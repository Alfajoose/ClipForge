"""Update check for ClipForge: asks GitHub for the latest release and downloads its installer.
No Qt in here (the window shows the banner)."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import urllib.request

REPO = "Alfajoose/ClipForge"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"

try:
    from _version import VERSION   # written by the build
except Exception:                  # running from source
    VERSION = "dev"


def parse_version(v: str) -> tuple:
    """'v1.0.17' -> (1, 0, 17); anything unparsable -> ()."""
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:4])


def is_newer(tag: str, current: str | None = None) -> bool:
    new, cur = parse_version(tag), parse_version(VERSION if current is None else current)
    return bool(new) and bool(cur) and new > cur


def installed() -> bool:
    """True when this copy was installed with the setup program (it has an uninstaller next to it)."""
    if not getattr(sys, "frozen", False):
        return False
    d = os.path.dirname(sys.executable)
    return any(f.lower().startswith("unins") and f.lower().endswith(".exe") for f in os.listdir(d))


def check_latest(timeout: float = 8.0) -> dict | None:
    """{'tag', 'version', 'notes', 'page', 'setup_url', 'setup_size'} of the newest release, or None."""
    req = urllib.request.Request(API_LATEST, headers={"Accept": "application/vnd.github+json",
                                                      "User-Agent": "ClipForge-update-check"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    tag = data.get("tag_name") or ""
    if not tag:
        return None
    setup = next((a for a in data.get("assets", []) if a.get("name", "").lower().endswith(".exe")
                  and "setup" in a.get("name", "").lower()), None)
    return {"tag": tag, "version": tag.lstrip("vV"), "notes": data.get("body") or "",
            "page": data.get("html_url") or RELEASES_PAGE,
            "setup_url": setup.get("browser_download_url") if setup else "",
            "setup_size": int(setup.get("size") or 0) if setup else 0}


def download(url: str, progress=lambda f: None, cancel=lambda: False) -> str:
    """Download the installer to a temp folder and return its path."""
    d = tempfile.mkdtemp(prefix="clipforge_update_")
    out = os.path.join(d, os.path.basename(url.split("?")[0]) or "ClipForge-Setup.exe")
    req = urllib.request.Request(url, headers={"User-Agent": "ClipForge-update-check"})
    with urllib.request.urlopen(req, timeout=30) as r, open(out, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            if cancel():
                raise InterruptedError("cancelled")
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if total:
                progress(got / total)
    if total and got < total:
        raise IOError("The download was cut off. Please try again.")
    return out


def end_child_processes() -> int:
    """End every process this app started (and theirs): FFmpeg helpers making previews, proxies, stills or
    thumbnails run from the app's own folder and would lock the files the installer must replace.
    Windows only; returns how many were ended."""
    if sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]

    H, D = wintypes.HANDLE, wintypes.DWORD
    k32.CreateToolhelp32Snapshot.restype = H; k32.CreateToolhelp32Snapshot.argtypes = [D, D]
    k32.Process32FirstW.argtypes = [H, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32NextW.argtypes = [H, ctypes.POINTER(PROCESSENTRY32W)]
    k32.OpenProcess.restype = H; k32.OpenProcess.argtypes = [D, wintypes.BOOL, D]
    k32.TerminateProcess.argtypes = [H, wintypes.UINT]
    k32.WaitForSingleObject.argtypes = [H, D]
    k32.CloseHandle.argtypes = [H]
    k32.GetProcessTimes.argtypes = [H] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)          # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return 0
    parent_of = {}
    try:
        e = PROCESSENTRY32W(); e.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            parent_of[e.th32ProcessID] = e.th32ParentProcessID
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    me = os.getpid()
    mine, grew = {me}, True
    while grew:                       # children, grandchildren, ...
        grew = False
        for pid, ppid in parent_of.items():
            if ppid in mine and pid not in mine and pid != ppid:
                mine.add(pid); grew = True
    def created(h):
        c, x, k, u = (wintypes.FILETIME() for _ in range(4))
        if not k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(x), ctypes.byref(k), ctypes.byref(u)):
            return None
        return (c.dwHighDateTime << 32) | c.dwLowDateTime

    k32.GetCurrentProcess.restype = wintypes.HANDLE
    my_start = created(k32.GetCurrentProcess())
    ended = 0
    for pid in mine - {me}:
        # PROCESS_TERMINATE | SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
        h = k32.OpenProcess(0x0001 | 0x00100000 | 0x1000, False, pid)
        if not h:
            continue
        try:
            t = created(h)
            # process ids are reused, and Windows never re-parents orphans: only end what started after us
            if my_start is None or t is None or t < my_start:
                continue
            if k32.TerminateProcess(h, 1):
                k32.WaitForSingleObject(h, 2000)
                ended += 1
        finally:
            k32.CloseHandle(h)
    return ended
