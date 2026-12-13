"""Preferences (Edit → Preferences, Ctrl+,) and Project settings (File → Project settings…).

Every option here changes something real in ClipForge; they are kept in the same QSettings as the rest of the
app. `get(settings, key)` reads one with its default, `apply(win)` pushes them into the running app."""
from __future__ import annotations

import os
import shutil
import tempfile
import time

from ui_base import *  # noqa: F401,F403
import ui_base as B
from PySide6.QtWidgets import QTabWidget, QDoubleSpinBox, QSpinBox, QLineEdit, QFontComboBox, QGridLayout

import engine as E
import updater as U

# key -> default
DEFAULTS = {
    # General
    "update_check": "start",            # start | daily | weekly | never
    "auto_download_updates": True,
    "welcome_every_start": False,
    # Folders
    "project_dir": "",                  # "" = the last folder used
    "export_dir": "",
    "autosave_on": True,
    "autosave_min": 1,
    "save_backup": True,                # keep the previous save as name.cfproj.bak
    # Editing
    "photo_len": 5.0,
    "trans_len": 1.0,
    "title_len": 3.0,
    "freeze_len": 2.0,
    "adjust_len": 5.0,
    "text_font": "Arial",
    # Storage
    "temp_auto": True,
    "temp_days": 7,
    "proxies_on_exit": False,
    # Performance
    "gpu_encode": True,
    "gpu_decode": True,
    "proxy_all": False,          # light preview copies of every video, not only heavy footage (slow PCs)
    "auto_cpu": False,           # the PC check found the processor exports faster than the graphics card
    # Project defaults (new projects)
    "proj_w": 1920, "proj_h": 1080, "proj_fps": 30, "proj_fill": "black", "proj_sr": 48000,
}

UPDATE_CHECKS = {"Every time ClipForge starts": "start", "Once a day": "daily", "Once a week": "weekly",
                 "Never (only Help → Check for updates)": "never"}


def get(settings, key):
    d = DEFAULTS[key]
    v = settings.value(key, d)
    try:
        if isinstance(d, bool):
            return v if isinstance(v, bool) else str(v).lower() in ("true", "1", "yes")
        if isinstance(d, int):
            return int(float(v))
        if isinstance(d, float):
            return float(v)
    except (TypeError, ValueError):
        return d
    return v if v is not None else d


def apply(win):
    """Push the preferences into the running app."""
    s = win.settings
    E.DEFAULT_IMAGE_SECONDS = get(s, "photo_len")
    E.HW_DECODE = get(s, "gpu_decode")
    on = get(s, "autosave_on")
    win.autosave_timer.setInterval(max(1, get(s, "autosave_min")) * 60000)
    if on and not win.autosave_timer.isActive():
        win.autosave_timer.start()
    elif not on:
        win.autosave_timer.stop()
    if hasattr(win, "auto_dl_act"):
        win.auto_dl_act.setChecked(get(s, "auto_download_updates"))


def update_check_due(settings) -> bool:
    """Should the automatic update check run now?"""
    how = get(settings, "update_check")
    if how == "never":
        return False
    if how == "start":
        return True
    try:
        last = float(settings.value("last_update_check", 0) or 0)
    except (TypeError, ValueError):
        last = 0
    return time.time() - last >= (86400 if how == "daily" else 7 * 86400)


def new_project_defaults(settings) -> dict:
    return {"width": get(settings, "proj_w"), "height": get(settings, "proj_h"), "fps": get(settings, "proj_fps"),
            "bg_fill": get(settings, "proj_fill"), "sample_rate": get(settings, "proj_sr")}


# ------------------------------------------------------------------ storage
def _size(path: str) -> tuple:
    """(files, bytes) under path."""
    n = b = 0
    if os.path.isfile(path):
        return 1, os.path.getsize(path)
    for root, _d, files in os.walk(path):
        for f in files:
            try:
                b += os.path.getsize(os.path.join(root, f)); n += 1
            except OSError:
                pass
    return n, b


def temp_items() -> list:
    """ClipForge's leftovers in the system temp folder (scratch folders of exports, stills, voice takes…)."""
    t = tempfile.gettempdir()
    out = []
    try:
        for f in os.listdir(t):
            if f.startswith("clipforge_") and f != os.path.basename(B.THUMB_DIR):
                out.append(os.path.join(t, f))
    except OSError:
        pass
    return out


