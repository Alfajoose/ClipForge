"""Help → Check my PC (how fast this PC plays and exports video) and Help → Make a problem report
(one zip with the log, the PC's details and, if you like, the project — to send when something goes wrong)."""
from __future__ import annotations

import json
import os
import platform
import sys
import tempfile
import threading
import time
import zipfile

from ui_base import *  # noqa: F401,F403
import engine as E
import updater as U
from PySide6.QtWidgets import QPlainTextEdit, QTextBrowser

RESULTS_PATH = os.path.join(LOG_DIR, "pc_check.txt")
ISSUES_URL = f"https://github.com/{U.REPO}/issues/new"


# --------------------------------------------------------------------------- facts about this PC
def ram_gb() -> tuple:
    """(total, free) memory in GB, (0, 0) if it can't tell."""
    try:
        if sys.platform == "win32":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS(); m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys / 2 ** 30, m.ullAvailPhys / 2 ** 30
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.split()[0]) * 1024
        return info["MemTotal"] / 2 ** 30, info.get("MemAvailable", 0) / 2 ** 30
    except Exception:
        return 0.0, 0.0


def app_memory_mb() -> float:
    """Memory ClipForge itself is using (MB)."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            c = PMC(); c.cb = ctypes.sizeof(PMC)
            k = ctypes.windll.kernel32
            ctypes.windll.psapi.GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb)
            return c.WorkingSetSize / 2 ** 20
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except Exception:
        pass
    return 0.0


def cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        except Exception:
            pass
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or "unknown"


def free_disk_gb(path: str) -> float:
    try:
        import shutil
        return shutil.disk_usage(path).free / 2 ** 30
    except Exception:
        return 0.0


def system_facts(win=None) -> list:
    """[(label, value)] about the PC and ClipForge, for the check and the problem report."""
    tot, free = ram_gb()
    facts = [("ClipForge", f"{U.VERSION} ({'installed' if U.installed() else 'unzipped copy'})"),
             ("Windows" if sys.platform == "win32" else "System", f"{platform.platform()}"),
             ("Processor", f"{cpu_name()} — {os.cpu_count() or '?'} threads"),
             ("Memory", f"{tot:.1f} GB ({free:.1f} GB free)" if tot else "unknown"),
             ("Free disk space", f"{free_disk_gb(LOG_DIR):.0f} GB where ClipForge keeps its files")]
    rep = getattr(win, "gpu_report", None) if win is not None else None
    cards = (rep or {}).get("cards") or E.graphics_cards()
    facts.append(("Graphics", "; ".join(f"{n} (driver {v})" for n, v in cards) if cards else "unknown"))
    if rep:
        facts.append(("Graphics-card export", ", ".join(rep.get("works") or []) or "none works"))
        for k, why in (rep.get("why") or {}).items():
            if why != "not in this ffmpeg":
                facts.append((f"  {k}", why))
    try:
        from PySide6 import __version__ as pyside_v
        from PySide6.QtCore import qVersion
        facts.append(("Qt", f"{qVersion()} (PySide6 {pyside_v}), Python {platform.python_version()}"))
    except Exception:
        pass
    try:
        from PySide6.QtGui import QGuiApplication
        scr = QGuiApplication.primaryScreen()
        if scr is not None:
            g = scr.geometry()
            facts.append(("Screen", f"{g.width()}×{g.height()} at {round(scr.devicePixelRatio() * 100)}% scale"))
    except Exception:
        pass
    facts.append(("ClipForge memory now", f"{app_memory_mb():.0f} MB"))
    return facts


# --------------------------------------------------------------------------- the speed test
def _run(args, timeout=300):
    t0 = time.monotonic()
    r = E.run_quiet(args, timeout=timeout)
    return r.returncode == 0, time.monotonic() - t0, r.stderr.decode("utf-8", "replace") if r.stderr else ""


def make_test_clip(path, w, h, secs, fps=30, codec="libx264"):
    """A moving test picture (plus a tone) like a phone video — busy enough to be a fair test."""
    ff = E.find_ffmpeg()
    v = ["-c:v", codec, "-preset", "ultrafast"] + (["-tag:v", "hvc1", "-x265-params", "log-level=none"]
                                                    if codec == "libx265" else ["-crf", "20"])
    ok, _t, err = _run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r={fps}:d={secs}",
                        "-f", "lavfi", "-i", f"sine=f=440:d={secs}",
                        "-vf", "noise=alls=12:allf=t", "-pix_fmt", "yuv420p"] + v
                       + ["-c:a", "aac", "-shortest", path], timeout=600)
    return ok


def decode_fps(path, frames, hw=False) -> float:
    """How many frames a second this PC can unpack from the clip (what playing it needs)."""
    ff = E.find_ffmpeg()
    args = [ff, "-v", "error"] + (["-hwaccel", "auto"] if hw else []) + ["-i", path, "-an", "-f", "null", "-"]
    ok, t, _ = _run(args)
    return frames / t if ok and t > 0 else 0.0


def export_speed(src, secs, encoder="") -> float:
    """How many times faster than real time a 1080p export runs (with a title-like overlay and scaling)."""
    ff = E.find_ffmpeg()
    v = E.gpu_args(encoder, 23) if encoder else ["-c:v", "libx264", "-preset", E.SPEED_PRESETS["Balanced"],
                                                  "-crf", str(E.QUALITY["Balanced"]), "-pix_fmt", "yuv420p"]
    fc = "[0:v]scale=1920:1080,drawbox=x=100:y=800:w=900:h=140:color=black@0.5:t=fill,format=yuv420p[v]"
    ok, t, _ = _run([ff, "-v", "error", "-i", src, "-filter_complex", fc, "-map", "[v]", "-map", "0:a"] + v
                    + ["-c:a", "aac", "-f", "null", "-"])
    return secs / t if ok and t > 0 else 0.0


STEPS = ["Making test clips", "Playing 1080p", "Playing 4K", "Playing 4K HEVC (iPhone / Android)",
         "Playing 4K with the graphics card", "Exporting 1080p on the processor", "Exporting 1080p on the graphics card"]


class PCCheck(QObject):
    """Runs the speed test in the background; `step` reports (index, text) and `finished` the results dict."""
    step = Signal(int, str)
    finished = Signal(dict)

    def __init__(self, gpu_labels=(), short=False):
        super().__init__()
        self.gpu = [E.GPU_ENCODERS[g] for g in gpu_labels if g in E.GPU_ENCODERS]
        self.short = short          # quick version for the self-test
        self.cancelled = False

    def start(self):
        threading.Thread(target=self._go, daemon=True).start()

    def _emit(self, sig, *a):
        try:
            sig.emit(*a)
        except RuntimeError:
            pass

    def _go(self):
        res = {}
        try:
            res = self._measure()
        except Exception as ex:
            res["error"] = f"{ex.__class__.__name__}: {ex}"
        self._emit(self.finished, res)

    def _measure(self):
        d = tempfile.mkdtemp(prefix="clipforge_check_")
        s1, s4 = (2, 1) if self.short else (8, 4)
        size4 = (1280, 720) if self.short else (3840, 2160)     # the self-test doesn't need a real 4K clip
        hd, uhd, hevc = (os.path.join(d, n) for n in ("hd.mp4", "uhd.mp4", "uhd_hevc.mp4"))
        res = {"secs_hd": s1, "secs_4k": s4}
        self._emit(self.step, 0, "")
        if not (make_test_clip(hd, 1920, 1080, s1) and make_test_clip(uhd, *size4, s4)):
            res["error"] = "ffmpeg couldn't make the test clips"
            return res
        has_hevc = E.has_encoder("libx265") and make_test_clip(hevc, *size4, s4, codec="libx265")
        if self.cancelled:
            return res
        self._emit(self.step, 1, "")
        res["play_hd"] = decode_fps(hd, s1 * 30)
        self._emit(self.step, 2, "")
        res["play_4k"] = decode_fps(uhd, s4 * 30)
        self._emit(self.step, 3, "")
        res["play_hevc"] = decode_fps(hevc, s4 * 30) if has_hevc else 0.0
        if self.cancelled:
            return res
        self._emit(self.step, 4, "")
        res["play_4k_hw"] = decode_fps(hevc if has_hevc else uhd, s4 * 30, hw=True)
        self._emit(self.step, 5, "")
        res["export_cpu"] = export_speed(hd, s1)
        self._emit(self.step, 6, "")
        res["export_gpu"], res["gpu_encoder"] = 0.0, ""
        for enc in self.gpu:
            sp = export_speed(hd, s1, enc)
            if sp > res["export_gpu"]:
                res["export_gpu"], res["gpu_encoder"] = sp, enc
        try:
            import shutil
            shutil.rmtree(d, ignore_errors=True)
        except Exception:
            pass
        return res


def verdicts(res: dict) -> list:
    """[(ok: True/False/None, line)] in plain words."""
    out = []
    if res.get("error"):
        return [(False, "The check couldn't finish: " + res["error"])]
    hd, k4, hv, hw = (res.get(k, 0.0) for k in ("play_hd", "play_4k", "play_hevc", "play_4k_hw"))
    out.append((True if hd >= 60 else None if hd >= 30 else False,
                f"1080p video: unpacks at {hd:.0f} frames a second (playing needs 30) — " +
                ("plays smoothly" if hd >= 60 else "plays, but may stutter with several tracks" if hd >= 30 else
                 "too slow: turn on light preview copies (Preferences → Performance)")))
    best4 = max(k4, hw)
    out.append((True if best4 >= 45 else None if best4 >= 25 else False,
                f"4K video: {k4:.0f} frames a second on the processor" +
                (f", {hw:.0f} with the graphics card" if hw else "") + " — " +
                ("plays smoothly" if best4 >= 45 else
                 "ClipForge plays it from a light preview copy (made in the background); export is full quality")))
    if hv:
        out.append((True if max(hv, hw) >= 45 else None,
                    f"4K HEVC (iPhone / most Android phones): {hv:.0f} frames a second" +
                    ("" if max(hv, hw) >= 45 else " — played from a light preview copy")))
    cpu, gpu = res.get("export_cpu", 0.0), res.get("export_gpu", 0.0)
    out.append((True if cpu >= 1.5 else None if cpu >= 0.6 else False,
                f"Export on the processor: {cpu:.1f}× real time — a 1-minute video takes about "
                f"{_mins(60 / cpu) if cpu else '?'}"))
    if gpu:
        lab = next((k for k, v in E.GPU_ENCODERS.items() if v == res.get("gpu_encoder")), res.get("gpu_encoder"))
        out.append((True, f"Export on the graphics card ({lab}): {gpu:.1f}× real time — about "
                          f"{_mins(60 / gpu)} for a 1-minute video" +
                    (" — it's the faster one, so Auto uses it" if gpu > cpu else "")))
    else:
        out.append((None, "Export on the graphics card: not available on this PC — the processor does it"))
    tot, _free = ram_gb()
    if tot:
        out.append((True if tot >= 8 else None if tot >= 6 else False,
                    f"Memory: {tot:.0f} GB" + ("" if tot >= 8 else " — close other apps when editing long or 4K videos")))
    return out


def _mins(s: float) -> str:
    return f"{s:.0f} seconds" if s < 90 else f"{s / 60:.1f} minutes"


def results_text(res: dict, win=None) -> str:
    lines = [f"ClipForge PC check — {time.strftime('%Y-%m-%d %H:%M')}", ""]
    lines += [f"{k}: {v}" for k, v in system_facts(win)]
    lines += [""] + [("✓ " if ok else "⚠ " if ok is None else "✗ ") + t for ok, t in verdicts(res)]
    lines += ["", "raw: " + json.dumps({k: (round(v, 2) if isinstance(v, float) else v) for k, v in res.items()})]
    return "\n".join(lines)


class PCCheckDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Check my PC")
        self.resize(720, 560)
        v = QVBoxLayout(self)
        hd = QLabel("How well does this PC play and export video?")
        hd.setStyleSheet("font-size:15px; font-weight:700; color:#f4f1ea;")
        v.addWidget(hd)
        v.addWidget(QLabel("ClipForge makes short test clips (1080p, 4K and phone-style HEVC), plays them and exports "
                           "them. It takes about a minute; nothing leaves your PC."))
        self.view = QTextBrowser(); self.view.setOpenExternalLinks(False)
        v.addWidget(self.view, 1)
        self.bar = QProgressBar(); self.bar.setRange(0, len(STEPS)); self.bar.setValue(0)
        v.addWidget(self.bar)
        row = QHBoxLayout()
        self.copy_b = QPushButton("Copy results"); self.copy_b.clicked.connect(self._copy); self.copy_b.setEnabled(False)
        self.report_b = QPushButton("Make a problem report…"); self.report_b.clicked.connect(win.problem_report)
        self.fix_b = QPushButton("Use light copies for every video")
        self.fix_b.setToolTip("Ordinary videos play from a light copy too, so the preview keeps up on this PC")
        self.fix_b.clicked.connect(lambda: (win.use_light_copies_for_all(), self.fix_b.setVisible(False)))
        self.fix_b.setVisible(False)
        row.addWidget(self.copy_b); row.addWidget(self.report_b); row.addWidget(self.fix_b); row.addStretch(1)
        self.start_b = QPushButton("Start the check")
        self.start_b.setStyleSheet(f"QPushButton {{ background:{ACCENT}; color:white; border:none; font-weight:600;"
                                   " padding:7px 22px; }")
        self.start_b.clicked.connect(self.run)
        close = QPushButton("Close"); close.clicked.connect(self.close)
        row.addWidget(self.start_b); row.addWidget(close)
        v.addLayout(row)
        self.text = ""
        self.res = None
        self._show_facts()
        if os.path.isfile(RESULTS_PATH):
            try:
                with open(RESULTS_PATH, encoding="utf-8") as f:
                    self.text = f.read()
                self.view.append("<br><span style='color:#99968f'>Last check:</span><pre>" +
                                 html_escape(self.text.split("\n\n", 2)[-1].split("\nraw:")[0]) + "</pre>")
                self.copy_b.setEnabled(True)
            except OSError:
                pass

    def _show_facts(self):
        rows = "".join(f"<tr><td style='color:#99968f;padding-right:14px'>{html_escape(k)}</td>"
                       f"<td>{html_escape(str(v))}</td></tr>" for k, v in system_facts(self.win))
        self.view.setHtml(f"<table>{rows}</table>")

    def run(self, short=False):
        self.start_b.setEnabled(False); self.copy_b.setEnabled(False)
        self._show_facts()
        self.view.append("<br><b>Checking…</b>")
        self.bar.setValue(0)
        rep = getattr(self.win, "gpu_report", None) or {}
        self.job = PCCheck(rep.get("works") or getattr(self.win, "gpu_encoders", []) or [], short=short)
        self.job.step.connect(self._step)
        self.job.finished.connect(self._done)
        self.job.start()
        return self.job

    def _step(self, i, _t):
        try:
            self.bar.setValue(i)
            self.view.append(f"<span style='color:#b6b3ac'>• {html_escape(STEPS[i])}…</span>")
        except RuntimeError:
            pass

    def _done(self, res):
        try:
            self.res = res
            self.bar.setValue(len(STEPS))
            self.text = results_text(res, self.win)
            try:
                with open(RESULTS_PATH, "w", encoding="utf-8") as f:
                    f.write(self.text)
            except OSError:
                pass
            log("PC check:\n" + self.text)
            self._apply(res)
            self._show_facts()
            col = {True: "#7bd88f", None: "#e0b050", False: "#ff6b6b"}
            sym = {True: "✓", None: "⚠", False: "✗"}
            self.view.append("<br><b>Results</b>")
            for ok, t in verdicts(res):
                self.view.append(f"<span style='color:{col[ok]}'>{sym[ok]}</span>&nbsp; {html_escape(t)}")
            self.view.append("<br><span style='color:#99968f'>The results are kept and go into a problem report. "
                             "Copy them to send them on.</span>")
            self.start_b.setEnabled(True); self.start_b.setText("Check again")
            self.copy_b.setEnabled(True)
        except RuntimeError:
            pass

    def _apply(self, res):
        """Use what the check found: the faster encoder for Auto, and offer light copies on a slow PC."""
        st = self.win.settings
        cpu, gpu = res.get("export_cpu", 0.0), res.get("export_gpu", 0.0)
        if cpu and gpu:
            st.setValue("auto_cpu", cpu > gpu * 1.1)
        slow = 0 < res.get("play_hd", 0.0) < 60
        self.fix_b.setVisible(slow and not st.value("proxy_all", False, type=bool))

    def _copy(self):
        QApplication.clipboard().setText(self.text)
        self.copy_b.setText("Copied ✓")
        QTimer.singleShot(1500, lambda: self.copy_b.setText("Copy results"))

    def closeEvent(self, e):
        if getattr(self, "job", None) is not None:
            self.job.cancelled = True
        super().closeEvent(e)


def html_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# --------------------------------------------------------------------------- problem report
def _private(text: str) -> str:
    """Hide the Windows user name in paths (C:\\Users\\name\\... -> ~\\...)."""
    home = os.path.expanduser("~")
    out = text.replace(home, "~")
    return out.replace(home.replace("\\", "/"), "~")


def _tail(path: str, max_bytes: int = 3 * 2 ** 20) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - max_bytes))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


SKIP_SETTINGS = ("recent", "geometry", "state", "splitter", "card_pictures")


def make_report(win, out_path: str, what: str = "", include_project: bool = True) -> list:
    """Write the problem report zip. Returns the names of the files in it."""
    names = []
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        def add(name, text):
            z.writestr(name, _private(text)); names.append(name)
        add("what_happened.txt", what.strip() or "(nothing written)")
        add("pc.txt", "\n".join(f"{k}: {v}" for k, v in system_facts(win)))
        add("clipforge.log", _tail(LOG_PATH))
        for extra in ("update-install.log", "update-result.txt", "pc_check.txt"):
            p = os.path.join(LOG_DIR, extra)
            if os.path.isfile(p):
                add(extra, _tail(p, 2 ** 20))
        st = getattr(win, "settings", None)
        if st is not None:
            keep = {}
            for k in st.allKeys():
                if any(s in k.lower() for s in SKIP_SETTINGS):
                    continue
                val = st.value(k)
                keep[k] = val if isinstance(val, (bool, int, float, str)) else str(val)
            add("settings.json", json.dumps(keep, indent=1, sort_keys=True))
        if include_project and getattr(win, "project", None) is not None:
            try:
                d = win.project.to_dict()
                add("project.cfproj", json.dumps(d, indent=1))
                media = sorted({c.get("path", "") for c in d.get("clips", [])} |
                               {c.get("path", "") for t in d.get("tracks", []) for c in t.get("clips", [])})
                info = []
                for p in media:
                    if not p or "ClipForge" in p and "stickers" in p:
                        continue
                    if os.path.isfile(p):
                        mi = win.media.get(p) if hasattr(win, "media") else None
                        info.append(f"{p}  —  {os.path.getsize(p) / 2 ** 20:.1f} MB" +
                                    (f", {mi.width}×{mi.height}, {mi.duration:.1f} s, {getattr(mi, 'vcodec', '')}"
                                     if mi is not None else ""))
                    else:
                        info.append(f"{p}  —  missing")
                add("media.txt", "\n".join(info) or "(no media)")
            except Exception as ex:
                add("project_error.txt", repr(ex))
    return names


class ProblemReportDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Make a problem report")
        self.resize(600, 460)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("<b>What happened?</b> What were you doing, what did you expect, what went wrong?"))
        self.what = QPlainTextEdit()
        self.what.setPlaceholderText("e.g. I dragged a 4K video onto the timeline and the preview froze…")
        v.addWidget(self.what, 1)
        self.proj = QCheckBox("Include the project (the edit itself — not your videos or photos)")
        self.proj.setChecked(True)
        v.addWidget(self.proj)
        note = QLabel("The report is one .zip file with ClipForge's log, this PC's details (processor, memory, "
                      "graphics), your settings and the PC check results. Your Windows user name is taken out "
                      "of file paths. Nothing is sent anywhere — you choose where to send the file.")
        note.setWordWrap(True); note.setStyleSheet("color:#a8a49b;")
        v.addWidget(note)
        row = QHBoxLayout(); row.addStretch(1)
        self.save_b = QPushButton("Save the report…")
        self.save_b.setStyleSheet(f"QPushButton {{ background:{ACCENT}; color:white; border:none; font-weight:600;"
                                  " padding:7px 22px; }")
        self.save_b.clicked.connect(self.save)
        close = QPushButton("Close"); close.clicked.connect(self.close)
        row.addWidget(self.save_b); row.addWidget(close)
        v.addLayout(row)
        self.saved = ""

    def default_path(self):
        d = os.path.join(os.path.expanduser("~"), "Desktop")
        if not os.path.isdir(d):
            d = os.path.expanduser("~")
        return os.path.join(d, f"ClipForge report {time.strftime('%Y-%m-%d %H%M')}.zip")

    def save(self, path=None):
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Save the problem report", self.default_path(), "Zip (*.zip)")
            if not path:
                return ""
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            make_report(self.win, path, self.what.toPlainText(), self.proj.isChecked())
        except OSError as ex:
            QMessageBox.warning(self, "Problem report", f"Couldn't save the report:\n{ex}")
            return ""
        self.saved = path
        log(f"problem report saved: {_private(path)}")
        if not getattr(self.win, "_testing", False):
            box = QMessageBox(QMessageBox.Information, "Problem report",
                              f"Saved:\n{path}\n\nSend this file to the ClipForge developer — for example attach it "
                              "to a new issue on GitHub.", parent=self)
            show = box.addButton("Show the file", QMessageBox.ActionRole)
            gh = box.addButton("Open GitHub issues", QMessageBox.ActionRole)
            box.addButton(QMessageBox.Close)
            box.exec()
            from PySide6.QtGui import QDesktopServices
            if box.clickedButton() is show:
                reveal(path)
            elif box.clickedButton() is gh:
                QDesktopServices.openUrl(QUrl(ISSUES_URL))
        return path


def reveal(path):
    """Show a file in Explorer (selected)."""
    import subprocess
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))
    except Exception:
        pass
