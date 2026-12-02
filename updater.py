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