def _remove(p: str) -> None:
    try:
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        else:
            os.remove(p)
    except OSError:
        pass


def clean_temp(older_than_days: float = 0.0) -> tuple:
    """Delete ClipForge temp files (only those older than `older_than_days`, when given). -> (items, bytes)"""
    cut = time.time() - older_than_days * 86400
    n = b = 0
    for p in temp_items():
        try:
            if older_than_days and os.path.getmtime(p) > cut:
                continue
        except OSError:
            continue
        b += _size(p)[1]
        _remove(p); n += 1
    return n, b


def fmt_size(b: float) -> str:
    if b < 1e6:
        return f"{b / 1e3:.0f} KB"
    if b < 1e9:
        return f"{b / 1e6:.1f} MB"
    return f"{b / 1e9:.2f} GB"


def _hint(text: str) -> QLabel:
    l = QLabel(text); l.setWordWrap(True); l.setStyleSheet("color:#99968f;")
    return l


def _head(text: str) -> QLabel:
    l = QLabel(text); l.setStyleSheet(f"color:{B.ACCENT_HOT}; font-weight:700; margin-top:8px;")
    return l


class PreferencesDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.s = win.settings
        self.setWindowTitle("Preferences")
        self.setMinimumSize(560, 560)
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self._build_general()
        self._build_folders()
        self._build_editing()
        self._build_storage()
        self._build_performance()
        row = QHBoxLayout()
        reset = QPushButton("Restore defaults"); reset.clicked.connect(self._restore_defaults)
        row.addWidget(reset); row.addStretch(1)
        ok = QPushButton("OK"); ok.setDefault(True); ok.clicked.connect(self._ok)
        cancel = QPushButton("Cancel"); cancel.clicked.connect(self.reject)
        apply_b = QPushButton("Apply"); apply_b.clicked.connect(self.save)
        for b_ in (ok, cancel, apply_b):
            row.addWidget(b_)
        lay.addLayout(row)
        self.load()

    # ---- pages
    def _page(self, title):
        w = QWidget(); f = QVBoxLayout(w); f.setContentsMargins(14, 10, 14, 10)
        self.tabs.addTab(w, title)
        return f

    def _build_general(self):
        f = self._page("General")
        f.addWidget(_head("Updates"))
        g = QFormLayout()
        self.upd = QComboBox(); self.upd.addItems(UPDATE_CHECKS.keys())
        g.addRow("Check for updates", self.upd)
        f.addLayout(g)
        self.auto_dl = QCheckBox("Download updates in the background, then offer Restart to update")
        f.addWidget(self.auto_dl)
        f.addWidget(_head("Start-up"))
        self.welcome = QCheckBox("Show the quick start guide every time ClipForge starts")
        f.addWidget(self.welcome)
        f.addWidget(_head("Messages"))
        r = QHBoxLayout()
        b = QPushButton("Reset"); b.clicked.connect(self._reset_messages)
        r.addWidget(b); r.addWidget(_hint("Shows skipped updates and the quick start guide again."), 1)
        f.addLayout(r)
        r = QHBoxLayout()
        b = QPushButton("Clear"); b.clicked.connect(self._clear_recent)
        r.addWidget(b); r.addWidget(_hint("Empties File → Open recent."), 1)
        f.addLayout(r)
        f.addStretch(1)

    def _folder_row(self, grid, row, label, edit, placeholder):
        grid.addWidget(QLabel(label), row, 0)
        edit.setPlaceholderText(placeholder)
        grid.addWidget(edit, row, 1)
        b = QPushButton("Change…")
        b.clicked.connect(lambda: self._pick_folder(edit))
        grid.addWidget(b, row, 2)

    def _pick_folder(self, edit):
        d = QFileDialog.getExistingDirectory(self, "Choose a folder", edit.text() or os.path.expanduser("~"))
        if d:
            edit.setText(d)

    def _build_folders(self):
        f = self._page("Folders")
        f.addWidget(_head("Default folders"))
        grid = QGridLayout()
        self.proj_dir = QLineEdit(); self.exp_dir = QLineEdit()
        self._folder_row(grid, 0, "Projects", self.proj_dir, "The last folder you used")
        self._folder_row(grid, 1, "Exports", self.exp_dir, "The last folder you exported to")
        f.addLayout(grid)
        f.addWidget(_hint("Leave empty to start in the folder you used last time."))
        f.addWidget(_head("Auto-save and backups"))
        r = QHBoxLayout()
        self.as_on = QCheckBox("Auto-save my project every")
        self.as_min = QSpinBox(); self.as_min.setRange(1, 60); self.as_min.setSuffix(" min")
        self.as_on.toggled.connect(self.as_min.setEnabled)
        r.addWidget(self.as_on); r.addWidget(self.as_min); r.addStretch(1)
        f.addLayout(r)
        f.addWidget(_hint("If ClipForge or Windows crashes, the auto-saved copy is offered the next time it starts."))
        self.backup = QCheckBox("Keep the previous version when saving (project.cfproj.bak)")
        f.addWidget(self.backup)
        f.addWidget(_head("Where ClipForge keeps its files"))
        r = QHBoxLayout()
        lbl = QLabel(LOG_DIR); lbl.setTextInteractionFlags(Qt.TextSelectableByMouse); lbl.setWordWrap(True)
        b = QPushButton("Open"); b.clicked.connect(lambda: self._open(LOG_DIR))
        r.addWidget(lbl, 1); r.addWidget(b)
        f.addLayout(r)
        f.addStretch(1)

    def _len_spin(self, lo=0.1, hi=600.0):
        sp = QDoubleSpinBox(); sp.setRange(lo, hi); sp.setDecimals(1); sp.setSingleStep(0.5); sp.setSuffix(" s")
        return sp

    def _build_editing(self):
        f = self._page("Editing")
        f.addWidget(_head("Default lengths"))
        g = QFormLayout()
        self.photo_len = self._len_spin(); g.addRow("Photos", self.photo_len)
        self.trans_len = self._len_spin(0.1, 10.0); g.addRow("Transitions", self.trans_len)
        self.title_len = self._len_spin(); g.addRow("Text and titles", self.title_len)
        self.freeze_len = self._len_spin(0.1, 60.0); g.addRow("Freeze frames", self.freeze_len)
        self.adjust_len = self._len_spin(); g.addRow("Adjustment layers", self.adjust_len)
        f.addLayout(g)
        f.addWidget(_hint("Used for new items. A transition is never longer than its clips allow."))
        f.addWidget(_head("Text"))
        g = QFormLayout()
        self.font = QFontComboBox(); g.addRow("Default font for new text", self.font)
        f.addLayout(g)
        f.addStretch(1)

    def _build_storage(self):
        f = self._page("Storage")
        f.addWidget(_hint("Files ClipForge makes to work faster. Clearing them is safe: what is needed is made "
                          "again (speech models are downloaded again)."))
        self.store_grid = QGridLayout(); self.store_grid.setColumnStretch(1, 1)
        f.addLayout(self.store_grid)
        self.store_rows = {}
        win = self.win
        import sfx as SFX
        import speech as SP
        rows = [
            ("proxies", "Smooth-preview copies", lambda: [win.proxy_dir()], win.clear_proxies),
            ("thumbs", "Thumbnails and filmstrips", lambda: [B.THUMB_DIR], None),
            ("temp", "Temporary files", temp_items, lambda: clean_temp(0)),
            ("updates", "Downloaded updates", lambda: [U.updates_dir()], None),
            ("models", "Speech-to-text models", lambda: [SP.model_dir()], None),
            ("sfx", "Your sounds and sound packs", lambda: [SFX.my_dir()], None),
            ("old_sfx", "Old built-in sounds (no longer used)", lambda: [SFX.old_sfx_dir()], None),
            ("emoji", "Caption emoji", lambda: [os.path.join(LOG_DIR, "emoji")], None),
        ]
        for r_, (key, label, paths, clear) in enumerate(rows):
            self.store_grid.addWidget(QLabel(label), r_, 0)
            info = QLabel("…"); info.setStyleSheet("color:#99968f;")
            self.store_grid.addWidget(info, r_, 1)
            b = QPushButton("Clear")
            b.clicked.connect(lambda _=False, k=key: self._clear(k))
            self.store_grid.addWidget(b, r_, 2)
            o = QPushButton("Open")
            o.clicked.connect(lambda _=False, p=paths, k=key: self._open(
                tempfile.gettempdir() if k == "temp" else (p() or [LOG_DIR])[0]))
            self.store_grid.addWidget(o, r_, 3)
            self.store_rows[key] = (info, paths, clear, b)
        f.addWidget(_head("Clean up by itself"))
        r = QHBoxLayout()
        self.temp_auto = QCheckBox("On start-up, delete temporary files older than")
        self.temp_days = QSpinBox(); self.temp_days.setRange(1, 365); self.temp_days.setSuffix(" days")
        self.temp_auto.toggled.connect(self.temp_days.setEnabled)
        r.addWidget(self.temp_auto); r.addWidget(self.temp_days); r.addStretch(1)
        f.addLayout(r)
        self.px_exit = QCheckBox("Delete the smooth-preview copies when ClipForge closes")
        f.addWidget(self.px_exit)
        f.addStretch(1)
        QTimer.singleShot(0, self._refresh_storage)

    def _refresh_storage(self):
        for key, (info, paths, _c, b) in self.store_rows.items():
            n = s_ = 0
            for p in paths():
                if os.path.exists(p):
                    a, c = _size(p); n += a; s_ += c
            info.setText(f"{n} file{'s' if n != 1 else ''}, {fmt_size(s_)}")
            b.setEnabled(n > 0)

    def _clear(self, key):
        info, paths, clear, _b = self.store_rows[key]
        if key == "sfx" and QMessageBox.question(
                self, "Your sounds", "Delete all the sounds and sound packs you added to ClipForge?\n"
                "(The files you added them from aren't touched.)") != QMessageBox.Yes:
            return
        if key == "models" and QMessageBox.question(
                self, "Speech models", "Delete the speech-to-text models? Auto captions download them again "
                "(about 150 MB for the standard model) the next time you use them.") != QMessageBox.Yes:
            return
        if clear:
            clear()
        else:
            for p in paths():
                if os.path.isdir(p):
                    for f in os.listdir(p):
                        _remove(os.path.join(p, f))
        self._refresh_storage()

    def _build_performance(self):
        f = self._page("Performance")
        f.addWidget(_head("Graphics card"))
        self.gpu_enc = QCheckBox("Export with the graphics card when it can (much faster)")
        f.addWidget(self.gpu_enc)
        self.gpu_dec = QCheckBox("Also decode video on the graphics card while exporting")
        f.addWidget(self.gpu_dec)
        r = QHBoxLayout()
        b = QPushButton("Check my graphics card"); b.clicked.connect(self._gpu_check)
        self.gpu_lbl = QLabel(); self.gpu_lbl.setWordWrap(True)
        self.gpu_lbl.setTextFormat(Qt.RichText)
        self._show_gpus(getattr(self.win, "gpu_report", None), checked=False)
        r.addWidget(b); r.addWidget(self.gpu_lbl, 1)
        f.addLayout(r)
        f.addWidget(_hint("If a graphics-card export fails, ClipForge finishes it on the CPU by itself."))
        f.addWidget(_head("Preview"))
        self.smooth = QCheckBox("Smooth playback: prepare the preview in the background")
        f.addWidget(self.smooth)
        f.addWidget(_hint("Renders effects, transitions and titles ahead of the playhead so they play without "
                          "stutter. Uses some CPU while you edit."))
        self.proxies = QCheckBox("Play heavy footage (4K, phone HEVC) from light copies")
        f.addWidget(self.proxies)
        self.proxy_all = QCheckBox("Use light copies for every video (for slower PCs)")
        self.proxy_all.setToolTip("Even ordinary 1080p videos play from a light 540p copy, made in the background. "
                                  "Help → Check my PC suggests this when it would help.")
        f.addWidget(self.proxy_all)
        self.proxies.toggled.connect(self.proxy_all.setEnabled)
        f.addWidget(_hint("Exports always use the original files."))
        f.addStretch(1)

    def _show_gpus(self, rep, checked=True):
        """rep: E.gpu_report() (None while the start-up check is still running)."""
        if rep is None:
            self.gpu_lbl.setText("Checking your graphics card…" if not checked else "Testing…")
            self.gpu_lbl.setStyleSheet("color:#99968f;")
            if not checked:
                QTimer.singleShot(1000, lambda: self._still_here() and self._show_gpus(
                    getattr(self.win, "gpu_report", None), checked=False))
            return
        import html
        cards = rep.get("cards") or []
        lines = []
        if cards:
            lines.append("<b>Your graphics:</b> " + ", ".join(
                html.escape(n) + (f" <span style='color:#99968f'>(driver {html.escape(E.nvidia_driver(v) if 'nvidia' in n.lower() else v)})</span>"
                                  if v else "") for n, v in cards))
        works = rep.get("works") or []
        if works:
            lines.append("<span style='color:#7fd07f'>✓ Exports can use: " + ", ".join(works) + "</span>")
        else:
            lines.append("<span style='color:#e8b04a'>No graphics-card encoder works right now — exports use the "
                         "CPU (slower, same quality).</span>")
        # why the card's own encoder failed (only for the makers actually in this PC, when we know them)
        makers = " ".join(n.lower() for n, _v in cards)
        for label, why in (rep.get("why") or {}).items():
            vendor = label.split(" ")[0].lower()
            relevant = (vendor in makers) if cards else (label != "Windows (Media Foundation)")
            if label in works or not relevant or why == "not in this ffmpeg":
                continue
            lines.append(f"<span style='color:#ff9a8a'>✗ {html.escape(label)}: {html.escape(why)}</span>")
        self.gpu_lbl.setText("<br>".join(lines))
        self.gpu_lbl.setStyleSheet("")

    def _still_here(self) -> bool:
        try:
            return self.isVisible()
        except RuntimeError:
            return False

    def _gpu_check(self):
        import threading
        self._show_gpus(None)
        res = {}
        th = threading.Thread(target=lambda: res.__setitem__("g", E.gpu_report()), daemon=True)
        th.start()

        def poll():
            if th.is_alive():
                QTimer.singleShot(200, poll); return
            rep = res.get("g") or {"cards": [], "works": [], "why": {}}
            self.win.gpu_report, self.win.gpu_encoders = rep, rep["works"]
            if self._still_here():
                self._show_gpus(rep)
        QTimer.singleShot(200, poll)

    # ---- load / save
    def load(self):
        g = (lambda k: get(self.s, k))
        self.upd.setCurrentText(next((k for k, v in UPDATE_CHECKS.items() if v == g("update_check")),
                                     list(UPDATE_CHECKS)[0]))
        self.auto_dl.setChecked(g("auto_download_updates"))
        self.welcome.setChecked(g("welcome_every_start"))
        self.proj_dir.setText(g("project_dir")); self.exp_dir.setText(g("export_dir"))
        self.as_on.setChecked(g("autosave_on")); self.as_min.setValue(g("autosave_min"))
        self.as_min.setEnabled(g("autosave_on"))
        self.backup.setChecked(g("save_backup"))
        for k in ("photo_len", "trans_len", "title_len", "freeze_len", "adjust_len"):
            getattr(self, k).setValue(g(k))
        self.font.setCurrentFont(QFont(g("text_font")))
        self.temp_auto.setChecked(g("temp_auto")); self.temp_days.setValue(g("temp_days"))
        self.temp_days.setEnabled(g("temp_auto"))
        self.px_exit.setChecked(g("proxies_on_exit"))
        self.gpu_enc.setChecked(g("gpu_encode")); self.gpu_dec.setChecked(g("gpu_decode"))
        self.smooth.setChecked(bool(getattr(self.win, "_rp_on", True)))
        self.proxies.setChecked(bool(B.USE_PROXIES))
        self.proxy_all.setChecked(g("proxy_all")); self.proxy_all.setEnabled(bool(B.USE_PROXIES))

    def save(self):
        s = self.s
        s.setValue("update_check", UPDATE_CHECKS[self.upd.currentText()])
        s.setValue("auto_download_updates", self.auto_dl.isChecked())
        s.setValue("welcome_every_start", self.welcome.isChecked())
        s.setValue("project_dir", self.proj_dir.text().strip())
        s.setValue("export_dir", self.exp_dir.text().strip())
        s.setValue("autosave_on", self.as_on.isChecked()); s.setValue("autosave_min", self.as_min.value())
        s.setValue("save_backup", self.backup.isChecked())
        for k in ("photo_len", "trans_len", "title_len", "freeze_len", "adjust_len"):
            s.setValue(k, round(getattr(self, k).value(), 2))
        s.setValue("text_font", self.font.currentFont().family())
        s.setValue("temp_auto", self.temp_auto.isChecked()); s.setValue("temp_days", self.temp_days.value())
        s.setValue("proxies_on_exit", self.px_exit.isChecked())
        s.setValue("gpu_encode", self.gpu_enc.isChecked()); s.setValue("gpu_decode", self.gpu_dec.isChecked())
        win = self.win
        if self.smooth.isChecked() != bool(getattr(win, "_rp_on", False)) and hasattr(win, "smooth_act"):
            win.smooth_act.setChecked(self.smooth.isChecked())       # runs set_smooth_playback
        all_was = get(s, "proxy_all")
        s.setValue("proxy_all", self.proxy_all.isChecked())
        if self.proxies.isChecked() != bool(B.USE_PROXIES):
            win.set_proxies(self.proxies.isChecked())
        elif self.proxy_all.isChecked() and not all_was and B.USE_PROXIES:
            win.queue_proxies(list(win.media.values()))
        s.sync()
        apply(win)
        win.statusBar().showMessage("Preferences saved", 2500)

    def _ok(self):
        self.save()
        self.accept()

    def _restore_defaults(self):
        if QMessageBox.question(self, "Preferences", "Put every preference back to how ClipForge came?") \
                != QMessageBox.Yes:
            return
        for k in DEFAULTS:
            if not k.startswith("proj_"):
                self.s.remove(k)
        self.load()
        self.smooth.setChecked(True); self.proxies.setChecked(True)

    def _reset_messages(self):
        for k in ("skip_version", "welcomed"):
            self.s.remove(k)
        self.win.statusBar().showMessage("Skipped updates and the quick start guide will show again", 3000)

    def _clear_recent(self):
        self.s.remove("recent_projects")
        self.win.statusBar().showMessage("Recent projects cleared", 2500)

    def _open(self, path):
        from PySide6.QtGui import QDesktopServices
        os.makedirs(path, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))


# ------------------------------------------------------------------ project settings
ASPECTS = {
    "16:9 Widescreen": [(3840, 2160), (2560, 1440), (1920, 1080), (1280, 720), (854, 480)],
    "9:16 Vertical (TikTok, Reels, Shorts)": [(2160, 3840), (1080, 1920), (720, 1280)],
    "1:1 Square": [(2160, 2160), (1080, 1080), (720, 720)],
    "4:5 Portrait (Instagram)": [(1080, 1350), (864, 1080)],
    "4:3 Standard": [(1440, 1080), (1024, 768), (640, 480)],
    "21:9 Cinema": [(2560, 1080), (3440, 1440)],
    "Custom": [],
}
FPS_CHOICES = [24, 25, 30, 50, 60]
SAMPLE_RATES = [44100, 48000]


def _res_name(w, h):
    p = min(w, h)
    tag = {2160: "4K", 1440: "1440p", 1080: "1080p", 720: "720p", 480: "480p"}.get(p, f"{p}p")
    return f"{w} × {h}  ({tag})"


class ProjectSettingsDialog(QDialog):
    """Canvas size, frame rate, what fills empty bars, audio sample rate — and Save as default for new projects."""

    def __init__(self, win, project):
        super().__init__(win)
        self.win, self.project = win, project
        self.setWindowTitle("Project settings")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.aspect = QComboBox(); self.aspect.addItems(ASPECTS.keys())
        f.addRow("Aspect ratio", self.aspect)
        self.res = QComboBox()
        f.addRow("Resolution", self.res)
        r = QHBoxLayout()
        self.w = QSpinBox(); self.h = QSpinBox()
        for sp in (self.w, self.h):
            sp.setRange(16, 8192); sp.setSingleStep(2)
        r.addWidget(self.w); r.addWidget(QLabel("×")); r.addWidget(self.h); r.addStretch(1)
        f.addRow("Size", r)
        self.fps = QComboBox(); self.fps.addItems([f"{x} fps" for x in FPS_CHOICES])
        f.addRow("Frame rate", self.fps)
        self.fill = QComboBox(); self.fill.addItems(["Black bars", "Blurred copy of the video"])
        f.addRow("Empty space", self.fill)
        self.sr = QComboBox(); self.sr.addItems([f"{x} Hz" for x in SAMPLE_RATES])
        f.addRow("Audio sample rate", self.sr)
        lay.addLayout(f)
        lay.addWidget(_hint("Change these any time: clips keep their place and size on the canvas. Export can "
                            "still pick another size or frame rate for one file."))
        row = QHBoxLayout()
        d = QPushButton("Save as default"); d.setToolTip("New projects start with these settings")
        d.clicked.connect(self.save_default)
        row.addWidget(d); row.addStretch(1)
        ok = QPushButton("OK"); ok.setDefault(True); ok.clicked.connect(self.accept)
        c = QPushButton("Cancel"); c.clicked.connect(self.reject)
        row.addWidget(ok); row.addWidget(c)
        lay.addLayout(row)
        self.aspect.currentTextChanged.connect(self._fill_res)
        self.res.currentIndexChanged.connect(self._res_picked)
        self.w.valueChanged.connect(self._size_typed); self.h.valueChanged.connect(self._size_typed)
        self._busy = False
        self.set_values(project.width, project.height, project.fps, project.bg_fill,
                        getattr(project, "sample_rate", 48000))

    def set_values(self, w, h, fps, fill, sr):
        self._busy = True
        asp = next((k for k, v in ASPECTS.items() if (w, h) in v), "Custom")
        self.aspect.setCurrentText(asp)
        self._fill_res(asp)
        self.w.setValue(w); self.h.setValue(h)
        i = self.res.findData(f"{w}x{h}")
        self.res.setCurrentIndex(i if i >= 0 else self.res.count() - 1)
        self.fps.setCurrentIndex(FPS_CHOICES.index(fps) if fps in FPS_CHOICES else 2)
        self.fill.setCurrentIndex(1 if fill == "blur" else 0)
        self.sr.setCurrentIndex(SAMPLE_RATES.index(sr) if sr in SAMPLE_RATES else 1)
        self._busy = False

    def _fill_res(self, asp):
        was = self._busy
        self._busy = True
        self.res.clear()
        for w, h in ASPECTS.get(asp, []):
            self.res.addItem(_res_name(w, h), f"{w}x{h}")
        self.res.addItem("Custom size", None)
        self._busy = was
        if not was and ASPECTS.get(asp):
            pick = next((i for i, v in enumerate(ASPECTS[asp]) if 1080 in v), 0)
            self.res.setCurrentIndex(pick)
            self._res_picked(pick)

    def _res_picked(self, i):
        if self._busy:
            return
        wh = self.res.itemData(i)
        if wh:
            wh = tuple(int(x) for x in wh.split("x"))
            self._busy = True
            self.w.setValue(wh[0]); self.h.setValue(wh[1])
            self._busy = False

    def _size_typed(self):
        if self._busy:
            return
        self._busy = True
        wh = (self.w.value(), self.h.value())
        asp = next((k for k, v in ASPECTS.items() if wh in v), None)
        if asp and asp != self.aspect.currentText():
            self.aspect.setCurrentText(asp); self._fill_res(asp)
        i = self.res.findData(f"{wh[0]}x{wh[1]}")
        self.res.setCurrentIndex(i if i >= 0 else self.res.count() - 1)
        self._busy = False

    def values(self) -> dict:
        w, h = self.w.value() // 2 * 2, self.h.value() // 2 * 2      # encoders need even sizes
        return {"width": w, "height": h, "fps": FPS_CHOICES[self.fps.currentIndex()],
                "bg_fill": "blur" if self.fill.currentIndex() == 1 else "black",
                "sample_rate": SAMPLE_RATES[self.sr.currentIndex()]}

    def save_default(self):
        v = self.values()
        s = self.win.settings
        s.setValue("proj_w", v["width"]); s.setValue("proj_h", v["height"]); s.setValue("proj_fps", v["fps"])
        s.setValue("proj_fill", v["bg_fill"]); s.setValue("proj_sr", v["sample_rate"])
        self.win.statusBar().showMessage("New projects will start with these settings", 3000)
