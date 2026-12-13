"""
ClipForge — a lightweight video editor for Windows.

Run:   python clipforge.py
Build: build.bat   (creates dist\\ClipForge\\ClipForge.exe)
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import traceback

from ui_base import *  # noqa: F401,F403
import ui_base as B
import packs as PK
import graph as G
import anim as A
import prefs as PF
import layouts as LY
import home as HM
import pccheck as PCC
from PySide6.QtWidgets import QLineEdit
from PySide6.QtGui import QCursor, QDesktopServices
from timeline import *  # noqa: F401,F403
from preview import *  # noqa: F401,F403
from panels import *  # noqa: F401,F403
from dialogs import *  # noqa: F401,F403



def _on_start_fail(proc, cb):
    """QProcess sends no finished() when the program cannot start at all: call `cb` then instead."""
    proc.errorOccurred.connect(lambda err: cb() if err == QProcess.FailedToStart else None)

def _zip_has_manifest(path):
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            return any(n.replace("\\", "/").split("/")[-1] == PK.MANIFEST and n.count("/") <= 1 for n in z.namelist())
    except Exception:
        return False


class PacksDialog(QDialog):
    """Installed content packs: switch them on or off, install, remove, make your own."""

    def __init__(self, win):
        super().__init__(win)
        from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem, QHeaderView
        self.win = win
        self.setWindowTitle("Content packs"); self.resize(760, 640)
        lay = QVBoxLayout(self)
        intro = QLabel("Packs add looks, transitions, title styles and templates, stickers, fonts and export presets. "
                       "Drop a <b>.cfpack</b> file on the window or use <b>Install…</b>. Changes apply straight away.")
        intro.setWordWrap(True); lay.addWidget(intro)
        self.tree = QTreeWidget(); self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Pack", "Contents", "By"]); self.tree.setRootIsDecorated(False)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tree.setMaximumHeight(170)
        lay.addWidget(self.tree, 1)
        self.info = QLabel(); self.info.setWordWrap(True); self.info.setStyleSheet("color:#a39d93;")
        lay.addWidget(self.info)
        gh = QLabel("<b>Inside this pack</b> — double-click one to use it")
        gh.setStyleSheet("color:#d3d0c9; padding-top:4px;")
        lay.addWidget(gh)
        # gallery: a card for each thing the selected pack adds (double-click one to use it)
        self.gallery = QListWidget()
        self.gallery.setViewMode(QListView.IconMode); self.gallery.setMovement(QListView.Static)
        self.gallery.setResizeMode(QListView.Adjust); self.gallery.setWrapping(True)
        self.gallery.setIconSize(QSize(160, 90)); self.gallery.setGridSize(QSize(176, 128))
        self.gallery.setUniformItemSizes(True); self.gallery.setWordWrap(True)
        self.gallery.setMinimumHeight(150)
        self.gallery.setStyleSheet("QListWidget { background:#1e1b19; border:none; } QListWidget::item { color:#d3d0c9; }"
                                   "QListWidget::item:hover { background:#2f2b27; border-radius:3px; }"
                                   "QListWidget::item:selected { background:#633823; border-radius:3px; }")
        self.gallery.itemDoubleClicked.connect(self._use_item)
        lay.addWidget(self.gallery, 4)
        self._looks = LookPreviews(160, 90, 384)
        self.finished.connect(lambda *_: setattr(self._looks, "gen", self._looks.gen + 1))   # stop its previews
        row = QHBoxLayout()
        for label, slot in (("Install…", self._install), ("Remove", self._remove), ("Make a new pack…", self._make),
                            ("Share as .cfpack…", self._share), ("Open packs folder", self._open_folder),
                            ("Reload", self._reload)):
            b = QPushButton(label); b.clicked.connect(slot); row.addWidget(b)
            setattr(self, "btn_" + label.split()[0].lower().strip("…"), b)
        row.addStretch(1)
        close = QPushButton("Close"); close.clicked.connect(self.accept); row.addWidget(close)
        lay.addLayout(row)
        self._item_cls = QTreeWidgetItem
        self._changed = False
        self.tree.itemChanged.connect(self._toggled)
        self.tree.currentItemChanged.connect(lambda *_: self._show_info())
        self._fill()

    def _fill(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        off = PK.disabled_ids(self.win.settings)
        for pk in PK.LOADED:
            it = self._item_cls([f"{pk.name}  {pk.version}".strip(),
                                 ("⚠ " + pk.errors[0]) if pk.errors else
                                 (pk.summary() if pk.contents else ("switched off" if not pk.enabled else "—")),
                                 pk.author or ("comes with ClipForge" if pk.builtin else "")])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Unchecked if pk.id in off else Qt.Checked)
            it.setData(0, Qt.UserRole, pk.id)
            it.setToolTip(0, pk.path)
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        for i in range(3):
            self.tree.resizeColumnToContents(i)
        self._show_info()

    def _current(self):
        it = self.tree.currentItem()
        if it is None:
            return None
        pid = it.data(0, Qt.UserRole)
        return next((p for p in PK.LOADED if p.id == pid), None)

    def _show_info(self):
        pk = self._current()
        if pk is None:
            self.info.setText("No packs yet. “Make a new pack…” starts one you can edit.")
            return
        txt = pk.description or ""
        if pk.errors:
            txt = "This pack has a problem and isn't used: " + "; ".join(pk.errors)
        self.info.setText(txt)
        self.btn_remove.setEnabled(not pk.builtin)
        self._fill_gallery(pk)

    # ---- gallery
    _KIND_LABEL = {"looks": "Look", "transitions": "Transition", "text styles": "Title style", "templates": "Template",
                   "stickers": "Sticker", "fonts": "Font", "export presets": "Export preset",
                   "animations": "Animation"}

    def _card(self, text: str, sub: str = "", font: str = "") -> QIcon:
        pm = QPixmap(160, 90); pm.fill(QColor("#2a2623"))
        p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
        f = QFont(font or UI_FONT); f.setPixelSize(30 if font else 15); f.setBold(not font)
        p.setFont(f); p.setPen(QColor("#f2efe9"))
        p.drawText(QRectF(6, 4, 148, 60 if sub else 82), Qt.AlignCenter | Qt.TextWordWrap, text)
        if sub:
            f2 = QFont(UI_FONT); f2.setPixelSize(11); p.setFont(f2); p.setPen(QColor("#a39d93"))
            p.drawText(QRectF(6, 58, 148, 28), Qt.AlignCenter | Qt.TextWordWrap, sub)
        p.end()
        return QIcon(pm)

    def _fill_gallery(self, pk):
        import dialogs as D_
        self.gallery.clear()
        if pk is None or not pk.items or pk.errors:
            if pk is not None and not pk.enabled:
                it = QListWidgetItem("Switch the pack on to see what's inside"); it.setFlags(Qt.NoItemFlags)
                self.gallery.addItem(it)
            return
        looks = []
        for kind, names in pk.items.items():
            for n in names:
                label, data = n, n
                if kind == "transitions":
                    label, data = n
                    icon = QIcon(transition_frame(data, 0.5, 160, 90))
                elif kind == "looks":
                    icon = self._card("…", "making preview"); looks.append(n)
                elif kind == "text styles":
                    icon = text_preset_icon(n, 160, 90)
                elif kind == "templates":
                    icon = template_icon(n, 160, 90)
                elif kind == "stickers":
                    pm = QPixmap(160, 90); pm.fill(QColor("#2a2623"))
                    q = QPainter(pm); q.setRenderHint(QPainter.SmoothPixmapTransform)
                    im = sticker_image(n).scaled(150, 80, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    q.drawImage(QPointF((160 - im.width()) / 2, (90 - im.height()) / 2), im); q.end()
                    icon = QIcon(pm)
                elif kind == "fonts":
                    icon = self._card("Aa Bb 123", "", font=n)
                elif kind == "animations":
                    props = (A.PACK_ANIMS.get(n) or {}).get("props", {})
                    icon = self._card("✦ " + n, "animates " + ", ".join(sorted(props)))
                else:
                    fmt, res, fps, q_ = D_.EXPORT_PRESETS.get(n, ("", "", "", ""))
                    icon = self._card(n, " · ".join(str(x) for x in (fmt, res, f"{fps} fps" if fps else "", q_) if x))
                it = QListWidgetItem(icon, label)
                it.setData(Qt.UserRole, (kind, data))
                use = {"looks": "apply it to the selected clip", "transitions": "add it at the playhead",
                       "text styles": "add a title in this style", "templates": "add it at the playhead",
                       "stickers": "add it at the playhead", "fonts": "use it for the selected title",
                       "export presets": "pick it in the Export window",
                       "animations": "put it on the selected clip"}[kind]
                it.setToolTip(f"{self._KIND_LABEL[kind]}: {label}\nDouble-click to {use}")
                self.gallery.addItem(it)
        if looks:
            import glob
            sample = (glob.glob(os.path.join(ASSETS, "samples", "*.jpg")) or [""])[0]
            if sample:
                src = E.Clip(path=sample, kind="image")

                def show(name, icon):
                    if icon is None:
                        return
                    try:
                        for i in range(self.gallery.count()):
                            it = self.gallery.item(i)
                            if it.data(Qt.UserRole) == ("looks", name):
                                it.setIcon(icon)
                    except RuntimeError:          # the window was closed meanwhile
                        self._looks.gen += 1
                self._looks.key = None          # same picture for every pack: ask again for this pack's looks
                self._looks.request(src, 0.0, looks, show)

    def _use_item(self, it):
        d = it.data(Qt.UserRole)
        if not d:
            return
        kind, name = d
        w = self.win
        if kind == "looks":
            w.apply_look(name)
        elif kind == "transitions":
            w.apply_transition_here(name)
        elif kind == "text styles":
            w.add_text_preset(name)
        elif kind == "templates":
            w.add_text_template(name)
        elif kind == "stickers":
            w.add_sticker(name)
        elif kind == "animations":
            ts = w._anim_targets()
            if not ts:
                w.statusBar().showMessage("Select a clip first, then double-click the animation", 4000)
                return
            w.snapshot()
            for _r, c, on_main in ts:
                A.apply_saved(c, A.PACK_ANIMS.get(name) or {}, on_main)
            w.after_curve_edit(final=True)
        elif kind == "fonts":
            c = w.props.clip if getattr(w, "props", None) is not None else None
            if c is None or c.kind != "text":
                w.statusBar().showMessage("Select a title first, then double-click the font", 4000)
                return
            w.snapshot(); c.font = name; w._refresh_all()
        else:
            w.statusBar().showMessage(f"“{name}” is in the Export window's presets", 4000)
            return
        w.statusBar().showMessage(f"Used “{it.text()}” from the pack", 3000)

    def _toggled(self, it, _col):
        off = PK.disabled_ids(self.win.settings)
        pid = it.data(0, Qt.UserRole)
        if it.checkState(0) == Qt.Checked:
            off.discard(pid)
        else:
            off.add(pid)
        self.win.settings.setValue("packs_disabled", sorted(off))
        self._changed = True

    def _install(self):
        if self.win.install_packs():
            self.accept()

    def _remove(self):
        pk = self._current()
        if pk is None or pk.builtin:
            return
        if QMessageBox.question(self, "Content packs", f"Remove “{pk.name}”? Clips that use its looks or "
                                "transitions fall back to no look / a crossfade.") != QMessageBox.Yes:
            return
        try:
            PK.remove(pk)
        except Exception as ex:
            QMessageBox.warning(self, "Content packs", f"Couldn't remove it: {ex}")
            return
        PK.LOADED.remove(pk)
        self._changed = True
        self._fill()

    def _make(self):
        name, ok = QInputDialog.getText(self, "Make a new pack", "Pack name:", text="My pack")
        if not ok or not name.strip():
            return
        d = PK.make_template(name.strip())
        QDesktopServices.openUrl(QUrl.fromLocalFile(d))
        QMessageBox.information(self, "Make a new pack",
                                f"Made “{name.strip()}” in\n{d}\n\nEdit manifest.json there (it has a look, a "
                                "transition and a title style to start from), then press Reload to try your changes. "
                                "The README explains every setting.")
        self._changed = True

    def _share(self):
        pk = self._current()
        if pk is None:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Share pack", os.path.join(
            self.win.settings.value("last_dir", "") or os.path.expanduser("~"), pk.id + ".cfpack"),
            "ClipForge pack (*.cfpack)")
        if out:
            try:
                PK.export_pack(pk.path, out)
                self.win.statusBar().showMessage(f"Saved {os.path.basename(out)}", 4000)
            except Exception as ex:
                QMessageBox.warning(self, "Share pack", str(ex))

    def _reload(self):
        """Read every pack again (e.g. after editing a manifest.json) and use the changes now."""
        self._changed = False
        self.win.reload_packs()
        self._fill()

    def _open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(PK.user_dir()))

    def done(self, r):
        super().done(r)
        if self._changed:
            self._changed = False
            self.win.reload_packs()


class TypingGuard(QObject):
    """Single-key shortcuts (Space, letters, arrows, Delete…) never fire while you type in a text box or a
    number field: the key goes to the field. Ctrl/Alt shortcuts and F-keys still work. K and Shift+K on a
    setting with a keyframe button are meant for that setting, so they go through."""
    TEXT = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.ShortcutOverride:
            fw = QApplication.focusWidget()
            typing = isinstance(fw, self.TEXT) or (isinstance(fw, QComboBox) and fw.isEditable())
            if typing and hasattr(fw, "isReadOnly") and fw.isReadOnly():
                typing = False
            if typing and not (ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)):
                k = ev.key()
                if Qt.Key_F1 <= k <= Qt.Key_F35:
                    return False
                if k == Qt.Key_K:
                    win = fw.window()
                    if hasattr(win, "_focused_key_widget") and win._focused_key_widget() is not None:
                        ev.ignore()          # don't let the number box swallow it: K is the keyframe key here
                        return True
                ev.accept()
                return True
        return False


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.project = E.Project()
        self.project_path: str | None = None
        self.dirty = False
        self.media: dict[str, E.MediaInfo] = {}
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        self.settings = QSettings("ClipForge", "ClipForge")

        # playback state
        self.t = 0.0
        self.playing = False
        self._clock_ref = None
        self.tick = QTimer(self, interval=30, timeout=self._on_tick)
        self.gpu_encoders: list = []
        self.gpu_report: dict | None = None     # filled in by the check below
        self.still_timer = QTimer(self, singleShot=True, interval=250, timeout=self._paused_refresh)
        self._still_cache: dict = {}
        self._still_pending: dict = {}
        self._luts: dict = {}          # grade_key -> numpy LUT (or None while it is being made)
        self._proxy_queue: list = []   # MediaInfo still waiting for a proxy
        self._proxy_proc = None
        self._proxy_cur = None
        self._proxy_done = 0
        B.USE_PROXIES = self.settings.value("proxies", True, type=bool)
        import threading
        def _detect():
            try:
                rep = E.gpu_report()
                self.gpu_report, self.gpu_encoders = rep, rep["works"]
                log(f"Graphics cards: {rep['cards'] or 'unknown'}; GPU encoders: {self.gpu_encoders or 'none'}"
                    + (f"; failed: {rep['why']}" if rep["why"] else ""))
            except Exception as ex:
                log(f"GPU detection failed: {ex}")
        threading.Thread(target=_detect, daemon=True).start()

        self._build_ui()
        self.setAcceptDrops(True)
        self._build_actions()
        self.home = HM.StartScreen(self)
        self.resize(1500, 920)
        self.showMaximized()
        self._refresh_all()

    # ---------------------------------------------------------------- UI
    def _build_ui(self):
        central = QWidget(); self.setCentralWidget(central)
        root = QVBoxLayout(central); root.setContentsMargins(6, 6, 6, 6); root.setSpacing(6)
        # "a new version is available" bar (hidden until the update check finds one)
        self.update_bar = QFrame()
        self.update_bar.setStyleSheet(f"QFrame {{ background:#663014; border:1px solid {ACCENT}; border-radius:3px; }}"
                                      "QLabel { border:none; background:transparent; font-size:14px; }")
        ub = QHBoxLayout(self.update_bar); ub.setContentsMargins(12, 6, 8, 6)
        self.update_lbl = QLabel(); ub.addWidget(self.update_lbl, 1)
        self.update_now = QPushButton("Update now"); self.update_now.setStyleSheet(
            f"background:{ACCENT}; color:white; font-weight:700; padding:5px 16px;")
        self.update_now.clicked.connect(self.install_update)
        notes = QPushButton("What's new"); notes.clicked.connect(self._update_notes)
        later = QPushButton("Later"); later.clicked.connect(lambda: self.update_bar.setVisible(False))
        skip = QPushButton("Skip this version"); skip.clicked.connect(self._skip_update)
        self.update_skip = skip
        for b in (self.update_now, notes, later, skip):
            ub.addWidget(b)
        self.update_bar.setVisible(False)
        root.addWidget(self.update_bar)
        self._update_info = None
        self._dl = None          # the update download (runs in the background; see _start_update_download)

        vsplit = QSplitter(Qt.Vertical)
        top = QSplitter(Qt.Horizontal)
        self._vsplit, self._hsplit = vsplit, top

        # media panel
        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 0, 0)
        hdr = QHBoxLayout()
        hdr.addStretch(1)
        self.bin = MediaBin()
        for mode, icon, tip in ((False, "grid", "Show as cards"), (True, "list", "Show as a list")):
            vb = QToolButton(); vb.setIcon(make_icon(icon)); vb.setToolTip(tip); vb.setAutoRaise(True)
            vb.setIconSize(QSize(20, 20)); vb.setFixedSize(30, 30)
            vb.clicked.connect(lambda _=False, m=mode: self.bin.set_list_mode(m))
            hdr.addWidget(vb)
        ll.addLayout(hdr)
        self.bin.addRequested.connect(lambda p: self.add_to_timeline([p]))
        self.bin.importRequested.connect(self.import_dialog)
        ll.addWidget(self.bin, 1)
        trw = QWidget(); tl_ = QVBoxLayout(trw); tl_.setContentsMargins(0, 6, 0, 0)
        self.transitions = TransitionList()
        self.transitions.applyRequested.connect(self.apply_transition_here)
        th = QLabel("Drag onto the join between two clips, or double-click to add at the playhead. "
                    "Hover a card to preview it.")
        th.setWordWrap(True); th.setStyleSheet("color:#938b7e; font-size:12px; padding:2px 6px 6px 6px;")
        tl_.addWidget(th)
        prow = QHBoxLayout(); prow.setContentsMargins(6, 0, 6, 4)
        pl_ = QLabel("Cards show:"); pl_.setStyleSheet("color:#938b7e; font-size:12px;")
        self.card_pics = QComboBox()
        self.card_pics.addItems(["Sample pictures", "My clips", "Pictures I choose…"])
        self.card_pics.setToolTip("What the transition cards show: the sample pictures, two frames from your "
                                  "own clips, or two pictures you pick")
        prow.addWidget(pl_); prow.addWidget(self.card_pics, 1)
        tl_.addLayout(prow)
        tl_.addWidget(self.transitions, 1)
        top.addWidget(self._build_side_panel(left, trw))
        self._restore_card_pictures()

        # preview + transport
        mid = QWidget(); ml = QVBoxLayout(mid); ml.setContentsMargins(0, 0, 0, 0)
        self.preview = Preview()
        self.preview.host = self
        self.preview.setToolTip("Click a title or overlay to select it, drag to move it,\n"
                                "drag a corner (or use the mouse wheel) to resize it. Double-click a title to edit the words.")
        self._pdrag = None
        self._wheel_snap = 0.0
        self.music_player = QMediaPlayer(self)
        self.music_out = QAudioOutput(self)
        self.music_out.setVolume(0)
        self.music_player.setAudioOutput(self.music_out)
        ph = QFrame(); ph.setStyleSheet("QFrame { background:#24211e; border-top-left-radius:3px;"
                                        " border-top-right-radius:3px; } QLabel { background:transparent; }")
        phl = QHBoxLayout(ph); phl.setContentsMargins(12, 6, 12, 6)
        pl = QLabel("Player"); pl.setStyleSheet("color:#a39d93;"); pl.setFont(label_font(12))
        self.project_lbl = QToolButton(); self.project_lbl.setText("Untitled")
        self.project_lbl.setAutoRaise(True); self.project_lbl.setCursor(Qt.PointingHandCursor)
        self.project_lbl.setToolTip("Click to name your project (it becomes the file name when you save or export)")
        self.project_lbl.setStyleSheet("QToolButton { color:#c9c2b6; border:none; padding:1px 8px; }"
                                       "QToolButton:hover { color:#ffffff; background:#3a342e; border-radius:3px; }")
        self.project_lbl.clicked.connect(lambda: self.rename_project())
        phl.addWidget(pl); phl.addWidget(self.project_lbl, 1); phl.addSpacing(pl.sizeHint().width())
        ml.addWidget(ph)
        ml.addWidget(self.preview, 1)
        self.scrub = QSlider(Qt.Horizontal)
        self.scrub.setToolTip("Drag to scrub through the video")
        self.scrub.setRange(0, 1000)
        self.scrub.valueChanged.connect(lambda v: self.seek(v / 1000.0))
        self.scrub.sliderPressed.connect(self.pause)
        self.scrub.setStyleSheet("QSlider { min-height: 26px; }"
                                 "QSlider::groove:horizontal { height: 4px; background:#2e2a26; border-radius:0px; }"
                                 "QSlider::sub-page:horizontal { background:#ff6b2c; border-radius:0px; }"
                                 "QSlider::handle:horizontal { width: 4px; margin: -9px 0; border-radius: 1px;"
                                 " background: #ffb27a; }")
        ml.addWidget(self.scrub)
        tr = QHBoxLayout()

        def tb(icon, tip, slot):
            btn = QToolButton(); btn.setIcon(make_icon(icon)); btn.setToolTip(tip)
            btn.setIconSize(QSizeF(26, 26).toSize()); btn.setMinimumSize(44, 40)
            btn.clicked.connect(slot); btn.setAutoRaise(True); tr.addWidget(btn); return btn

        tb("start", "Go to start (Home)", lambda: self.seek(0))
        tb("prev", "Previous frame (←)", lambda: self.step(-1))
        self.play_btn = tb("play", "Play / Pause (Space)", self.toggle_play)
        self.play_btn.setIconSize(QSizeF(34, 34).toSize()); self.play_btn.setMinimumSize(56, 46)
        self.play_btn.setMinimumSize(64, 42)
        self.play_btn.setStyleSheet(f"QToolButton {{ background:{ACCENT}; border-radius:3px; }}"
                                    "QToolButton:hover { background:#ff8547; }")
        tb("next", "Next frame (→)", lambda: self.step(1))
        tb("end", "Go to end (End)", lambda: self.seek(self.project.duration))
        self.compare_btn = tb("mirror", "Compare with the original (\\): left half shows the clip as it was "
                                        "filmed, right half with your looks, colour and effects", lambda: None)
        self.compare_btn.setCheckable(True)
        self.compare_btn.toggled.connect(self.set_compare)
        self.time_lbl = QLabel("00:00.00 / 00:00.00")
        self.time_lbl.setFont(mono_font(16, QFont.Medium))
        self.time_lbl.setStyleSheet("color:#ffb27a; background:#12100e; border:1px solid #2e2a26; border-radius:2px;"
                                    " padding:5px 10px;")
        self.canvas_combo = QComboBox(); self.canvas_combo.addItems(RESOLUTIONS.keys())
        self.canvas_combo.currentTextChanged.connect(self._canvas_changed)
        self.canvas_combo.setToolTip("Canvas size / aspect ratio of the video")
        self.bg_combo = QComboBox(); self.bg_combo.addItems(["Black", "Blur"])
        self.bg_combo.setToolTip("What fills the empty bars when a video doesn't match the canvas shape")
        self.bg_combo.currentTextChanged.connect(self._bg_changed)
        self.canvas_combo.setVisible(False); self.bg_combo.setVisible(False)
        self.canvas_btn = QToolButton()
        self.canvas_btn.setToolTip("Video shape (16:9, vertical 9:16, square…) and what fills empty bars")
        self.canvas_btn.setPopupMode(QToolButton.InstantPopup)
        self.canvas_btn.setStyleSheet("QToolButton { padding:6px 12px; border:1px solid #403c36; border-radius:3px; }"
                                      "QToolButton:hover { background:#3c3732; } QToolButton::menu-indicator { image: none; width: 0; }")
        cm = QMenu(self.canvas_btn)
        cm.addSection("Video shape")
        from PySide6.QtGui import QActionGroup
        cg = QActionGroup(cm)
        self.canvas_actions = {}
        for key in RESOLUTIONS:
            a = cm.addAction(key); a.setCheckable(True); cg.addAction(a)
            a.triggered.connect(lambda _=False, k=key: self.canvas_combo.setCurrentText(k))
            self.canvas_actions[key] = a
        cm.addSection("Auto reframe")
        ar = cm.addAction(make_icon("track"), "Make it vertical 9:16, following the person")
        ar.triggered.connect(lambda: self.auto_reframe_all("Vertical 9:16  (1080×1920)"))
        ar = cm.addAction(make_icon("track"), "Make it square 1:1, following the person")
        ar.triggered.connect(lambda: self.auto_reframe_all("Square 1:1  (1080×1080)"))
        cm.addSection("Empty bars")
        bg_g = QActionGroup(cm)
        self.bg_actions = {}
        for key, label in (("Black", "Black"), ("Blur", "Blurred copy of the video")):
            a = cm.addAction(label); a.setCheckable(True); bg_g.addAction(a)
            a.triggered.connect(lambda _=False, k=key: self.bg_combo.setCurrentText(k))
            self.bg_actions[key] = a
        self.canvas_btn.setMenu(cm)
        self.level_meter = LevelMeter()
        right = QHBoxLayout(); right.addStretch(1); right.addWidget(self.level_meter)
        right.addWidget(self.canvas_combo); right.addWidget(self.bg_combo)
        right.addWidget(self.canvas_btn)
        # three equal-stretch columns keep the play buttons exactly centred under the video
        row = QHBoxLayout()
        lw = QWidget(); ll2 = QHBoxLayout(lw); ll2.setContentsMargins(0, 0, 0, 0)
        ll2.addWidget(self.time_lbl); ll2.addStretch(1)
        cw = QWidget(); cw.setLayout(tr); tr.setContentsMargins(0, 0, 0, 0); tr.setSpacing(6)
        rw = QWidget(); rw.setLayout(right); right.setContentsMargins(0, 0, 0, 0)
        for wdg in (lw, rw):
            wdg.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(lw, 1); row.addWidget(cw, 0); row.addWidget(rw, 1)
        ml.addLayout(row)
        top.addWidget(mid)

        # properties
        self.props = PropertiesPanel()
        self.props.aboutToChange.connect(self.snapshot)
        self.props.changed.connect(self._clip_edited)
        top.addWidget(self.props)
        top.setSizes([360, 760, 360])
        top.setStretchFactor(1, 1)
        vsplit.addWidget(top)

        # timeline area
        tl = QWidget(); tll = QVBoxLayout(tl); tll.setContentsMargins(0, 0, 0, 0); tll.setSpacing(4)
        bar = QHBoxLayout(); bar.setSpacing(2)
        self.toolbar_buttons = {}

        def tbtn(name, tip, slot=None, checkable=False, checked=False, text=None):
            b = QToolButton(); b.setIcon(make_icon(name)); b.setToolTip(tip)
            b.setIconSize(QSizeF(22, 22).toSize()); b.setAutoRaise(True)
            if text:
                b.setText(text); b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon); b.setFixedHeight(36)
            else:
                b.setFixedSize(40, 36)
            b.setCheckable(checkable); b.setChecked(checked)
            if slot:
                (b.toggled if checkable else b.clicked).connect(slot)
            bar.addWidget(b)
            self.toolbar_buttons[name] = b
            return b

        def sep():
            line = QFrame(); line.setFrameShape(QFrame.VLine); line.setStyleSheet("color:#403c36;")
            line.setFixedHeight(24); bar.addSpacing(6); bar.addWidget(line); bar.addSpacing(6)

        def check_action(menu, text, slot, checked):
            a = QAction(text, self); a.setCheckable(True); a.setChecked(checked)
            a.toggled.connect(slot); menu.addAction(a)
            return a
        from PySide6.QtGui import QActionGroup

        # one row of icon tools right above the timeline (names + shortcuts in the tooltips)
        def tool(name, label, tip, slot=None, checkable=False, checked=False):
            b = QToolButton(); b.setIcon(make_icon(name)); b.setText(label)
            b.setAutoRaise(True); b.setIconSize(QSizeF(20, 20).toSize())
            b.setToolButtonStyle(Qt.ToolButtonIconOnly); b.setFixedSize(36, 32)
            b.setToolTip(f"{label} — {tip}" if not tip.lower().startswith(label.lower()) else tip)
            b.setCheckable(checkable); b.setChecked(checked)
            if slot:
                (b.toggled if checkable else b.clicked).connect(slot)
            bar.addWidget(b)
            self.toolbar_buttons[name] = b
            return b

        self.tool_actions = {}
        tg = QButtonGroup(self); tg.setExclusive(True)
        for key, icon, label, tip in (("select", "select", "Select", "Select tool: click and drag clips  (V)"),
                                      ("blade", "blade", "Split tool", "Split tool: click clips to cut them  (B)"),
                                      ("hand", "hand", "Hand", "Hand tool: drag to move around the timeline  (H)"),
                                      ("zoom", "zoom_in", "Zoom", "Zoom tool: click to zoom in, Alt-click to zoom out  (Z)")):
            b = tool(icon, label, tip, checkable=True, checked=(key == "select"))
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            tg.addButton(b)
            self.tool_actions[key] = b
        sep()
        tool("undo", "Undo", "Undo  (Ctrl+Z)", self.undo)
        tool("redo", "Redo", "Redo  (Ctrl+Shift+Z)", self.redo)
        sep()
        tool("split", "Split", "Split at the playhead  (Ctrl+K or S)", self.split)
        tool("del_left", "Delete left", "Delete everything left of the playhead in the clip  (Q)", self.trim_start)
        tool("del_right", "Delete right", "Delete everything right of the playhead in the clip  (W)", self.trim_end)
        tool("delete", "Delete", "Delete the selected clip  (Del)", self.delete_clip)
        sep()
        tool("freeze", "Freeze", "Freeze frame: hold the picture at the playhead  (Shift+F)", self.freeze_frame)
        tool("reverse", "Reverse", "Play the selected clip backwards  (Ctrl+Shift+R)", self.reverse_clip)
        tool("mirror", "Mirror", "Mirror the selected clip left-right", self.mirror_clip)
        tool("crop", "Crop", "Crop the selected clip…  (C)", self.crop_clip)
        tool("silence", "Silences", "Remove silences and filler words (um, uh)…  (Ctrl+Shift+X)", self.remove_silences)
        tool("detach", "Detach audio", "Move the clip's sound to its own audio track  (Ctrl+Shift+D)", self.detach_audio)
        tool("marker", "Marker", "Add / remove a marker at the playhead  (M)", self.toggle_marker)
        # the selected Split tool button shows the tool; this chip is kept hidden for older code paths
        self.tool_chip = QPushButton("Split tool on", self); self.tool_chip.setVisible(False)
        bar.addStretch(1)

        # --- music & ducking
        music = self.music_btn = QToolButton()
        music.setIcon(make_icon("music")); music.setText("Music options")
        music.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.music_menu = QMenu(music)
        self.music_menu.addAction("Set background music…", self.choose_music)
        self.music_menu.addAction("Remove background music", self.remove_music)
        self.music_menu.addSeparator()
        vw = QWidget(); vh = QHBoxLayout(vw); vh.setContentsMargins(12, 4, 12, 4)
        vh.addWidget(QLabel("Volume"))
        self.music_vol = QSlider(Qt.Horizontal); self.music_vol.setRange(0, 150); self.music_vol.setFixedWidth(150)
        self.music_vol.setToolTip("Background music volume")
        self.music_vol.valueChanged.connect(self._music_vol)
        vh.addWidget(self.music_vol)
        wa = QWidgetAction(self.music_menu); wa.setDefaultWidget(vw); self.music_menu.addAction(wa)
        self.music_menu.addSeparator()
        self.duck_btn = QAction("Lower the music while people talk (auto-ducking)", self)
        self.duck_btn.setCheckable(True)
        self.duck_btn.triggered.connect(lambda on: self.set_duck(mode=("voice" if on else "off")))
        self.music_menu.addAction(self.duck_btn)
        dm = self.music_menu.addMenu("Duck under")
        g1 = QActionGroup(dm)
        self.duck_actions = {}
        for key, label in (("off", "Nothing (off)"), ("voice", "Voice-overs and audio tracks"),
                           ("all", "All clip sound")):
            a = dm.addAction(label); a.setCheckable(True); g1.addAction(a)
            a.triggered.connect(lambda _=False, k=key: self.set_duck(mode=k))
            self.duck_actions[key] = a
        lm = self.music_menu.addMenu("How much quieter")
        g2 = QActionGroup(lm)
        self.duck_level_actions = {}
        for label, lvl in E.DUCK_LEVELS.items():
            a = lm.addAction(f"{label}  ({int(lvl * 100)}% volume)"); a.setCheckable(True); g2.addAction(a)
            a.triggered.connect(lambda _=False, v=lvl: self.set_duck(level=v))
            self.duck_level_actions[lvl] = a
        music.setMenu(self.music_menu); music.setPopupMode(QToolButton.InstantPopup)
        music.setStyleSheet("QToolButton { padding:6px 14px; border-radius:3px; background:#322e29; font-size:14px; }"
                            "QToolButton:hover { background:#3d3833; }")
        music.setIconSize(QSize(20, 20)); music.setMinimumHeight(40)
        music.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        music.setText("Volume, ducking && remove ▾")
        self._music_slot.addWidget(music)

        tool("mic", "Record", "Record a voice-over from your microphone  (Ctrl+R)", self.record_voice)
        sep()
        # switches (lit up when on)
        self.magnet_btn = tool("magnet", "Magnet", "Magnetic main track: clips stay joined, no gaps",
                               self.set_magnet, True, True)
        self.snap_btn = tool("snap", "Snap", "Snapping: clips and the playhead snap to edges  (N)",
                             self.set_snap, True, True)
        self.link_btn = tool("link", "Link", "Linkage: overlays and audio move with the clip under them",
                             self.set_linkage, True, True)
        self.hover_btn = tool("hover", "Hover preview", "Preview on hover: the preview follows the mouse over the timeline",
                              self.set_hover, True, False)
        self.proxy_btn = tool("proxy", "Smooth 4K", "Smooth preview for 4K / HEVC footage: plays light copies.\n"
                              "Export always uses the originals. Right-click to delete the copies.",
                              self.set_proxies, True, B.USE_PROXIES)
        self.proxy_btn.setContextMenuPolicy(Qt.CustomContextMenu)
        self.proxy_btn.customContextMenuRequested.connect(
            lambda pos: (lambda m: (m.addAction("Delete the smooth-preview copies", self.clear_proxies),
                                    m.addAction("Delete unused background-removal files", self.clear_mattes),
                                    m.exec(self.proxy_btn.mapToGlobal(pos))))(QMenu(self)))
        sep()
        tool("zoom_out", "Zoom out", "Zoom the timeline out  (Ctrl+-)", lambda: self.timeline.zoom(1 / 1.5))
        self.zoom_slider = QSlider(Qt.Horizontal); self.zoom_slider.setRange(0, 1000); self.zoom_slider.setFixedWidth(110)
        self.zoom_slider.setToolTip("Timeline zoom (Ctrl + mouse wheel)")
        self.zoom_slider.valueChanged.connect(self._zoom_slider_moved)
        bar.addWidget(self.zoom_slider)
        tool("zoom_in", "Zoom in", "Zoom the timeline in  (Ctrl+=)", lambda: self.timeline.zoom(1.5))
        tool("fit", "Fit", "Zoom to fit the whole video  (Ctrl+0)", lambda: self.timeline.zoom_to_fit())

        # Export + auto-save time in the top-right corner of the window
        self.export_btn = QPushButton(make_icon("export", "#ffffff"), " Export")
        self.export_btn.setFont(label_font(14))
        self.export_btn.setIconSize(QSize(18, 18))
        self.export_btn.setStyleSheet(f"QPushButton {{ background:{ACCENT}; color:white;"
                                      " padding:5px 22px; border-radius:3px; border:none; }"
                                      "QPushButton:hover { background:#ff8547; } QPushButton:pressed { background:#d4531c; }")
        self.export_btn.clicked.connect(self.export)
        self.export_btn.setMinimumWidth(120)
        self.export_btn.setToolTip("Export the video (Ctrl+M)")
        corner = self._export_corner = QWidget(self); cl = QHBoxLayout(corner); cl.setContentsMargins(0, 3, 8, 3)
        cl.setSpacing(14)
        self.saved_lbl = QLabel("")
        self.saved_lbl.setStyleSheet("color:#938b7e;")
        self.saved_lbl.setFixedWidth(150); self.saved_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        cl.addWidget(self.saved_lbl)
        cl.addWidget(self.export_btn)
        self.menuBar().setCornerWidget(corner, Qt.TopRightCorner)
        brand = QWidget(self); bl = QHBoxLayout(brand); bl.setContentsMargins(10, 0, 6, 0); bl.setSpacing(7)
        logo = QLabel(); logo.setPixmap(QIcon(os.path.join(ASSETS, "clipforge.svg")).pixmap(QSize(20, 20)))
        word = QLabel("ClipForge"); word.setFont(label_font(14, QFont.DemiBold, 112)); word.setStyleSheet("color:#e9e5dd;")
        bl.addWidget(logo); bl.addWidget(word); bl.addSpacing(10)
        self.menuBar().setCornerWidget(brand, Qt.TopLeftCorner)
        for b in self.toolbar_buttons.values():
            b.setStyleSheet("QToolButton { border-radius:3px; } QToolButton:hover { background:#3c3732; }"
                            "QToolButton:checked { background:#3a2519; border-bottom:2px solid #ff6b2c; }"
                            "QToolButton::menu-indicator { subcontrol-position: bottom right; width:8px; }")
        bar.setContentsMargins(4, 2, 4, 2)
        tbar = QFrame(); tbar.setLayout(bar)
        tbar.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        tbar.setStyleSheet("QFrame { background:#24211e; border-radius:3px; }")
        tll.addWidget(tbar)
        # narrow window: the least-used tools move into a "»" menu instead of being cut off
        self._tbar, self._tbar_layout = tbar, bar
        self._overflow_order = [n for n in ("marker", "detach", "silence", "crop", "mirror", "reverse", "freeze",
                                            "fx_copy", "fx_paste", "edit_text", "beat", "del_left", "del_right")
                                if n in self.toolbar_buttons]
        more = self.more_tools_btn = QToolButton(); more.setIcon(make_icon("more")); more.setAutoRaise(True)
        more.setFixedSize(36, 32); more.setToolTip("More tools"); more.setPopupMode(QToolButton.InstantPopup)
        more.setMenu(QMenu(more)); more.setVisible(False)
        bar.insertWidget(bar.indexOf(self.toolbar_buttons["marker"]) + 1, more)     # where the hidden tools were
        tbar.installEventFilter(self)

        self.timeline = Timeline(self.project)
        self.timeline.seekRequested.connect(self.seek)
        self.timeline.selectionChanged.connect(self._selection_changed)
        self.timeline.aboutToEdit.connect(self.snapshot)
        self.timeline.edited.connect(self._clip_edited)
        self.timeline.filesDropped.connect(self.on_files_dropped)
        self.timeline.stickerDropped.connect(lambda name, ti, t: self.add_sticker(name, t=t, track=ti))
        self.timeline.addTrackRequested.connect(self.add_track_menu)
        self.timeline.trackAction.connect(self.on_track_action)
        self.timeline.lockedClicked.connect(self._on_locked_click)
        self.timeline.transitionRequested.connect(self.on_transition_request)
        self.timeline.trackTransitionRequested.connect(self.on_track_transition_request)
        self.timeline.bladeRequested.connect(self.on_blade)
        self.timeline.hoverTime.connect(self._on_hover)
        self.timeline.zoomChanged.connect(self._sync_zoom_slider)
        self.timeline.markersChanged.connect(self._refresh_all)
        self.timeline.contextRequested.connect(self.clip_menu)
        self.timeline.joinMenuRequested.connect(self._transition_menu)
        self.timeline.keyMenuRequested.connect(self.key_menu)
        self.timeline.musicMenuRequested.connect(self.music_edit_menu)
        self.props.curvesRequested.connect(lambda prop: self.open_curves(None, prop, self.props.local_t))
        self.timeline.musicVolumeChanged.connect(self._on_header_sound)
        self.timeline.headerToggled.connect(self._on_header_toggled)
        self.clipboard = []
        self._fx_clip = None
        self.export_jobs, self._queue_running, self._queue_stop = [], False, False
        self._cut_job, self._cut_queue = None, []
        self._cut_timer = QTimer(self, interval=300, timeout=self._cut_poll)
        self.autosave_timer = QTimer(self, interval=60000, timeout=self.autosave)
        self.autosave_timer.start()
        PF.apply(self)
        self._link_cap = []
        tll.addWidget(self.timeline, 1)
        vsplit.addWidget(tl)
        vsplit.setSizes([560, 270])
        root.addWidget(vsplit)
        self.proxy_bar = QProgressBar()
        self.proxy_bar.setRange(0, 100); self.proxy_bar.setFixedWidth(140); self.proxy_bar.setFixedHeight(4)
        self.proxy_bar.setTextVisible(False); self.proxy_bar.setVisible(False)
        self.proxy_bar.setStyleSheet(f"QProgressBar {{ background:#2e2a26; border:none; border-radius:0px; }}"
                                     f"QProgressBar::chunk {{ background:{ACCENT}; }}")
        self.proxy_lbl = QLabel(""); self.proxy_lbl.setVisible(False); self.proxy_lbl.setStyleSheet("color:#a39d93;")
        self.statusBar().addPermanentWidget(self.proxy_lbl)
        self.statusBar().addPermanentWidget(self.proxy_bar)
        self.rp_lbl = QLabel("")
        self.rp_lbl.setStyleSheet("color:#8fd18f; padding-right:8px;")
        self.rp_lbl.setToolTip("ClipForge renders your timeline in the background so it plays smoothly, exactly as it "
                               "will export (File menu → Smooth playback)")
        self.statusBar().addPermanentWidget(self.rp_lbl)
        self.statusBar().showMessage("Ready — import media to get started (Ctrl+I)")

    def _build_actions(self):
        mb = self.menuBar()

        def act(menu, text, slot, shortcut=None):
            a = QAction(text, self)
            if isinstance(shortcut, (list, tuple)):
                a.setShortcuts([QKeySequence(k) for k in shortcut])
            elif shortcut:
                a.setShortcut(QKeySequence(shortcut))
            a.triggered.connect(slot)
            menu.addAction(a)
            self.addAction(a)
            return a

        # When a menu opens, items that can't do anything right now are greyed out. They are switched back on
        # when it closes, so their keyboard shortcuts always work (each command explains itself if it can't run).
        self._menu_rules = []          # (action, predicate)

        def when(a, pred):
            self._menu_rules.append((a, pred))
            return a

        def sub(menu, title):
            sm = menu.addMenu(title)
            self._watch_menu(sm)
            return sm

        has_sel = lambda: bool(self.timeline.selection())
        one_sel = lambda: self.timeline.clip_of(self.timeline.sel) is not None
        vis_sel = lambda: (lambda c: c is not None and c.kind in ("video", "image"))(self.timeline.clip_of(self.timeline.sel))
        vid_sel = lambda: (lambda c: c is not None and c.kind == "video")(self.timeline.clip_of(self.timeline.sel))
        snd_sel = lambda: (lambda c: c is not None and c.kind == "video" and c.has_audio)(
            self.timeline.clip_of(self.timeline.sel))
        has_clips = lambda: bool(self.project.clips or any(t.clips for t in self.project.tracks))
        main_joins = lambda: len(self.project.clips) > 1

        # ---------------- File
        m = mb.addMenu("&File"); self._watch_menu(m)
        act(m, "&New project", self.new_project, "Ctrl+N")
        act(m, "New from &template…", self.new_from_template, "Ctrl+Shift+N")
        act(m, "Start &screen", lambda: self.home.open(), "Ctrl+Shift+H")
        m.addSeparator()
        act(m, "&Open project…", self.open_project, "Ctrl+O")
        self.recent_menu = sub(m, "Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        m.addSeparator()
        act(m, "&Import media…", self.import_dialog, "Ctrl+I")
        act(m, "Project se&ttings…", self.project_settings, "Ctrl+Shift+,")
        act(m, "Rena&me project…", lambda: self.rename_project())
        when(act(m, "Re&link missing media…", lambda: self.relink_media()), lambda: bool(self.offline_paths()))
        act(m, "Photo &slideshow…", self.slideshow, "Ctrl+Alt+P")
        act(m, "Content &packs…", self.show_packs)
        rec = sub(m, "Recor&d")
        act(rec, "Voice-over…", self.record_voice, "Ctrl+R")
        ex = sub(m, "&Export")
        when(act(ex, "&Export video…", self.export, ["Ctrl+M", "Ctrl+E"]), has_clips)
        act(ex, "Export &queue (several files at once)…", self.export_queue, "Ctrl+Alt+Q")
        when(act(ex, "Save current &frame as image…", self.save_frame, "Ctrl+Alt+S"), has_clips)
        when(act(ex, "Export captions as subtitles (.srt)…", self.export_srt),
             lambda: any(c.text.strip() for c in self.project.clips) or any(
                 c.kind == "text" for t in self.project.tracks for c in t.clips))
        m.addSeparator()
        when(act(m, "&Save project", self.save_project, "Ctrl+S"), lambda: self.dirty or not self.project_path)
        act(m, "Save project &as…", lambda: self.save_project(True), "Ctrl+Shift+S")
        act(m, "&Close project", self.new_project, "Ctrl+Shift+W")
        m.addSeparator()
        self._rp_init()
        self.smooth_act = m.addAction("Smooth playback (prepares the preview in the background)")
        self.smooth_act.setCheckable(True); self.smooth_act.setChecked(self._rp_on)
        self.smooth_act.setToolTip("Renders the timeline in the background so it always plays smoothly, exactly as it "
                                   "will export. The green strip under the time ruler shows what is ready.")
        self.smooth_act.toggled.connect(self.set_smooth_playback)
        act(m, "Delete smooth playback files", self.clear_rendered_preview)
        m.addSeparator()
        act(m, "E&xit", self.close, "Alt+F4")

        # ---------------- Edit
        m = mb.addMenu("&Edit"); self._watch_menu(m)
        when(act(m, "&Undo", self.undo, "Ctrl+Z"), lambda: bool(self.undo_stack))
        when(act(m, "&Redo", self.redo, ["Ctrl+Shift+Z", "Ctrl+Y"]), lambda: bool(self.redo_stack))
        m.addSeparator()
        act(m, "&Preferences…", self.show_preferences, "Ctrl+,")
        m.addSeparator()
        when(act(m, "Cu&t", self.cut_clips, "Ctrl+X"), has_sel)
        when(act(m, "&Copy", self.copy_clips, "Ctrl+C"), has_sel)
        when(act(m, "&Paste at playhead", self.paste_clips, "Ctrl+V"), lambda: bool(self.clipboard))
        when(act(m, "&Duplicate clip", self.duplicate, "Ctrl+D"), one_sel)
        when(act(m, "Copy animation", self.copy_animation, "Ctrl+Alt+Shift+C"),
             lambda: bool(getattr(self.timeline.clip_of(self.timeline.sel), "keyframes", None)))
        when(act(m, "Paste animation", self.paste_animation, "Ctrl+Alt+Shift+V"),
             lambda: bool(getattr(self, "_anim_clip", None)) and has_sel())
        m.addSeparator()
        when(act(m, "De&lete clip", self.delete_clip, "Delete"), has_sel)
        when(act(m, "Ripple delete (close the gap)", self.ripple_delete, "Shift+Del"), has_sel)
        when(act(m, "Insert selected media at playhead", self.insert_bin_media, ","), lambda: bool(self._bin_paths()))
        fx = sub(m, "Effects")
        when(act(fx, "Add a&djustment layer", self.add_adjustment, "Ctrl+Alt+L"), has_clips)
        when(act(fx, "Copy e&ffects", self.copy_effects, "Ctrl+Alt+C"), one_sel)
        when(act(fx, "Paste effe&cts", self.paste_effects, "Ctrl+Alt+V"),
             lambda: bool(self._fx_clip) and has_sel())
        m.addSeparator()
        when(act(m, "Select &all clips", lambda: self.timeline.select_all(), "Ctrl+A"), has_clips)
        when(act(m, "Deselect all", self.deselect_all, "Ctrl+Shift+A"), has_sel)
        when(act(m, "&Group clips", self.group_clips, "Ctrl+G"), lambda: len(self.timeline.selection()) > 1)
        when(act(m, "Ungroup clips", self.ungroup_clips, "Ctrl+Shift+G"),
             lambda: any((self.timeline.clip_of(r) or E.Clip(path="")).group for r in self.timeline.selection()))
        m.addSeparator()
        act(m, "Add / remove marker", self.toggle_marker, "M")

        # ---------------- Tools
        m = mb.addMenu("&Tools"); self._watch_menu(m)
        v = sub(m, "&Video")
        when(act(v, "Crop clip…", self.crop_clip, "C"), vis_sel)
        when(act(v, "Mirror clip", self.mirror_clip), vis_sel)
        when(act(v, "Reverse clip", self.reverse_clip, "Ctrl+Shift+R"), vid_sel)
        act(v, "Compare with the original (before / after)", lambda: self.compare_btn.toggle(), "\\")
        when(act(v, "Freeze frame", lambda: self.freeze_frame(), "Shift+F"), has_clips)  # (not the "checked" flag as length)
        au = sub(m, "&Audio")
        when(act(au, "Detach audio", self.detach_audio, "Ctrl+Shift+D"), snd_sel)
        act(au, "Record voice-over…", self.record_voice)
        when(act(au, "Remove silences && filler words…", self.remove_silences, "Ctrl+Shift+X"), has_clips)
        act(au, "Sound effects…", self.sound_effects, "Ctrl+Alt+F")
        bs = sub(au, "Beat sync")
        act(bs, "Mark the beats", self.mark_beats)
        when(act(bs, "Cut to the beat (every beat)", lambda: self.beat_sync("fit", 1)), has_clips)
        when(act(bs, "Cut every 2 beats", lambda: self.beat_sync("fit", 2)), has_clips)
        when(act(bs, "Cut every 4 beats (one bar)", lambda: self.beat_sync("fit", 4)), has_clips)
        when(act(bs, "Snap cuts to the nearest beat", lambda: self.beat_sync("snap")), has_clips)
        when(act(bs, "Pulse on the beat (selected clips)", lambda: self.beat_sync("pulse")), has_clips)
        tx = sub(m, "Te&xt")
        act(tx, "Add &text", self.add_text, "Ctrl+T")
        when(act(tx, "Auto captions…", self.auto_captions, "Ctrl+Shift+C"), has_clips)
        act(tx, "Restyle all captions…", self.restyle_captions, "Ctrl+Alt+R")
        act(tx, "Edit all captions…", self.caption_editor, "Ctrl+Alt+J")
        when(act(tx, "Edit by text…", self.edit_by_text, "Ctrl+Alt+E"), has_clips)
        m.addSeparator()
        when(act(m, "&Split at playhead", self.split, ["Ctrl+K", "S"]), has_clips)
        tr = sub(m, "T&rim")
        when(act(tr, "Trim nearest edge to playhead", self.trim_to_playhead, "T"), has_clips)
        when(act(tr, "Trim start to playhead", self.trim_start, "Q"), one_sel)
        when(act(tr, "Trim end to playhead", self.trim_end, "W"), one_sel)
        ar = sub(m, "Arrange")
        when(act(ar, "Move clip &left", lambda: self.move_clip(-1), "Ctrl+Left"), one_sel)
        when(act(ar, "Move clip &right", lambda: self.move_clip(1), "Ctrl+Right"), one_sel)
        m.addSeparator()
        tn = sub(m, "Tra&nsitions")
        when(act(tn, "Add crossfade at playhead", lambda: self.apply_transition_here("fade"), "Ctrl+Shift+T"), main_joins)
        when(act(tn, "Crossfade between all clips", self.crossfade_all), main_joins)
        when(act(tn, "Remove all transitions", self.remove_all_transitions), main_joins)
        tk = sub(m, "Trac&ks")
        act(tk, "Add video track", lambda: self.add_track("video"), "Ctrl+Shift+V")
        act(tk, "Add audio track", lambda: self.add_track("audio"), "Ctrl+Alt+A")
        tk.addSeparator()
        when(act(tk, "Mute selected clip's track", lambda: self._sel_track_action("mute"), "Shift+M"),
             lambda: bool(self.timeline.sel and self.timeline.sel[0] >= 0))
        when(act(tk, "Hide selected clip's track", lambda: self._sel_track_action("hide"), "Shift+H"),
             lambda: bool(self.timeline.sel and self.timeline.sel[0] >= 0))
        when(act(tk, "Lock / unlock track", self.toggle_track_lock, "Ctrl+Shift+K"),
             lambda: bool(self.timeline.sel and self.timeline.sel[0] >= 0) or self._lock_target() is not None)
        tk.addSeparator()
        act(tk, "Taller tracks", lambda: self.timeline.set_track_scale(self.timeline.track_scale + 0.2), "Ctrl+Up")
        act(tk, "Shorter tracks", lambda: self.timeline.set_track_scale(self.timeline.track_scale - 0.2), "Ctrl+Down")
        m.addSeparator()
        act(m, "Select tool", lambda: self.set_tool("select"), "V")
        act(m, "Split (blade) tool", lambda: self.set_tool("blade"), "B")
        act(m, "Hand tool (pan the timeline)", lambda: self.set_tool("hand"), "H")
        act(m, "Zoom tool", lambda: self.set_tool("zoom"), "Z")
        self.snap_act = act(m, "Snapping", lambda: self.snap_btn.toggle(), "N")
        self.snap_act.setCheckable(True)
        self.link_act = act(m, "Link audio and overlays to clips", lambda: self.link_btn.toggle(), "Ctrl+L")
        self.link_act.setCheckable(True)
        m.addSeparator()
        when(act(m, "Apply last look again", self.apply_last_look, "Ctrl+Shift+E"),
             lambda: bool(getattr(self, "_last_look", None)))
        kf = sub(m, "Keyframes")
        act(kf, "Add / remove keyframe  (K while a setting is selected)", lambda: self.key_k(menu=True))
        act(kf, "Remove keyframe (focused setting)", lambda: self.key_k(remove=True), "Shift+K")
        when(act(kf, "Previous keyframe", lambda: self._goto_key(-1), "Alt+Left"), one_sel)
        when(act(kf, "Next keyframe", lambda: self._goto_key(1), "Alt+Right"), one_sel)

        # ---------------- View
        m = mb.addMenu("&View"); self._watch_menu(m)
        act(m, "Play / Pause", self.toggle_play, "Space")
        pb = sub(m, "&Playback")
        act(pb, "Play backwards (press again for faster)", self.play_reverse, "J")
        act(pb, "Pause", self.key_k, "K")
        act(pb, "Play forwards", self.play_forward, "L")
        pb.addSeparator()
        act(pb, "Mark in", lambda: self.set_mark("in"), "I")
        act(pb, "Mark out", lambda: self.set_mark("out"), "O")
        when(act(pb, "Clear in / out", lambda: self.set_mark(None), "Alt+X"),
             lambda: self.timeline.mark_in is not None or self.timeline.mark_out is not None)
        self.loop_act = act(pb, "Loop playback", self.toggle_loop, "Ctrl+Shift+L")
        self.loop_act.setCheckable(True)
        act(m, "Previous frame", lambda: self.step(-1), "Left")
        act(m, "Next frame", lambda: self.step(1), "Right")
        act(m, "Back 5 frames", lambda: self.step(-5), "Shift+Left")
        act(m, "Forward 5 frames", lambda: self.step(5), "Shift+Right")
        go = sub(m, "&Go to")
        act(go, "Previous edit point", lambda: self._goto_edit(-1), "Up")
        act(go, "Next edit point", lambda: self._goto_edit(1), "Down")
        act(go, "Start", lambda: self.seek(0), "Home")
        act(go, "End", lambda: self.seek(self.project.duration), "End")
        when(act(go, "Previous marker", lambda: self._goto_marker(-1)), lambda: bool(self.project.markers))
        when(act(go, "Next marker", lambda: self._goto_marker(1)), lambda: bool(self.project.markers))
        m.addSeparator()
        self.hover_act = act(m, "Hover preview", lambda: self.hover_btn.toggle())
        self.hover_act.setCheckable(True)
        act(m, "Colour scopes (waveform, vectorscope, histogram)", self.show_scopes, "Ctrl+Alt+K")
        act(m, "Animation curves (graph editor)…", lambda: self.open_curves(), "Ctrl+Alt+G")
        act(m, "Animate (in / out / loop presets)…", lambda: self.animate_dialog(), "Ctrl+Alt+N")
        self.paths_act = act(m, "Show motion paths", self._toggle_paths)
        self.paths_act.setCheckable(True); self.paths_act.setChecked(True)
        m.addSeparator()
        z = sub(m, "&Zoom timeline")
        act(z, "Zoom in", lambda: self.timeline.zoom(1.5), ["=", "+", "Ctrl+=", "Ctrl++"])
        act(z, "Zoom out", lambda: self.timeline.zoom(1 / 1.5), ["-", "Ctrl+-"])
        act(z, "Fit the whole timeline", self.timeline.zoom_to_fit, ["Shift+Z", "Ctrl+0"])
        when(act(z, "Zoom to selection", self.zoom_to_selection, "Alt+Z"), has_sel)
        self.waves_act = act(m, "Show audio waveforms", self._toggle_waves, "Shift+W")
        self.waves_act.setCheckable(True); self.waves_act.setChecked(True)
        self.thumbs_act = act(m, "Show video thumbnails", self._toggle_thumbs, "Shift+T")
        self.thumbs_act.setCheckable(True); self.thumbs_act.setChecked(True)
        m.addSeparator()
        pn = sub(m, "P&anels")
        for key_, name_, label_ in (("Ctrl+1", "Media", "Media"), ("Ctrl+2", "Filters", "Looks / effects"),
                                    ("Ctrl+3", "Audio", "Audio"), ("Ctrl+4", "Text", "Text"),
                                    ("Ctrl+5", "Filters", "Effects library"),
                                    ("Ctrl+6", "Transitions", "Transitions library"),
                                    ("Ctrl+7", "Text", "Fonts and titles"),
                                    ("Ctrl+Alt+T", "Text", "Text properties")):
            act(pn, label_, lambda _=False, n=name_: self.open_panel(n), key_)
        pn.addSeparator()
        self.focus_act = act(pn, "Fullscreen preview", self.toggle_focus_mode, ["Ctrl+Shift+F", "F11"])
        self.focus_act.setCheckable(True)
        self._esc_act = QAction("Leave fullscreen preview", self)
        self._esc_act.setShortcut(QKeySequence("Esc")); self._esc_act.setEnabled(False)
        self._esc_act.triggered.connect(lambda: self.toggle_focus_mode(False))
        self.addAction(self._esc_act)
        self.timeline_act = act(pn, "Show timeline", self.toggle_timeline_panel, "Ctrl+`")
        self.timeline_act.setCheckable(True); self.timeline_act.setChecked(True)
        act(pn, "Reset layout", self.reset_layout, "Ctrl+Shift+0")

        # ---------------- Help
        m = mb.addMenu("&Help")
        act(m, "Quick start guide", lambda: self.show_welcome(force=True))
        act(m, "Keyboard shortcuts", self.show_shortcuts, "F1")
        m.addSeparator()
        act(m, "Check for updates…", lambda: self.check_updates(manual=True))
        self.auto_dl_act = act(m, "Download updates automatically", lambda on: self.settings.setValue(
            "auto_download_updates", bool(on)))
        self.auto_dl_act.setCheckable(True)
        self.auto_dl_act.setChecked(self.settings.value("auto_download_updates", True, type=bool))
        act(m, "Check my PC…", self.pc_check)
        act(m, "Make a problem report…", self.problem_report)
        act(m, "Open error log", self.open_log)
        act(m, "Open install folder", self.open_install_folder)
        m.addSeparator()
        act(m, "About", lambda: QMessageBox.about(
            self, APP_NAME, f"<b>{APP_NAME} {U.VERSION}</b><br>A simple video editor for Windows.<br>"
                            f"Installed in: {self.install_folder()}"
                            f"{'' if U.installed() else ' (unzipped copy, not installed)'}<br>"
                            f"Rendering powered by FFmpeg ({E.find_ffmpeg()}).<br>"
                            f"<a href='{U.RELEASES_PAGE}'>Latest version</a>"))

    @staticmethod
    def install_folder() -> str:
        """The folder ClipForge runs from (where the installer put it)."""
        return os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))

    def open_install_folder(self):
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.install_folder()))

    def _watch_menu(self, menu):
        menu.aboutToShow.connect(lambda: self._menu_states(menu, True))
        menu.aboutToHide.connect(lambda: self._menu_states(menu, False))

    def _menu_states(self, menu, showing):
        """Grey out what can't run now while the menu is open; switch everything back on when it closes."""
        mine = set(menu.actions())
        for a, pred in self._menu_rules:
            if a in mine:
                try:
                    a.setEnabled(bool(pred()) if showing else True)
                except Exception:
                    a.setEnabled(True)
        if showing:
            if hasattr(self, "snap_act"):
                self.snap_act.setChecked(self.snap_btn.isChecked())
            if hasattr(self, "hover_act"):
                self.hover_act.setChecked(self.hover_btn.isChecked())
            if hasattr(self, "link_act"):
                self.link_act.setChecked(self.link_btn.isChecked())
            if hasattr(self, "smooth_act"):
                self.smooth_act.setChecked(bool(getattr(self, "_rp_on", False)))

    def _goto_marker(self, d):
        ms = sorted(self.project.markers, key=lambda m: m["t"] if isinstance(m, dict) else m)
        ts = [m["t"] if isinstance(m, dict) else float(m) for m in ms]
        nxt = [t for t in ts if t > self.t + 1e-3] if d > 0 else [t for t in ts if t < self.t - 1e-3]
        if nxt:
            self.seek(nxt[0] if d > 0 else nxt[-1])

    def deselect_all(self):
        self.timeline.sel = None
        self.timeline.multi = []
        self._selection_changed()
        self.timeline.update()

    # ---- shortcut commands
    def _bin_paths(self):
        b = getattr(self, "bin", None)
        if b is None:
            return []
        return [i.data(Qt.UserRole) for i in b.selectedItems() if i.data(Qt.UserRole) != b.IMPORT_KEY]

    def insert_bin_media(self):
        """, : put the media selected in the bin into the main track at the playhead (splitting the clip there)."""
        paths = self._bin_paths()
        if not paths:
            self.statusBar().showMessage("Select media in the Media panel first, then press , to insert it", 3500)
            return
        P = self.project
        if not P.clips or self.t >= P.duration - 1e-3:
            self.add_to_timeline(paths)
            return
        idx, start = P.clip_at(self.t)
        local = self.t - start
        c = P.clips[idx]
        if 0.05 < local < c.duration - 0.05:
            self.timeline.sel = (-1, idx)
            self.split()
            idx += 1
        elif local >= c.duration - 0.05:
            idx += 1
        self.add_to_timeline(paths, idx)

    def ripple_delete(self):
        """Shift+Delete: delete and close the gap, whatever the magnet is set to."""
        refs = self.timeline.selection()
        if not refs:
            self.statusBar().showMessage("Select a clip to ripple delete", 2500)
            return
        P = self.project
        gone = [self.timeline.clip_of(r) for r in refs]
        gone = [g for g in gone if g is not None]
        if not gone:
            return
        self.snapshot()
        is_gone = lambda c: any(c is g for g in gone)
        for tr in P.tracks:
            out = sorted((c for c in tr.clips if is_gone(c)), key=lambda c: -c.start)
            for g in out:
                tr.clips = [c for c in tr.clips if c is not g]
                end = g.start + g.duration
                for c in tr.clips:
                    if c.start >= end - 1e-6:
                        c.start = max(0.0, c.start - g.duration)
            tr.clips.sort(key=lambda c: c.start)
        P.clips[:] = [c for c in P.clips if not is_gone(c)]
        self.timeline.sel = None
        self.timeline.multi = []
        self._refresh_all()
        self.statusBar().showMessage(f"Ripple deleted {len(gone)} clip(s)", 2000)

    def trim_to_playhead(self):
        """T: trim whichever end of the clip under the playhead is nearer to it."""
        sel, c = self._extra_sel_at_playhead()
        if c is None:
            if not self.project.clips:
                return
            idx, start = self.project.clip_at(self.t)
            c, local = self.project.clips[idx], self.t - start
        else:
            local = self.t - c.start
        if not (0.05 < local < c.duration - 0.05):
            self.statusBar().showMessage("Move the playhead inside a clip to trim it", 2500)
            return
        if local < c.duration / 2:
            self.trim_start()
            self.statusBar().showMessage("Trimmed the start to the playhead", 2000)
        else:
            self.trim_end()
            self.statusBar().showMessage("Trimmed the end to the playhead", 2000)

    def _sel_track_action(self, action):
        sel = self.timeline.sel
        if not sel or sel[0] < 0:
            self.statusBar().showMessage("Select a clip on an extra track first (the main track can't be "
                                         "muted or hidden)", 3500)
            return
        self.on_track_action(sel[0], action)

    def group_clips(self):
        """Ctrl+G: the selected clips select and move together from now on."""
        refs = self.timeline.selection()
        if len(refs) < 2:
            self.statusBar().showMessage("Select two or more clips (Ctrl/Shift-click or drag a box), then Ctrl+G", 3500)
            return
        self.snapshot()
        gid = E.new_group_id()
        for r in refs:
            self.timeline.clip_of(r).group = gid
        self._refresh_all()
        self.timeline.multi = refs
        self.statusBar().showMessage(f"Grouped {len(refs)} clips — click any of them to select the group "
                                     "(Ctrl+Shift+G to ungroup)", 4000)

    def ungroup_clips(self):
        tl = self.timeline
        gids = {tl.clip_of(r).group for r in tl.selection() if tl.clip_of(r).group}
        if not gids:
            self.statusBar().showMessage("The selection isn't grouped", 2500)
            return
        self.snapshot()
        n = 0
        for c in list(self.project.clips) + [c for tr in self.project.tracks for c in tr.clips]:
            if c.group in gids:
                c.group = ""; n += 1
        self._refresh_all()
        self.statusBar().showMessage(f"Ungrouped {n} clips", 2500)

    def _on_locked_click(self, ti):
        self._lock_hint = ti
        if ti in (-1, -2):
            self.statusBar().showMessage(("The main track" if ti == -1 else "The background music") +
                                         " is locked — click the lock in its header to unlock it", 4000)
        elif 0 <= ti < len(self.project.tracks):
            self.statusBar().showMessage(f"“{self.project.tracks[ti].name}” is locked — click the lock in its header "
                                         "or press Ctrl+Shift+K to unlock it", 4000)

    def _lock_target(self):
        ti = getattr(self, "_lock_hint", None)
        return ti if ti is not None and 0 <= ti < len(self.project.tracks) else None

    def toggle_track_lock(self):
        """Ctrl+Shift+K: lock the selected clip's track; press again to unlock it."""
        sel = self.timeline.sel
        if sel and sel[0] >= 0 and not self.timeline.is_locked(sel):
            ti = sel[0]
        else:
            ti = self._lock_target()
        if ti is None:
            self.statusBar().showMessage("Select a clip on an extra track to lock that track (the main track "
                                         "can't be locked)", 3500)
            return
        self.on_track_action(ti, "lock")

    def apply_last_look(self):
        name = getattr(self, "_last_look", None)
        if not name:
            self.statusBar().showMessage("Apply a look from the Filters panel first", 3000)
            return
        self.apply_look(name)

    def _focused_key_widget(self):
        kb = getattr(self.props, "kf_btns", {}) or {}
        w = QApplication.focusWidget()
        twin = {sl: sp for sp, sl in (getattr(self.props, "sliders", {}) or {}).items()}
        if w in twin:                     # a slider and its number box share one keyframe button
            w = twin[w]
        while w is not None:
            if w in kb and kb[w].isVisible():
                return w
            w = w.parentWidget()
        return None

    def key_k(self, remove=False, menu=False):
        """K: add/remove a keyframe on the setting that has focus; anywhere else K pauses."""
        w = self._focused_key_widget() or (getattr(self, "_last_key_widget", None) if menu else None)
        if w is not None:
            self._last_key_widget = w
            on = self.props.kf_btns[w].isChecked()
            if remove and not on:
                return
            self.props._toggle_key(w)
            self.statusBar().showMessage("Keyframe removed" if on else "Keyframe added", 1500)
            return
        if remove:
            self.statusBar().showMessage("Click a setting with a ◇ button first, then Shift+K removes its keyframe", 3500)
            return
        if menu:
            self.statusBar().showMessage("Click a setting with a ◇ button first, then press K", 3500)
            return
        self.pause()

    def _goto_key(self, d):
        ref = self.timeline.sel
        c = self.timeline.clip_of(ref)
        if c is None:
            return
        s0 = self.clip_start(ref)
        ts = sorted({round(s0 + k[0], 4) for keys in (c.keyframes or {}).values() for k in keys})
        if not ts:
            self.statusBar().showMessage("This clip has no keyframes", 2000)
            return
        nxt = [t for t in ts if t > self.t + 1e-3] if d > 0 else [t for t in ts if t < self.t - 1e-3]
        if nxt:
            self.pause()
            self.seek(nxt[0] if d > 0 else nxt[-1])

    def _edit_points(self):
        P = self.project
        pts = {0.0, round(P.duration, 4)}
        for s0, c in zip(P.starts(), P.clips):
            pts.add(round(s0, 4)); pts.add(round(s0 + c.duration, 4))
        for tr in P.tracks:
            for c in tr.clips:
                pts.add(round(c.start, 4)); pts.add(round(c.start + c.duration, 4))
        return sorted(pts)

    def _goto_edit(self, d):
        """Up / Down: jump to the previous / next cut or clip edge on any track."""
        pts = self._edit_points()
        nxt = [t for t in pts if t > self.t + 1e-3] if d > 0 else [t for t in pts if t < self.t - 1e-3]
        if nxt:
            self.pause()
            self.seek(nxt[0] if d > 0 else nxt[-1])

    def zoom_to_selection(self):
        refs = self.timeline.selection()
        spans = []
        for r in refs:
            c = self.timeline.clip_of(r)
            if c is not None:
                s0 = self.clip_start(r)
                spans.append((s0, s0 + c.duration))
        if spans:
            a, b = min(x for x, _ in spans), max(y for _, y in spans)
            pad = (b - a) * 0.05
            self.timeline.zoom_to_range(max(0.0, a - pad), b + pad)

    def _toggle_waves(self):
        self.timeline.show_waves = not self.timeline.show_waves
        self.waves_act.setChecked(self.timeline.show_waves)
        self.timeline.update()

    def _toggle_thumbs(self):
        self.timeline.show_thumbs = not self.timeline.show_thumbs
        self.thumbs_act.setChecked(self.timeline.show_thumbs)
        self.timeline.update()

    # in / out and loop
    def set_mark(self, which):
        tl = self.timeline
        if which is None:
            tl.mark_in = tl.mark_out = None
            self.statusBar().showMessage("In and out cleared", 1500)
        elif which == "in":
            tl.mark_in = self.t
            if tl.mark_out is not None and tl.mark_out <= self.t:
                tl.mark_out = None
            self.statusBar().showMessage(f"In at {fmt_time(self.t)}", 1500)
        else:
            tl.mark_out = self.t
            if tl.mark_in is not None and tl.mark_in >= self.t:
                tl.mark_in = None
            self.statusBar().showMessage(f"Out at {fmt_time(self.t)}", 1500)
        tl.update()

    def _loop_range(self):
        tl = self.timeline
        a = tl.mark_in if tl.mark_in is not None else 0.0
        b = tl.mark_out if tl.mark_out is not None else self.project.duration
        b = min(b, self.project.duration)
        return (a, b) if b - a > 0.05 else (0.0, self.project.duration)

    def toggle_loop(self):
        self.loop_play = not getattr(self, "loop_play", False)
        self.loop_act.setChecked(self.loop_play)
        a, b = self._loop_range()
        self.statusBar().showMessage(f"Loop playback on: {fmt_time(a)} – {fmt_time(b)}" if self.loop_play
                                     else "Loop playback off", 2500)

    # J / L
    def play_reverse(self):
        if self.project.duration <= 0:
            return
        rate = getattr(self, "_rev_rate", 0)
        if self.playing:
            self.pause()
        self._rev_rate = 1 if not rate else min(8, rate * 2)
        if not hasattr(self, "_rev_timer"):
            self._rev_timer = QTimer(self, interval=40, timeout=self._rev_tick)
        self._rev_last = time.monotonic()
        self._rev_timer.start()
        self.play_btn.setIcon(make_icon("pause"))
        self.statusBar().showMessage(f"Playing backwards ×{self._rev_rate}  (K stops, L plays forwards)", 2000)

    def _stop_reverse(self):
        if getattr(self, "_rev_rate", 0):
            self._rev_rate = 0
            self._rev_timer.stop()
            self.play_btn.setIcon(make_icon("play"))

    def _rev_tick(self):
        now = time.monotonic()
        dt, self._rev_last = now - self._rev_last, now
        t = self.t - dt * self._rev_rate
        lo = self._loop_range()[0] if getattr(self, "loop_play", False) else 0.0
        if t <= lo:
            if getattr(self, "loop_play", False):
                t = self._loop_range()[1]
            else:
                t = 0.0
                self._stop_reverse()
        self.t = t
        self._clock_ref = (now, t)
        self.render(t, False, exact=False)
        self._update_time()

    def play_forward(self):
        self._stop_reverse()
        if not self.playing:
            self.play()

    # workspace
    def open_panel(self, name):
        if getattr(self, "_focus_mode", False):
            self.toggle_focus_mode(False)
        self._hsplit.widget(0).setVisible(True)
        self.show_side(name)

    def toggle_focus_mode(self, on=None):
        """Fullscreen preview: hide everything but the player (Esc or Ctrl+Shift+F to come back)."""
        on = (not getattr(self, "_focus_mode", False)) if on is None else bool(on)
        if on == getattr(self, "_focus_mode", False):
            return
        self._focus_mode = on
        if on:
            self._focus_saved = (self._hsplit.sizes(), self._vsplit.sizes(), self.isFullScreen(),
                                 self.isMaximized(), [self._hsplit.widget(i).isVisible() for i in (0, 2)],
                                 self._vsplit.widget(1).isVisible())
            for i in (0, 2):
                self._hsplit.widget(i).setVisible(False)
            self._vsplit.widget(1).setVisible(False)
            self.menuBar().setVisible(False)
            self.showFullScreen()
            self.statusBar().showMessage("Fullscreen preview — Esc to go back", 3000)
        else:
            hs, vs, was_full, was_max, vis, tl_vis = self._focus_saved
            for i, v in zip((0, 2), vis):
                self._hsplit.widget(i).setVisible(v)
            self._vsplit.widget(1).setVisible(tl_vis)
            self.menuBar().setVisible(True)
            if not was_full:
                self.showMaximized() if was_max else self.showNormal()
            self._hsplit.setSizes(hs); self._vsplit.setSizes(vs)
        self.focus_act.setChecked(on)
        self._esc_act.setEnabled(on)

    def toggle_timeline_panel(self):
        w = self._vsplit.widget(1)
        w.setVisible(not w.isVisible())
        self.timeline_act.setChecked(w.isVisible())

    def reset_layout(self):
        if getattr(self, "_focus_mode", False):
            self.toggle_focus_mode(False)
        for i in range(self._hsplit.count()):
            self._hsplit.widget(i).setVisible(True)
        self._vsplit.widget(1).setVisible(True)
        self.timeline_act.setChecked(True)
        tot = sum(self._hsplit.sizes()) or 1480
        self._hsplit.setSizes([int(tot * 360 / 1480), int(tot * 760 / 1480), int(tot * 360 / 1480)])
        vt = sum(self._vsplit.sizes()) or 830
        self._vsplit.setSizes([int(vt * 560 / 830), int(vt * 270 / 830)])
        self.timeline.set_track_scale(1.0)
        self.timeline.show_waves = self.timeline.show_thumbs = True
        self.waves_act.setChecked(True); self.thumbs_act.setChecked(True)
        self.timeline.zoom_to_fit()
        self.show_side("Media")
        self.statusBar().showMessage("Layout reset", 2000)

    # ---- content packs
    def _fill_content_lists(self):
        """(Re)build the Text, Stickers and Filters lists from what's loaded (built in + content packs)."""
        self.text_styles.clear()
        for name in TEXT_PRESETS:
            it = QListWidgetItem(text_preset_icon(name), name); it.setData(Qt.UserRole, name)
            it.setSizeHint(QSize(128, 94))
            it.setToolTip(f"Add a “{name}” title at the playhead")
            self.text_styles.addItem(it)
        self.text_templates.clear()
        for name in TEXT_TEMPLATES:
            it = QListWidgetItem(template_icon(name), name); it.setData(Qt.UserRole, name)
            it.setSizeHint(QSize(128, 94))
            it.setToolTip(f"Add the “{name}” template at the playhead (animated titles you can edit)")
            self.text_templates.addItem(it)
        self.sticker_list.clear()
        for name, _i, _c in STICKERS:
            pm = QPixmap.fromImage(sticker_image(name)).scaled(168, 168, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            it = QListWidgetItem(QIcon(pm), name); it.setData(Qt.UserRole, name)
            moving = name in ANIMATED_STICKERS or (name in PACK_STICKERS and E.is_animated(PACK_STICKERS[name]))
            it.setToolTip(f"Add a “{name}” sticker at the playhead" + (" — it moves, in a loop" if moving else ""))
            self.sticker_list.addItem(it)
        self.filter_list.clear()
        blank = QPixmap(96, 56); blank.fill(QColor("#322e29"))
        for name in E.FILTERS:
            it = QListWidgetItem(QIcon(blank), name); it.setData(Qt.UserRole, name)
            it.setSizeHint(QSize(112, 86)); it.setToolTip(f"Apply the “{name}” look to the selected clip")
            self.filter_list.addItem(it)

    def reload_packs(self):
        """Load content packs again and refresh every list that shows their content — no restart needed.
        Clips that use something a pack no longer provides keep their setting and fall back safely."""
        PK.load_all(self.settings, log)
        self._fill_content_lists()
        self.transitions.fill()
        self.props.fill_content()
        self._filter_thumbs()
        if self.props.clip is not None:
            self.props.set_clip(self.props.clip, self.props.where)
        self.render(self.t, False, exact=True)
        self.statusBar().showMessage("Content packs updated", 3000)

    def show_packs(self):
        PacksDialog(self).exec()

    def install_packs(self, paths=None):
        """Install .cfpack files (or pack folders); their content is ready to use straight away."""
        if not paths:
            paths, _ = QFileDialog.getOpenFileNames(self, "Install a content pack", self.settings.value("last_dir", ""),
                                                    "ClipForge packs (*.cfpack *.zip)")
            if not paths:
                return False
        done, failed = [], []
        for p in paths:
            try:
                try:
                    _pid, name, _rep = PK.install(p)
                except FileExistsError as ex:
                    if QMessageBox.question(self, "Content packs", f"A pack called “{ex.args[0]}” is already "
                                            "installed. Replace it with this one?") != QMessageBox.Yes:
                        continue
                    _pid, name, _rep = PK.install(p, replace=True)
                done.append(name)
                log(f"pack installed: {p} -> {_pid}")
            except PK.PackError as ex:
                failed.append(f"{os.path.basename(p)}: {ex}")
            except Exception as ex:
                failed.append(f"{os.path.basename(p)}: {ex}")
                log(f"pack install failed {p}: {ex!r}")
        if failed:
            QMessageBox.warning(self, "Content packs", "This pack can't be used:\n\n" + "\n\n".join(failed))
        if done:
            self.reload_packs()
            self.statusBar().showMessage(f"Installed {', '.join('“' + n + '”' for n in done)} — "
                                         "its looks, transitions and titles are ready to use", 6000)
        return bool(done)

    # ---- recent projects
    def _remember_recent(self, path):
        if not path:
            return
        path = os.path.abspath(path)
        lst = [p for p in (self.settings.value("recent_projects", []) or []) if isinstance(p, str)]
        lst = [path] + [p for p in lst if os.path.normcase(p) != os.path.normcase(path)]
        self.settings.setValue("recent_projects", lst[:10])

    def _fill_recent_menu(self):
        m = self.recent_menu
        m.clear()
        lst = [p for p in (self.settings.value("recent_projects", []) or []) if isinstance(p, str)]
        if isinstance(self.settings.value("recent_projects", []), str):
            lst = [self.settings.value("recent_projects")]
        shown = 0
        for p in lst:
            a = m.addAction(os.path.basename(p))
            a.setToolTip(p); a.setStatusTip(p)
            if os.path.exists(p):
                a.triggered.connect(lambda _c=False, p=p: self.open_project(p))
            else:
                a.setText(os.path.basename(p) + "  (missing)"); a.setEnabled(False)
            shown += 1
        if not shown:
            a = m.addAction("No recent projects"); a.setEnabled(False)
        else:
            m.addSeparator()
            m.addAction("Clear list", lambda: self.settings.setValue("recent_projects", []))

    def clear_rendered_preview(self):
        """Delete the smooth-playback files (they are made again as needed while it is on)."""
        self._rp_init()
        self._rp_stop_job()
        if self._rp_using:
            self._rp_leave()
        self._rp_segs, self._rp_joined = [], None
        d = self._rp_dir()
        freed = 0
        for f in os.listdir(d):
            fp = os.path.join(d, f)
            try:
                freed += os.path.getsize(fp); os.remove(fp)
            except OSError:
                pass
        self._rp_sig = None
        self._rp_show()
        self.statusBar().showMessage(f"Deleted smooth playback files ({freed / 1e6:.0f} MB)", 4000)
        if self._rp_on:
            self._rp_plan_timer.start()

    # ---------------------------------------------------------------- undo
    def snapshot(self):
        self._link_cap = self._link_capture() if self.link_btn.isChecked() else []
        self.undo_stack.append(copy.deepcopy(self.project.to_dict()))
        if len(self.undo_stack) > 200:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self.dirty = True
        self._update_title()

    def _restore(self, d):
        self._link_cap = []
        sel = self.timeline.sel
        newp = E.Project.from_dict(d)
        self.project.__dict__.update(newp.__dict__)
        self.timeline.sel = sel if self.timeline.clip_of(sel) is not None else None
        self.timeline.multi = [r for r in self.timeline.multi if self.timeline.clip_of(r) is not None]
        self._refresh_all()
        cw = getattr(self, "curves_win", None)
        if cw is not None and cw.isVisible():
            cw.follow()          # the clips are new objects now
        ce = getattr(self, "capedit_win", None)
        if ce is not None and ce.isVisible():
            ce.refresh()

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.project.to_dict())
            self._restore(self.undo_stack.pop())
            self.statusBar().showMessage("Undo", 1500)

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.project.to_dict())
            self._restore(self.redo_stack.pop())
            self.statusBar().showMessage("Redo", 1500)

    # ---------------------------------------------------------------- refresh
    # ---------------------------------------------------------------- side panel (left)
    def _build_side_panel(self, media_page, transitions_page):
        """Category tabs across the top (Media, Audio, Text, Captions, Transitions, Filters), one page each."""
        side = QWidget(); sl = QVBoxLayout(side); sl.setContentsMargins(0, 0, 0, 0); sl.setSpacing(6)
        cats = QFrame(); cats.setStyleSheet("QFrame { background:#24211e; border-radius:3px; }")
        chl = QHBoxLayout(cats); chl.setContentsMargins(4, 4, 4, 4); chl.setSpacing(0)
        self.side_stack = QStackedWidget()
        self.side_btns = {}
        group = QButtonGroup(self); group.setExclusive(True)

        def big_button(text, icon, slot, primary=False):
            b = QPushButton(make_icon(icon, "#ffffff" if primary else "#e7e4dd"), "  " + text)
            b.setIconSize(QSize(20, 20)); b.setMinimumHeight(40); b.clicked.connect(slot)
            b.setStyleSheet(f"QPushButton {{ text-align:left; padding:6px 14px; border-radius:3px; font-size:14px;"
                            f" background:{ACCENT if primary else '#322e29'}; color:white; }}"
                            f"QPushButton:hover {{ background:{'#ff8547' if primary else '#3d3833'}; }}")
            return b

        def hint(text):
            h = QLabel(text); h.setWordWrap(True); h.setStyleSheet("color:#938b7e; font-size:13px;")
            return h

        def page_box():
            w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6, 6, 6, 6); lay.setSpacing(8)
            return w, lay

        # Audio
        audio, al = page_box()
        def section(title):
            h = QLabel(title.upper())
            h.setStyleSheet("color:#bdb6aa; font-size:11px; font-weight:600; letter-spacing:1px; padding:6px 2px 0 2px;")
            return h

        def pair(a, b):
            row = QHBoxLayout(); row.setSpacing(8); row.addWidget(a, 1); row.addWidget(b, 1)
            return row
        al.addWidget(section("Music"))
        self.music_add_btn = big_button("Add background music…", "music", self.choose_music, True)
        al.addWidget(self.music_add_btn)
        self._music_slot = QVBoxLayout(); self._music_slot.setContentsMargins(0, 0, 0, 0)
        al.addLayout(self._music_slot)      # the "Music volume & ducking" button goes here (made with the toolbar)
        al.addWidget(section("Voice"))
        al.addLayout(pair(big_button("Record", "mic", self.record_voice),
                          big_button("Text to speech", "speech", self.text_to_speech)))
        al.addWidget(section("Effects & beat"))
        al.addLayout(pair(big_button("Sound effects", "duck", self.sound_effects),
                          big_button("Beat sync ▾", "beat", self.beat_sync_menu)))
        al.addWidget(hint("Drop music or sound files onto the timeline. Clean up a noisy voice in the clip's "
                          "Audio tab on the right."))
        al.addStretch(1)
        def tip(b, text):
            b.setToolTip(text); return b
        # Sounds: the sound effects browser, right in the panel
        sounds, snl = page_box()
        self.sfx_win = SoundFxDialog(self, compact=True)
        self.sfx_win.addRequested.connect(self.add_sfx)
        self.sfx_win.transitionsRequested.connect(self.sfx_on_cuts)
        snl.addWidget(self.sfx_win, 1)
        # Text
        text, tl_ = page_box()
        tl_.addWidget(tip(big_button("Add text", "title", self.add_text, True),
                          "Adds a plain title at the playhead (Ctrl+T)"))
        tl_.addWidget(section("Pick a look"))
        self.text_styles = side_card_list()
        self.text_styles.itemClicked.connect(lambda it: self.add_text_preset(it.data(Qt.UserRole)))
        self.text_templates = side_card_list()
        self.text_templates.itemClicked.connect(lambda it: self.add_text_template(it.data(Qt.UserRole)))
        seg = QWidget(); sgl = QHBoxLayout(seg); sgl.setContentsMargins(0, 0, 0, 0); sgl.setSpacing(4)
        text_stack = QStackedWidget(); text_stack.addWidget(self.text_styles); text_stack.addWidget(self.text_templates)
        seg_group = QButtonGroup(self)
        for k, lbl in enumerate(("Styles", "Templates")):
            sb = QPushButton(lbl); sb.setCheckable(True); sb.setChecked(k == 0)
            sb.setStyleSheet("QPushButton { min-height:24px; padding:3px 14px; border-radius:3px; background:#2f2b27;"
                             " border:none; color:#d3d0c9; }"
                             f"QPushButton:checked {{ background:{ACCENT}; color:white; }}")
            sb.clicked.connect(lambda _=False, k=k: text_stack.setCurrentIndex(k))
            seg_group.addButton(sb); sgl.addWidget(sb, 1)
        self.text_seg = seg_group
        tl_.addWidget(seg)
        tl_.addWidget(text_stack, 1)
        tl_.addWidget(hint("Click to add at the playhead, then drag it on the preview."))
        # Stickers
        stick, stl = page_box()
        stl.addWidget(hint("Click to add, or drag onto the preview or the timeline."))
        self.sticker_list = side_card_list(84, 84, 100, 112, drag_mime=STICKER_MIME)
        self.sticker_list.itemClicked.connect(lambda it: self.add_sticker(it.data(Qt.UserRole)))
        self.sticker_list.setToolTip("Drag it on the preview to move it; use the corners or the mouse wheel to resize.")
        stl.addWidget(self.sticker_list, 1)
        # Captions
        caps, cl_ = page_box()
        cl_.addWidget(section("Make"))
        cl_.addWidget(tip(big_button("Auto captions", "cc", self.auto_captions, True),
                          "ClipForge listens to the speech and writes timed captions on their own track, "
                          "in 20+ languages. It runs on your PC — nothing is uploaded. (Ctrl+Shift+C)"))
        cl_.addWidget(hint("Runs on your PC · 20+ languages"))
        cl_.addWidget(section("Edit"))
        cl_.addLayout(pair(tip(big_button("Edit all", "edit_text", self.caption_editor),
                               "Every caption in one list: fix words, find & replace, change case, move the timing"),
                           tip(big_button("Restyle", "title", self.restyle_captions),
                               "Change the look of every caption at once")))
        cl_.addWidget(section("Cut by speech"))
        cl_.addLayout(pair(tip(big_button("Edit by text", "edit_text", self.edit_by_text),
                               "Read your video as text: delete words or sentences and the video is cut to match"),
                           tip(big_button("Silences", "silence", self.remove_silences),
                               "Remove silences and filler words (um, uh…)")))
        cl_.addWidget(section("Share"))
        cl_.addWidget(tip(big_button("Export as .srt…", "import", self.export_srt),
                          "Save the captions as a subtitle file for YouTube and other sites"))
        cl_.addStretch(1)
        # Filters
        filt, fl = page_box()
        fl.addWidget(tip(big_button("Add adjustment layer", "filter", self.add_adjustment),
                         "An adjustment layer changes everything below it at once"))
        fl.addWidget(section("Looks"))
        self.filter_list = side_card_list(96, 56, 112, 86)
        self._fill_content_lists()
        self.filter_list.itemClicked.connect(lambda it: self.apply_look(it.data(Qt.UserRole)))
        fl.addWidget(self.filter_list, 1)
        fl.addWidget(hint("Click a look to apply it to the selected clip. Fine-tune in the Look tab."))
        self._filter_previews = LookPreviews(192, 112, 384)

        pages = [("Media", "media", media_page), ("Audio", "music", audio), ("Sounds", "duck", sounds),
                 ("Text", "title", text),
                 ("Stickers", "sticker", stick), ("Captions", "cc", caps), ("Transitions", "transition", transitions_page),
                 ("Filters", "filter", filt)]
        for i, (label, icon, w) in enumerate(pages):
            b = QToolButton(); b.setText(label); b.setIcon(make_icon(icon)); b.setIconSize(QSize(22, 22))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); b.setCheckable(True); b.setAutoRaise(True)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed); b.setMinimumHeight(52)
            b.setMinimumWidth(30); b.setToolTip(label)
            b.setFont(label_font(10.5, spacing=100))
            b.setStyleSheet("QToolButton { border-radius:0px; color:#a39d93; padding:2px 0px;"
                            " border-bottom:2px solid transparent; }"
                            "QToolButton:hover { background:#2c2824; color:#e9e5dd; }"
                            f"QToolButton:checked {{ color:{ACCENT}; background:#2a201a; border-bottom:2px solid {ACCENT}; }}")
            b.clicked.connect(lambda _=False, k=label: self.show_side(k))
            group.addButton(b); chl.addWidget(b)
            self.side_btns[label] = (b, i)
            self.side_stack.addWidget(w)
        self.side_btns["Media"][0].setChecked(True)
        sl.addWidget(cats)
        sl.addWidget(self.side_stack, 1)
        side.setMinimumWidth(290)
        self._side_cats = [b for b, _i in self.side_btns.values()]
        side.installEventFilter(self); self._side = side
        return side

    def _fit_side_tabs(self):
        """Category tabs show icon + name, or just the icon (name in the tooltip) when the panel is narrow."""
        style = Qt.ToolButtonTextUnderIcon if self._side.width() >= 340 else Qt.ToolButtonIconOnly
        for b in self._side_cats:
            if b.toolButtonStyle() != style:
                b.setToolButtonStyle(style); b.setToolTip(b.text())

    def _fit_toolbar(self):
        """Hide tools (least used first) until the row fits; hidden ones are listed in the "»" menu."""
        bar, avail = self._tbar_layout, self._tbar.width()
        for n in self._overflow_order:
            self.toolbar_buttons[n].setVisible(True)
        self.more_tools_btn.setVisible(False)
        hidden = []
        for n in self._overflow_order:
            if bar.sizeHint().width() <= avail:
                break
            if not hidden:
                self.more_tools_btn.setVisible(True)
            self.toolbar_buttons[n].setVisible(False); hidden.append(n)
        m = self.more_tools_btn.menu(); m.clear()
        for n in reversed(hidden):
            b = self.toolbar_buttons[n]
            a = m.addAction(b.icon(), b.text() or b.toolTip().split("  (")[0]); a.setToolTip(b.toolTip())
            a.triggered.connect(b.click)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Resize:
            if obj is getattr(self, "_tbar", None):
                self._fit_toolbar()
            elif obj is getattr(self, "_side", None):
                self._fit_side_tabs()
        return super().eventFilter(obj, ev)

    def show_side(self, name):
        b, i = self.side_btns[name]
        b.setChecked(True)
        self.side_stack.setCurrentIndex(i)
        if name == "Filters":
            self._filter_thumbs()

    def add_text_preset(self, name):
        st = dict(TEXT_PRESETS[name])
        self.add_text()
        c = self.timeline.clip_of(self.timeline.sel)
        if c is None or c.kind != "text":
            return
        for k, v in st.items():
            setattr(c, k, v)
        self._show_props()
        self.reload_preview()
        self.statusBar().showMessage(f"“{name}” title added — type your words in the panel on the right, "
                                     "drag it on the preview to move it", 5000)

    def _place_overlay(self, c, label="Text", prefer=None):
        """Put clip c (start already set) on a free track of its own sort — text on a Text track, stickers on a
        Stickers track — adding one on top if every one is busy."""
        if c.kind == "text":
            role = "caption" if label == "Captions" else "text"
        else:
            role = "sticker" if label == "Stickers" else ""
        ti = self._free_track("video", c.start, c.duration, prefer=prefer, role=role)
        if ti is None and role == "caption":      # extra captions can go on any text track
            ti = self._free_track("video", c.start, c.duration, role="text")
        if ti is None:
            self.project.tracks.append(E.new_track(self.project, "video", role))
            ti = len(self.project.tracks) - 1
        lst = self.project.tracks[ti].clips
        lst.append(c); lst.sort(key=lambda x: x.start)
        return ti, lst.index(c)

    def _sticker_clip(self, name, start, dur=3.0, scale=0.28, x=0.5, y=0.5, pop=True):
        path = sticker_path(name)
        im = sticker_image(name)
        c = E.Clip(path=path, kind="image", src_duration=3600.0, has_audio=False, in_point=0.0, out_point=dur,
                   src_w=im.width(), src_h=im.height())
        c.start, c.pip_scale, c.pip_x, c.pip_y = start, scale, x, y
        if pop:     # pop in, settle, and fade out at the end
            c.keyframes = {"scale": [[0.0, round(scale * 0.2, 4)], [0.22, round(scale * 1.15, 4)], [0.38, scale]]}
            c.fade_out = min(0.3, dur / 4)
        return c

    def add_sticker(self, name, t=None, track=None, x=0.5, y=0.5):
        """Add a sticker at time t (the playhead when None) at (x, y) on the picture; track: a track to try first
        (a sticker dragged onto a track row)."""
        if not name:
            return
        self.pause()
        self.snapshot()
        t = self.t if t is None else max(0.0, t)
        c = self._sticker_clip(name, t, x=x, y=y)
        prefer = track if track is not None and track >= 0 else None
        ref = None
        if prefer is not None and prefer < len(self.project.tracks):
            tr = self.project.tracks[prefer]
            if self._free_track("video", c.start, c.duration, prefer=prefer, role=tr.role) == prefer:
                tr.clips.append(c); tr.clips.sort(key=lambda x: x.start)
                ref = (prefer, tr.clips.index(c))
        if ref is None:
            ref = self._place_overlay(c, "Stickers")
        self.timeline.sel = ref
        if t != self.t:
            self.seek(t)
        self._refresh_all()
        self.timeline.ensure_row_visible(ref[0])
        self.statusBar().showMessage(f"“{name}” sticker added — drag it on the preview to move it, "
                                     "corners or mouse wheel to resize", 5000)

    def add_text_template(self, name):
        self.pause()
        self.snapshot()
        first = self._place_template_items(TEXT_TEMPLATES[name], self.t)
        self.timeline.sel = first
        self._refresh_all()
        self.timeline.ensure_row_visible(first[0])
        self.statusBar().showMessage(f"“{name}” template added — click each title to change its words", 5000)

    def _place_template_items(self, items, t0):
        """Put a template's titles / stickers on the overlay tracks from time t0 (no undo step of its own)."""
        first = None
        for it in items:
            st = dict(it)
            at, dur = st.pop("at", 0.0), st.pop("dur", 3.0)
            if "sticker" in st:
                c = self._sticker_clip(st["sticker"], t0 + at, dur, st.get("pip_scale", 0.28),
                                       st.get("pip_x", 0.5), st.get("pip_y", 0.5))
            else:
                c = E.Clip.text_clip(st.pop("text"), dur)
                c.start = t0 + at
                for k, v in st.items():
                    setattr(c, k, v)
            if "font" not in it and c.kind == "text":
                c.font = PF.get(self.settings, "text_font")
            ref = self._place_overlay(c, "Stickers" if "sticker" in st else "Text")
            first = first or ref
        return first

    # ---- project layouts (File → New from template…)
    def new_from_template(self):
        self.pause()
        has = bool(self.project.clips or any(t.clips for t in self.project.tracks))
        dlg = LY.LayoutDialog(self, can_apply=has)
        if dlg.exec() != QDialog.Accepted or not dlg.name():
            return
        if not dlg.apply_here.isChecked():
            if not self._confirm_discard():
                return
            self.new_project()
        self.apply_layout(dlg.name(), dlg.paths)

    def _fit_anchored(self):
        """Layout titles marked to follow the video's end (or a point part-way through) move with its length."""
        P = self.project
        length = P.main_duration
        if length <= 0:
            return
        moved = False
        for tr in P.tracks:
            for c in tr.clips:
                if not c.anchor:
                    continue
                if c.anchor == "span":            # a look over the whole video
                    if abs(c.duration - length) > 1e-3 or c.start:
                        c.start, c.out_point = 0.0, c.in_point + length
                        moved = True
                    continue
                try:
                    kind, rest = c.anchor.split(":", 1)
                    v, off = rest.split("@")
                    v, off = float(v), float(off)
                except ValueError:
                    continue
                t0 = max(0.0, length - v) if kind == "end" else length * v
                if abs(c.start - (t0 + off)) > 1e-3:
                    c.start = t0 + off
                    moved = True
            if moved:
                tr.clips.sort(key=lambda x: x.start)
        return moved

    def apply_layout(self, name: str, paths=()):
        L = LY.LAYOUTS[name]
        if paths:
            self.add_to_timeline(list(paths))
        self.snapshot()
        P = self.project
        P.width, P.height = L["size"]
        P.fps = L["fps"]
        self.preview.set_canvas(P.width, P.height)
        if L.get("transition"):
            for i in range(len(P.clips) - 1):
                c = P.clips[i]
                c.transition = L["transition"]
                c.transition_duration = min(1.0, P.max_transition(i))
        length = P.main_duration if P.clips else LY.EMPTY_LENGTH
        first = None
        for where, spec in L["items"]:
            span = LY.item_span(spec)
            t0 = LY.place_time(where, length, span)
            before = {id(c) for tr in P.tracks for c in tr.clips}
            ref = self._place_template_items(LY.items_of(spec), t0)
            first = first or ref
            if where[0] != "start":
                tag = f"end:{max(where[1], span):.3f}" if where[0] == "end" else f"frac:{where[1]:.4f}"
                for tr in P.tracks:
                    for c in tr.clips:
                        if id(c) not in before:
                            c.anchor = tag + f"@{c.start - t0:.3f}"     # + its offset inside the item
        if L.get("look") and L["look"] in E.FILTERS:
            c = E.Clip.adjust_clip(length)
            c.start, c.filter, c.anchor = 0.0, L["look"], "span"
            P.tracks.insert(0, E.Track(kind="video", name="Look"))
            P.tracks[0].clips.append(c)
        if not getattr(P, "name", ""):
            P.name = name
        self.dirty = True
        self._sync_canvas_btn()
        self._refresh_all()
        self.reload_preview()
        self._update_title()
        self.timeline.zoom_to_fit()
        self.seek(0.0)
        self.statusBar().showMessage(f"“{name}” layout ready — " + (
            "click a title to change its words" if P.clips else
            "drop your videos on Video 1; the ending titles are at 20 s until you do"), 7000)

    def auto_color_values_for(self, c) -> dict:
        """Auto colour for a clip, judged on the frame under the playhead (or its middle)."""
        local = c.duration / 2
        ref = self.timeline.sel
        if ref is not None and self.timeline.clip_of(ref) is c:
            lt = self.t - self.clip_start(ref)
            if 0 <= lt < c.duration:
                local = lt
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            return E.auto_color_values(E.media_path(c) if hasattr(E, "media_path") else c.path, c.src_at(local),
                                       c.kind == "image")
        finally:
            QApplication.restoreOverrideCursor()

    def _look_target(self):
        ref = self.timeline.sel
        c = self.timeline.clip_of(ref) if ref is not None else None
        if c is None and self.project.clips:
            idx, _st = self.project.clip_at(self.t)
            c = self.project.clips[idx] if idx >= 0 else None
        return c if c is not None and c.kind in ("video", "image", "adjust") else None

    def add_adjustment(self):
        """An adjustment layer at the playhead, on top of everything: its look and colour change all below it."""
        self.pause()
        self.snapshot()
        al = PF.get(self.settings, "adjust_len")
        c = E.Clip.adjust_clip(min(al, max(1.0, self.project.duration - self.t)) if self.project.duration > self.t + 1 else al)
        c.start = self.t
        vids = [i for i, tr in enumerate(self.project.tracks) if tr.kind == "video"]
        top = vids[-1] if vids else None
        tr = self.project.tracks[top] if top is not None else None
        if tr is None or tr.role or tr.locked or tr.hidden or any(
                not (x.start + x.duration <= c.start + 1e-3 or x.start >= c.start + c.duration - 1e-3) for x in tr.clips):
            names = {t_.name for t_ in self.project.tracks}
            n, name = 1, "Adjustment"
            while name in names:
                n += 1; name = f"Adjustment {n}"
            # above every other video track (audio tracks may follow it)
            at = (top + 1) if top is not None else 0
            self.project.tracks.insert(at, E.Track(kind="video", name=name))
            top = at
        lst = self.project.tracks[top].clips
        lst.append(c); lst.sort(key=lambda x: x.start)
        self.timeline.sel = (top, lst.index(c))
        self._refresh_all()
        self.timeline.ensure_row_visible(top)
        self.props.set_clip(c, "adjust")
        self.props.tabs.setCurrentIndex(self.props.TABS.index("Look"))
        self.statusBar().showMessage("Adjustment layer added — pick a look or colour settings on the right; "
                                     "it changes everything on the tracks below it", 6000)

    def _adjust_above(self, ti, t):
        """Adjustment layers over track ti (-1 = main) at time t, as (clip, amount) for the preview."""
        out = []
        for tj, tr in enumerate(self.project.tracks):
            if tj <= ti or tr.kind != "video" or tr.hidden:
                continue
            for a in tr.clips:
                if a.kind == "adjust" and a.start <= t < a.start + a.duration and E.adjust_does_something(a):
                    loc = t - a.start
                    amt = max(0.0, min(1.0, E.kf_value(a, "opacity", loc, a.opacity))) * E.fade_gain(a, loc)
                    amt = round(amt * 20) / 20           # steps of 5%: a handful of cached colour tables
                    if amt > 0:
                        out.append((a, amt))
        return tuple(out)

    def apply_look(self, name):
        c = self._look_target()
        if c is None:
            self.statusBar().showMessage("Select a video or photo clip first, then click a look", 4000)
            return
        self.snapshot()
        c.filter = name
        if name != "None":
            self._last_look = name
        self._show_props()
        self._clip_edited()
        self.statusBar().showMessage(f"Look “{name}” applied" if name != "None" else "Look removed", 2500)

    def _filter_thumbs(self):
        """Preview every look on the frame under the playhead (or 1 s into the selected clip)."""
        c = self._look_target()
        if c is not None and c.kind == "adjust":       # show the looks on the picture under it
            idx, _st = self.project.clip_at(self.t)
            c = self.project.clips[idx] if idx >= 0 else None
        if c is None:                  # nothing to show them on yet: a sample picture (or the card picture)
            pic = (B.CARD_PICTURES[0] if B.CARD_PICTURES else
                   os.path.join(ASSETS, "samples", B.SAMPLE_SHOTS[1] + ".jpg"))
            if not os.path.isfile(pic):
                return
            c = E.Clip(path=pic, kind="image", src_duration=3600.0, has_audio=False, in_point=0.0, out_point=5.0)
            self._filter_previews.request(c, 0.0, [self.filter_list.item(i).data(Qt.UserRole)
                                                   for i in range(self.filter_list.count())], self._filter_show)
            return
        ref = self.timeline.sel
        if ref is not None and self.timeline.clip_of(ref) is c:
            local = self.t - self.clip_start(ref)
        else:
            idx, st = self.project.clip_at(self.t)
            local = self.t - st if idx >= 0 and self.project.clips[idx] is c else None
        items = [self.filter_list.item(i).data(Qt.UserRole) for i in range(self.filter_list.count())]
        self._filter_previews.request(c, LookPreviews.frame_time(c, local), items, self._filter_show)

    def _filter_show(self, name, icon):
        for i in range(self.filter_list.count()):
            it = self.filter_list.item(i)
            if it.data(Qt.UserRole) == name:
                try:
                    it.setIcon(icon if icon is not None else QIcon())
                except RuntimeError:          # list rebuilt meanwhile
                    pass
                return

    # ---- files dropped anywhere else on the window (preview, panels, toolbar) go on the timeline
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.setDropAction(Qt.CopyAction); e.accept()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.setDropAction(Qt.CopyAction); e.accept()

    def dropEvent(self, e):
        if not e.mimeData().hasUrls():
            return
        e.setDropAction(Qt.CopyAction); e.accept()
        paths = dropped_paths(e.mimeData(), self)
        if not paths:
            return
        packs_ = [p for p in paths if p.lower().endswith(".cfpack") or (
            p.lower().endswith(".zip") and _zip_has_manifest(p))]
        if packs_:
            QTimer.singleShot(0, lambda: self.install_packs(packs_))
            return
        projects = [p for p in paths if p.lower().endswith(".cfproj")]
        if projects:
            QTimer.singleShot(0, lambda: self.open_project(projects[0]))
            return
        QTimer.singleShot(0, lambda: self.add_to_timeline(paths))   # after the drag finishes

    def _update_title(self):
        pname = getattr(self.project, "name", "") or ""
        shown = pname or (os.path.splitext(os.path.basename(self.project_path))[0] if self.project_path
                          else "Untitled")
        ver = f" {U.VERSION}" if U.VERSION != "dev" else ""
        self.setWindowTitle(f"{'*' if self.dirty else ''}{shown} — {APP_NAME}{ver}")
        if hasattr(self, "project_lbl"):
            self.project_lbl.setText(shown + ("  •" if self.dirty else ""))

    def _refresh_all(self):
        self._link_apply()
        self.bin.set_used(self._used_paths())
        self.preview.set_canvas(self.project.width, self.project.height)
        key = next((k for k, v in RESOLUTIONS.items() if v == (self.project.width, self.project.height)), None)
        if key:
            self.canvas_combo.blockSignals(True); self.canvas_combo.setCurrentText(key); self.canvas_combo.blockSignals(False)
        self.bg_combo.blockSignals(True)
        self.bg_combo.setCurrentText("Blur" if self.project.bg_fill == "blur" else "Black")
        self.bg_combo.blockSignals(False)
        self._sync_canvas_btn()
        self.music_vol.blockSignals(True)
        self.music_vol.setValue(int(self.project.music_volume * 100))
        self.music_vol.blockSignals(False)
        self._sync_music_btn()
        self.duck_btn.blockSignals(True)
        self.duck_btn.setChecked(self.project.duck != "off")
        self.duck_btn.blockSignals(False)
        for k, a in self.duck_actions.items():
            a.setChecked(k == self.project.duck)
        for lvl, a in self.duck_level_actions.items():
            a.setChecked(abs(lvl - self.project.duck_level) < 1e-3)
        self._show_props()
        self.t = min(self.t, self.project.duration)
        self.reload_preview()
        self._update_time()
        self._update_title()

    def _sync_canvas_btn(self):
        from math import gcd
        W, H = self.project.width, self.project.height
        g = gcd(W, H) or 1
        ratio = {(16, 9): "16:9", (9, 16): "9:16", (1, 1): "1:1", (4, 5): "4:5", (427, 240): "16:9"}.get(
            (W // g, H // g), f"{W}×{H}")
        self.canvas_btn.setText(f"{ratio}  ·  {min(W, H)}p" + ("  ·  blur" if self.project.bg_fill == "blur" else "") + "  ▾")
        key = next((k for k, v in RESOLUTIONS.items() if v == (W, H)), None)
        for k, a in self.canvas_actions.items():
            a.setChecked(k == key)
        for k, a in self.bg_actions.items():
            a.setChecked((k == "Blur") == (self.project.bg_fill == "blur"))

    def _keep_tracks_sorted(self):
        """Clips on a track stay in time order (joins, transitions and the preview rely on it) — e.g. after
        typing a new start time. The selection follows its clip."""
        tl = self.timeline
        cur = tl.clip_of(tl.sel) if tl.sel is not None else None
        multi = [tl.clip_of(r) for r in tl.multi]
        changed = False
        for tr in self.project.tracks:
            if any(a.start > b.start for a, b in zip(tr.clips, tr.clips[1:])):
                tr.clips.sort(key=lambda x: x.start)
                changed = True
        if changed:
            refs = {id(c): (ti, ci) for ti, tr in enumerate(self.project.tracks) for ci, c in enumerate(tr.clips)}
            refs.update({id(c): (-1, i) for i, c in enumerate(self.project.clips)})
            tl.multi = [refs[id(c)] for c in multi if c is not None and id(c) in refs]
            tl._sel = refs.get(id(cur)) if cur is not None else None
        return changed

    def _clip_edited(self):
        self._keep_tracks_sorted()
        self._link_apply()
        self.dirty = True
        self._update_title()
        if self.sender() is self.timeline:
            self._show_props()
        self.t = min(self.t, self.project.duration)
        self.reload_preview()      # so trims/speed/effects apply in the preview
        self._update_time()

    def _show_props(self):
        tl = self.timeline
        c = tl.clip_of(tl.sel)
        if c is None:
            tl.sel = None
            self.props.set_clip(None)
            return
        tr = tl.sel[0]
        where = "main" if tr == -1 else ("overlay" if self.project.tracks[tr].kind == "video" else "audio")
        if c.kind == "audio":
            where = "audio"
        if c.kind == "text":
            where = "text"
        if c.kind == "adjust":
            where = "adjust"
        self.props.local_t = max(0.0, self.t - self.clip_start(tl.sel))
        self.props.set_clip(c, where)

    def _selection_changed(self, *_):
        self._show_props()
        self.timeline.update()
        cw = getattr(self, "curves_win", None)
        if cw is not None and cw.isVisible():
            cw.follow()

    # ---- animation curves (graph editor)
    def open_curves(self, ref=None, prop=None, kt=None):
        if getattr(self, "curves_win", None) is None:
            self.curves_win = G.CurvesWindow(self)
            self._curve_timer = QTimer(self, singleShot=True, interval=60, timeout=self.reload_preview)
        if ref is not None and ref != self.timeline.sel:
            self.timeline.select_clips([self.timeline.clip_of(ref)])
        self.curves_win.follow(ref, prop, kt)
        self.curves_win.show(); self.curves_win.raise_(); self.curves_win.activateWindow()
        return self.curves_win

    def _anim_targets(self):
        """[(ref, clip, on_main)] for the selected clips that can be animated."""
        out = []
        for ref in self.timeline.selection():
            c = self.timeline.clip_of(ref)
            if c is not None and c.kind != "audio":
                out.append((ref, c, ref[0] == -1))
        return out

    def quick_animate(self, tab, name):
        ts = self._anim_targets()
        if not ts:
            self.statusBar().showMessage("Select a clip to animate", 2500)
            return
        self.snapshot()
        n = 0
        for _ref, c, on_main in ts:
            done = (A.apply_in(c, name, None, on_main) if tab == "In" else
                    A.apply_out(c, name, None, on_main) if tab == "Out" else
                    A.apply_combo(c, name, None, on_main) if tab == "In & out" else A.apply_loop(c, name, on_main))
            n += bool(done)
        self.after_curve_edit(final=True)
        self.statusBar().showMessage(f"{name}: {n} clip(s) animated" if n else
                                     "That animation doesn't apply here (main-track clips can zoom, spin and fade)", 3500)

    def animate_dialog(self, ref=None):
        ref = ref if ref is not None else self.timeline.sel
        c = self.timeline.clip_of(ref) if ref is not None else None
        if c is None or c.kind == "audio":
            self.statusBar().showMessage("Select a clip, title or sticker to animate", 2500)
            return None
        dlg = G.AnimDialog(self, c, ref[0] == -1)
        dlg.show()
        return dlg

    def copy_animation(self):
        c = self.timeline.clip_of(self.timeline.sel)
        if c is None or not c.keyframes:
            self.statusBar().showMessage("This clip has no animation (keyframes) to copy", 2500)
            return
        self._anim_clip = (A.copy_animation(c), c.duration)
        self.statusBar().showMessage(f"Animation copied ({len(c.keyframes)} setting(s)) — select clips and "
                                     "Paste animation (Ctrl+Alt+Shift+V)", 3500)

    def paste_animation(self):
        data = getattr(self, "_anim_clip", None)
        ts = self._anim_targets()
        if not data or not ts:
            return
        self.snapshot()
        for _ref, c, _m in ts:
            A.paste_animation(c, data[0], scale_time=abs(c.duration - data[1]) > 0.05, src_len=data[1])
        self.after_curve_edit(final=True)
        self.statusBar().showMessage(f"Animation pasted onto {len(ts)} clip(s) (fitted to each clip's length)", 3000)

    def remove_animation(self):
        ts = self._anim_targets()
        if not ts:
            return
        self.snapshot()
        for _ref, c, _m in ts:
            A.clear(c)
        self.after_curve_edit(final=True)

    def after_curve_edit(self, final=True, from_curves=False):
        """The graph editor changed keyframes: show it in the timeline, the settings panel and the preview."""
        self.dirty = True
        self.timeline.update()
        if final:
            self._update_title()
            self._show_props()
            self.reload_preview()
            cw = getattr(self, "curves_win", None)
            if cw is not None and cw.isVisible() and not from_curves:
                cw.follow()
        else:
            if getattr(self, "_curve_timer", None) is None:
                self._curve_timer = QTimer(self, singleShot=True, interval=60, timeout=self.reload_preview)
            if not self._curve_timer.isActive():
                self._curve_timer.start()

    def _canvas_changed(self, key):
        w, h = RESOLUTIONS[key]
        if (w, h) != (self.project.width, self.project.height):
            self.snapshot()
            self.project.width, self.project.height = w, h
            self.preview.set_canvas(w, h)
            self.reload_preview()
        self._sync_canvas_btn()

    # ---------------------------------------------------------------- media
    def import_dialog(self):
        exts = " ".join("*" + e for e in sorted(E.VIDEO_EXT | E.IMAGE_EXT | E.AUDIO_EXT))
        last = self.settings.value("last_dir", os.path.expanduser("~"))
        paths, _ = QFileDialog.getOpenFileNames(self, "Import media", last,
                                                f"Media files ({exts});;All files (*.*)")
        if paths:
            self.settings.setValue("last_dir", os.path.dirname(paths[0]))
            self.import_files(paths)

    @staticmethod
    def _read_media(path):
        """Background thread: read the file's details, and its keyframe spacing (cached) for the proxy decision."""
        info = E.probe(path)
        E.needs_proxy(info)
        return info

    def import_files(self, paths, front: bool = True) -> list[E.MediaInfo]:
        """Add files to the media bin. Files are read on background threads (several at once) while the window
        keeps responding; a progress bar with Cancel appears when it takes more than a moment.
        New files go first in the bin (front=True, in the order given) or last (front=False, opening a project)."""
        from concurrent.futures import ThreadPoolExecutor
        if getattr(self, "home", None) is not None and self.home.isVisible() and paths:
            self.home.hide()
        if getattr(self, "_importing", False):     # a second drop while one import is running: do it right after
            QTimer.singleShot(300, lambda: self.import_files(paths, front))
            return []
        todo, seen = [], set()
        for p in paths:
            p = os.path.abspath(p)
            if not os.path.isdir(p) and p not in seen:
                seen.add(p); todo.append(p)
        out, errors, added = [], [], []
        new = [p for p in todo if p not in self.media]
        self._importing = True
        dlg = None
        pool = ThreadPoolExecutor(max_workers=min(4, max(1, len(new))))
        try:
            futs = {p: pool.submit(self._read_media, p) for p in new}
            t0 = time.time()
            done = 0
            while done < len(futs):
                done = sum(f.done() for f in futs.values())
                if dlg is None and time.time() - t0 > 0.5 and len(futs) > 1:
                    dlg = QProgressDialog("Importing…", "Cancel", 0, len(futs), self)
                    dlg.setWindowTitle("Import"); dlg.setMinimumDuration(0); dlg.setWindowModality(Qt.WindowModal)
                    dlg.show()
                if dlg is not None:
                    dlg.setValue(done); dlg.setLabelText(f"Reading {done + 1 if done < len(futs) else done} of {len(futs)} files…")
                    if dlg.wasCanceled():
                        for f in futs.values():
                            f.cancel()
                        break
                if done < len(futs):
                    QApplication.processEvents(QEventLoop.AllEvents, 50)
                    time.sleep(0.01)
            for p in todo:
                if p in self.media:
                    out.append(self.media[p]); continue
                f = futs.get(p)
                if f is None or f.cancelled() or not f.done():
                    continue
                try:
                    info = f.result()
                    self.media[p] = info
                    self.bin.add_media(info, len(added) if front else None)
                    added.append(p)
                    out.append(info)
                except Exception as ex:
                    errors.append(f"{os.path.basename(p)}: {ex}")
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
            self._importing = False
            if dlg is not None:
                dlg.canceled.disconnect(); dlg.close()
        self.project.media = self.bin.ordered_paths()
        if added and front:          # show what just came in: selected, scrolled into view
            self.bin.clearSelection()
            for p in added:
                it = self.bin.paths.get(p)
                if it is not None:
                    it.setSelected(True)
            first = self.bin.paths.get(added[0])
            if first is not None:
                self.bin.scrollToItem(first)
        if errors:
            QMessageBox.warning(self, "Some files could not be imported", "\n\n".join(errors))
        if out:
            self.statusBar().showMessage(f"Imported {len(out)} file(s)", 3000)
            self.queue_proxies(out)
        return out

    # ---- proxies: the preview plays a light copy of heavy footage so it stays smooth
    def proxy_dir(self) -> str:
        d = os.path.join(LOG_DIR, "proxies")
        os.makedirs(d, exist_ok=True)
        return d

    def queue_proxies(self, infos):
        if not B.USE_PROXIES:
            return
        every = PF.get(self.settings, "proxy_all")
        for info in infos:
            if not (E.needs_proxy(info) or every and info.kind == "video" and info.has_video and info.duration >= 1.0
                    and info.height > E.PROXY_HEIGHT):
                continue
            key = os.path.abspath(info.path)
            out = E.proxy_path(info.path, self.proxy_dir())
            if os.path.isfile(out):
                PROXIES[key] = out
                self._reload_decks(key)
            elif key not in PROXIES and all(os.path.abspath(i.path) != key for i in self._proxy_queue) and \
                    not (self._proxy_cur and os.path.abspath(self._proxy_cur.path) == key):
                self._proxy_queue.append(info)
        if self._proxy_proc is None and self._proxy_queue:
            self._proxy_done = 0
            self._next_proxy()

    def _next_proxy(self):
        if not self._proxy_queue or not B.USE_PROXIES:
            self._proxy_proc = self._proxy_cur = None
            self.proxy_bar.setVisible(False); self.proxy_lbl.setVisible(False)
            return
        info = self._proxy_cur = self._proxy_queue.pop(0)
        out = E.proxy_path(info.path, self.proxy_dir())
        args = E.proxy_command(info.path, out)
        p = self._proxy_proc = QProcess(self)
        p.setProgram(args[0]); p.setArguments(args[1:])
        p.setProcessChannelMode(QProcess.SeparateChannels)
        n = self._proxy_done + 1 + len(self._proxy_queue)

        def progress():
            txt = bytes(p.readAllStandardOutput()).decode("ascii", "replace")
            for m in re.finditer(r"out_time_us=(\d+)", txt):
                f = int(m.group(1)) / 1e6 / max(0.1, info.duration)
                self.proxy_bar.setValue(int(max(0.0, min(1.0, f)) * 100))
            self.proxy_lbl.setText(f"Smooth preview copy {self._proxy_done + 1}/{n} · {self.proxy_bar.value()}%")

        def finished(code, _st=None):
            if self._proxy_proc is not p:
                return
            ok = code == 0 and os.path.isfile(out + ".part")
            if ok:
                try:
                    os.replace(out + ".part", out)
                    PROXIES[os.path.abspath(info.path)] = out
                    log(f"proxy ready: {os.path.basename(info.path)} -> {out}")
                except OSError as ex:
                    ok = False; log(f"proxy rename failed: {ex}")
            else:
                log(f"proxy failed for {info.path}: " + bytes(p.readAllStandardError()).decode("utf-8", "replace")[-400:])
                try:
                    os.remove(out + ".part")
                except OSError:
                    pass
            self._proxy_done += 1
            if ok:
                self._reload_decks(os.path.abspath(info.path))
            self._next_proxy()
        p.readyReadStandardOutput.connect(progress)
        p.finished.connect(finished)
        _on_start_fail(p, lambda: finished(-1))
        self.proxy_bar.setValue(0)
        self.proxy_lbl.setText(f"Smooth preview copy {self._proxy_done + 1}/{n} · {self.proxy_bar.value()}%")
        self.proxy_bar.setToolTip(f"Making a light copy of {os.path.basename(info.path)} so the preview plays smoothly.\n"
                                  "Export always uses the original file.")
        self.proxy_bar.setVisible(True); self.proxy_lbl.setVisible(True)
        p.start()

    def _reload_decks(self, key=None):
        """Point the preview at (or away from) proxies for `key` (None = every file)."""
        decks = list(self.preview.decks) + list(self.preview.extra.values())
        touched = False
        for d in decks:
            if d._clip is not None and d._clip.kind == "video" and (key is None or os.path.abspath(d._clip.path) == key):
                d.clip_sig = None
                d.clip_index = -1
                d.pending_pos = None
                touched = True
        if touched:
            self.render(self.t, self.playing, exact=True)

    def set_proxies(self, on):
        B.USE_PROXIES = bool(on)
        self.settings.setValue("proxies", B.USE_PROXIES)
        if on:
            self.queue_proxies(list(self.media.values()))
        else:
            self._proxy_queue.clear()
            if self._proxy_proc is not None:
                p, self._proxy_proc = self._proxy_proc, None
                p.kill(); p.waitForFinished(2000)
                if self._proxy_cur:
                    try:
                        os.remove(E.proxy_path(self._proxy_cur.path, self.proxy_dir()) + ".part")
                    except OSError:
                        pass
                self._proxy_cur = None
            self.proxy_bar.setVisible(False); self.proxy_lbl.setVisible(False)
        self._reload_decks()
        self.statusBar().showMessage("Smooth preview on: heavy footage plays from light copies" if on
                                     else "Smooth preview off: the preview plays the original files", 3000)

    def clear_proxies(self):
        was = B.USE_PROXIES
        self.set_proxies(False)
        PROXIES.clear()
        self._reload_decks()
        n = size = 0
        for f in os.listdir(self.proxy_dir()):
            fp = os.path.join(self.proxy_dir(), f)
            try:
                size += os.path.getsize(fp); os.remove(fp); n += 1
            except OSError:
                pass
        if was:
            B.USE_PROXIES = True
            self.settings.setValue("proxies", True)
        self.statusBar().showMessage(f"Deleted {n} smooth-preview copies ({size / 1e6:.0f} MB). "
                                     "They are made again when needed.", 5000)

    def clear_mattes(self):
        """Delete background-removal mattes that no clip in this project uses."""
        used = set()
        for c in list(self.project.clips) + [x for t in self.project.tracks for x in t.clips]:
            if c.matte:
                used.add(os.path.splitext(os.path.basename(c.matte))[0])
        d = X.data_dir("mattes")
        n = size = 0
        for f in os.listdir(d):
            if os.path.splitext(f)[0] in used or (self._cut_job and not self._cut_job.get("done")):
                continue
            fp = os.path.join(d, f)
            try:
                size += os.path.getsize(fp); os.remove(fp); n += 1
            except OSError:
                pass
        self.statusBar().showMessage(f"Deleted {n} unused background-removal files ({size / 1e6:.0f} MB)", 5000)

    def add_to_timeline(self, paths, index=None):
        infos = self.import_files(paths)
        if not infos:
            return
        self.snapshot()
        idx = len(self.project.clips) if index is None else index
        added = 0
        for info in infos:
            if info.kind == "audio":
                self.project.music_path = info.path
                self.statusBar().showMessage(f"Music set: {os.path.basename(info.path)}", 3000)
                continue
            self.project.clips.insert(idx + added, E.Clip.from_media(info))
            added += 1
        if added:
            if (len(self.project.clips) == added and infos[0].kind == "video" and infos[0].width
                    and infos[0].height > infos[0].width):
                # first clip is vertical → use a vertical canvas
                self.project.width, self.project.height = 1080, 1920
                QTimer.singleShot(0, lambda: self.statusBar().showMessage(
                    "Vertical video — the project is now 9:16. Change it with the shape button under the preview.", 6000))
            self.timeline.selected = idx
            self._fit_anchored()
        self._refresh_all()
        if added and self.project.duration * self.timeline.pps > self.timeline.width():
            self.timeline.zoom_to_fit()

    def on_files_dropped(self, paths, track, value):
        if track == -1:
            self.add_to_timeline(paths, int(value))
        elif track == -2:
            infos = [i for i in self.import_files(paths) if i.kind in ("audio", "video")]
            if infos:
                self.snapshot()
                self.project.music_path = infos[0].path
                self._refresh_all()
        elif track == -3:
            infos = self.import_files(paths)
            if infos:
                kind = "audio" if all(i.kind == "audio" for i in infos) else "video"
                ti = self.add_track(kind, snapshot=True)
                self.add_to_track(paths, ti, value, snapshot=False)
        else:
            self.add_to_track(paths, track, value)

    def add_to_track(self, paths, ti, t, snapshot=True):
        """Place media on extra track ti starting at time t (one after another)."""
        infos = self.import_files(paths)
        tr = self.project.tracks[ti]
        if tr.role in ("text", "caption") and any(i.kind != "audio" for i in infos):
            if snapshot:
                self.snapshot(); snapshot = False
            self.project.tracks.append(E.new_track(self.project, "video"))
            ti = len(self.project.tracks) - 1; tr = self.project.tracks[ti]
            self.statusBar().showMessage("Text tracks hold only text — the media went on a video track of its own", 4000)
        infos = [i for i in infos if (i.kind == "audio" or tr.kind == "audio" and i.has_audio)
                 or (tr.kind == "video" and i.kind != "audio")]
        if not infos:
            self.statusBar().showMessage("That file type can't go on this track", 3000)
            return
        if snapshot:
            self.snapshot()
        for info in infos:
            c = E.Clip.from_media(info)
            if tr.kind == "audio":
                c.kind = "audio" if info.kind != "image" else c.kind
            c.start = max(0.0, t)
            t += c.duration
            tr.clips.append(c)
        tr.clips.sort(key=lambda c: c.start)
        self.timeline.sel = (ti, tr.clips.index(c))
        self._refresh_all()
        self.timeline.ensure_row_visible(ti)

    def add_track(self, kind: str, snapshot: bool = True, role: str = "") -> int:
        if snapshot:
            self.snapshot()
        self.project.tracks.append(E.new_track(self.project, kind, role))
        self._refresh_all()
        ti = len(self.project.tracks) - 1
        self.timeline.ensure_row_visible(ti)
        self.statusBar().showMessage(
            "Text track added — titles and text go here (Add text puts them on it)" if role == "text" else
            "Video track added — clips on it play on top of the main video (picture-in-picture, logos, B-roll)"
            if kind == "video" else "Audio track added — for voice-overs and sound effects", 5000)
        return ti

    def add_track_menu(self):
        from PySide6.QtGui import QCursor
        menu = QMenu(self)
        menu.setObjectName("popMenu")
        head = menu.addAction("Add a track")
        head.setEnabled(False)
        menu.addSeparator()
        menu.addAction("🎞  Add video track  (overlay / picture-in-picture)", lambda: self.add_track("video"))
        menu.addAction("🅣  Add text track  (titles and text)", lambda: self.add_track("video", role="text"))
        menu.addAction("🔊  Add audio track  (voice-over / sound effects)", lambda: self.add_track("audio"))
        menu.exec(QCursor.pos())

    def on_track_action(self, ti, action):
        if not (0 <= ti < len(self.project.tracks)):
            return
        tr = self.project.tracks[ti]
        if action == "delete":
            if tr.clips and QMessageBox.question(
                    self, APP_NAME, f"Delete “{tr.name}” and its {len(tr.clips)} clip(s)?") != QMessageBox.Yes:
                return
            self.snapshot()
            self.project.tracks.pop(ti)
            self.timeline.sel = None
        elif action == "rename":
            name, ok = QInputDialog.getText(self, "Rename track", "Track name:", text=tr.name)
            if not ok or not name.strip():
                return
            self.snapshot()
            tr.name = name.strip()
        else:
            self.snapshot()
            if action == "hide":
                tr.hidden = not tr.hidden
            elif action == "mute":
                tr.muted = not tr.muted
            elif action == "lock":
                tr.locked = not tr.locked
                if tr.locked:            # nothing on a locked track stays selected
                    tl = self.timeline
                    tl.multi = [r for r in tl.multi if r[0] != ti]
                    if tl.sel and tl.sel[0] == ti:
                        tl._sel = tl.multi[-1] if tl.multi else None
                    self._lock_hint = ti
                    self._selection_changed()
                self.statusBar().showMessage(
                    f"“{tr.name}” locked — its clips can't be moved or changed (click the lock to unlock)"
                    if tr.locked else f"“{tr.name}” unlocked", 3500)
            elif action == "duck":
                tr.duck = not tr.duck
                if tr.duck and self.project.duck == "off":
                    self.project.duck = "voice"
                self.statusBar().showMessage(
                    f"“{tr.name}” {'is treated as music: it dips under voices' if tr.duck else 'no longer ducks'}", 3500)
        self._refresh_all()

    def set_duck(self, mode=None, level=None):
        """Auto-ducking: lower the music (and ducked tracks) while voices play."""
        self.snapshot()
        if mode is not None:
            self.project.duck = mode
        if level is not None:
            self.project.duck_level = level
            if self.project.duck == "off":
                self.project.duck = "voice"
        p = self.project
        n = len(E.voice_intervals(p))
        if p.duck == "off":
            msg = "Auto-ducking off"
        elif n == 0:
            msg = ("Auto-ducking on — add a voice-over (audio track or Record) and the music will dip under it")
        else:
            msg = f"Auto-ducking on: music drops to {int(p.duck_level * 100)}% during {n} voice section(s)"
        self.statusBar().showMessage(msg, 4000)
        self.dirty = True
        self._refresh_all()

    def choose_music(self):
        exts = " ".join("*" + e for e in sorted(E.AUDIO_EXT | E.VIDEO_EXT))
        p, _ = QFileDialog.getOpenFileName(self, "Choose background music",
                                           self.settings.value("last_dir", ""), f"Audio ({exts})")
        if p:
            info = self.import_files([p])
            if info:
                self.snapshot()
                self.project.music_path = info[0].path
                self.timeline.update()
                self._sync_music_btn()

    def remove_music(self):
        if self.project.music_path:
            self.snapshot()
            self.project.music_path = ""
            self.timeline.update()
            self._sync_music_btn()

    def _sync_music_btn(self):
        if getattr(self, "music_add_btn", None) is not None:
            has = bool(self.project.music_path)
            self.music_add_btn.setText("  " + ("Change the music…" if has else "Add background music…"))

    def _music_vol(self, v):
        self.project.music_volume = v / 100.0
        self.project.music_muted = False
        self.dirty = True
        self.timeline.update()
        self.render_music(self.t, self.playing)

    def _on_header_sound(self):
        """A volume slider in the Music / Video 1 header moved: hear it now, keep the toolbar slider in step."""
        self.music_vol.blockSignals(True)
        self.music_vol.setValue(int(round(self.project.music_volume * 100)))
        self.music_vol.blockSignals(False)
        self.dirty = True
        self.render(self.t, self.playing)

    def _on_header_toggled(self, action):
        p = self.project
        msg = {"sound_mute": None,
               "main_hide": "Main track hidden (black) — its sound still plays" if p.main_hidden else "Main track shown",
               "main_lock": "Main track locked — its clips can't be moved, trimmed or deleted" if p.main_locked
               else "Main track unlocked",
               "music_lock": "Background music locked" if p.music_locked else "Background music unlocked"}.get(action)
        if msg:
            self.statusBar().showMessage(msg, 3500)

    # ---- background music editing
    def music_edit_menu(self):
        """Right-click / double-click on the background music: everything you can change about it."""
        p = self.project
        if not p.music_path:
            self.choose_music()
            return
        m = QMenu(self)
        head = m.addAction(f"♪ {os.path.basename(p.music_path)}"); head.setEnabled(False)
        m.addSeparator()
        if p.music_locked:
            m.addAction(make_icon("unlock"), "Unlock the music", lambda: self._music_set(music_locked=False))
            m.exec(QCursor.pos())
            return
        vm = m.addMenu(make_icon("volume"), f"Volume ({'muted' if p.music_muted else str(int(round(p.music_volume * 100))) + '%'})")
        vw = QWidget(); vh = QHBoxLayout(vw); vh.setContentsMargins(12, 6, 12, 6)
        sl = QSlider(Qt.Horizontal); sl.setRange(0, 150); sl.setFixedWidth(180)
        sl.setValue(int(round(p.music_volume * 100)))
        lab = QLabel(f"{sl.value()}%"); lab.setFixedWidth(40)
        def moved(v):
            lab.setText(f"{v}%")
            p.music_volume = v / 100.0; p.music_muted = False
            self._on_header_sound(); self.timeline.update()
        sl.sliderPressed.connect(self.snapshot)
        sl.valueChanged.connect(moved)
        vh.addWidget(sl); vh.addWidget(lab)
        wa = QWidgetAction(vm); wa.setDefaultWidget(vw); vm.addAction(wa)
        vm.addSeparator()
        for pct in (25, 50, 75, 100, 125, 150):
            a = vm.addAction(f"{pct}%"); a.setCheckable(True)
            a.setChecked(abs(p.music_volume * 100 - pct) < 0.5)
            a.triggered.connect(lambda _=False, v=pct: self._music_set(music_volume=v / 100.0, music_muted=False))
        m.addAction(make_icon("volume" if p.music_muted else "silence"),
                    "Unmute" if p.music_muted else "Mute",
                    lambda: self._music_set(music_muted=not p.music_muted))
        m.addSeparator()
        m.addAction(f"Start the song at… (now {self._fmt_secs(p.music_offset)})", self._music_start_at)
        fi = m.addMenu(f"Fade in ({self._fmt_secs(p.music_fade_in) if p.music_fade_in else 'off'})")
        fo = m.addMenu(f"Fade out at the end ({self._fmt_secs(p.music_fade_out) if p.music_fade_out else 'off'})")
        for menu, key in ((fi, "music_fade_in"), (fo, "music_fade_out")):
            for sec in (0, 1, 2, 3, 5, 8):
                a = menu.addAction("Off" if sec == 0 else f"{sec} s"); a.setCheckable(True)
                a.setChecked(abs(getattr(p, key) - sec) < 0.05)
                a.triggered.connect(lambda _=False, k=key, v=sec: self._music_set(**{k: float(v)}))
        duck = m.addAction("Lower the music while people talk (auto-ducking)")
        duck.setCheckable(True); duck.setChecked(p.duck != "off")
        duck.triggered.connect(lambda on: self.set_duck(mode=("voice" if on else "off")))
        m.addSeparator()
        m.addAction(make_icon("split"), "Edit like a clip (cut, trim, move)…", self.music_to_track)
        m.addAction(make_icon("music"), "Replace music…", self.choose_music)
        m.addAction(make_icon("lock"), "Lock the music", lambda: self._music_set(music_locked=True))
        m.addAction(make_icon("close"), "Remove background music", self.remove_music)
        m.exec(QCursor.pos())

    @staticmethod
    def _fmt_secs(s):
        s = max(0.0, float(s))
        return f"{int(s // 60)}:{s % 60:04.1f}" if s >= 60 else f"{s:.1f} s"

    def _music_set(self, **kw):
        self.snapshot()
        for k, v in kw.items():
            setattr(self.project, k, v)
        self.dirty = True
        self._refresh_all()
        self.timeline.update()
        self.reload_preview()

    def _music_start_at(self):
        p = self.project
        pk = B.WAVES.get(p.music_path)
        song = len(pk) / E.WAVE_RATE if pk is not None and len(pk) else 0.0
        if song <= 0:
            try:
                song = float(E.probe(p.music_path).duration or 0.0)
            except Exception:
                song = 0.0
        v, ok = QInputDialog.getDouble(self, "Start the song at",
                                       "Skip this many seconds of the song (for example a long intro):",
                                       p.music_offset, 0.0, max(0.0, float(song or 600.0) - 0.5), 1)
        if ok:
            self._music_set(music_offset=v)

    def music_to_track(self):
        """Turn the background music into ordinary audio clip(s) on an audio track, so it can be cut, trimmed,
        moved and given a volume line like any other clip. Loops become separate clips."""
        p = self.project
        if not p.music_path:
            return
        info = None
        try:
            info = E.probe(p.music_path)
        except Exception:
            info = None
        pk = B.WAVES.get(p.music_path)
        song = float(getattr(info, "duration", 0.0) or 0.0) or (len(pk) / E.WAVE_RATE if pk is not None else 0.0)
        if song <= 0.1:
            QMessageBox.warning(self, "Background music", "Couldn't read the length of the song.")
            return
        self.snapshot()
        total = p.duration if p.duration > 0.05 else song - p.music_offset
        clips, t, src = [], 0.0, max(0.0, min(p.music_offset, song - 0.1))
        while t < total - 1e-3 and len(clips) < 200:
            ln = min(song - src, total - t)
            clips.append(E.Clip(path=p.music_path, kind="audio", src_duration=song, has_audio=True,
                                in_point=src, out_point=src + ln, volume=min(1.5, p.music_volume),
                                start=t))
            t += ln; src = 0.0
        if clips:
            clips[0].fade_in = min(p.music_fade_in, clips[0].duration / 2)
            clips[-1].fade_out = min(p.music_fade_out, clips[-1].duration / 2)
        n = sum(1 for tr in p.tracks if tr.kind == "audio") + 1
        tr = E.Track(kind="audio", name="Music" if n == 1 else f"Music {n}", clips=clips,
                     muted=p.music_muted, duck=p.duck != "off")
        p.tracks.append(tr)
        p.music_path = ""
        self.dirty = True
        self._refresh_all()
        self.reload_preview()
        self.timeline.ensure_row_visible(len(p.tracks) - 1)
        self.statusBar().showMessage(f"The music is now on the “{tr.name}” track — split it (S), trim its ends, "
                                     "drag it, or drag its volume line", 6000)

    # ---------------------------------------------------------------- text, clipboard, clip tools
    def _app_dir(self, sub=""):
        d = os.path.join(LOG_DIR, sub) if sub else LOG_DIR
        os.makedirs(d, exist_ok=True)
        return d

    def _is_internal(self, path):
        return os.path.abspath(path).startswith(os.path.abspath(LOG_DIR))

    def _free_track(self, kind, t, dur, prefer=None, role=None):
        """Index of a `kind` track with nothing in [t, t+dur), or None. role: only tracks of that role
        ("text", "sticker", "caption", "" = plain video)."""
        order = list(range(len(self.project.tracks)))
        if prefer is not None and 0 <= prefer < len(order):
            order.remove(prefer); order.insert(0, prefer)
        for i in order:
            tr = self.project.tracks[i]
            if role is not None and tr.role != role:
                continue
            if tr.kind == kind and not tr.locked and all(c.start + c.duration <= t + 1e-3 or c.start >= t + dur - 1e-3
                                       for c in tr.clips):
                return i
        return None

    def add_text(self):
        self.pause()
        c = E.Clip.text_clip("Your text", PF.get(self.settings, "title_len"))
        c.font = PF.get(self.settings, "text_font")
        t = self.t
        self.snapshot()
        c.start = t
        ti, ci = self._place_overlay(c, "Text")
        self.timeline.sel = (ti, ci)
        self._refresh_all()
        self.timeline.ensure_row_visible(ti)
        self.props.text.setFocus(); self.props.text.selectAll()
        self.statusBar().showMessage("Text added — type in the panel on the right; pick font, outline and animation there", 5000)

    def copy_clips(self):
        refs = self.timeline.selection()
        if not refs:
            self.statusBar().showMessage("Select clips to copy", 2000)
            return False
        starts = {r: self.timeline.clip_start(r) for r in refs}
        t0 = min(starts.values())
        self.clipboard = [{"track": r[0], "kind": ("main" if r[0] == -1 else self.project.tracks[r[0]].kind),
                           "offset": starts[r] - t0, "clip": self.timeline.clip_of(r).copy()}
                          for r in sorted(refs, key=lambda r: starts[r])]
        self.statusBar().showMessage(f"Copied {len(refs)} clip(s)", 2000)
        return True

    def cut_clips(self):
        if self.copy_clips():
            self.delete_clip()

    def paste_clips(self):
        if not self.clipboard:
            self.statusBar().showMessage("Nothing to paste — copy a clip first (Ctrl+C)", 2500)
            return
        self.snapshot()
        proj, t = self.project, self.t
        pasted = []
        regroup = {}                 # a pasted group is a new group, not part of the one it was copied from
        fresh = lambda g: regroup.setdefault(g, E.new_group_id()) if g else ""
        # main-track clips go in after the clip under the playhead, in their original order
        mains = [e for e in self.clipboard if e["kind"] == "main"]
        if mains:
            if proj.clips:
                idx, s0 = proj.clip_at(t)
                pos = idx + 1 if t > s0 + 0.01 else idx
            else:
                pos = 0
            for e in mains:
                c = e["clip"].copy(); c.gap_before = 0.0; c.group = fresh(c.group)
                proj.clips.insert(pos, c); pos += 1
                pasted.append(c)
        for e in self.clipboard:
            if e["kind"] == "main":
                continue
            c = e["clip"].copy(); c.group = fresh(c.group)
            c.start = t + e["offset"]
            ti = e["track"] if (0 <= e["track"] < len(proj.tracks) and proj.tracks[e["track"]].kind == e["kind"]
                                and E.track_takes(proj.tracks[e["track"]], c)) else None
            role = ("text" if c.kind == "text" else "") if e["kind"] == "video" else None
            if ti is not None:
                role = proj.tracks[ti].role
            if ti is None or self._free_track(e["kind"], c.start, c.duration, prefer=ti, role=role) != ti:
                ti = self._free_track(e["kind"], c.start, c.duration, prefer=ti, role=role)
            if ti is None:
                proj.tracks.append(E.new_track(proj, e["kind"], role or ""))
                ti = len(proj.tracks) - 1
            proj.tracks[ti].clips.append(c)
            proj.tracks[ti].clips.sort(key=lambda x: x.start)
            pasted.append(c)
        self._link_cap = []
        self._refresh_all()
        self.timeline.select_clips(pasted)
        self.statusBar().showMessage(f"Pasted {len(pasted)} clip(s)", 2000)

    def key_menu(self, ref, kt):
        """Right-click on a keyframe ◆: how the motion eases out of it, or delete it."""
        from PySide6.QtGui import QCursor
        c = self.timeline.clip_of(ref)
        if c is None or not c.keyframes:
            return
        here = [(p, k) for p, keys in c.keyframes.items() for k in keys if abs(round(k[0], 2) - kt) < 0.006]
        if not here:
            return
        cur = {E.key_ease(k) for _p, k in here}
        if len(cur) == 1 and E.parse_bez(next(iter(cur))) is not None:
            pass        # a custom curve: none of the presets is ticked
        m = QMenu(self)
        hdr = m.addAction(f"Keyframe at {fmt_time(kt)} — motion after it:"); hdr.setEnabled(False)
        for name, label in E.EASES.items():
            a = m.addAction(label.replace("&&", "&"))
            a.setCheckable(True); a.setChecked(cur == {name})
            a.triggered.connect(lambda _=False, n=name: self._set_ease(c, kt, n))
        m.addSeparator()
        m.addAction("Edit the curve… (graph editor)",
                    lambda: self.open_curves(ref, here[0][0], kt))
        m.addAction(make_icon("delete"), "Delete this keyframe", lambda: self._delete_key(c, kt))
        m.exec(QCursor.pos())

    def _set_ease(self, c, kt, name):
        self.snapshot()
        for keys in c.keyframes.values():
            for i, k in enumerate(keys):
                if abs(round(k[0], 2) - kt) < 0.006:
                    keys[i] = [k[0], k[1]] if name == "linear" else [k[0], k[1], name]
        self._refresh_all()
        self.statusBar().showMessage(f"Motion after this keyframe: {E.ease_label(name)}", 2500)

    def _delete_key(self, c, kt):
        self.snapshot()
        c.keyframes = {p: [k for k in keys if abs(round(k[0], 2) - kt) >= 0.006] for p, keys in c.keyframes.items()}
        c.keyframes = {p: keys for p, keys in c.keyframes.items() if keys}
        self._refresh_all()

    def clip_menu(self, ref):
        from PySide6.QtGui import QCursor
        m = QMenu(self)
        n = len(self.timeline.selection())
        if ref is not None:
            c = self.timeline.clip_of(ref)
            if B.is_offline(c):
                m.addAction(make_icon("import"), "Relink media… (the file is missing)",
                            lambda p_=c.path: self.relink_media(p_))
                m.addSeparator()
            m.addAction(make_icon("split"), "Split at playhead", self.split)
            m.addAction("Copy" + (f" {n} clips" if n > 1 else ""), self.copy_clips)
            m.addAction("Cut", self.cut_clips)
        if self.clipboard:
            m.addAction("Paste at playhead", self.paste_clips)
        if ref is not None and c.kind != "audio":
            am = m.addMenu("Animate")
            on_main = ref[0] == -1
            for title, names, fn in (("In", A.IN_PRESETS, A.apply_in), ("Out", A.OUT_PRESETS, A.apply_out),
                                     ("In & out", A.COMBOS, A.apply_combo), ("Loop", A.LOOP_PRESETS, None)):
                sm = am.addMenu(title)
                for pn in names:
                    sm.addAction(G.preset_card(title, pn, w=48, h=30), pn,
                                 lambda _=False, pn=pn, t=title: self.quick_animate(t, pn))
            am.addSeparator()
            am.addAction("More… (with preview)", lambda: self.animate_dialog(ref))
            if c.keyframes:
                am.addAction("Animation curves… (graph editor)", lambda: self.open_curves(ref))
                am.addAction("Copy animation", self.copy_animation)
            if getattr(self, "_anim_clip", None):
                am.addAction("Paste animation", self.paste_animation)
            if c.keyframes:
                am.addAction("Remove animation", self.remove_animation)
        if ref is not None and c.kind != "text":
            m.addAction(make_icon("fx_copy"), "Copy effects", self.copy_effects)
        if ref is not None and self._fx_clip is not None:
            m.addAction(make_icon("fx_paste"), "Paste effects" + (f" to {n} clips" if n > 1 else ""), self.paste_effects)
        if ref is not None:
            m.addAction("Duplicate", self.duplicate)
            m.addAction(make_icon("delete"), "Delete" + (f" {n} clips" if n > 1 else ""), self.delete_clip)
            if n > 1:
                m.addAction(make_icon("group"), f"Group {n} clips", self.group_clips)
            if any((self.timeline.clip_of(r) or c).group for r in self.timeline.selection()):
                m.addAction("Ungroup", self.ungroup_clips)
            if ref[0] >= 0:
                m.addAction(make_icon("lock"), "Lock this track", lambda: self.on_track_action(ref[0], "lock"))
            m.addSeparator()
            if c.kind == "video" and c.has_audio:
                m.addAction("Detach audio", self.detach_audio)
            if c.kind == "video":
                m.addAction("Freeze frame", self.freeze_frame)
                if c.stab_from:
                    m.addAction("Remove stabilization", lambda: self.stabilize_clip("Off"))
                else:
                    m.addAction("Stabilize shaky video", lambda: (self.props.set_clip(c, "main" if ref[0] == -1 else "overlay"),
                                                                  self.stabilize_clip("Medium")))
                m.addAction("Un-reverse" if c.reversed_from else "Reverse", self.reverse_clip)
            if c.kind in ("video", "image"):
                m.addAction(make_icon("crop"), "Crop…", self.crop_clip)
                m.addAction(make_icon("mirror"), "Mirror", self.mirror_clip)
        m.addSeparator()
        m.addAction(make_icon("title"), "Add text here", self.add_text)
        m.addAction(make_icon("filter"), "Add adjustment layer here", self.add_adjustment)
        m.addAction("Select all clips", self.timeline.select_all)
        m.exec(QCursor.pos())

    def detach_audio(self):
        ref = self.timeline.sel
        c = self.timeline.clip_of(ref)
        if c is None or c.kind != "video" or not c.has_audio:
            self.statusBar().showMessage("Select a video clip that has sound", 2500)
            return
        if c.muted:
            self.statusBar().showMessage("This clip's sound is muted (already detached?)", 2500)
            return
        self.snapshot()
        start = self.timeline.clip_start(ref)
        a = E.Clip(path=c.path, kind="audio", src_duration=c.src_duration, has_audio=True,
                   in_point=c.in_point, out_point=c.out_point, speed=c.speed, volume=c.volume,
                   fade_in=c.fade_in, fade_out=c.fade_out, start=start)
        ti = self._free_track("audio", start, a.duration)
        if ti is None:
            n = sum(1 for tr in self.project.tracks if tr.kind == "audio") + 1
            self.project.tracks.append(E.Track(kind="audio", name=f"Audio {n}"))
            ti = len(self.project.tracks) - 1
        self.project.tracks[ti].clips.append(a)
        self.project.tracks[ti].clips.sort(key=lambda x: x.start)
        c.muted = True
        self._refresh_all()
        self.timeline.ensure_row_visible(ti)
        self.statusBar().showMessage(f"Audio detached to {self.project.tracks[ti].name} — the video clip is now silent", 4000)

    def freeze_frame(self, length: float | None = None):
        if length is None:
            length = PF.get(self.settings, "freeze_len")
        ref = self.timeline.sel
        c = self.timeline.clip_of(ref)
        if c is None or c.kind != "video":
            if self.project.clips:
                idx, _s = self.project.clip_at(self.t)
                ref, c = (-1, idx), self.project.clips[idx]
        if c is None or c.kind != "video":
            self.statusBar().showMessage("Put the playhead over a video clip to freeze a frame", 2500)
            return
        start = self.timeline.clip_start(ref)
        local = min(max(0.0, self.t - start), c.duration - 0.01)
        src = c.src_at(local)
        out = os.path.join(self._app_dir("frames"), time.strftime("freeze_%Y%m%d_%H%M%S_") + f"{int(src * 1000)}.png")
        if not E.export_frame(c, src, out):
            QMessageBox.warning(self, APP_NAME, "Could not grab that frame.")
            return
        f = E.Clip.from_media(E.probe(out))
        f.out_point = length
        for attr in ("rotation", "flip_h", "crop_l", "crop_r", "crop_t", "crop_b", "brightness", "contrast",
                     "saturation", "grayscale", "pip_x", "pip_y", "pip_scale", "opacity") + E.COLOR_FIELDS + (
                     "sharpen", "vignette", "color_on", "light_on", "detail_on", "auto_color"):
            setattr(f, attr, getattr(c, attr))
        f.auto_vals = dict(c.auto_vals)
        f.angle = E.kf_value(c, "angle", local, c.angle)
        self.timeline.sel = ref
        inside = 0.05 < local < c.duration - 0.05
        if inside:
            self.split()        # takes its own undo snapshot
        else:
            self.snapshot()
        ref = self.timeline.sel
        if ref[0] == -1:
            i = ref[1] if inside else (ref[1] + (1 if local > c.duration / 2 else 0))
            self.project.clips.insert(i, f)
            self.timeline.sel = (-1, i)
        else:
            tr = self.project.tracks[ref[0]]
            f.start = self.t
            for o in tr.clips:
                if o.start >= self.t - 1e-6:
                    o.start += length
            tr.clips.append(f); tr.clips.sort(key=lambda x: x.start)
            self.timeline.sel = (ref[0], tr.clips.index(f))
        self._refresh_all()
        self.statusBar().showMessage(f"Freeze frame added ({length:g} s) — drag its edge to change the length", 4000)

    # ---- auto reframe
    def _reframe_run(self, clips, title):
        """Find the person in each clip (with a progress dialog) and keyframe the framing. Returns how many."""
        import threading
        if not X.runtime_ready() or not X.model_ready():
            QMessageBox.warning(self, "Auto reframe", "The AI model for finding people is missing from this copy of ClipForge.")
            return 0
        job = {"i": 0, "p": 0.0, "done": False, "cancel": False, "res": {}}
        work = [c.copy() for c in clips]

        def run():
            for i, wc in enumerate(work):
                if job["cancel"]:
                    break
                job["i"] = i
                try:
                    if wc.kind == "video":
                        job["res"][i] = X.subject_path(wc, lambda f: job.__setitem__("p", f), lambda: job["cancel"])
                except X.Cancelled:
                    break
                except Exception:
                    log(f"auto reframe failed: {traceback.format_exc()}")
            job["done"] = True
        dlg = QProgressDialog(title, "Cancel", 0, 100, self)
        dlg.setWindowTitle("Auto reframe"); dlg.setMinimumDuration(0); dlg.setWindowModality(Qt.WindowModal)
        dlg.canceled.connect(lambda: job.__setitem__("cancel", True))
        threading.Thread(target=run, daemon=True).start()
        while not job["done"]:
            dlg.setLabelText(f"{title}\nClip {job['i'] + 1} of {len(work)}")
            dlg.setValue(int((job["i"] + job["p"]) / max(1, len(work)) * 100))
            QApplication.processEvents(); time.sleep(0.03)
        dlg.canceled.disconnect(); dlg.close()
        if job["cancel"]:
            return -1
        self.snapshot()
        n = 0
        for i, c in enumerate(clips):
            c.reframe = True
            pts = job["res"].get(i) or []
            c.keyframes = {k: v for k, v in (c.keyframes or {}).items() if k not in ("rx", "ry")}
            if len(pts) >= 2:
                c.keyframes["rx"] = [[round(t, 3), round(x, 4)] for t, x, _y in pts]
                c.keyframes["ry"] = [[round(t, 3), round(y, 4)] for t, _x, y in pts]
                n += 1
            elif len(pts) == 1:
                c.reframe_x, c.reframe_y = pts[0][1], pts[0][2]
                n += 1
        return n

    def auto_reframe_clip(self):
        c = self.props.clip
        if c is None or c.kind != "video" or self.props.where != "main":
            return
        self.pause()
        n = self._reframe_run([c], "Finding the person in the clip…")
        if n < 0:
            return
        self._refresh_all(); self.props.set_clip(c, "main")
        self.statusBar().showMessage("The frame now follows the person" if n else
                                     "Nobody found in this clip — it is cropped around the centre", 4000)

    def auto_reframe_all(self, shape_key):
        clips = [c for c in self.project.clips if c.kind in ("video", "image")]
        if not clips:
            self.statusBar().showMessage("Add some clips first", 2500)
            return
        self.pause()
        if self.canvas_combo.currentText() != shape_key:
            self.canvas_combo.setCurrentText(shape_key)
        n = self._reframe_run(clips, "Finding the people in your clips…")
        if n < 0:
            return
        self._refresh_all()
        self.statusBar().showMessage(f"Reframed {len(clips)} clip(s); {n} follow a person. Fine-tune any clip in its "
                                     "Motion tab → Reframe.", 6000)

    def stabilize_clip(self, level: str):
        """Off: back to the original file.  Light / Medium / Strong: play a steadied copy of the clip."""
        c = self.props.clip
        if c is None or c.kind != "video":
            return
        cur = c.stab_level if c.stab_from else "Off"
        if level == cur:
            return
        self.pause()

        def unstab():
            a = c.stab_in
            c.path, c.stab_from, c.stab_level = c.stab_from, "", ""
            c.in_point, c.out_point = c.in_point + a, c.out_point + a
            if c.ramp != "None":
                c.ramp_in, c.ramp_out = c.ramp_in + a, c.ramp_out + a
            c.stab_in = 0.0
            if os.path.exists(c.path):
                c.src_duration = E.probe(c.path).duration
            c.matte = ""
        if level == "Off":
            self.snapshot(); unstab()
            self._refresh_all(); self.props.set_clip(c, self.props.where)
            if c.bg_remove:
                self.ensure_cutout(c)
            self.statusBar().showMessage("Clip uses the original (unsteadied) video again", 2500)
            return
        work = c.copy()
        if work.stab_from:                    # change of strength: start again from the original
            a = work.stab_in
            work.path, work.in_point, work.out_point = work.stab_from, work.in_point + a, work.out_point + a
        seg = work.out_point - work.in_point
        key = hashlib.md5(f"{work.path}|{work.in_point:.3f}|{work.out_point:.3f}|{level}|v1".encode()).hexdigest()[:16]
        dest = os.path.join(self._app_dir("stabilized"), f"steady_{key}.mp4")

        def apply():
            self.snapshot()
            if c.stab_from:
                unstab()
            a = c.in_point
            c.stab_from, c.stab_in, c.stab_level = c.path, a, level
            c.path, c.in_point, c.out_point = dest, 0.0, c.out_point - a
            if c.ramp != "None":
                c.ramp_in, c.ramp_out = c.ramp_in - a, c.ramp_out - a
            c.src_duration = E.probe(dest).duration
            c.out_point = min(c.out_point, c.src_duration)
            c.matte = ""              # the picture moved: the cut-out is made again
            self._refresh_all(); self.props.set_clip(c, self.props.where)
            if c.bg_remove:
                self.ensure_cutout(c)
            self.statusBar().showMessage(f"Clip stabilized ({level.lower()})", 3000)

        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            apply()
            return
        import threading
        wd = tempfile.mkdtemp(prefix="clipforge_stab_")
        cmds = E.stabilize_commands(work, dest + ".part.mp4", level)
        job = {"p": 0.0, "done": False, "rc": 0, "cancel": False, "proc": None, "err": ""}

        def run():
            import subprocess
            for n, cmd in enumerate(cmds):
                if job["cancel"]:
                    break
                # errors go to a file: a damaged file can print one per frame, and an unread pipe would stall ffmpeg
                errf = open(os.path.join(wd, f"err{n}.txt"), "w+", encoding="utf-8", errors="replace")
                pr = subprocess.Popen(cmd, cwd=wd, stdout=subprocess.PIPE, stderr=errf, text=True,
                                      creationflags=E._NO_WINDOW)
                job["proc"] = pr
                for line in pr.stdout:
                    if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                        try:
                            t = int(line.split("=")[1]) / 1e6
                            job["p"] = (n + min(1.0, t / max(0.1, seg))) / len(cmds)
                        except ValueError:
                            pass
                pr.wait()
                errf.seek(0)
                err = errf.read()
                errf.close()
                if pr.returncode != 0:
                    job["rc"] = pr.returncode
                    job["err"] = err[-600:]
                    break
            job["done"] = True
        dlg = QProgressDialog("Stabilizing the clip… (the first pass studies the camera's movement)", "Cancel", 0, 100, self)
        dlg.setWindowTitle("Stabilize"); dlg.setMinimumDuration(0); dlg.setWindowModality(Qt.WindowModal)
        dlg.canceled.connect(lambda: (job.__setitem__("cancel", True), job["proc"] and job["proc"].kill()))
        threading.Thread(target=run, daemon=True).start()
        while not job["done"]:
            dlg.setValue(int(job["p"] * 100))
            QApplication.processEvents()
            time.sleep(0.03)
        dlg.canceled.disconnect(); dlg.close()
        shutil.rmtree(wd, ignore_errors=True)
        part = dest + ".part.mp4"
        if job["cancel"] or job["rc"] != 0 or not os.path.exists(part):
            if os.path.exists(part):
                os.remove(part)
            if not job["cancel"]:
                log(f"stabilize failed: {job['err']}")
                QMessageBox.warning(self, APP_NAME, "Could not stabilize this clip (see Help → Open error log).")
            self.props.set_clip(c, self.props.where)
            return
        os.replace(part, dest)
        apply()

    def reverse_clip(self):
        ref = self.timeline.sel
        c = self.timeline.clip_of(ref)
        if c is None or c.kind != "video":
            self.statusBar().showMessage("Select a video clip to reverse", 2500)
            return
        if c.reversed_from:          # back to the original file
            self.snapshot()
            # time x in the reversed file is time rev_out - x in the original
            a, b = c.in_point, c.out_point
            c.path, c.reversed_from = c.reversed_from, ""
            c.in_point, c.out_point = max(0.0, c.rev_out - b), c.rev_out - a
            if os.path.exists(c.path):
                c.src_duration = E.probe(c.path).duration
            self._refresh_all()
            self.statusBar().showMessage("Clip plays forwards again", 2500)
            return
        seg = c.out_point - c.in_point
        if seg > 120 and QMessageBox.question(
                self, APP_NAME, f"Reversing {seg:.0f} seconds of video can take a while. Continue?") != QMessageBox.Yes:
            return
        key = hashlib.md5(f"{c.path}|{c.in_point:.3f}|{c.out_point:.3f}".encode()).hexdigest()[:16]
        dest = os.path.join(self._app_dir("reversed"), f"rev_{key}.mp4")

        def apply():
            self.snapshot()
            c.reversed_from, c.rev_in, c.rev_out = c.path, c.in_point, c.out_point
            c.path, c.in_point, c.out_point, c.src_duration = dest, 0.0, seg, E.probe(dest).duration
            c.out_point = min(c.out_point, c.src_duration)
            self._refresh_all()
            self.statusBar().showMessage("Clip reversed", 2500)

        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            apply()
            return
        proc = QProcess(self)
        args = E.reverse_command(c, dest + ".part.mp4")
        dlg = QProgressDialog("Reversing clip…", "Cancel", 0, 0, self)
        dlg.setWindowTitle(APP_NAME); dlg.setMinimumDuration(300); dlg.setWindowModality(Qt.WindowModal)
        state = {"cancel": False}

        def done(code, _st):
            dlg.canceled.disconnect(); dlg.close()
            part = dest + ".part.mp4"
            if state["cancel"]:
                if os.path.exists(part):
                    os.remove(part)
                return
            if code == 0 and os.path.exists(part):
                os.replace(part, dest)
                apply()
            else:
                log(bytes(proc.readAllStandardError()).decode("utf-8", "replace"))
                QMessageBox.warning(self, APP_NAME, "Could not reverse this clip (see Help → Open error log).")

        def cancel():
            state["cancel"] = True
            proc.kill()

        proc.finished.connect(done)
        _on_start_fail(proc, lambda: done(-1, None))
        dlg.canceled.connect(cancel)
        proc.start(args[0], args[1:])
        self._rev_proc = proc

    # ---------------------------------------------------------------- auto-save
    def autosave_path(self):
        return os.path.join(self._app_dir(), "autosave.cfproj")

    def autosave(self):
        if not self.dirty:
            return
        P = self.project
        if not P.clips and not any(t.clips for t in P.tracks):
            return
        try:
            P.media = self.bin.ordered_paths()
            d = P.to_dict()
            d["autosave_of"] = self.project_path or ""
            tmp = self.autosave_path() + ".tmp"
            import json
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f)
            os.replace(tmp, self.autosave_path())
            self.saved_lbl.setText("✓  Auto-saved " + time.strftime("%H:%M"))
        except Exception as ex:
            log(f"autosave failed: {ex}")

    def clear_autosave(self):
        try:
            if os.path.exists(self.autosave_path()):
                os.remove(self.autosave_path())
        except Exception:
            pass

    def offer_restore(self):
        """After a crash: offer to bring back the auto-saved project."""
        p = self.autosave_path()
        if not os.path.exists(p):
            return
        try:
            import json
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            when = time.strftime("%d %b %Y %H:%M", time.localtime(os.path.getmtime(p)))
        except Exception:
            self.clear_autosave()
            return
        name = os.path.basename(d.get("autosave_of") or "") or "an unsaved project"
        r = QMessageBox.question(self, "Recover your work?",
                                 f"ClipForge didn't close normally last time.\n\n"
                                 f"Restore the auto-saved copy of {name} from {when}?",
                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if r == QMessageBox.Yes:
            self.restore_autosave(d)
        else:
            self.clear_autosave()

    def restore_autosave(self, d):
        p = E.Project.from_dict(d)
        self.project.__dict__.update(p.__dict__)
        self.project_path = d.get("autosave_of") or None
        media = [c.path for c in p.clips + [c for t in p.tracks for c in t.clips] if c.kind != "text"]
        self._import_project_media(p, media)
        self.undo_stack.clear(); self.redo_stack.clear()
        self.dirty = True
        self.t = 0
        self._refresh_all()
        self.timeline.zoom_to_fit()
        self.statusBar().showMessage("Restored your auto-saved project — save it with Ctrl+S", 6000)

    def _bg_changed(self, text):
        val = "blur" if text == "Blur" else "black"
        if val != self.project.bg_fill:
            self.snapshot()
            self.project.bg_fill = val
            self.reload_preview()
        self._sync_canvas_btn()

    # ---------------------------------------------------------------- toolbar features
    def _used_paths(self):
        out = {c.path for c in self.project.clips}
        for tr in self.project.tracks:
            out |= {c.path for c in tr.clips}
        if self.project.music_path:
            out.add(self.project.music_path)
        return out

    def _link_capture(self):
        """Remember which main clip each clip on the other tracks sits on (linkage)."""
        proj = self.project
        st = proj.starts()
        cap = []
        for tr in proj.tracks:
            if tr.locked:              # a locked track stays exactly where it is
                continue
            for c in tr.clips:
                for s0, m in zip(st, proj.clips):
                    if s0 - 1e-6 <= c.start < s0 + m.duration - 1e-6:
                        cap.append([c, m, c.start - s0, c.start])
                        break
        return cap

    def _link_apply(self):
        if not self._link_cap:
            return
        where = {id(m): s0 for s0, m in zip(self.project.starts(), self.project.clips)}
        keep, moved = [], False
        for entry in self._link_cap:
            c, m, off, last = entry
            if abs(c.start - last) > 1e-9:      # the user moved this clip itself: unlink it
                continue
            if id(m) in where:
                new = max(0.0, where[id(m)] + off)
                if abs(new - c.start) > 1e-9:
                    c.start = new; moved = True
                entry[3] = c.start
            keep.append(entry)
        self._link_cap = keep
        if moved:
            sel = self.timeline.clip_of(self.timeline.sel)
            for ti, tr in enumerate(self.project.tracks):
                tr.clips.sort(key=lambda x: x.start)
                if sel is not None and self.timeline.sel[0] == ti and sel in tr.clips:
                    self.timeline.sel = (ti, tr.clips.index(sel))

    # ---------------------------------------------------------------- background jobs
    def run_bg(self, title, fn, on_done):
        """Run fn(progress, cancel) on a worker thread with a progress dialog, then on_done(result)."""
        import threading
        st = {"f": 0.0, "msg": "Starting…", "done": False, "res": None, "err": None, "cancel": False}
        self._bg_state = st

        def progress(f, msg):
            st["f"], st["msg"] = f, msg

        def work():
            try:
                st["res"] = fn(progress, lambda: st["cancel"])
            except S.Cancelled:
                st["err"] = "cancelled"
            except S.NoSound as ex:
                st["err"], st["plain"] = str(ex), True
            except Exception as ex:
                log(f"{title} failed:\n" + traceback.format_exc())
                st["err"] = str(ex) or ex.__class__.__name__
            st["done"] = True
        prog = QProgressDialog(title + "…", "Cancel", 0, 1000, self)
        prog.setWindowTitle(title)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        prog.setMinimumWidth(420)
        prog.setValue(0)
        prog.canceled.connect(lambda: st.__setitem__("cancel", True))
        timer = QTimer(self, interval=120)

        def poll():
            prog.setValue(int(max(0.0, min(1.0, st["f"])) * 1000))
            prog.setLabelText(st["msg"])
            if not st["done"]:
                return
            timer.stop()
            prog.canceled.disconnect()
            prog.close()
            if st["err"] == "cancelled":
                self.statusBar().showMessage(f"{title} cancelled", 3000)
            elif st.get("plain"):
                QMessageBox.information(self, title, st["err"])
            elif st["err"]:
                QMessageBox.critical(self, title, f"{title} failed:\n\n{st['err']}\n\n"
                                     "If it was downloading the speech model, check your internet connection "
                                     "(it is only needed the first time).")
            else:
                on_done(st["res"])
            st["handled"] = True
        timer.timeout.connect(poll)
        timer.start()
        threading.Thread(target=work, daemon=True).start()
        return st

    # ---------------------------------------------------------------- captions
    def auto_captions(self):
        if self.project.duration <= 0:
            QMessageBox.information(self, APP_NAME, "Add a clip with speech to the timeline first.")
            return
        dlg = CaptionsDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        style, lang, model = dlg.values()
        self.settings.setValue("caption_style", style)
        self.settings.setValue("caption_emoji", "true" if dlg.emoji.isChecked() else "false")
        self.make_captions(style, lang, model)

    def make_captions(self, style, lang, model):
        self.pause()
        self._free_memory()
        proj = copy.deepcopy(self.project)

        def work(progress, cancel):
            progress(0.0, "Collecting the speech from your timeline…")
            path = S.voice_mix(proj, cancel)
            samples = S.load_audio(path)
            try:
                shutil.rmtree(os.path.dirname(path), ignore_errors=True)
            except Exception:
                pass
            return S.transcribe(samples, model, lang, progress, cancel)
        return self.run_bg("Auto captions", work, lambda r: self.place_captions(r[0], style, r[1]))

    def _free_memory(self):
        """Before heavy work (the speech model): drop picture caches so there is memory to spare."""
        import gc
        self._still_cache.clear()
        for k in ("_orig_cache", "_beat_cache"):
            self.__dict__.pop(k, None)
        gc.collect()

    def place_captions(self, words, style, lang="", emoji=None):
        col, size, ypos, outline, box, anim, per, upper = S.CAPTION_STYLES.get(
            style, next(iter(S.CAPTION_STYLES.values())))
        W, H = self.project.width, self.project.height
        px = max(16, int(min(W, H) * size))
        max_chars = max(10, int(W * 0.88 / (px * 0.56)))
        caps = S.make_captions(words, max_chars=max_chars, per_caption=per, upper=upper, with_words=True)
        if not caps:
            QMessageBox.information(self, "Auto captions", "No speech was found in the timeline's audio.")
            return
        if emoji is None:
            emoji = self.settings.value("caption_emoji", "false") == "true"
        self.snapshot()
        tracks = self.project.tracks
        ti = next((i for i, t in enumerate(tracks) if t.kind == "video" and self._is_cap_track(t)), None)
        if ti is None:
            ti = self.add_track("video", snapshot=False, role="caption")
            tracks[ti].name = "Captions"
        else:
            tracks[ti].clips.clear()
        for a, b, text, wt in caps:
            c = E.Clip.text_clip(text, max(0.2, b - a))
            c.start = a
            c.word_times = wt
            self._style_caption(c, style)
            tracks[ti].clips.append(c)
        self._caption_emoji(emoji)
        self.dirty = True
        self._refresh_all()
        self.statusBar().showMessage(
            f"Added {len(caps)} captions" + (f" ({lang})" if lang else "") +
            " on the “Captions” track — click one to fix a word, or Text → Restyle all captions", 6000)

    def _style_caption(self, c, style):
        """Give caption c a caption look (colours, size, position, animation, word effect, emphasis)."""
        col, size, ypos, outline, box, anim, _per, upper = S.CAPTION_STYLES.get(
            style, next(iter(S.CAPTION_STYLES.values())))
        fx, hl, loop, out, emph = S.CAPTION_EXTRAS.get(style, ("", "#ffd84a", "none", "auto", False))
        W, H = self.project.width, self.project.height
        c.text_color, c.text_size, c.pip_y = col, max(16, int(min(W, H) * size)), ypos
        c.outline, c.text_box, c.text_anim = outline, box, anim
        c.shadow, c.bold = not box, True
        c.cap_fx, c.hl_color, c.text_loop, c.text_out = fx, hl, loop, out
        if upper and c.text != c.text.upper():
            c.text = c.text.upper()
        self._caption_emph(c, emph)

    @staticmethod
    def _caption_emph(c, on):
        i = S.emphasis_index(c.text) if on else None
        c.emph = [i] if i is not None else []

    @staticmethod
    def _is_cap_track(t):
        return t.kind == "video" and (t.role == "caption" or (t.name or "").startswith("Captions"))

    def _caption_tracks(self):
        """The caption tracks — or, when there are none, the text tracks (captions typed in by hand)."""
        tr = [t for t in self.project.tracks if self._is_cap_track(t)]
        return tr or [t for t in self.project.tracks if t.kind == "video" and t.role == "text"]

    def _caption_clips(self):
        caps = [c for t in self._caption_tracks() for c in t.clips if c.kind == "text"]
        return sorted(caps, key=lambda c: c.start)

    # ---- emoji next to captions
    def _emoji_png(self, ch: str) -> str:
        """A picture of one emoji (rendered once with the system's colour emoji font)."""
        d = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "ClipForge", "emoji")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "_".join(f"{ord(x):x}" for x in ch) + ".png")
        if not os.path.exists(p):
            from PySide6.QtGui import QImage
            im = QImage(256, 256, QImage.Format_ARGB32_Premultiplied); im.fill(Qt.transparent)
            qp = QPainter(im)
            qp.setRenderHint(QPainter.Antialiasing); qp.setRenderHint(QPainter.TextAntialiasing)
            f = QFont(); f.setFamilies(["Segoe UI Emoji", "Apple Color Emoji", "Noto Color Emoji", "Segoe UI Symbol"])
            f.setPixelSize(200); qp.setFont(f)
            qp.drawText(QRectF(0, 0, 256, 256), Qt.AlignCenter, ch)
            qp.end()
            im.save(p)
        return p

    def _caption_emoji(self, on: bool):
        """Put (or take away) an emoji above every caption that has a keyword, on an "Emoji" track."""
        tracks = self.project.tracks
        ti = next((i for i, t in enumerate(tracks) if t.kind == "video" and t.name == "Emoji"), None)
        if ti is not None:
            tracks[ti].clips.clear()
        if not on:
            if ti is not None:
                del tracks[ti]
            return 0
        made = []
        W, H = self.project.width, self.project.height
        for c in self._caption_clips():
            ch = S.emoji_for(c.text)
            if not ch:
                continue
            path = self._emoji_png(ch)
            sc = min(0.4, 1.5 * c.text_size / max(1, min(W, H)))
            e = E.Clip(path=path, kind="image", src_duration=3600.0, has_audio=False, in_point=0.0,
                       out_point=c.duration, src_w=256, src_h=256)
            e.start, e.pip_scale, e.pip_x = c.start, sc, c.pip_x
            e.pip_y = max(0.05, c.pip_y - (1.35 * c.text_size) / H)
            e.keyframes = {"scale": [[0.0, round(sc * 0.3, 4)], [0.18, round(sc * 1.15, 4)], [0.3, round(sc, 4)]]}
            made.append(e)
        if made:
            if ti is None:
                ti = self.add_track("video", snapshot=False)
                tracks[ti].name = "Emoji"
            tracks[ti].clips = sorted(made, key=lambda x: x.start)
        elif ti is not None:
            del tracks[ti]
        return len(made)

    # ---- edit all captions at once
    def caption_editor(self):
        if getattr(self, "capedit_win", None) is None:
            self.capedit_win = CaptionEditorDialog(self)
        self.capedit_win.refresh()
        self.capedit_win.show(); self.capedit_win.raise_()
        return self.capedit_win

    def _captions_changed(self):
        caps = self._caption_clips()
        for tr in self._caption_tracks():
            tr.clips.sort(key=lambda c: c.start)
        if any(t.name == "Emoji" for t in self.project.tracks):
            self._caption_emoji(True)          # the emoji follow the new words and times
        self.dirty = True
        self._refresh_all()
        if getattr(self, "capedit_win", None) is not None and self.capedit_win.isVisible():
            self.capedit_win.refresh()
        return caps

    @staticmethod
    def _set_caption_text(c, text):
        text = " ".join(ln.strip() for ln in text.split("\n") if ln.strip()) if "\n" in text else text.strip()
        if len(text.split()) != len(c.text.split()):
            # different number of words: spread the old timing over the new words
            old = c.word_times or []
            n = len(text.split())
            if old and n:
                a0, b0 = old[0][0], old[-1][1]
                c.word_times = [[round(a0 + (b0 - a0) * i / n, 3), round(a0 + (b0 - a0) * (i + 1) / n, 3)]
                                for i in range(n)]
            c.emph = [i for i in c.emph if i < n]
        c.text = text

    def caption_live_text(self, row, text):
        """Typing in the caption editor's live box: the caption on the video changes with every key.
        One undo step per caption you type in (not one per key)."""
        caps = self._caption_clips()
        if not (0 <= row < len(caps)) or not text.strip() or caps[row].text == text.strip():
            return False
        c = caps[row]
        now = time.monotonic()
        if getattr(self, "_live_cap", None) != (row, len(caps)) or now - getattr(self, "_live_cap_t", 0.0) > 4.0:
            self.snapshot()
            c = self._caption_clips()[row]
        self._live_cap, self._live_cap_t = (row, len(caps)), now
        self._set_caption_text(c, text)
        self.dirty = True
        if not (c.start <= self.t < c.start + c.duration):
            self.seek(c.start + min(0.05, c.duration / 2))      # show the caption being typed
        tl = self.timeline
        if tl.clip_of(tl.sel) is c:
            self._show_props()
        tl.update()
        self.reload_preview()
        return True

    def caption_live_times(self, row, start, end):
        """Start / end changed in the caption editor: the caption moves on the video right away."""
        caps = self._caption_clips()
        if not (0 <= row < len(caps)):
            return False
        c = caps[row]
        start, dur = max(0.0, start), max(0.1, end - max(0.0, start))
        if abs(c.start - start) < 1e-4 and abs(c.duration - dur) < 1e-4:
            return False
        now = time.monotonic()
        if getattr(self, "_live_cap", None) != ("t", row) or now - getattr(self, "_live_cap_t", 0.0) > 4.0:
            self.snapshot()
            c = self._caption_clips()[row]
        self._live_cap, self._live_cap_t = ("t", row), now
        old = max(0.01, c.duration)
        if c.word_times:
            f = dur / old
            c.word_times = [[round(a * f, 3), round(b * f, 3)] for a, b in c.word_times]
        c.start = start
        c.out_point = c.in_point + dur * (1.0 if c.still else max(c.speed, 0.01))
        self.dirty = True
        self.seek(c.start + min(0.05, dur / 2))
        self.timeline.update()
        self.reload_preview()
        return True

    def caption_live_done(self):
        """The live box lost focus / another caption was picked: emoji and the rest catch up."""
        if getattr(self, "_live_cap", None) is not None:
            self._live_cap = None
            if any(t.name == "Emoji" for t in self.project.tracks):
                self._caption_emoji(True)
                self.reload_preview()

    def caption_set_text(self, row, text):
        caps = self._caption_clips()
        if not (0 <= row < len(caps)) or caps[row].text == text.strip():
            return
        self.snapshot()
        if not text.strip():
            self._remove_captions([caps[row]])
        else:
            self._set_caption_text(caps[row], text)
        self._captions_changed()

    def captions_replace(self, find, repl, match_case=False, whole=False):
        import re as _re
        if not find:
            return 0
        pat = _re.compile((r"\b%s\b" if whole else "%s") % _re.escape(find), 0 if match_case else _re.IGNORECASE)
        caps = self._caption_clips()
        def sub(m):          # keep the caption's case: MONEY -> CASH, Money -> Cash
            w = m.group(0)
            if match_case or not repl:
                return repl
            if w.isupper() and len(w) > 1:
                return repl.upper()
            if w[:1].isupper():
                return repl[:1].upper() + repl[1:]
            return repl
        hits = [(c, pat.subn(sub, c.text)) for c in caps]
        n = sum(k for _c, (_t, k) in hits)
        if not n:
            self.statusBar().showMessage(f"“{find}” isn't in any caption", 3000)
            return 0
        self.snapshot()
        gone = []
        for c, (t, k) in hits:
            if k:
                if t.strip():
                    self._set_caption_text(c, t)
                else:
                    gone.append(c)
        self._remove_captions(gone)
        self._captions_changed()
        self.statusBar().showMessage(f"Replaced {n} time(s) in the captions", 3000)
        return n

    def captions_case(self, how):
        caps = self._caption_clips()
        if not caps:
            return
        self.snapshot()
        for c in caps:
            t = c.text
            c.text = t.upper() if how == "upper" else t.lower() if how == "lower" else (t[:1].upper() + t[1:].lower())
        self._captions_changed()

    def captions_shift(self, sec):
        caps = self._caption_clips()
        if not caps:
            return
        self.snapshot()
        for c in caps:
            c.start = max(0.0, c.start + sec)
        self._captions_changed()
        self.statusBar().showMessage(f"Captions moved {'later' if sec > 0 else 'earlier'} by {abs(sec):.2f} s", 3000)

    def _remove_captions(self, gone):
        for tr in self._caption_tracks():
            tr.clips = [c for c in tr.clips if all(c is not g for g in gone)]

    def captions_delete(self, rows):
        caps = self._caption_clips()
        gone = [caps[r] for r in rows if 0 <= r < len(caps)]
        if not gone:
            return
        self.snapshot()
        self._remove_captions(gone)
        self.timeline.sel = None
        self._captions_changed()

    def captions_merge(self, row):
        caps = self._caption_clips()
        if not (0 <= row < len(caps) - 1):
            return
        a, b = caps[row], caps[row + 1]
        self.snapshot()
        off = b.start - a.start
        wa = a.word_times if len(a.word_times) == len(a.text.split()) else []
        wb = b.word_times if len(b.word_times) == len(b.text.split()) else []
        a.word_times = (wa + [[round(x + off, 3), round(y + off, 3)] for x, y in wb]) if wa and wb else []
        na = len(a.text.split())
        a.emph = a.emph + [i + na for i in b.emph]
        a.text = (a.text + " " + b.text).strip()
        a.out_point = a.in_point + max(a.duration, b.start + b.duration - a.start)
        self._remove_captions([b])
        self._captions_changed()

    def captions_split(self, row):
        caps = self._caption_clips()
        if not (0 <= row < len(caps)):
            return
        c = caps[row]
        words = c.text.split()
        if len(words) < 2:
            self.statusBar().showMessage("A one-word caption can't be split", 2500)
            return
        self.snapshot()
        k = len(words) // 2
        wt = c.word_times if len(c.word_times) == len(words) else []
        cut = wt[k][0] if wt else c.duration * k / len(words)
        cut = min(max(0.1, cut), c.duration - 0.1)
        b = c.copy()
        b.start = c.start + cut
        b.out_point = b.in_point + (c.duration - cut)
        b.text = " ".join(words[k:])
        b.word_times = [[round(x - cut, 3), round(y - cut, 3)] for x, y in wt[k:]] if wt else []
        b.emph = [i - k for i in c.emph if i >= k]
        b.keyframes = {}
        c.text = " ".join(words[:k])
        c.word_times = wt[:k] if wt else []
        c.emph = [i for i in c.emph if i < k]
        c.out_point = c.in_point + cut
        for tr in self.project.tracks:
            if tr.kind == "video" and any(x is c for x in tr.clips):
                tr.clips.append(b)
        self._captions_changed()

    def restyle_captions(self):
        caps = self._caption_clips()
        if not caps:
            QMessageBox.information(self, APP_NAME, "There are no captions yet — use Auto captions (CC) first.")
            return None
        dlg = CaptionRestyleDialog(self, len(caps))
        if dlg.exec() != QDialog.Accepted:
            return None
        return self.apply_caption_restyle(dlg.values())

    def apply_caption_restyle(self, v):
        caps = self._caption_clips()
        if not caps:
            return 0
        self.snapshot()
        if v.get("look"):
            self.settings.setValue("caption_style", v["look"])
        for c in caps:
            if v.get("look"):
                self._style_caption(c, v["look"])
            if v.get("font"):
                c.font = v["font"]
            if v.get("size") and abs(v["size"] - 1.0) > 1e-3:
                c.text_size = max(8, int(round(c.text_size * v["size"])))
            if v.get("y") is not None:
                c.pip_y = v["y"]
            if v.get("color"):
                c.text_color = v["color"]
            if v.get("hl"):
                c.hl_color = v["hl"]
            for key, field_ in (("anim", "text_anim"), ("out", "text_out"), ("loop", "text_loop"), ("fx", "cap_fx")):
                if v.get(key) is not None:
                    setattr(c, field_, v[key])
            if v.get("emph") is not None:
                self._caption_emph(c, v["emph"])
        if v.get("emoji") is not None:
            self._caption_emoji(v["emoji"])
        elif any(t.name == "Emoji" for t in self.project.tracks):
            self._caption_emoji(True)          # keep the emoji with their (moved / resized) captions
        self.dirty = True
        self._refresh_all()
        self.statusBar().showMessage(f"{len(caps)} caption(s) restyled — Ctrl+Z undoes it", 4000)
        return len(caps)

    def caption_list(self):
        """[(start, end, text)] from the Captions track (or every text clip)."""
        tr = [t for t in self.project.tracks if self._is_cap_track(t)] or \
             [t for t in self.project.tracks if t.kind == "video"]
        caps = [(c.start, c.start + c.duration, c.text) for t in tr for c in t.clips if c.kind == "text" and c.text.strip()]
        return sorted(caps)

    def export_srt(self):
        caps = self.caption_list()
        if not caps:
            QMessageBox.information(self, APP_NAME, "There are no captions yet — use Auto captions (CC) first.")
            return
        base = self._default_name()
        default = os.path.join(self.settings.value("export_dir", os.path.expanduser("~/Videos")), base + ".srt")
        out, _ = QFileDialog.getSaveFileName(self, "Save subtitles", default, "SubRip subtitles (*.srt)")
        if not out:
            return
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(S.to_srt(caps))
        self.statusBar().showMessage(f"Saved {len(caps)} subtitles to {out}", 4000)

    # ---------------------------------------------------------------- silences & fillers
    def _silence_targets(self):
        refs = [r for r in self.timeline.selection() if r is not None]
        if not refs:
            refs = [(-1, i) for i in range(len(self.project.clips))]
        out = []
        for r in refs:
            c = self.timeline.clip_of(r)
            if c is not None and not c.still and c.has_audio and c.kind in ("video", "audio"):
                out.append((r, c))
        return out

    def edit_by_text(self):
        if self.project.duration <= 0:
            QMessageBox.information(self, APP_NAME, "Add a clip with speech to the timeline first.")
            return
        dlg = getattr(self, "_text_dlg", None)
        if dlg is None:
            dlg = self._text_dlg = TextEditDialog(self)
            tr = getattr(self, "_transcript", None)
            if tr:
                dlg.set_words(*tr)
        dlg.show(); dlg.raise_(); dlg.activateWindow()
        dlg._update_info()
        if not dlg.words:
            dlg.transcribe()

    def remove_silences(self):
        items = self._silence_targets()
        if not items:
            QMessageBox.information(self, APP_NAME, "Select a video or audio clip with sound first.")
            return
        dlg = SilenceDialog(self, len(items))
        if dlg.exec() != QDialog.Accepted:
            return
        self.cut_silences(items, *dlg.values())

    def cut_silences(self, items, noise_db, min_len, pad, fillers):
        self.pause()
        jobs = [(r, c.path, c.in_point, c.out_point, c.speed, c.name) for r, c in items]

        def work(progress, cancel):
            res = []
            n = len(jobs)
            for k, (r, path, a, b, sp, name) in enumerate(jobs):
                if cancel():
                    raise S.Cancelled()
                progress(k / n, f"Finding pauses in {name}…")
                cuts = S.detect_silence(path, a, b, noise_db, min_len)
                nf = 0
                if fillers:
                    samples = S.load_audio(path, a, b - a)
                    try:
                        words, _l = S.transcribe(
                            samples, "base", None,
                            lambda f, m, k=k: progress((k + 0.1 + 0.9 * f) / n, f"Listening for um / uh… ({name})"),
                            cancel, fillers=True)
                    except S.NoSound:
                        words = []
                    fs = [(a + x, a + y) for x, y in S.filler_spans(words)]
                    nf = len(fs)
                    cuts += fs
                res.append((r, S.keep_ranges(a, b, cuts, pad), len(cuts), nf))
            return res
        return self.run_bg("Remove silences", work, self.apply_silence_cuts)

    def apply_silence_cuts(self, results):
        proj = self.project
        self.snapshot()
        removed_total, cuts_total, fill_total = 0.0, 0, 0
        # back to front so earlier indices stay valid
        for ref, keep, ncuts, nfill in sorted(results, key=lambda x: (x[0][0], x[0][1]), reverse=True):
            c = self.timeline.clip_of(ref)
            if c is None or not keep:
                continue
            if len(keep) == 1 and abs(keep[0][0] - c.in_point) < 1e-3 and abs(keep[0][1] - c.out_point) < 1e-3:
                continue
            sp = max(0.01, c.speed)
            old_dur = c.duration
            pieces = []
            for j, (a, b) in enumerate(keep):
                pc = c.copy()
                pc.in_point, pc.out_point = a, b
                E.shift_keyframes(pc, -(a - c.in_point) / sp)
                if j > 0:
                    pc.fade_in = 0.0; pc.gap_before = 0.0
                if j < len(keep) - 1:
                    pc.fade_out = 0.0; pc.transition = "none"
                pieces.append(pc)
            removed = old_dur - sum(pc.duration for pc in pieces)

            def remap(local):
                """old local time in the clip -> new local time after the cuts"""
                s = c.in_point + local * sp
                acc = 0.0
                for a, b in keep:
                    if s < a:
                        return acc
                    if s <= b:
                        return acc + (s - a) / sp
                    acc += (b - a) / sp
                return acc
            if ref[0] == -1:
                s0 = proj.start_of(ref[1])
                proj.clips[ref[1]:ref[1] + 1] = pieces
                # keep the other tracks in sync with the shortened main track
                for tr in proj.tracks:
                    for oc in tr.clips:
                        if oc.start >= s0 + old_dur - 1e-6:
                            oc.start = max(0.0, oc.start - removed)
                        elif oc.start > s0:
                            oc.start = s0 + remap(oc.start - s0)
                proj.markers = [m - removed if m >= s0 + old_dur else (s0 + remap(m - s0) if m > s0 else m)
                                for m in proj.markers]
            else:
                lst = proj.tracks[ref[0]].clips
                t = c.start
                for pc in pieces:
                    pc.start = t; t += pc.duration
                end_old = c.start + old_dur
                lst[ref[1]:ref[1] + 1] = pieces
                for oc in lst:
                    if all(oc is not pc for pc in pieces) and oc.start >= end_old - 1e-6:
                        oc.start -= removed
            removed_total += removed
            cuts_total += len(keep) - 1 + (1 if keep[0][0] > c.in_point + 1e-3 else 0)
            fill_total += nfill
        self.timeline.sel = None
        self.dirty = True
        self._refresh_all()
        if removed_total < 0.05:
            self.statusBar().showMessage("No pauses long enough to cut were found — try a lower “Pause longer than”", 6000)
        else:
            self.statusBar().showMessage(
                f"Removed {removed_total:.1f} s: {cuts_total} cut(s)"
                + (f", including {fill_total} filler word(s)" if fill_total else "") + ". Ctrl+Z to undo.", 8000)
        self._last_silence = (removed_total, cuts_total, fill_total)

    # ---------------------------------------------------------------- audio clean-up preview
    def listen_clean(self):
        c = self.props.clip
        if c is None or c.still or not c.has_audio:
            return
        self.pause()
        local = max(0.0, self.t - self.clip_start(self.timeline.sel))
        if local >= c.duration - 0.2:
            local = 0.0
        src_t = c.src_at(local)
        out = os.path.join(tempfile.gettempdir(), f"clipforge_listen_{os.getpid()}.wav")
        args = E.listen_command(c, src_t, out, min(8.0, max(0.5, c.out_point - src_t)))
        proc = QProcess(self)
        self.statusBar().showMessage("Preparing the cleaned-up audio…")

        def done(code, _s):
            if code != 0 or not os.path.isfile(out):
                self.statusBar().showMessage("Could not render the audio preview", 4000)
                return
            if not hasattr(self, "_listen_player"):
                self._listen_player = QMediaPlayer(self)
                self._listen_out = QAudioOutput(self)
                self._listen_player.setAudioOutput(self._listen_out)
            self._listen_player.stop()
            self._listen_player.setSource(QUrl())
            self._listen_player.setSource(QUrl.fromLocalFile(out))
            self._listen_out.setVolume(1.0)
            self._listen_player.play()
            self.statusBar().showMessage("Playing 8 seconds of the cleaned-up audio", 4000)
            self._listen_done = True
        proc.finished.connect(done)
        _on_start_fail(proc, lambda: done(-1, None))
        proc.start(args[0], args[1:])

    def set_tool(self, tool):
        self.timeline.tool = tool
        if tool in self.tool_actions:
            self.tool_actions[tool].setChecked(True)
        self.tool_chip.setVisible(False)
        self.timeline.update()
        self.statusBar().showMessage({"blade": "Split tool: click any clip to cut it there (V = back to select)",
                                      "hand": "Hand tool: drag to move around the timeline (V = back to select)",
                                      "zoom": "Zoom tool: click to zoom in, Alt-click to zoom out (V = back to select)",
                                      }.get(tool, "Select tool"), 3000)

    def on_blade(self, tr, idx, t):
        self.pause()
        self.timeline.sel = (tr, idx)
        self.seek(t)
        self.split()

    def toggle_marker(self):
        tol = 1.0 / max(1, self.project.fps)
        self.snapshot()
        near = [m for m in self.project.markers if abs(m - self.t) <= tol]
        if near:
            self.project.markers.remove(near[0])
            self.statusBar().showMessage("Marker removed", 1500)
        else:
            self.project.markers.append(round(self.t, 3))
            self.project.markers.sort()
            self.statusBar().showMessage("Marker added — click it on the ruler to jump back, right-click to delete", 3000)
        self.timeline.update()

    def _target_clip(self):
        """The selected clip, or the main clip under the playhead (which then gets selected)."""
        c = self.timeline.clip_of(self.timeline.sel)
        if c is None and self.project.clips:
            idx, _s = self.project.clip_at(self.t)
            if idx >= 0:
                self.timeline.sel = (-1, idx)
                self._show_props()
                c = self.project.clips[idx]
        return c

    def mirror_clip(self):
        c = self._target_clip()
        if c is None or c.kind == "audio":
            self.statusBar().showMessage("Select a video or photo clip to mirror", 2500)
            return
        self.snapshot()
        c.flip_h = not c.flip_h
        self._refresh_all()

    def _frame_for_crop(self, c: E.Clip) -> QPixmap:
        if c.kind == "image":
            pm = QPixmap(c.path)
        else:
            src = c.in_point
            ref = self.timeline.sel
            if ref is not None:
                local = self.t - self.timeline.clip_start(ref)
                if 0 <= local <= c.duration:
                    src = c.src_at(local)
            out = os.path.join(tempfile.gettempdir(), "clipforge_cropframe.png")
            pm = QPixmap(out) if E.export_frame(c, src, out) else QPixmap()
        if pm.isNull():
            pm = QPixmap(max(16, c.src_w or 1280), max(9, c.src_h or 720)); pm.fill(QColor(40, 40, 40))
        tf = QTransform().rotate(c.rotation % 360)
        if c.flip_h:
            tf = tf * QTransform().scale(-1, 1)
        return pm.transformed(tf, Qt.SmoothTransformation)

    def crop_clip(self):
        c = self._target_clip()
        if c is None or c.kind == "audio":
            self.statusBar().showMessage("Select a video or photo clip to crop", 2500)
            return
        dlg = CropDialog(c, self._frame_for_crop(c), self)
        if dlg.exec() == QDialog.Accepted:
            l, r, t, b = dlg.values()
            self.snapshot()
            c.crop_l, c.crop_r, c.crop_t, c.crop_b = (round(max(0.0, v), 4) for v in (l, r, t, b))
            self._refresh_all()
            self.statusBar().showMessage("Cropped" if c.cropped else "Crop removed", 2000)

    def record_voice(self):
        self.pause()
        dlg = RecordDialog(self)
        dlg.recorded.connect(self.place_recording)
        dlg.exec()

    def text_to_speech(self):
        self.pause()
        dlg = TTSDialog(self)
        if dlg.exec() != QDialog.Accepted or not dlg.made:
            return
        t = self.t
        self.place_recording(dlg.made, t)
        if dlg.caption.isChecked():
            info = E.probe(dlg.made)
            c = E.Clip.text_clip(dlg.text.toPlainText().strip(), max(0.5, info.duration))
            c.start, c.text_size, c.pip_y, c.outline = t, 54, 0.86, 3
            self._place_overlay(c, "Captions")
            self._refresh_all()
        self.statusBar().showMessage("Voice added on an audio track — drag it to move it", 4000)

    def _find_beats(self, prefer_selected=True):
        """Beats of the music as timeline times: (bpm, [times], what) or None (with a message shown)."""
        c = self.timeline.clip_of(self.timeline.sel) if (prefer_selected and self.timeline.sel) else None
        if c is not None and c.kind in ("audio", "video") and c.has_audio and self.timeline.sel[0] >= 0:
            path, a, b = c.path, c.in_point, c.out_point
            cs, cd, ramp, sp = c.start, c.duration, c.ramp, c.speed
            to_tl = lambda bt: cs + (cd * (bt / max(0.01, b - a)) if ramp != "None" else bt / max(0.01, sp))
            what = c.name
        elif self.project.music_path:
            p = self.project
            moff = getattr(p, "music_offset", 0.0) or 0.0
            path, a = p.music_path, moff
            b = moff + max(30.0, (p.duration or 0.0) + 10.0)      # room for clips that get longer
            to_tl = lambda bt: bt
            what = "the background music"
        else:
            self.statusBar().showMessage("Add background music, or select a music clip on an audio track, first", 4000)
            return None
        key = (path, round(a, 3), round(b, 3))
        cache = getattr(self, "_beat_cache", {})
        if key not in cache:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            self.statusBar().showMessage(f"Listening for the beat in {what}…"); QApplication.processEvents()
            try:
                cache[key] = E.detect_beats(path, a, b - a)
            except Exception as ex:
                log(f"beat detection failed: {ex}"); cache[key] = (0.0, [])
            finally:
                QApplication.restoreOverrideCursor()
            self._beat_cache = cache
        bpm, beats = cache[key]
        if not beats:
            self.statusBar().showMessage("Could not find a steady beat in this music", 4000)
            return None
        end = max(self.project.duration, 1.0)
        tl = sorted({round(to_tl(bt), 3) for bt in beats if 0 <= to_tl(bt) <= end + 30})
        return bpm, tl, what

    def mark_beats(self):
        """Put a marker on every beat of the music, so cuts snap to the rhythm."""
        r = self._find_beats()
        if r is None:
            return
        bpm, new, _what = r
        self.snapshot()
        keep = [m for m in self.project.markers if all(abs(m - n) > 0.05 for n in new)]
        self.project.markers = sorted(keep + new)
        self.timeline.update()
        self.statusBar().showMessage(f"{len(new)} beat markers added ({bpm:.0f} BPM) — cuts and clips now snap to "
                                     "the beat. Right-click a marker on the ruler to delete it.", 6000)

    def beat_sync_menu(self):
        from PySide6.QtGui import QCursor
        m = QMenu(self)
        m.addAction("Mark the beats on the timeline", self.mark_beats)
        m.addSeparator()
        m.addAction("Cut to the beat (every beat)", lambda: self.beat_sync("fit", 1))
        m.addAction("Cut every 2 beats", lambda: self.beat_sync("fit", 2))
        m.addAction("Cut every 4 beats (one bar)", lambda: self.beat_sync("fit", 4))
        m.addAction("Snap cuts to the nearest beat", lambda: self.beat_sync("snap"))
        m.addSeparator()
        m.addAction("Pulse on the beat (selected clips)", lambda: self.beat_sync("pulse"))
        m.addSeparator()
        cm = m.addMenu("Captions on the beat")
        cm.addAction("Captions pop on the beat", lambda: self.captions_to_beat("pulse"))
        cm.addAction("Start each caption on a beat", lambda: self.captions_to_beat("snap"))
        cm.addAction("Words light up on the beat", lambda: self.captions_to_beat("words"))
        cm.addSeparator()
        cm.addAction("All three", lambda: self.captions_to_beat("all"))
        cm.setEnabled(bool(self._caption_clips()))
        if not cm.isEnabled():
            cm.setTitle("Captions on the beat (make captions first)")
        m.addSeparator()
        cl = m.addAction("Clear all markers", self.clear_markers)
        cl.setEnabled(bool(self.project.markers))
        m.exec(QCursor.pos())

    SNAP_TOL = 0.3        # a caption moves to a beat only if one is this close (seconds), so it stays with the voice
    WORD_TOL = 0.18

    def captions_to_beat(self, mode):
        """Make the captions follow the music: pop on every beat, start on the nearest beat, and/or light up
        each word on the nearest beat — only moving things a little, so they still match the speech."""
        caps = self._caption_clips()
        if not caps:
            self.statusBar().showMessage("Make captions first (Text → Auto captions)", 3500)
            return 0
        r = self._find_beats(prefer_selected=False)
        if r is None:
            return 0
        bpm, beats, _what = r
        import bisect

        def near(t, tol):
            i = bisect.bisect_left(beats, t)
            best = min((beats[j] for j in (i - 1, i) if 0 <= j < len(beats)), key=lambda b: abs(b - t), default=None)
            return best if best is not None and abs(best - t) <= tol else None
        self.snapshot()
        moved = words = pulses = 0
        if mode in ("snap", "all"):
            prev_start = -1.0
            for c in caps:
                b = near(c.start, self.SNAP_TOL)
                if b is not None and b >= max(0.0, prev_start + 0.3) and abs(b - c.start) > 1e-3:
                    d = b - c.start
                    end = c.start + c.duration
                    if c.word_times:          # the words stay where they are spoken
                        c.word_times = [[round(max(0.0, x - d), 3), round(max(0.05, y - d), 3)] for x, y in c.word_times]
                        c.word_times[0][0] = 0.0
                    c.start = round(b, 3)
                    dur = max(0.3, end - c.start)
                    c.out_point = c.in_point + dur * (1.0 if c.still else max(c.speed, 0.01))
                    moved += 1
                prev_start = c.start
            for a_, b_ in zip(caps, caps[1:]):      # no overlaps after moving
                if a_.start + a_.duration > b_.start:
                    dur = max(0.2, b_.start - a_.start)
                    a_.out_point = a_.in_point + dur * (1.0 if a_.still else max(a_.speed, 0.01))
        if mode in ("words", "all"):
            for c in caps:
                if not c.word_times:
                    continue
                for k, (x, y) in enumerate(c.word_times):
                    b = near(c.start + x, self.WORD_TOL)
                    if b is not None and k > 0:
                        nx = round(b - c.start, 3)
                        lo = c.word_times[k - 1][0] + 0.05
                        if nx > lo and nx < c.duration:
                            c.word_times[k - 1][1] = min(c.word_times[k - 1][1], nx)
                            c.word_times[k] = [nx, round(max(nx + 0.05, y), 3)]
                            words += 1
        if mode in ("pulse", "all"):
            for c in caps:
                pulses += A.beat_pulse(c, [b - c.start for b in beats], A.where_of(c, False), amount=0.12)
        if any(t.name == "Emoji" for t in self.project.tracks):
            self._caption_emoji(True)
        self.dirty = True
        self._refresh_all()
        if mode in ("pulse", "all"):
            self.after_curve_edit(final=True)
        bits = []
        if mode in ("snap", "all"):
            bits.append(f"{moved} caption(s) moved onto a beat")
        if mode in ("words", "all"):
            bits.append(f"{words} word(s) light up on a beat")
        if mode in ("pulse", "all"):
            bits.append(f"{pulses} beat pops")
        self.statusBar().showMessage(", ".join(bits) + f" ({bpm:.0f} BPM). Ctrl+Z undoes it.", 6000)
        return moved + words + pulses

    def beat_sync(self, mode, every=1):
        """Fit the main-track cuts to the music's beat, or pulse the selected clips on it."""
        if mode == "pulse":
            ts = self._anim_targets()
            if not ts:
                self.statusBar().showMessage("Select the clips that should pulse on the beat", 3000)
                return
        elif not self.project.clips:
            self.statusBar().showMessage("Put some clips on the main track first", 3000)
            return
        r = self._find_beats(prefer_selected=(mode != "pulse"))
        if r is None:
            return
        bpm, beats, what = r
        self.snapshot()
        if mode == "pulse":
            n = 0
            for ref, c, on_main in ts:
                st = self.project.starts()[ref[1]] if on_main else c.start
                n += A.beat_pulse(c, [b - st for b in beats], A.where_of(c, on_main))
            self.after_curve_edit(final=True)
            self.statusBar().showMessage(f"{n} beat pulses added ({bpm:.0f} BPM)", 3500)
            return
        n = A.beat_fit(self.project, beats, every, mode)
        self._refresh_all()
        how = ("on the nearest beat" if mode == "snap" else
               "on every beat" if every == 1 else f"every {every} beats")
        self.statusBar().showMessage(f"{n} cut(s) moved {how} of {what} ({bpm:.0f} BPM). Ctrl+Z undoes it."
                                     if n else "The cuts are already on the beat (or the clips are too short)", 5000)

    def clear_markers(self):
        if self.project.markers:
            self.snapshot()
            self.project.markers = []
            self.timeline.update()
            self.statusBar().showMessage("All markers removed", 2500)

    # ---- copy / paste effects
    def copy_effects(self):
        c = self.timeline.clip_of(self.timeline.sel) if self.timeline.sel else None
        if c is None or c.kind == "text":
            self.statusBar().showMessage("Select a clip to copy its effects", 2500)
            return
        self._fx_clip = {f: copy.deepcopy(getattr(c, f)) for f in EFFECT_FIELDS}
        self._fx_clip["_mask_keys"] = {p: copy.deepcopy(c.keyframes[p]) for p in ("mask_x", "mask_y")
                                       if c.keyframes and c.keyframes.get(p)}
        self.statusBar().showMessage("Effects copied — select other clips and press Ctrl+Alt+V to paste them", 3500)

    def paste_effects(self):
        if not self._fx_clip:
            self.statusBar().showMessage("Copy a clip's effects first (Ctrl+Alt+C)", 2500)
            return
        targets = [self.timeline.clip_of(r) for r in self.timeline.selection()]
        targets = [c for c in targets if c is not None and c.kind != "text"]
        if not targets:
            self.statusBar().showMessage("Select the clips to paste the effects onto", 2500)
            return
        self.snapshot()
        for c in targets:
            for f in EFFECT_FIELDS:
                if f in ("bg_remove", "bg_color") and c.kind not in ("video", "image"):
                    continue
                setattr(c, f, copy.deepcopy(self._fx_clip[f]))
            c.keyframes = {k: v for k, v in (c.keyframes or {}).items() if k not in ("mask_x", "mask_y")}
            c.keyframes.update(copy.deepcopy(self._fx_clip["_mask_keys"]))
            if c.bg_remove and not E.has_cutout(c):
                QTimer.singleShot(0, lambda c_=c: self.ensure_cutout(c_))
        self._refresh_all()
        self.statusBar().showMessage(f"Effects pasted onto {len(targets)} clip(s)", 3000)

    # ---- background removal (AI cut-out), done once per clip in the background
    def ensure_cutout(self, c):
        if c.bg_remove and c.kind == "image" and E.is_animated(c.path):
            self.statusBar().showMessage("Background removal works on photos and videos — a moving GIF keeps "
                                         "its own see-through parts", 5000)
            return
        if not c.bg_remove or E.has_cutout(c) and (c.kind == "image" or (
                c.matte_start <= c.in_point + 0.05 and c.matte_end >= c.out_point - 0.05)):
            return
        if self._cut_job and not self._cut_job.get("done"):
            self._cut_queue.append(c)
            return
        if not X.runtime_ready():
            QMessageBox.warning(self, "Remove background",
                                "The AI runtime (onnxruntime) is missing from this copy of ClipForge.")
            c.bg_remove = False; self.props.set_clip(self.props.clip, self.props.where)
            return
        if not X.model_ready():
            if "--selftest" not in sys.argv and QMessageBox.question(
                    self, "Remove background",
                    f"Background removal needs a small AI model ({X.MODEL_MB} MB). Download it now? "
                    "It is downloaded once and then works offline.") != QMessageBox.Yes:
                c.bg_remove = False; self.props.set_clip(self.props.clip, self.props.where)
                return
        import threading
        job = {"path": c.path, "clip": c, "p": 0.0, "msg": "Starting…", "done": False, "cancel": False}
        self._cut_job = job
        cc = c.copy()

        def work():
            try:
                if not X.model_ready():
                    job["msg"] = "Downloading the AI model…"
                    X.download_model(lambda f: job.__setitem__("p", f * 0.2), lambda: job["cancel"])

                def prog(f):
                    job["p"] = f
                    job["msg"] = f"Removing the background… {int(f * 100)}%"
                job["result"] = X.make_cutout(cc, prog, lambda: job["cancel"])
            except X.Cancelled:
                job["error"] = "cancelled"
            except Exception as ex:
                job["error"] = str(ex)
                log(f"cut-out failed: {traceback.format_exc()}")
            job["done"] = True
        threading.Thread(target=work, daemon=True).start()
        self._cut_timer.start()

    def _cut_poll(self):
        job = self._cut_job
        if not job:
            self._cut_timer.stop()
            return
        if not job["done"]:
            self.statusBar().showMessage(f"{job['msg']}  ({os.path.basename(job['path'])})")
            if self.props.clip is not None:
                self.props._cut_status(self.props.clip)
            return
        self._cut_timer.stop()
        self._cut_job = None
        if job.get("error"):
            if job["error"] != "cancelled":
                self.statusBar().showMessage("Could not remove the background: " + job["error"][:120], 6000)
        else:
            r = job["result"]
            src = job["clip"]
            for c in list(self.project.clips) + [x for t in self.project.tracks for x in t.clips]:
                if c.path == src.path and c.bg_remove and not E.has_cutout(c) and (
                        c.kind == "image" or (r["matte_start"] <= c.in_point + 0.05 and r["matte_end"] >= c.out_point - 0.05)):
                    for k, v in r.items():
                        setattr(c, k, v)
            for k, v in r.items():
                setattr(src, k, v)
            self.statusBar().showMessage("Background removed ✓", 3000)
            self.dirty = True
            self.reload_preview()
            self.timeline.update()
        if self.props.clip is not None:
            self.props._cut_status(self.props.clip)
        while self._cut_queue:
            nxt = self._cut_queue.pop(0)
            if nxt.bg_remove and not E.has_cutout(nxt):
                self.ensure_cutout(nxt)
                break

    # ---- motion tracking: a sticker / title / overlay follows something in the main video
    def _main_picture_tf(self, mc, local):
        """(map, unmap) between a main clip's picture (fractions of its cropped picture) and the canvas (pixels)
        at `local` seconds into it — the same fit, reframe, turn and zoom as the preview."""
        pv = self.preview
        W, H = pv.W, pv.H
        S = picture_aspect(mc)
        pw, ph = (W, W / S) if S > W / H else (H * S, H)
        deck = pv.decks[0]
        frame, zoom = deck._motion_tf(mc, local)
        tf = frame * deck._turn(mc, local) * zoom
        inv, ok = tf.inverted()

        def fwd(fx, fy):
            q = tf.map(QPointF((W - pw) / 2 + fx * pw, (H - ph) / 2 + fy * ph))
            return q.x(), q.y()

        def back(x, y):
            q = inv.map(QPointF(x, y)) if ok else QPointF(x, y)
            return (q.x() - (W - pw) / 2) / pw, (q.y() - (H - ph) / 2) / ph
        return fwd, back, pw / W, ph / H

    def follow_motion(self, ref=None, quiet=False):
        """The selected overlay (sticker, title, picture) follows what is under it in the main video, from the
        playhead to the end of the overlay or of that video clip: x / y keyframes. Returns the number of keys."""
        tl = self.timeline
        ref = ref or tl.sel
        c = tl.clip_of(ref) if ref is not None else None
        if c is None or ref[0] < 0:
            self.statusBar().showMessage("Select a sticker, title or overlay clip first", 3000)
            return 0
        t0 = max(self.t, c.start)
        idx, ms = self.project.clip_at(t0)
        mc = self.project.clips[idx] if 0 <= idx < len(self.project.clips) else None
        if mc is None or mc.kind != "video":
            self.statusBar().showMessage("There's no video on the main track under it at the playhead", 4000)
            return 0
        self.pause()
        local0 = max(0.0, min(t0 - ms, mc.duration - 0.1))
        W, H = self.preview.W, self.preview.H
        lo = t0 - c.start
        cx, cy = W * E.kf_value(c, "x", lo, c.pip_x), H * E.kf_value(c, "y", lo, c.pip_y)
        fwd0, back0, pwf, phf = self._main_picture_tf(mc, local0)
        fx, fy = back0(cx, cy)
        if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
            self.statusBar().showMessage("Put it over the picture first (it's outside the video)", 4000)
            return 0
        probe = copy.deepcopy(mc)
        probe.keyframes = {k: v for k, v in (mc.keyframes or {}).items() if k not in ("mask_x", "mask_y")}
        sz = 0.14
        probe.mask_w, probe.mask_h = sz, sz * (pwf * W) / max(1.0, phf * H)
        probe.mask_x, probe.mask_y = min(1 - sz / 2, max(sz / 2, fx)), min(1 - probe.mask_h / 2, max(probe.mask_h / 2, fy))
        # don't follow past the end of the overlay
        end_local = min(mc.duration, (c.start + c.duration) - ms)
        probe.out_point = min(mc.out_point, mc.src_at(max(local0 + 0.2, end_local)))
        dlg = None if quiet else QProgressDialog("Following it through the video…", "Cancel", 0, 100, self)
        if dlg is not None:
            dlg.setWindowTitle("Follow something"); dlg.setMinimumDuration(400); dlg.setWindowModality(Qt.WindowModal)
        stop = [False]

        def prog(f):
            if dlg is not None:
                dlg.setValue(int(f * 100)); QApplication.processEvents()
                stop[0] = stop[0] or dlg.wasCanceled()
        try:
            pts = X.track_region(probe, local0, prog, lambda: stop[0])
        except X.Cancelled:
            pts = []
        except Exception:
            log(f"follow failed: {traceback.format_exc()}"); pts = []
        if dlg is not None:
            dlg.close()
        if len(pts) < 2:
            if not stop[0]:
                self.statusBar().showMessage("Couldn't follow that — put it over something with clear detail", 4000)
            return 0
        # where the tracked spot started vs the overlay's centre (keep the overlay where you put it)
        sx, sy = fwd0(pts[0][1], pts[0][2])
        offx, offy = cx - sx, cy - sy
        keys_x, keys_y = [], []
        for lt, px, py in pts:
            lt, px, py = float(lt), float(px), float(py)
            ot = ms + lt - c.start                      # time in the overlay
            if ot < lo - 0.02 or ot > c.duration + 0.02:
                continue
            fwd, _b, _w, _h = self._main_picture_tf(mc, lt)
            X_, Y_ = fwd(px, py)
            keys_x.append([round(max(0.0, ot), 3), round((X_ + offx) / W, 4)])
            keys_y.append([round(max(0.0, ot), 3), round((Y_ + offy) / H, 4)])
        if len(keys_x) < 2:
            return 0
        self.snapshot()
        c = tl.clip_of(ref)
        if c.keyframes is None:
            c.keyframes = {}
        for prop, keys in (("x", keys_x), ("y", keys_y)):
            keep = [k for k in c.keyframes.get(prop, []) if k[0] < lo - 0.02]
            c.keyframes[prop] = keep + keys
        self.dirty = True
        self._refresh_all()
        self.reload_preview()
        self.statusBar().showMessage(f"It follows that to {fmt_time(c.start + keys_x[-1][0])} "
                                     f"({len(keys_x)} position keys) — drag it on the preview to fix a spot", 6000)
        return len(keys_x)

    SOUND_FIELDS = ("denoise", "voice_enhance", "dehum", "level", "voice_fx", "reverb", "pitch", "bass", "treble")

    def sound_to_track(self, ref=None):
        """Copy the selected clip's sound clean-up and effects to every clip on its track."""
        tl = self.timeline
        ref = ref or tl.sel
        c = tl.clip_of(ref) if ref is not None else None
        if c is None:
            return 0
        clips = self.project.clips if ref[0] == -1 else self.project.tracks[ref[0]].clips
        others = [x for x in clips if x is not c and x.kind in ("video", "audio") and (x.has_audio or x.kind == "audio")]
        if not others:
            self.statusBar().showMessage("There are no other clips with sound on this track", 3000)
            return 0
        self.snapshot()
        for x in others:
            for k in self.SOUND_FIELDS:
                setattr(x, k, copy.deepcopy(getattr(c, k)))
        self.dirty = True
        self._refresh_all()
        self.statusBar().showMessage(f"Sound settings copied to {len(others)} other clip(s) on this track", 4000)
        return len(others)

    # ---- mask tracking
    def track_mask(self):
        c = self.props.clip
        if c is None or c.kind != "video" or c.mask == "None":
            self.statusBar().showMessage("Choose a mask shape on a video clip first", 2500)
            return
        self.pause()
        local0 = max(0.0, min(self.props.local_t, c.duration - 0.05))
        dlg = QProgressDialog("Following the object…", "Cancel", 0, 100, self)
        dlg.setWindowTitle("Follow the object"); dlg.setMinimumDuration(400); dlg.setWindowModality(Qt.WindowModal)
        stop = [False]

        def prog(f):
            dlg.setValue(int(f * 100)); QApplication.processEvents()
            stop[0] = stop[0] or dlg.wasCanceled()
        try:
            pts = X.track_region(c, local0, prog, lambda: stop[0])
        except X.Cancelled:
            pts = []
        except Exception as ex:
            log(f"tracking failed: {traceback.format_exc()}"); pts = []
        dlg.close()
        if len(pts) < 2:
            if not stop[0]:
                self.statusBar().showMessage("Could not follow that — try a bigger mask over something with detail", 4000)
            return
        self.snapshot()
        if c.keyframes is None:
            c.keyframes = {}
        for i, prop in ((1, "mask_x"), (2, "mask_y")):
            keep = [k for k in c.keyframes.get(prop, []) if k[0] < local0 - 0.02]
            c.keyframes[prop] = keep + [[round(float(p[0]), 3), round(float(p[i]), 4)] for p in pts]
        self._refresh_all()
        self.props.set_time(self.props.local_t)
        self.statusBar().showMessage(f"Mask follows the object to the end of the clip ({len(pts)} keyframes). "
                                     "Fix a spot by moving the mask there.", 5000)

    def _place_audio(self, path, t, snapshot=True):
        """Put a sound on the first audio track with room at time t (a new track if none). Returns the track."""
        info = self.import_files([path])
        if not info:
            return None
        dur = info[0].duration
        ti = None
        for i, tr in enumerate(self.project.tracks):
            if tr.kind == "audio" and not tr.locked and all(c.start + c.duration <= t + 1e-3 or c.start >= t + dur - 1e-3
                                                            for c in tr.clips):
                ti = i
                break
        if snapshot:
            self.snapshot()
        if ti is None:
            ti = self.add_track("audio", snapshot=False)
        self.add_to_track([path], ti, t, snapshot=False)
        return ti

    def place_recording(self, path, t):
        """Put a recorded voice-over on a free audio track at time t."""
        ti = self._place_audio(path, t)
        if ti is not None:
            self.statusBar().showMessage(f"Voice-over added on {self.project.tracks[ti].name}", 4000)

    # ---- sound effects
    def sound_effects(self):
        """The Sounds tab of the side panel (all the sound effects, and your own)."""
        self.show_side("Sounds")
        self.sfx_win.search.setFocus()
        return self.sfx_win

    def add_sfx(self, name, t=None):
        import sfx
        t = self.t if t is None else t
        ti = self._place_audio(sfx.path_of(name), t)
        if ti is not None:
            self._refresh_all()
            self.statusBar().showMessage(f"“{name.removeprefix('my:')}” added on {self.project.tracks[ti].name}"
                                         " — drag it to move it", 3500)

    def sfx_on_cuts(self, name=None):
        """The effect on every cut / transition of the main track, centred on it."""
        import sfx
        name = name or sfx.DEFAULT_WHOOSH
        p = self.project
        if len(p.clips) < 2:
            self.statusBar().showMessage("There are no cuts yet — put two or more clips on the main track", 3000)
            return
        path = sfx.path_of(name)
        d = E.probe(path).duration
        st = p.starts()
        cuts = [st[i + 1] + p.transition_length(i) / 2 for i in range(len(p.clips) - 1)]
        self.snapshot()
        for cut in cuts:
            self._place_audio(path, max(0.0, cut - d / 2), snapshot=False)
        self._refresh_all()
        self.statusBar().showMessage(f"“{name.removeprefix('my:')}” added on {len(cuts)} cut(s). Ctrl+Z removes them.", 4000)

    def set_magnet(self, on):
        self.timeline.magnet = on
        if on and any(c.gap_before > 0 for c in self.project.clips):
            self.snapshot()
            for c in self.project.clips:
                c.gap_before = 0.0
            self._refresh_all()
        self.statusBar().showMessage("Magnetic main track on: clips stay joined, gaps closed" if on else
                                     "Magnetic main track off: drag main clips anywhere, gaps are kept", 3500)

    def set_snap(self, on):
        self.timeline.snap_enabled = on
        self.statusBar().showMessage("Snapping on" if on else "Snapping off", 1500)

    def set_linkage(self, on):
        if not on:
            self._link_cap = []
        self.statusBar().showMessage("Linkage on: overlays and audio move with the main clip under them" if on
                                     else "Linkage off: other tracks stay where they are", 3000)

    def set_hover(self, on):
        self.timeline.hover_preview = on
        if not on:
            self._on_hover(-1)
        self.statusBar().showMessage("Hover preview on: move the mouse over the timeline to preview" if on
                                     else "Hover preview off", 2500)

    def _on_hover(self, t):
        if self.playing:
            return
        if t < 0 or not self.timeline.hover_preview:
            if getattr(self, "_hover_t", None) is None:
                return
            self._hover_t = None
            self._drop_stale_stills()
            self.render(self.t, False, exact=True)
        else:
            self._hover_t = min(t, self.project.duration)
            self._drop_stale_stills()           # show the hovered frame now; its graded still follows
            self.render(self._hover_t, False)

    def _drop_stale_stills(self):
        for d in list(self.preview.decks) + list(self.preview.extra.values()):
            if d.still_key is not None and not (d._clip is not None and d._clip.kind == "image"):
                d.set_still(None)

    def _sync_zoom_slider(self):
        import math
        lo, hi = self.timeline.zoom_range()
        v = 0 if hi <= lo else math.log(max(lo, self.timeline.pps) / lo) / math.log(hi / lo) * 1000
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setValue(int(round(max(0, min(1000, v)))))
        self.zoom_slider.blockSignals(False)

    def _zoom_slider_moved(self, v):
        lo, hi = self.timeline.zoom_range()
        self.timeline.set_pps(lo * (hi / lo) ** (v / 1000.0))

    # ---------------------------------------------------------------- editing
    def _sel(self):
        i = self.timeline.selected
        return i if 0 <= i < len(self.project.clips) else -1

    def _extra_sel_at_playhead(self):
        """Selected clip on an extra track, if the playhead is inside it."""
        sel = self.timeline.sel
        if sel and sel[0] >= 0 and not self.timeline.is_locked(sel):
            c = self.timeline.clip_of(sel)
            if c and c.start + 0.05 < self.t < c.start + c.duration - 0.05:
                return sel, c
        return None, None

    def split(self):
        sel, c = self._extra_sel_at_playhead()
        if c is None:
            # a clip on an extra track under the playhead? (top-most first)
            for ti, ci, cc in reversed(self.project.track_clips_at(self.t)):
                if self.project.tracks[ti].locked:
                    continue
                if cc.start + 0.05 < self.t < cc.start + cc.duration - 0.05 and not self.project.clips:
                    sel, c = (ti, ci), cc
                    break
        if c is not None:
            self.snapshot()
            local = self.t - c.start
            b = c.copy()
            if c.still:
                b.out_point = c.out_point - local; c.out_point = local
            else:
                cut = c.src_at(local)
                c.out_point = cut; b.in_point = cut
            b.start = self.t
            E.shift_keyframes(b, -local)
            c.fade_out = 0; b.fade_in = 0
            c.transition = "none"      # a cut, not a transition: the outgoing one stays with the second half
            lst = self.project.tracks[sel[0]].clips
            pos = sel[1] + 1
            while pos < len(lst) and lst[pos].start < b.start:     # clips it overlaps stay in time order
                pos += 1
            lst.insert(pos, b)
            if pos == sel[1] + 1:
                self._hand_over_overlays(sel[0], sel[1])
            self.timeline.sel = (sel[0], pos)
            self._refresh_all()
            self.statusBar().showMessage("Clip split — drag either piece to move it", 2500)
            return
        if not self.project.clips:
            return
        idx, start = self.project.clip_at(self.t)
        c = self.project.clips[idx]
        local = self.t - start
        if local < 0.05 or local > c.duration - 0.05:
            self.statusBar().showMessage("Move the playhead inside a clip to split it", 2500)
            return
        self.snapshot()
        cut = c.src_at(local)       # speed and speed ramps included
        b = c.copy()
        if c.still:
            b.in_point = 0; b.out_point = c.out_point - local; c.out_point = local
        else:
            c.out_point = cut; b.in_point = cut
        c.fade_out = 0; b.fade_in = 0
        E.shift_keyframes(b, -local)
        b.gap_before = 0.0
        c.transition = "none"      # the outgoing transition stays at the end of the second half
        self.project.clips.insert(idx + 1, b)
        # the player showing the frame under the playhead keeps showing it, now as the second piece
        # (it already has the file open at this exact frame: no reload, no seek)
        dk = self.preview.decks
        dk[0], dk[1] = dk[1], dk[0]
        dk[(idx + 1) % 2].clip_index = idx + 1
        self.timeline.selected = idx + 1
        self._refresh_all()
        self.statusBar().showMessage("Clip split — drag either piece to move it", 2500)

    def _hand_over_overlays(self, ti: int, ci: int):
        """A clip was inserted after clip ci of track ti: later players move up one place, and the player
        that showed clip ci now shows the new piece after it (the part under the playhead)."""
        ex = self.preview.extra
        moved = {}
        for (a, b), d in ex.items():
            key = (a, b + 1) if a == ti and b >= ci else (a, b)
            d.clip_index = key
            moved[key] = d
        ex.clear(); ex.update(moved)

    def trim_start(self):
        sel, c = self._extra_sel_at_playhead()
        if c is not None:
            self.snapshot()
            local = self.t - c.start
            if c.still:
                c.out_point -= local
            else:
                c.in_point = c.src_at(local)
            E.shift_keyframes(c, -local)
            c.start = self.t
            self._refresh_all()
            return
        if not self.project.clips:
            return
        idx, start = self.project.clip_at(self.t)
        c = self.project.clips[idx]
        local = self.t - start
        if 0.05 < local < c.duration - 0.05:
            self.snapshot()
            if c.still:
                c.out_point -= local
            else:
                c.in_point = c.src_at(local)
            E.shift_keyframes(c, -local)
            self.timeline.selected = idx
            if self.timeline.magnet:
                self.t = start
            else:
                c.gap_before += local         # keep the rest of the clip where it was
            self._refresh_all()

    def trim_end(self):
        sel, c = self._extra_sel_at_playhead()
        if c is not None:
            self.snapshot()
            local = self.t - c.start
            c.out_point = local if c.still else c.src_at(local)
            self._refresh_all()
            return
        if not self.project.clips:
            return
        idx, start = self.project.clip_at(self.t)
        c = self.project.clips[idx]
        local = self.t - start
        if 0.05 < local < c.duration - 0.05:
            self.snapshot()
            removed = c.duration - local
            if c.still:
                c.out_point = local
            else:
                c.out_point = c.src_at(local)
            if not self.timeline.magnet and idx + 1 < len(self.project.clips):
                self.project.clips[idx + 1].gap_before += removed
            self.timeline.selected = idx
            self._refresh_all()

    # ---------------------------------------------------------------- transitions
    def current_join(self):
        """((track, i), longest length) of the join after the selected clip, if a transition can go there."""
        sel = self.timeline.sel
        if sel is None:
            return None
        ti, i = sel
        pr = self.project
        if ti < 0:
            return ((-1, i), pr.max_transition(i)) if 0 <= i < len(pr.clips) - 1 else None
        if 0 <= ti < len(pr.tracks) and pr.tracks[ti].kind == "video" and i in pr.track_joins(ti) \
                and pr.tracks[ti].clips[i].kind in ("video", "image", "text") \
                and pr.tracks[ti].clips[i + 1].kind in ("video", "image", "text"):
            return (ti, i), pr.max_track_transition(ti, i)
        return None

    def set_transition(self, cut: int, kind: str, duration: float | None = None):
        if not (0 <= cut < len(self.project.clips) - 1):
            return
        self.snapshot()
        c = self.project.clips[cut]
        if duration is None and c.transition in ("", "none") and kind != "none":
            duration = PF.get(self.settings, "trans_len")      # a new transition: the default length
        c.transition = kind
        if duration is not None:
            c.transition_duration = duration
        mx = self.project.max_transition(cut)
        if kind != "none" and c.transition_duration > mx:
            c.transition_duration = max(0.1, round(mx, 2))   # store what actually plays
        self.timeline.selected = cut
        self._refresh_all()
        name = E.TRANSITION_LABEL.get(kind, kind)
        self.statusBar().showMessage(f"Transition: {name}" if kind != "none" else "Transition removed", 2500)
        if kind != "none":   # jump to just before the transition so it can be previewed with Space
            self.seek(max(0.0, self.project.start_of(cut + 1) - 0.5))

    def nearest_cut(self, t: float) -> int:
        st = self.project.starts()
        if len(st) < 2:
            return -1
        return min(range(len(st) - 1), key=lambda i: abs(st[i + 1] - t))

    def set_track_transition(self, ti: int, i: int, kind: str, duration: float | None = None):
        pr = self.project
        if not (0 <= ti < len(pr.tracks)) or i not in pr.track_joins(ti):
            return
        self.snapshot()
        if duration is None and pr.tracks[ti].clips[i].transition in ("", "none") and kind != "none":
            duration = PF.get(self.settings, "trans_len")
        d = pr.set_track_transition(ti, i, kind, duration)
        c = pr.tracks[ti].clips[i]
        if kind != "none":
            c.transition_duration = max(0.1, round(d, 2))
        self.timeline.sel = (ti, i)
        self._refresh_all()
        self.reload_preview()
        name = E.TRANSITION_LABEL.get(kind, kind)
        self.statusBar().showMessage(f"Transition on {pr.tracks[ti].name}: {name} ({d:.1f} s)"
                                     if kind != "none" else "Transition removed", 2500)
        if kind != "none":
            self.seek(max(0.0, pr.tracks[ti].clips[i + 1].start - 0.5))

    # ---- what the transition cards show
    def _restore_card_pictures(self):
        mode = int(self.settings.value("card_pictures_mode", 0) or 0)
        paths = self.settings.value("card_pictures", []) or []
        if isinstance(paths, str):
            paths = [paths]
        got = set_card_pictures(paths) if mode else []
        self.card_pics.blockSignals(True)
        self.card_pics.setCurrentIndex(mode if got else 0)
        self.card_pics.blockSignals(False)
        self.card_pics.currentIndexChanged.connect(self._card_pictures_changed)
        if got:
            self.transitions.fill()

    def _clip_card_frames(self) -> list:
        """Two pictures from the project for the transition cards: the clips either side of the join nearest
        the playhead (or the start and end of the only clip)."""
        clips = [c for c in self.project.clips if c.kind in ("video", "image")]
        if not clips:
            return []
        if len(clips) == 1:
            pairs = [(clips[0], 0.15), (clips[0], 0.85)]
        else:
            cut = max(0, self.nearest_cut(self.t)) if len(self.project.clips) > 1 else 0
            a = self.project.clips[cut] if self.project.clips[cut].kind in ("video", "image") else clips[0]
            nxt = self.project.clips[cut + 1] if cut + 1 < len(self.project.clips) else None
            b = nxt if nxt is not None and nxt.kind in ("video", "image") and nxt is not a else \
                next(c for c in clips if c is not a)
            pairs = [(a, 0.5), (b, 0.5)]
        d = os.path.join(LOG_DIR, "cards")
        os.makedirs(d, exist_ok=True)
        out = []
        for k, (c, f) in enumerate(pairs):
            if c.kind == "image" and not E.is_animated(c.path):
                out.append(c.path)
                continue
            dst = os.path.join(d, f"card_{k}.png")
            t = c.in_point + (c.out_point - c.in_point) * f if c.kind != "image" else 0.0
            if E.export_frame(c, t, dst) and os.path.isfile(dst):
                out.append(dst)
        return out

    def _card_pictures_changed(self, mode: int):
        paths = []
        if mode == 1:
            paths = self._clip_card_frames()
            if len(paths) < 2:
                self.statusBar().showMessage("Add a clip or two to the timeline first — the cards show the samples "
                                             "until then", 5000)
        elif mode == 2:
            exts = " ".join("*" + e for e in sorted(E.IMAGE_EXT))
            paths, _ = QFileDialog.getOpenFileNames(self, "Choose two pictures for the transition cards (first = A, "
                                                    "second = B)", self.settings.value("import_dir", ""),
                                                    f"Pictures ({exts})")
        got = set_card_pictures(paths)
        if not got:
            mode = 0
            self.card_pics.blockSignals(True); self.card_pics.setCurrentIndex(0); self.card_pics.blockSignals(False)
        self.settings.setValue("card_pictures_mode", mode)
        self.settings.setValue("card_pictures", got)
        self.transitions.fill()

    def apply_transition_here(self, kind: str):
        sel = self.timeline.sel
        pr = self.project
        if sel is not None and sel[0] >= 0 and pr.track_joins(sel[0]):
            ti = sel[0]                 # a clip on a video track is selected: its nearest join
            cl = pr.tracks[ti].clips
            j = min(pr.track_joins(ti), key=lambda i: abs(cl[i + 1].start - self.t))
            self.set_track_transition(ti, j, kind)
            return
        cut = self.nearest_cut(self.t)
        if cut < 0:
            self.statusBar().showMessage("Add at least two clips to use transitions", 3000)
            return
        self.set_transition(cut, kind)

    def on_transition_request(self, cut: int, kind: str):
        if kind:
            self.set_transition(cut, kind)
            return
        self._transition_menu((-1, cut))

    def on_track_transition_request(self, ti: int, i: int, kind: str):
        if kind:
            self.set_track_transition(ti, i, kind)
            return
        self._transition_menu((ti, i))

    def _transition_menu(self, key):
        """Right-click on a transition tag: just Remove (swap one by dropping another on it)."""
        from PySide6.QtGui import QCursor
        ti, i = key
        menu = QMenu(self)
        a = menu.addAction(make_icon("trash-2"), "Remove transition")
        a.triggered.connect(lambda: self.remove_transition_at(key))
        menu.exec(QCursor.pos())

    def remove_transition_at(self, key):
        ti, i = key
        if ti < 0:
            self.set_transition(i, "none")
        else:
            self.set_track_transition(ti, i, "none")
        self.timeline.sel_join = None
        self.timeline.update()

    def slideshow(self):
        """Photo slideshow maker: photos and music in, a finished slideshow on the timeline."""
        self.pause()
        sel = [self.timeline.clip_of(r) for r in self.timeline.selection()]
        photos = [c.path for c in sel if c is not None and c.kind == "image"]
        dlg = SlideshowDialog(self, photos, self.project.music_path or "")
        if dlg.exec() != QDialog.Accepted:
            return None
        return self.make_slideshow(dlg.values())

    MIX_TRANSITIONS = ("fade", "slideleft", "dissolve", "wipeleft", "circleopen", "zoomin", "slideup", "radial")

    def make_slideshow(self, o):
        import random
        infos = [i for i in self.import_files(o["photos"]) if i.kind == "image"]
        if not infos:
            self.statusBar().showMessage("Add some photos first", 3000)
            return None
        p = self.project
        self.snapshot()
        if o["replace"]:
            p.clips = []
        first = len(p.clips)
        new = []
        for info in infos:
            c = E.Clip.from_media(info)
            c.out_point = c.in_point + max(0.5, o["secs"])
            new.append(c)
        p.clips.extend(new)
        # transitions (not after the last photo)
        for k, c in enumerate(new):
            last = k == len(new) - 1
            if last or o["transition"] in ("none", None):
                c.transition = "none"
            else:
                c.transition = (self.MIX_TRANSITIONS[k % len(self.MIX_TRANSITIONS)] if o["transition"] == "mix"
                                else o["transition"])
                c.transition_duration = o["tlen"]
        music = o["music"]
        bpm = 0.0
        if music and os.path.exists(music):
            p.music_path = music
            p.music_offset = 0.0
            p.music_fade_out = max(p.music_fade_out, 2.0)
            mdur = E.probe(music).duration
            st0 = p.starts()[first] if first < len(p.clips) else 0.0
            if o["timing"] == "fit" and mdur > st0 + 1:
                # same length for every photo so the slideshow ends with the song
                n = len(new)
                overl = sum(p.transition_length(first + k) for k in range(n - 1))
                per = max(0.8, (mdur - st0 + overl) / n)
                for c in new:
                    c.out_point = c.in_point + per
            elif o["timing"] == "beat":
                bpm, beats = E.detect_beats(music, 0.0, mdur)
                if beats:
                    for c in new:            # long enough to reach the beat they'll be cut on
                        c.out_point = c.in_point + 60.0
                    A.beat_fit(p, [b for b in beats if b >= st0 - 0.05], o["every"], "fit")
                    # photos past the end of the song keep the last beat interval
                    step = (60.0 / bpm * o["every"]) if bpm else 2.0
                    for c in new:
                        if c.duration > 30:
                            c.out_point = c.in_point + step
        rng = random.Random(len(new))
        for k, c in enumerate(new):
            if o["motion"] == 0:
                A.ken_burns(c, zoom_out=bool(k % 2), rng=rng)
            elif o["motion"] == 1:
                A.ken_burns(c, zoom_out=False, rng=rng)
        if o["title"]:
            t = E.Clip.text_clip(o["title"], min(3.0, new[0].duration))
            t.start = p.starts()[first]
            t.text_size, t.outline = 72, 3
            self._place_overlay(t, "Titles")
        self._refresh_all()
        self.timeline.zoom_to_fit()
        how = f" on the beat ({bpm:.0f} BPM)" if bpm else ""
        self.statusBar().showMessage(f"Slideshow made: {len(new)} photos{how}, "
                                     f"{fmt_time(p.duration, False)} long. Ctrl+Z undoes it.", 5000)
        return new

    def crossfade_all(self):
        if len(self.project.clips) < 2:
            return
        self.snapshot()
        for c in self.project.clips[:-1]:
            if c.transition in ("", "none"):
                c.transition = "fade"
        self._refresh_all()

    def remove_all_transitions(self):
        self.snapshot()
        for c in self.project.clips:
            c.transition = "none"
        self._refresh_all()

    def duplicate(self):
        sel = self.timeline.sel
        if sel and sel[0] >= 0 and self.timeline.clip_of(sel):
            self.snapshot()
            c = self.timeline.clip_of(sel)
            b = c.copy(); b.start = c.start + c.duration; b.group = ""
            lst = self.project.tracks[sel[0]].clips
            lst.append(b); lst.sort(key=lambda x: x.start)
            self.timeline.sel = (sel[0], lst.index(b))
            self._refresh_all()
            return
        i = self._sel()
        if i < 0:
            return
        self.snapshot()
        dup = self.project.clips[i].copy(); dup.gap_before = 0.0; dup.group = ""
        self.project.clips.insert(i + 1, dup)
        self.timeline.selected = i + 1
        self._refresh_all()

    def delete_clip(self):
        if self.timeline.sel_join is not None:         # a transition tag is selected: remove that transition
            key = self.timeline.sel_join
            ok = (key[0] < 0 and key[1] < len(self.project.clips) - 1) or \
                 (0 <= key[0] < len(self.project.tracks) and key[1] < len(self.project.tracks[key[0]].clips) - 1)
            if ok and self.timeline.join_length(key) > 0:
                return self.remove_transition_at(key)
            self.timeline.sel_join = None
        refs = self.timeline.selection()
        if len(refs) > 1:
            self.snapshot()
            P = self.project
            gone = [self.timeline.clip_of(r) for r in refs]
            for ti, tr in enumerate(P.tracks):
                tr.clips = [c for c in tr.clips if not any(c is g for g in gone)]
            keep = []
            carry = 0.0
            for c in P.clips:
                if any(c is g for g in gone):
                    carry += c.gap_before + c.duration
                else:
                    if not self.timeline.magnet:
                        c.gap_before += carry
                    carry = 0.0
                    keep.append(c)
            P.clips[:] = keep
            self.timeline.sel = None
            self._refresh_all()
            self.statusBar().showMessage(f"Deleted {len(refs)} clips", 2000)
            return
        sel = self.timeline.sel
        if sel and sel[0] >= 0 and self.timeline.clip_of(sel):
            self.snapshot()
            lst = self.project.tracks[sel[0]].clips
            lst.pop(sel[1])
            self.timeline.sel = (sel[0], min(sel[1], len(lst) - 1)) if lst else None
            self._refresh_all()
            return
        i = self._sel()
        if i < 0:
            return
        self.snapshot()
        gone = self.project.clips.pop(i)
        if not self.timeline.magnet and i < len(self.project.clips):
            self.project.clips[i].gap_before += gone.gap_before + gone.duration
        self.timeline.selected = min(i, len(self.project.clips) - 1)
        self._refresh_all()

    def move_clip(self, d):
        i = self._sel()
        j = i + d
        if i < 0 or not (0 <= j < len(self.project.clips)):
            return
        self.snapshot()
        cl = self.project.clips
        cl[i], cl[j] = cl[j], cl[i]
        self.timeline.selected = j
        self._refresh_all()

    # ---------------------------------------------------------------- playback
    # Clip i always plays on deck i % 2, so during a transition the outgoing and
    # incoming clips are on different decks and can be blended.
    @property
    def player(self):          # main deck's player (kept for convenience / tests)
        idx, _ = self.project.clip_at(self.t)
        return self.preview.decks[max(idx, 0) % 2].player

    @property
    def audio(self):
        idx, _ = self.project.clip_at(self.t)
        return self.preview.decks[max(idx, 0) % 2].audio

    # ---------------------------------------------------------------- smooth playback (rendered preview)
    # The timeline is rendered in the background, in short pieces, with the export engine at preview size.
    # When every piece is ready, playback shows that one file: smooth whatever is on the timeline, and
    # exactly what the export will look and sound like. Pausing or editing goes back to the live preview.
    RP_LIMIT_MB = 3000

    def _rp_init(self):
        if hasattr(self, "_rp_segs"):
            return
        self._rp_on = self.settings.value("smooth_playback", "true") != "false" and "--selftest" not in sys.argv
        self._rp_segs: list = []        # [{"a", "b", "key", "path", "sub", "state": ready|todo|fail}]
        self._rp_job = None
        self._rp_joined = None          # the whole timeline, rendered (all pieces ready)
        self._rp_join_job = None
        self._rp_using = False
        self._rp_deck = None
        self._rp_plan_timer = QTimer(self, singleShot=True, interval=900, timeout=self._rp_plan)
        self._rp_poll = QTimer(self, interval=150, timeout=self._rp_step)

    def _rp_dir(self):
        return self._app_dir("rendered")

    def set_smooth_playback(self, on: bool):
        self._rp_init()
        self._rp_on = bool(on)
        self.settings.setValue("smooth_playback", "true" if on else "false")
        if on:
            self._rp_plan()
        else:
            self._rp_stop_job()
            self._rp_segs, self._rp_joined = [], None
            if self._rp_using:
                self._rp_leave()
            self._rp_show()

    def _rp_touch(self):
        """The timeline changed: the rendered copy is out of date until the changed pieces are redone."""
        self._rp_init()
        try:
            sig = hash(json.dumps(self.project.to_dict(), sort_keys=True, default=str))
        except Exception:
            sig = None
        if sig is not None and sig == getattr(self, "_rp_sig", None):
            return                      # nothing that shows or sounds has changed
        self._rp_sig = sig
        if self._rp_using:
            self._rp_leave()
        self._rp_joined = None
        if self._rp_on:
            self._rp_plan_timer.start()

    def _rp_plan(self):
        self._rp_init()
        if not self._rp_on or self.project.duration <= 0:
            self._rp_segs, self._rp_joined = [], None
            self._rp_show()
            return
        try:
            segs = []
            for a, b in E.preview_segments(self.project):
                sub = E.segment_project(self.project, a, b)
                key = E.segment_key(sub)
                path = os.path.join(self._rp_dir(), key + ".mkv")
                segs.append({"a": a, "b": b, "key": key, "path": path, "sub": sub,
                             "state": "ready" if os.path.isfile(path) else "todo"})
        except Exception:
            log(f"smooth playback: planning failed: {traceback.format_exc()}")
            segs = []
        old_fail = {x["key"] for x in self._rp_segs if x["state"] == "fail"}
        for x in segs:
            if x["key"] in old_fail:
                x["state"] = "fail"
        self._rp_segs = segs
        self._rp_show()
        if not self._rp_poll.isActive():
            self._rp_poll.start()

    def _rp_stop_job(self):
        j = getattr(self, "_rp_job", None)
        if j is not None:
            try:
                j["proc"].kill(); j["proc"].wait(5); j["proc"].err_fh.close()
            except Exception:
                pass
            self._rp_job = None

    def _rp_step(self):
        """Poll the piece being rendered; start the next one (the one at the playhead first)."""
        j = self._rp_job
        if j is not None:
            rc = j["proc"].poll()
            if rc is None:
                return
            j["proc"].err_fh.close()
            self._rp_job = None
            shutil.rmtree(j["wd"], ignore_errors=True)
            seg = j["seg"]
            if rc == 0 and os.path.isfile(j["part"]) and os.path.getsize(j["part"]) > 0:
                try:
                    os.replace(j["part"], seg["path"])
                    seg["state"] = "ready"
                except OSError:
                    seg["state"] = "fail"
            else:
                seg["state"] = "fail"
                try:
                    err = open(j["err"], encoding="utf-8", errors="replace").read()[-600:]
                except OSError:
                    err = ""
                log(f"smooth playback: piece {seg['a']:.2f}-{seg['b']:.2f} failed: {err}")
            for f in (j["part"], j["err"]):
                try:
                    os.remove(f)
                except OSError:
                    pass
            for x in self._rp_segs:           # the same piece may be listed again after an edit
                if x["key"] == seg["key"] and x is not seg:
                    x["state"] = seg["state"]
            self._rp_show()
        if self._rp_join_job is not None:
            jj = self._rp_join_job
            if jj["proc"].poll() is None:
                return
            jj["proc"].err_fh.close()
            self._rp_join_job = None
            for f in (jj["list"], jj["list"] + ".err"):
                try:
                    os.remove(f)
                except OSError:
                    pass
            if jj["proc"].returncode == 0 and os.path.isfile(jj["part"]):
                os.replace(jj["part"], jj["out"])
                if [x["key"] for x in self._rp_segs] == jj["keys"]:
                    self._rp_joined = jj["out"]
                    self._rp_show(); self._rp_prune()
                    self._rp_poll.stop()
            else:
                log("smooth playback: joining the pieces failed")
            return
        if getattr(self, "_bg_export", None) is not None or not self._rp_on:
            return                            # never slow an export down
        todo = [x for x in self._rp_segs if x["state"] == "todo"]
        if todo:
            todo.sort(key=lambda x: (x["b"] <= self.t, x["a"] if x["b"] > self.t else -x["a"]))
            self._rp_start(todo[0])
            return
        if self._rp_segs and all(x["state"] == "ready" for x in self._rp_segs):
            self._rp_start_join()
        else:
            self._rp_poll.stop()

    def _rp_popen(self, args, cwd, err_path):
        import subprocess
        kw = {}
        if sys.platform == "win32":
            kw["creationflags"] = E._NO_WINDOW | 0x00004000       # below-normal priority
        else:
            kw["preexec_fn"] = lambda: os.nice(10)
        fh = open(err_path, "w")
        try:
            proc = subprocess.Popen(args, cwd=cwd, stdout=subprocess.DEVNULL, stdin=subprocess.DEVNULL, stderr=fh, **kw)
        except OSError:
            fh.close()
            raise
        proc.err_fh = fh               # closed once the process has finished
        return proc

    def _rp_start(self, seg):
        part = seg["path"] + ".part"
        try:
            args, wd = E.preview_render_command(seg["sub"], part)
        except Exception as ex:
            log(f"smooth playback: {ex}"); seg["state"] = "fail"; self._rp_show()
            return
        err = os.path.join(wd, "err.txt")
        try:
            proc = self._rp_popen(args, wd, err)
        except OSError as ex:
            log(f"smooth playback: {ex}"); seg["state"] = "fail"
            return
        self._rp_job = {"proc": proc, "seg": seg, "part": part, "wd": wd, "err": err}
        seg["state"] = "busy"
        self._rp_show()

    def _rp_start_join(self):
        import hashlib
        keys = [x["key"] for x in self._rp_segs]
        out = os.path.join(self._rp_dir(), "timeline_" + hashlib.sha1("|".join(keys).encode()).hexdigest()[:16] + ".mkv")
        if os.path.isfile(out):
            self._rp_joined = out
            os.utime(out, None)
            self._rp_poll.stop(); self._rp_show(); self._rp_prune()
            return
        part = out + ".part"
        lst = out + ".txt"
        args = E.concat_command([x["path"] for x in self._rp_segs], part, lst)
        self._rp_join_job = {"proc": self._rp_popen(args, self._rp_dir(), lst + ".err"), "out": out,
                             "part": part, "keys": keys, "list": lst}

    def _rp_prune(self):
        """Keep the rendered pieces under RP_LIMIT_MB (oldest unused first)."""
        d = self._rp_dir()
        keep = {x["path"] for x in self._rp_segs} | ({self._rp_joined} if self._rp_joined else set())
        files = []
        for f in os.listdir(d):
            fp = os.path.join(d, f)
            try:
                st = os.stat(fp)
                files.append((st.st_mtime, st.st_size, fp))
            except OSError:
                pass
        total = sum(x[1] for x in files)
        for _m, size, fp in sorted(files):
            if total <= self.RP_LIMIT_MB * 1e6:
                break
            if fp in keep:
                continue
            try:
                os.remove(fp); total -= size
            except OSError:
                pass

    def _rp_show(self):
        """Green / grey strip under the ruler + a status note."""
        segs = getattr(self, "_rp_segs", [])
        self.timeline.render_state = [(x["a"], x["b"], x["state"]) for x in segs]
        self.timeline.update()
        lbl = getattr(self, "rp_lbl", None)
        if lbl is not None:
            n = len(segs)
            ready = sum(1 for x in segs if x["state"] == "ready")
            if not n or not self._rp_on:
                lbl.setText("")
            elif getattr(self, "_rp_joined", None):
                lbl.setText("●  Smooth playback ready")
            elif ready < n:
                lbl.setText(f"Preparing smooth playback… {int(ready * 100 / n)}%")
            else:
                lbl.setText("Preparing smooth playback…")

    def _rp_ready(self) -> bool:
        self._rp_init()
        return bool(self._rp_on and self._rp_segs and self._rp_joined and os.path.isfile(self._rp_joined)
                    and all(x["state"] == "ready" for x in self._rp_segs))

    def _rp_enter(self):
        if self._rp_deck is None:
            self._rp_deck = Deck(self.preview, 40)
            self.preview.scene_.addItem(self._rp_deck.container)
        self._rp_using = True
        self.preview.sel_box.setVisible(False)

    def _rp_leave(self):
        self._rp_using = False
        if self._rp_deck is not None:
            self._rp_deck.release()
        self.render(self.t, self.playing, exact=True)

    def _rp_render(self, t: float, playing: bool):
        """Show timeline time t from the rendered file (everything else in the preview is quiet)."""
        pv = self.preview
        for d in pv.decks + list(pv.extra.values()):
            d.release()
        if self.music_player.playbackState() == QMediaPlayer.PlayingState:
            self.music_player.pause()
        self.music_out.setVolume(0)
        pv.flash.setVisible(False)
        pv.placeholder.setVisible(False)
        dk = self._rp_deck
        dur = self.project.duration
        c = getattr(self, "_rp_clip", None)
        if c is None or c.path != self._rp_joined:
            h = min(E.PREVIEW_H, self.project.height)
            c = self._rp_clip = E.Clip(path=self._rp_joined, kind="video", src_duration=dur, has_audio=True,
                                       in_point=0.0, out_point=dur,
                                       src_w=max(2, int(round(self.project.width * h / self.project.height))), src_h=h)
        dk.load(-99, c)
        dk.container.setVisible(True)
        dk.container.setZValue(40)
        dk.container.setOpacity(1.0)
        dk.reset_effect()
        dk.audio.setVolume(1.0)
        dk.set_position(int(max(0.0, min(t, dur - 0.01)) * 1000), playing, tolerance_ms=250)

    def preview_rgb(self, max_w: int = 360):
        """What the preview shows right now, as an RGB numpy array (for the colour scopes)."""
        import numpy as np
        from PySide6.QtGui import QImage
        pv = self.preview
        vp = pv.viewport()
        r = pv.mapFromScene(QRectF(0, 0, pv.W, pv.H)).boundingRect().intersected(vp.rect())
        if r.width() < 8 or r.height() < 8:
            return None
        hidden = [it for it in [pv.sel_box] + list(pv.handles) if it.isVisible()]
        for it in hidden:
            it.setVisible(False)
        img = vp.grab(r).toImage()
        for it in hidden:
            it.setVisible(True)
        if img.isNull():
            return None
        if img.width() > max_w:
            img = img.scaledToWidth(max_w, Qt.SmoothTransformation)
        img = img.convertToFormat(QImage.Format_RGB888)
        w, h, bpl = img.width(), img.height(), img.bytesPerLine()
        return np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)[:, :w * 3].reshape(h, w, 3).copy()

    def show_scopes(self):
        if getattr(self, "_scopes", None) is None:
            self._scopes = ScopesWindow(self)
        self._scopes.show(); self._scopes.raise_()

    def reload_preview(self):
        self._rp_touch()
        # keep the players: each re-checks its clip (and only reopens the file if that changed), so an
        # edit doesn't make every overlay reload and flash
        for d in self.preview.decks + self.preview.spare + list(self.preview.extra.values()):
            d.clip_sig = None
        self.render(self.t, self.playing, exact=True)

    def render(self, t: float, playing: bool, exact: bool = False):
        """Make the preview show timeline time t (playing or paused)."""
        if getattr(self, "_rp_using", False):
            if playing:
                self._rp_render(t, True)
                return
            self._rp_using = False
            if self._rp_deck is not None:
                self._rp_deck.release()
        proj = self.project
        decks = self.preview.decks
        active = proj.active_at(t) if proj.clips else []
        used = set()
        for idx, start in active:
            deck = decks[idx % 2]
            used.add(id(deck))
            c = proj.clips[idx]
            deck.load(idx, c)
            deck.mask_local = t - start
            deck.update_blur(c, c.src_at(t - start), proj.bg_fill == "blur")
            if not c.still:
                pos = int((c.src_at(t - start)) * 1000)
                pos = min(pos, int(c.out_point * 1000) - 1)
                if c.ramp != "None":
                    deck.set_rate(c.speed_at(t - start))
                deck.set_position(pos, playing, tolerance_ms=(250 if playing else (0 if exact else 15)))
        # preload the next clip so cuts and transitions start without a hiccup
        if active:
            nxt = active[-1][0] + 1
            if nxt < len(proj.clips) and t > proj.start_of(nxt) - 1.5:
                deck = decks[nxt % 2]
                if id(deck) not in used:
                    c = proj.clips[nxt]
                    deck.load(nxt, c)
                    if not c.still:
                        deck.set_position(int(c.in_point * 1000), False, tolerance_ms=50)
                    deck.container.setVisible(False)
                    deck.audio.setVolume(0)
                    used.add(id(deck))
        for d in decks:
            if id(d) not in used:
                d.release()
        # visuals + audio levels
        starts = dict(active)
        def vol(c, i):
            if c.muted or c.still or proj.main_muted:
                return 0.0
            return max(0.0, min(1.0, E.kf_value(c, "volume", t - starts[i], c.volume) * proj.main_volume))
        if len(active) == 2:
            (i0, _s0), (i1, s1) = active
            d = proj.transition_length(i0)
            p = (t - s1) / d if d > 0 else 1.0
            self.preview.apply_transition(proj.clips[i0].transition, p, decks[i0 % 2], decks[i1 % 2])
            decks[i0 % 2].audio.setVolume(vol(proj.clips[i0], i0) * (1 - p))
            decks[i1 % 2].audio.setVolume(vol(proj.clips[i1], i1) * p)
        elif len(active) == 1:
            i = active[0][0]
            decks[i % 2].reset_effect()
            decks[i % 2].container.setZValue(2)
            self.preview.flash.setVisible(False)
            decks[i % 2].audio.setVolume(vol(proj.clips[i], i))
        else:
            self.preview.flash.setVisible(False)
        for i, st in active:
            decks[i % 2].apply_motion(proj.clips[i], t - st)
            self._apply_live(decks[i % 2], proj.clips[i], self._adjust_above(-1, t))
            f = E.fade_gain(proj.clips[i], t - st)          # clip fade in / out (to black)
            if f < 1.0:
                ct = decks[i % 2].container
                ct.setOpacity(ct.opacity() * f)
                decks[i % 2].audio.setVolume(decks[i % 2].audio.volume() * f)
            if proj.main_hidden:                              # hidden main track: black, sound still plays
                decks[i % 2].container.setOpacity(0.0)
        self.render_tracks(t, playing, exact)
        self.render_music(t, playing)
        if playing:
            self.still_timer.stop()
            for d in list(decks) + list(self.preview.extra.values()):
                if d._clip is not None and d._clip.kind == "image" and E.needs_grade(d._clip) \
                        and not E.is_animated(d._clip.path):
                    continue          # a graded photo doesn't change while playing
                d.set_still(None)
        else:
            self.still_timer.start()
        self.preview.placeholder.setVisible(not active and not self.preview.extra)
        self.preview.show_offline(self._offline_at(t))
        if self._pdrag is None:
            self._update_sel_box()

    def set_compare(self, on: bool):
        """Before / after: the untouched source frame next to the edited picture (shown while paused)."""
        if on:
            self.pause()
            self._compare_frame()
            self.statusBar().showMessage("Compare: left = original, right = edited. Press \\ again to turn it off",
                                         4000)
        else:
            self.preview.show_original(None)

    def _compare_target(self):
        """(clip, source time) to compare: the selected clip if the playhead is on it, else the main clip."""
        ref = self.timeline.sel
        c = self.timeline.clip_of(ref) if ref is not None else None
        if c is not None and c.kind in ("video", "image"):
            local = self.t - self.clip_start(ref)
            if 0 <= local < c.duration:
                return c, c.src_at(local)
        act = self.project.active_at(self.t)
        if act:
            i, s0 = act[-1]
            c = self.project.clips[i]
            if c.kind in ("video", "image"):
                return c, c.src_at(self.t - s0)
        return None, 0.0

    def _compare_frame(self):
        c, src_t = self._compare_target()
        if c is None or B.is_offline(c):
            self.preview.show_original(None)
            return
        key = (c.path, round(src_t, 2))
        cache = self.__dict__.setdefault("_orig_cache", {})
        if key in cache:
            self.preview.show_original(cache[key])
            return
        if c.kind == "image" and not E.is_animated(c.path):
            pm = QPixmap(c.path)
            cache[key] = pm
            self.preview.show_original(pm)
            return
        out = os.path.join(tempfile.gettempdir(), f"clipforge_orig_{hashlib.md5(repr(key).encode()).hexdigest()[:12]}.png")
        proc = QProcess(self)

        def done(*_a):
            pm = QPixmap(out)
            if not pm.isNull():
                cache[key] = pm
                if len(cache) > 40:
                    cache.pop(next(iter(cache)))
                if self.compare_btn.isChecked() and not self.playing and self._compare_target()[0] is c:
                    self.preview.show_original(pm)
            try:
                os.remove(out)
            except OSError:
                pass
        proc.finished.connect(done)
        proc.start(E.find_ffmpeg(), ["-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-ss", f"{src_t:.3f}",
                                     "-i", os.path.abspath(c.path), "-frames:v", "1",
                                     "-vf", "scale=-2:'min(1080,ih)'", out])

    def _offline_at(self, t) -> list:
        """Names of the missing files that should be showing at time t."""
        P = self.project
        clips = [P.clips[i] for i, _s in P.active_at(t)]
        clips += [c for tr in P.tracks if not tr.hidden for c in tr.clips if c.start <= t < c.start + c.duration]
        return list(dict.fromkeys(os.path.basename(c.path) for c in clips if B.is_offline(c)))

    def offline_paths(self) -> list:
        P = self.project
        allc = P.clips + [c for tr in P.tracks for c in tr.clips]
        return sorted({c.path for c in allc if B.is_offline(c)})

    def relink_media(self, old: str | None = None):
        """Point clips at a file's new place. Other missing files found in the same new folder (same names)
        are relinked too, so moving a whole folder takes one pick."""
        missing = self.offline_paths()
        if not missing:
            self.statusBar().showMessage("No missing media — every file is where the project expects it", 3000)
            return
        old = old if old in missing else missing[0]
        name = os.path.basename(old)
        ext = os.path.splitext(name)[1]
        new, _ = QFileDialog.getOpenFileName(self, f"Where is “{name}” now?", self._project_dir() or
                                             os.path.dirname(old), f"{name} (*{ext});;All files (*.*)")
        if not new:
            return
        mapping = {old: new}
        folder = os.path.dirname(new)
        for m in missing:
            cand = os.path.join(folder, os.path.basename(m))
            if m not in mapping and os.path.isfile(cand):
                mapping[m] = cand
        n = self.apply_relink(mapping)
        left = len(self.offline_paths())
        self.statusBar().showMessage(f"Relinked {len(mapping)} file(s), {n} clip(s)"
                                     + (f" — {left} still missing" if left else ""), 5000)

    def apply_relink(self, mapping: dict) -> int:
        self.snapshot()
        P = self.project
        n = 0
        for c in P.clips + [c for tr in P.tracks for c in tr.clips]:
            if c.path in mapping:
                c.path = mapping[c.path]; n += 1
        if P.music_path in mapping:
            P.music_path = mapping[P.music_path]
        P.media = [mapping.get(m, m) for m in (P.media or [])]
        B.forget_offline()
        self.dirty = True
        self.import_files([p for p in mapping.values() if os.path.isfile(p)], front=False)
        self._refresh_all()
        self.reload_preview()
        return n

    # ---- direct editing on the preview: move / resize titles and overlays with the mouse
    def _overlay_rect(self, deck, c):
        """Where an overlay / title is drawn, in scene coordinates."""
        W, H = self.preview.W, self.preview.H
        if c.kind == "text":
            r = deck.tfill.path().boundingRect()
            if c.text_box:
                r = deck.tbox.rect()
            return deck.tgroup.mapRectToScene(r.adjusted(-6, -6, 6, 6)) if r.width() > 0 else None
        if c.kind == "image":
            pm = deck._src_pm
            sw, sh = (pm.width(), pm.height()) if not pm.isNull() else (W, H)
        else:
            sw, sh = (c.src_w, c.src_h) if c.src_w and c.src_h else (W, H)
        if c.rotation % 360 in (90, 270):
            sw, sh = sh, sw
        if c.cropped:
            sw *= max(0.05, 1 - c.crop_l - c.crop_r)
            sh *= max(0.05, 1 - c.crop_t - c.crop_b)
        if sw <= 0 or sh <= 0:
            return None
        k = min(W / sw, H / sh)
        r = QRectF((W - sw * k) / 2, (H - sh * k) / 2, sw * k, sh * k)
        return deck.container.mapRectToScene(r)

    def _preview_items(self):
        """[(ref, deck, clip, rect)] of titles / overlays visible now, topmost first."""
        out = []
        proj = self.project
        for (ti, ci), deck in self.preview.extra.items():
            if not deck.container.isVisible() or ti >= len(proj.tracks) or ci >= len(proj.tracks[ti].clips):
                continue
            c = proj.tracks[ti].clips[ci]
            if c.kind in ("audio",) or proj.tracks[ti].kind != "video":
                continue
            r = self._overlay_rect(deck, c)
            if r is not None:
                out.append(((ti, ci), deck, c, r))
        out.sort(key=lambda x: -x[1].container.zValue())
        return out

    def _update_sel_box(self):
        ref = self.timeline.sel
        rect = None
        if ref is not None and ref[0] >= 0:
            for r_, _d, _c, rect_ in self._preview_items():
                if r_ == tuple(ref):
                    rect = rect_; break
        self.preview.show_selection(rect)
        c = self.timeline.clip_of(ref) if ref is not None and ref[0] >= 0 else None
        self.preview.show_path(c if c is not None and c.kind != "audio" and self.motion_paths_on() else None)

    def _toggle_paths(self):
        self._paths_on = self.paths_act.isChecked()
        self._update_sel_box()

    def motion_paths_on(self):
        return getattr(self, "_paths_on", True)

    def _set_key_xy(self, c, kt, x, y):
        """Move the motion-path point at clip time kt: x and y keyframes there (made if missing)."""
        for prop, attr, v in (("x", "pip_x", x), ("y", "pip_y", y)):
            keys = (c.keyframes or {}).get(prop)
            if not keys:
                c.keyframes = c.keyframes or {}
                base = getattr(c, attr)
                c.keyframes[prop] = keys = [[0.0, base, "smooth"]] if kt > 0.04 else []
            for k in keys:
                if abs(k[0] - kt) < 0.006:
                    k[1] = v; break
            else:
                ease = E.key_ease(next((k for k in reversed(sorted(keys)) if k[0] < kt), [0, 0, "smooth"]))
                keys.append([round(kt, 3), v] + ([] if ease == "linear" else [ease]))
                keys.sort(key=lambda k: k[0])

    def _handle_at(self, rect, pt):
        tol = 9 * self.preview.px()
        for i, p in enumerate((rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight())):
            if abs(p.x() - pt.x()) <= tol and abs(p.y() - pt.y()) <= tol:
                return i
        return -1

    @staticmethod
    def _set_animated(c, prop, attr, val, local):
        """Set a value; when it is animated, set (or add) the keyframe at the playhead instead."""
        if E.has_kf(c, prop):
            keys = c.keyframes[prop]
            for k in keys:
                if abs(k[0] - local) < 0.04:
                    k[1] = val; break
            else:
                keys.append([round(max(0.0, local), 3), val, "smooth"]); keys.sort(key=lambda k: k[0])
        else:
            setattr(c, attr, val)

    def preview_press(self, pt, e):
        if e.button() != Qt.LeftButton or not self.project.clips and not self.project.tracks:
            return False
        items = self._preview_items()
        sel = tuple(self.timeline.sel) if self.timeline.sel is not None else None
        kt = self.preview.path_key_at(pt) if self.preview.path_item.isVisible() else None
        if kt is not None and sel is not None:          # a ◆ of the motion path: drag it
            c = self.timeline.clip_of(sel)
            if c is not None:
                if self.playing:
                    self.pause()
                self._pdrag = dict(mode="pathkey", ref=sel, clip=c, kt=kt, start=QPointF(pt), moved=False,
                                   x=E.kf_value(c, "x", kt, c.pip_x), y=E.kf_value(c, "y", kt, c.pip_y),
                                   deck=self.preview.extra.get(sel))
                self.preview.viewport().setCursor(Qt.ClosedHandCursor)
                return True
        hit = None
        for it in items:                    # a corner handle of the selected item wins
            if it[0] == sel and self._handle_at(it[3], pt) >= 0:
                hit, mode = it, "scale"; break
        if hit is None:
            for it in items:
                if it[3].contains(pt):
                    hit, mode = it, "move"; break
        if hit is None:
            # clicking the main picture selects the main clip under the playhead
            if self.project.clips and QRectF(0, 0, self.preview.W, self.preview.H).contains(pt):
                idx, _st = self.project.clip_at(self.t)
                if idx >= 0 and self.timeline.sel != (-1, idx):
                    self.timeline.sel = (-1, idx)
                    self._selection_changed()
            return True
        if self.playing:
            self.pause()
        ref, deck, c, rect = hit
        if self.timeline.sel is None or tuple(self.timeline.sel) != ref:
            self.timeline.sel = ref
            self._selection_changed()
        local = self.t - c.start
        self._pdrag = dict(mode=mode, ref=ref, deck=deck, clip=c, start=QPointF(pt), local=local, moved=False,
                           x=E.kf_value(c, "x", local, c.pip_x), y=E.kf_value(c, "y", local, c.pip_y),
                           s=E.kf_value(c, "scale", local, c.pip_scale), size=c.text_size,
                           centre=rect.center())
        self.preview.viewport().setCursor(Qt.ClosedHandCursor if mode == "move" else Qt.SizeFDiagCursor)
        return True

    def preview_move(self, pt, e):
        d = self._pdrag
        if d is None:
            # hover feedback
            cur = Qt.ArrowCursor
            sel = tuple(self.timeline.sel) if self.timeline.sel is not None else None
            if self.preview.path_item.isVisible() and self.preview.path_key_at(pt) is not None:
                self.preview.viewport().setCursor(Qt.SizeAllCursor)
                return False
            for ref, _deck, _c, rect in self._preview_items():
                if ref == sel and self._handle_at(rect, pt) >= 0:
                    cur = Qt.SizeFDiagCursor; break
                if rect.contains(pt):
                    cur = Qt.OpenHandCursor; break
            self.preview.viewport().setCursor(cur)
            return False
        W, H = self.preview.W, self.preview.H
        dx, dy = pt.x() - d["start"].x(), pt.y() - d["start"].y()
        if not d["moved"]:
            if abs(dx) + abs(dy) < 3 * self.preview.px():
                return True
            self.snapshot()
            d["moved"] = True
        if d["mode"] == "pathkey":
            c = d["clip"]
            self._set_key_xy(c, d["kt"], round(max(-0.5, min(1.5, d["x"] + dx / W)), 4),
                             round(max(-0.5, min(1.5, d["y"] + dy / H)), 4))
            if d["deck"] is not None:
                self._redraw_item(d["deck"], c)
            self.preview.show_path(c)
            return True
        c, local = d["clip"], d["local"]
        if d["mode"] == "move":
            x, y = d["x"] + dx / W, d["y"] + dy / H
            snap = 10 * self.preview.px()
            # snap the centre to the middle of the frame
            cx = d["centre"].x() + dx; cy = d["centre"].y() + dy
            sx = abs(cx - W / 2) < snap and not (e.modifiers() & Qt.AltModifier)
            sy = abs(cy - H / 2) < snap and not (e.modifiers() & Qt.AltModifier)
            if sx:
                x += (W / 2 - cx) / W
            if sy:
                y += (H / 2 - cy) / H
            self.preview.show_guides(sx, sy)
            self._set_animated(c, "x", "pip_x", round(max(-0.5, min(1.5, x)), 4), local)
            self._set_animated(c, "y", "pip_y", round(max(-0.5, min(1.5, y)), 4), local)
        else:
            ctr = d["centre"]
            d0 = max(1.0, ((d["start"].x() - ctr.x()) ** 2 + (d["start"].y() - ctr.y()) ** 2) ** 0.5)
            d1 = ((pt.x() - ctr.x()) ** 2 + (pt.y() - ctr.y()) ** 2) ** 0.5
            self._scale_item(c, d["s"], d["size"], d1 / d0, local)
        self._redraw_item(d["deck"], c)
        return True

    def _scale_item(self, c, s0, size0, ratio, local):
        if c.kind == "text" and not E.has_kf(c, "scale"):
            c.text_size = int(max(8, min(600, round(size0 * ratio))))
        else:
            self._set_animated(c, "scale", "pip_scale", round(max(0.05, min(4.0, s0 * ratio)), 4), local)

    def _redraw_item(self, deck, c):
        local = self.t - c.start
        deck.apply_pip(c, local)
        if c.kind == "text":
            deck.text_frame(c, local)
        r = self._overlay_rect(deck, c)
        self.preview.show_selection(r)
        if self.preview.path_item.isVisible() or E.has_kf(c, "x") or E.has_kf(c, "y"):
            self.preview.show_path(c if self.motion_paths_on() else None)

    def preview_release(self, pt, e):
        d = self._pdrag
        if d is None:
            return False
        self._pdrag = None
        self.preview.show_guides(False, False)
        self.preview.viewport().setCursor(Qt.OpenHandCursor)
        if d["moved"]:
            self._after_preview_edit()
        return True

    def _after_preview_edit(self):
        self.dirty = True
        self._update_title()
        self._show_props()
        self.timeline.update()
        self.render(self.t, False, exact=True)

    def preview_double(self, pt, e):
        for ref, _deck, c, rect in self._preview_items():
            if rect.contains(pt):
                if c.kind == "text":
                    self.timeline.sel = ref
                    self._selection_changed()
                    self.props.show_tab("Text")
                    ed = getattr(self.props, "text", None)
                    if ed is not None:
                        ed.setFocus(); ed.selectAll()
                return True
        return False

    def preview_wheel(self, pt, e):
        if e.modifiers() & Qt.ControlModifier:
            return False
        for ref, deck, c, rect in self._preview_items():
            if rect.contains(pt):
                if self.playing:
                    self.pause()
                if time.monotonic() - self._wheel_snap > 0.8:
                    self.snapshot()           # one undo step per burst of wheel turns
                self._wheel_snap = time.monotonic()
                if self.timeline.sel is None or tuple(self.timeline.sel) != ref:
                    self.timeline.sel = ref
                    self._selection_changed()
                local = self.t - c.start
                ratio = 1.06 ** (e.angleDelta().y() / 120.0)
                self._scale_item(c, E.kf_value(c, "scale", local, c.pip_scale), c.text_size, ratio, local)
                self._redraw_item(deck, c)
                self._wheel_timer = getattr(self, "_wheel_timer", None) or QTimer(
                    self, singleShot=True, interval=350, timeout=self._after_preview_edit)
                self._wheel_timer.start()
                return True
        return False

    def render_tracks(self, t, playing, exact):
        """Overlay video tracks and audio tracks: one player per visible clip."""
        proj = self.project
        pv = self.preview
        wanted = {}
        for ti, ci, c in proj.track_clips_at(t, lookahead=1.5):
            tr = proj.tracks[ti]
            if tr.kind == "video" and tr.hidden:
                continue
            if c.kind == "adjust":          # no picture of its own: it grades the decks below (see _apply_live)
                continue
            if tr.kind == "audio" and tr.muted:
                continue
            wanted[(ti, ci)] = c
        for key in list(pv.extra):
            if key not in wanted:
                pv.free_overlay(key)
        fades = {}
        for (ti, ci), c in wanted.items():
            deck = pv.overlay_deck((ti, ci))
            if deck is None:
                continue
            tr = proj.tracks[ti]
            deck.load((ti, ci), c)
            deck.mask_local = t - c.start
            live = c.start <= t < c.start + c.duration
            if not c.still:
                local = max(0.0, t - c.start) if live else 0.0
                pos = min(int((c.src_at(local)) * 1000), int(c.out_point * 1000) - 1)
                if c.ramp != "None":
                    deck.set_rate(c.speed_at(local))
                deck.set_position(pos, playing and live,
                                  tolerance_ms=(250 if playing else (0 if exact else 15)))
            show = live and tr.kind == "video" and c.kind != "audio"
            if show:
                deck.apply_pip(c, t - c.start)
                post = self._adjust_above(ti, t)
                self._apply_live(deck, c, post)
                if c.kind == "text":
                    deck.text_lut = self._lut_for(c, post) if post else None
                    if post and deck.text_lut is None and not playing and \
                            E.grade_key(c, post) in getattr(self, "_lut_pending", ()):    # its colour table is on the way
                        QTimer.singleShot(500, lambda: None if self.playing else self.render(self.t, False))
                    deck.text_frame(c, t - c.start)
                f = E.fade_gain(c, t - c.start)
                if f < 1.0:
                    deck.container.setOpacity(deck.container.opacity() * f)
                # higher tracks sit on top; within a track, later clips on top
                deck.container.setZValue(10 + ti + ci * 0.001)
            deck.container.setVisible(show)
            audible = live and not tr.muted and not c.muted and not c.still
            v = max(0.0, min(1.0, E.kf_value(c, "volume", t - c.start, c.volume))) if audible else 0.0
            if audible and tr.kind == "audio" and tr.duck:
                v *= E.duck_gain(proj, t)
            if audible:
                v *= E.fade_gain(c, t - c.start)
            deck.audio.setVolume(v)
            fades[(ti, ci)] = deck
        # transitions between clips on a track (where the two overlap)
        for ti, tr in enumerate(proj.tracks):
            if tr.kind != "video" or tr.hidden:
                continue
            for ci in range(len(tr.clips) - 1):
                d = proj.track_transition_length(ti, ci)
                b = tr.clips[ci + 1]
                if d <= 0 or not (b.start <= t < b.start + d):
                    continue
                od, idk = pv.extra.get((ti, ci)), pv.extra.get((ti, ci + 1))
                if od is None or idk is None or not od.container.isVisible() or not idk.container.isVisible():
                    continue
                p = (t - b.start) / d
                pv.apply_layer_transition(tr.clips[ci].transition, p, od, idk)
                ao, ai = fades.get((ti, ci)), fades.get((ti, ci + 1))
                if ao is not None and not tr.muted:
                    ao.audio.setVolume(ao.audio.volume() * (1 - p))
                if ai is not None and not tr.muted:
                    ai.audio.setVolume(ai.audio.volume() * p)

    def render_music(self, t, playing):
        """Background music bed in the preview (looped, with ducking and the end fade)."""
        proj = self.project
        mp = self.music_player
        if (not proj.music_path or not os.path.isfile(proj.music_path) or t >= proj.duration
                or proj.music_muted):
            if mp.playbackState() == QMediaPlayer.PlayingState:
                mp.pause()
            self.music_out.setVolume(0)
            return
        url = QUrl.fromLocalFile(proj.music_path)
        if mp.source() != url:
            mp.setSource(url)
        mdur = mp.duration() / 1000.0
        tm = t + max(0.0, proj.music_offset)
        pos = tm % mdur if mdur > 0.5 else tm
        vol = proj.music_volume * E.duck_gain(proj, t)
        if proj.music_fade_in > 1e-3:
            vol *= max(0.0, min(1.0, t / proj.music_fade_in))
        if proj.music_fade_out > 0:
            vol *= max(0.0, min(1.0, (proj.duration - t) / proj.music_fade_out))
        self.music_out.setVolume(max(0.0, min(1.0, vol)))
        if playing:
            if mp.playbackState() != QMediaPlayer.PlayingState:
                mp.setPosition(int(pos * 1000)); mp.play()
            elif abs(mp.position() / 1000.0 - pos) > 0.3:
                mp.setPosition(int(pos * 1000))
        else:
            if mp.playbackState() == QMediaPlayer.PlayingState:
                mp.pause()

    # ---- live colour while playing: the clip's grade as a lookup table applied to every frame
    def _lut_for(self, c, post=()):
        """The clip's colour LUT (with any adjustment layers above it) if it is ready; otherwise start making
        it (in the background)."""
        key = E.grade_key(c, post)
        if key in self._luts:
            return self._luts[key]
        self._luts[key] = None
        cc = c.copy()
        import threading
        pending = self.__dict__.setdefault("_lut_pending", set())
        pending.add(key)

        def work():
            try:
                lut = E.grade_lut(cc, post)
            except Exception as ex:
                log(f"grade LUT failed: {ex}"); lut = None
            pending.discard(key)
            if lut is not None:
                if len(self._luts) > 30:
                    self._luts.pop(next(iter(self._luts)), None)
                self._luts[key] = lut
        threading.Thread(target=work, daemon=True).start()
        return None

    def _apply_live(self, deck, c, post=()):
        if c.kind == "video" and E.video_alpha(c.path) and not (E.needs_grade(c) or post):
            deck.set_live_grade(True)      # draws the frames itself, to keep a transparent video see-through
        elif c.kind == "video" and (E.needs_grade(c) or post):
            only_mask = not post and not E.needs_grade(dataclasses.replace(c, mask="None", bg_remove=False))
            lut = True if only_mask else self._lut_for(c, post)
            if lut is not None:
                deck.set_live_grade(lut)
        else:
            deck.set_live_grade(None)

    def _paused_refresh(self):
        """Playhead came to rest: exact graded frame, and look previews of this frame."""
        self.update_still()
        if self.playing:
            return
        if self.compare_btn.isChecked():
            self._compare_frame()
        if self.side_stack.isVisible() and self.side_btns["Filters"][0].isChecked():
            self._filter_thumbs()
        if self.props.clip is not None:
            self.props._look_thumbs_for(self.props.clip)

    # ---- graded still while paused (looks, LUTs, colour, green screen)
    def update_still(self):
        """When paused on a clip with colour work, ask ffmpeg for the exact graded frame."""
        if self.playing:
            return
        t = self.t if getattr(self, "_hover_t", None) is None else self._hover_t
        proj = self.project
        jobs = []
        for idx, st in proj.active_at(t) if proj.clips else []:
            c = proj.clips[idx]
            jobs.append((self.preview.decks[idx % 2], c, c.src_at(t - st), self._adjust_above(-1, t)))
        for (ti, ci), deck in self.preview.extra.items():
            if ti < len(proj.tracks) and ci < len(proj.tracks[ti].clips):
                c = proj.tracks[ti].clips[ci]
                if c.start <= t < c.start + c.duration:
                    jobs.append((deck, c, c.src_at(t - c.start), self._adjust_above(ti, t)))
        for deck, c, src_t, post in jobs:
            if not (E.needs_grade(c) or (post and c.kind in ("video", "image"))):
                deck.set_still(None)
                continue
            if E.has_kf(c, "mask_x") or E.has_kf(c, "mask_y"):
                lt = c.local_at(src_t)
                c = dataclasses.replace(c, mask_x=E.kf_value(c, "mask_x", lt, c.mask_x),
                                        mask_y=E.kf_value(c, "mask_y", lt, c.mask_y), keyframes={})
            if E.has_cutout(c) and not c.bg_color and deck in self.preview.decks:
                c = dataclasses.replace(c, bg_color="#000000")
            key = (repr(sorted(c.__dict__.items())), round(src_t, 2) if c.kind != "image" else
                   (round(E.gif_time(c.path, src_t), 2) if E.is_animated(c.path) else 0),
                   tuple((repr(sorted(a.__dict__.items())), amt) for a, amt in post))
            if deck.still_key == key:
                continue
            pm = self._still_cache.get(key)
            if pm is not None:
                self._still_cache[key] = self._still_cache.pop(key)     # most recently used goes last
                deck.set_still(pm, key)
                continue
            self._request_still(deck, c, src_t, key, post)

    def _request_still(self, deck, c, src_t, key, post=()):
        if key in self._still_pending:
            return
        out = os.path.join(tempfile.gettempdir(), f"clipforge_still_{hashlib.md5(repr(key).encode()).hexdigest()[:12]}.png")
        try:
            args, wd = E.still_command(c, src_t, out, post=post)
        except Exception as ex:
            log(f"still failed: {ex}"); return
        proc = QProcess(self)
        proc.setWorkingDirectory(wd)
        self._still_pending[key] = proc

        def done(code, _st):
            self._still_pending.pop(key, None)
            shutil.rmtree(wd, ignore_errors=True)        # its temporary working folder
            if code != 0 or not os.path.isfile(out):
                try:
                    log("graded still failed: " + bytes(proc.readAllStandardError()).decode("utf-8", "replace")[-600:])
                except RuntimeError:
                    pass
                return
            pm = QPixmap(out)
            try: os.remove(out)
            except OSError: pass
            if pm.isNull():
                return
            if len(self._still_cache) > 40:
                self._still_cache.pop(next(iter(self._still_cache)))
            self._still_cache[key] = pm
            if not self.playing:
                try:
                    self.update_still()
                except RuntimeError:      # the window closed while ffmpeg was working
                    pass
        proc.finished.connect(done)
        _on_start_fail(proc, lambda: done(-1, None))
        proc.start(args[0], args[1:])

    def seek(self, t: float):
        t = max(0.0, min(t, self.project.duration))
        self.t = t
        self._clock_ref = (time.monotonic(), t)
        if getattr(self, "_hover_t", None) is not None:      # the playhead wins until the mouse moves again
            self._hover_t = None
            self._drop_stale_stills()
        self.render(t, self.playing, exact=not self.playing)
        self._update_time()

    def step(self, frames):
        self.pause()
        self.seek(self.t + frames / max(1, self.project.fps))

    def toggle_play(self):
        if self.playing or getattr(self, "_rev_rate", 0):
            self.pause()
        else:
            self.play()

    def play(self):
        if self.project.duration <= 0:
            return
        self._stop_reverse()
        if self.t >= self.project.duration - 0.05:
            self.t = 0.0
        if getattr(self, "loop_play", False):
            a, b = self._loop_range()
            if not (a <= self.t < b - 0.05):
                self.t = a
        self.playing = True
        self.play_btn.setIcon(make_icon("pause"))
        self.preview.show_original(None)          # compare shows while paused
        self._clock_ref = (time.monotonic(), self.t)
        if self._rp_ready():
            self._rp_enter()
        self.render(self.t, True, exact=True)
        self.tick.start()

    def pause(self):
        self._stop_reverse()
        was = self.playing
        self.playing = False
        self.play_btn.setIcon(make_icon("play"))
        self.tick.stop()
        self.level_meter.reset()
        if was:
            self.render(self.t, False)

    def _on_tick(self):
        if self.project.duration <= 0:
            self.pause(); return
        t0, base = self._clock_ref
        t = base + (time.monotonic() - t0)
        # if the main clip's media is still loading, hold the clock so audio/video don't jump
        act = self.project.active_at(self.t)
        idx = act[-1][0] if act else -1
        deck = self.preview.decks[idx % 2] if idx >= 0 else None
        if self._rp_using:
            deck, idx = self._rp_deck, -1
        if deck is not None and (idx < 0 or self.project.clips[idx].kind != "image") and deck.pending_pos is not None:
            self._clock_ref = (time.monotonic(), self.t)
            return
        if getattr(self, "loop_play", False):
            a, b = self._loop_range()
            if t >= b:
                self._clock_ref = (time.monotonic(), a)
                self.t = a
                self.render(a, True, exact=True)
                self._update_time()
                return
        if t >= self.project.duration:
            self.t = self.project.duration
            self.pause()
            self.seek(self.project.duration)
            return
        self.t = t
        self.render(t, True)
        self._update_time()
        self._meter()

    def _meter(self):
        """Feed the level meter from the waveforms of what sounds under the playhead."""
        try:
            pk, rms = E.level_at(self.project, self.t, lambda p: B.WAVES.get(p) if B.WAVES is not None else None)
        except Exception:
            pk = rms = 0.0
        self.level_meter.set_level(pk, rms)

    def clip_start(self, ref):
        if ref is None:
            return 0.0
        if ref[0] == -1:
            return self.project.start_of(ref[1]) if ref[1] < len(self.project.clips) else 0.0
        c = self.timeline.clip_of(ref)
        return c.start if c is not None else 0.0

    def _update_time(self):
        if self.props.clip is not None:
            self.props.set_time(self.t - self.clip_start(self.timeline.sel))
            cw = getattr(self, "curves_win", None)
            if cw is not None and cw.isVisible() and cw.clip is self.props.clip:
                cw.set_time(self.t - self.clip_start(self.timeline.sel))
        self.timeline.playhead = self.t
        if not self.timeline._drag:      # don't fight the user while they drag in the timeline
            self.timeline.ensure_visible(self.t)
        self.timeline.playhead_changed()
        dur = self.project.duration
        self.time_lbl.setText(f"{fmt_time(self.t)} / {fmt_time(dur)}")
        if not self.scrub.isSliderDown():
            self.scrub.blockSignals(True)
            self.scrub.setRange(0, max(1, int(dur * 1000)))
            self.scrub.setValue(int(self.t * 1000))
            self.scrub.blockSignals(False)

    # ---------------------------------------------------------------- project files
    def _confirm_discard(self) -> bool:
        if not self.dirty or self.project.duration <= 0:
            return True
        r = QMessageBox.question(self, APP_NAME, "Save changes to the current project?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save_project()
        return r == QMessageBox.Discard

    def new_project(self):
        if not self._confirm_discard():
            return
        self.pause()
        self.project.__dict__.update(E.Project(**PF.new_project_defaults(self.settings)).__dict__)
        self.preview.set_canvas(self.project.width, self.project.height)
        self._sync_canvas_btn()
        self.project_path = None
        self.undo_stack.clear(); self.redo_stack.clear()
        self.dirty = False
        self.timeline.selected = -1
        self.t = 0
        self._refresh_all()
        self.clear_autosave()

    def _import_project_media(self, p, clip_media):
        """Fill the bin for an opened project in the order it was saved, then any other media its clips use."""
        order = [m for m in (p.media or []) if isinstance(m, str)]
        seen = set(order)
        order += sorted({m for m in clip_media if m not in seen})
        self.import_files([m for m in dict.fromkeys(order) if os.path.exists(m) and not self._is_internal(m)],
                          front=False)

    def open_project(self, path=None):
        if not self._confirm_discard():
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open project", self._project_dir(),
                                                  "ClipForge project (*.cfproj);;JSON (*.json)")
        if not path:
            return
        try:
            p = E.Project.load(path)
        except Exception as ex:
            QMessageBox.critical(self, "Open failed", str(ex)); return
        media = [c.path for c in p.clips + [c for t in p.tracks for c in t.clips] if c.kind != "text"]
        missing = sorted({m for m in media if not os.path.exists(m)})
        self.pause()
        self.project.__dict__.update(p.__dict__)
        self.project_path = path
        self._remember_recent(path)
        if getattr(self, "home", None) is not None:
            self.home.hide()
        self.undo_stack.clear(); self.redo_stack.clear()
        self.dirty = False
        self._import_project_media(p, media)
        self.timeline.selected = 0 if p.clips else -1
        self.t = 0
        self._refresh_all()
        self.timeline.zoom_to_fit()
        if missing and "--selftest" in sys.argv:
            log(f"missing media: {missing}")
        elif missing:
            B.forget_offline()
            box = QMessageBox(QMessageBox.Warning, "Missing media",
                              f"{len(missing)} file(s) this project uses could not be found. Their clips are marked "
                              "“Media offline” in red.\n\n" + "\n".join(missing[:12])
                              + ("\n…" if len(missing) > 12 else ""), parent=self)
            find = box.addButton("Find them…", QMessageBox.AcceptRole)
            box.addButton("Later", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is find:
                self.relink_media(missing[0])

    def save_project(self, save_as=False) -> bool:
        path = self.project_path
        if save_as or not path:
            path, _ = QFileDialog.getSaveFileName(
                self, "Save project", os.path.join(self._project_dir(), self._default_name() + ".cfproj")
                if getattr(self.project, "name", "") else self._project_dir(), "ClipForge project (*.cfproj)")
            if not path:
                return False
            if not path.lower().endswith((".cfproj", ".json")):
                path += ".cfproj"
        try:
            self.project.media = self.bin.ordered_paths()
            if PF.get(self.settings, "save_backup") and os.path.isfile(path):
                try:
                    shutil.copy2(path, path + ".bak")       # the previous save, one step back
                except OSError as ex:
                    log(f"backup copy failed: {ex}")
            self.project.save(path)
        except Exception as ex:
            QMessageBox.critical(self, "Save failed", str(ex)); return False
        self.project_path = path
        self.dirty = False
        self._update_title()
        self._remember_recent(path)
        try:
            if self.project.clips or self.project.tracks:
                HM.save_thumb(path, self.preview.viewport().grab())
        except Exception as ex:
            log(f"project picture: {ex}")
        self.clear_autosave()
        self.statusBar().showMessage(f"Saved {path}", 3000)
        self.saved_lbl.setText("✓  Saved " + time.strftime("%H:%M"))
        return True

    def closeEvent(self, e):
        if getattr(self, "_bg_export", None) is not None:
            if QMessageBox.question(self, APP_NAME, "An export is still running. Stop it and quit?") != QMessageBox.Yes:
                e.ignore(); return
            self._bg_export.canceled.emit()
        if self._confirm_discard():
            self.clear_autosave()
            self._rp_init(); self._rp_stop_job()
            if PF.get(self.settings, "proxies_on_exit"):
                try:
                    self._proxy_queue.clear()
                    if self._proxy_proc is not None:
                        self._proxy_proc.kill(); self._proxy_proc.waitForFinished(2000)
                    for d in self.preview.decks:
                        d.player.stop()
                    for f in os.listdir(self.proxy_dir()):
                        PF._remove(os.path.join(self.proxy_dir(), f))
                except Exception as ex:
                    log(f"deleting proxies on exit: {ex}")
            for d in self.preview.decks:
                d.player.stop()
            e.accept()
        else:
            e.ignore()

    # ---------------------------------------------------------------- export
    def save_frame(self):
        if not self.project.clips:
            return
        idx, start = self.project.clip_at(self.t)
        c = self.project.clips[idx]
        src_t = c.src_at(self.t - start)
        path, _ = QFileDialog.getSaveFileName(self, "Save frame", "frame.png", "PNG (*.png);;JPEG (*.jpg)")
        if path:
            ok = E.export_frame(c, src_t, path)
            self.statusBar().showMessage("Frame saved" if ok else "Could not save frame", 3000)

    def export(self):
        if self.project.duration <= 0:
            QMessageBox.information(self, APP_NAME, "Add some clips to the timeline first.")
            return
        self.pause()
        dlg = ExportDialog(self.project, self, self.gpu_encoders, name=self._default_name(),
                           folder=self.settings.value("export_dir", "") or os.path.expanduser("~/Videos"))
        if not PF.get(self.settings, "gpu_encode"):
            i = dlg.enc.findText("CPU (x264)")
            if i >= 0:
                dlg.enc.setCurrentIndex(i)
        if dlg.exec() != QDialog.Accepted:
            return
        if getattr(self, "_bg_export", None) is not None and not dlg.queued:
            QMessageBox.information(self, APP_NAME, "An export is already running — wait for it to finish, "
                                    "or cancel it in the status bar (or use Add to queue).")
            return
        fmt, w, h, fps, quality = dlg.values()
        encoder = dlg.encoder()
        opts = {"hevc": dlg.hevc(), "target_mb": dlg.target_mb(), "background": dlg.background()}
        if abs(dlg.loudness() - self.project.loudness) > 0.01:
            self.project.loudness = dlg.loudness(); self.dirty = True
        out = dlg.out_path()
        try:
            os.makedirs(os.path.dirname(out), exist_ok=True)
        except OSError as ex:
            QMessageBox.warning(self, APP_NAME, f"Can't save in that folder:\n{ex}")
            return
        self.settings.setValue("export_dir", os.path.dirname(out))
        proj = copy.deepcopy(self.project)
        proj.width, proj.height, proj.fps = w, h, fps
        if dlg.fill_blur():
            proj.bg_fill = "blur"
        if dlg.queued:
            label = f"{fmt}" + ("" if fmt == "MP3 (audio)" else f" · {w}×{h} · {fps} fps · {quality}")
            self._queue_job(proj, out, fmt, quality, encoder, opts["hevc"], opts["target_mb"], label)
            self.export_queue()
            return
        self.run_export(proj, out, fmt, quality, encoder, **opts)

    # ---- export queue
    def export_queue(self):
        if getattr(self, "queue_win", None) is None:
            folder = self.settings.value("export_dir", os.path.expanduser("~/Videos"))
            self.queue_win = ExportQueueDialog(self, folder)
            self.queue_win.startRequested.connect(self.start_queue)
            self.queue_win.stopRequested.connect(lambda: setattr(self, "_queue_stop", True))
            self.queue_win.removeRequested.connect(self._queue_remove)
            self.queue_win.clearDoneRequested.connect(self._queue_clear_done)
            self.queue_win.addPresetsRequested.connect(self.queue_presets)
        self._queue_show()
        self.queue_win.show(); self.queue_win.raise_()
        return self.queue_win

    def _queue_show(self):
        if getattr(self, "queue_win", None) is not None:
            self.queue_win.set_jobs(self.export_jobs, self._queue_running)

    def _queue_job(self, proj, out, fmt, quality, encoder, hevc, target_mb, label):
        self.export_jobs.append({"proj": proj, "out": out, "fmt": fmt, "quality": quality, "encoder": encoder,
                                 "hevc": hevc, "target_mb": target_mb, "label": label, "status": "Waiting"})
        self._queue_show()
        self.statusBar().showMessage(f"Added to the export queue ({len(self.export_jobs)} in the queue)", 3000)

    def queue_presets(self, names, folder):
        """One queued export per platform preset, all of the project as it is now."""
        if self.project.duration <= 0:
            self.statusBar().showMessage("Add some clips to the timeline first", 3000)
            return
        folder = folder or self.settings.value("export_dir", os.path.expanduser("~/Videos"))
        os.makedirs(folder, exist_ok=True)
        base = self._default_name()
        for name in names:
            pr = EXPORT_PRESETS.get(name)
            if not pr:
                continue
            fmt, res, fps, q = pr
            proj = copy.deepcopy(self.project)
            if res:
                proj.width, proj.height = RESOLUTIONS[res]
                if abs(proj.width / proj.height - self.project.width / max(1, self.project.height)) > 0.05:
                    proj.bg_fill = "blur" if self.project.bg_fill != "black" else proj.bg_fill
            if fps:
                proj.fps = fps
            if name.startswith(("YouTube", "TikTok", "Instagram", "WhatsApp")):
                proj.loudness = -14.0
            ext = E.FORMATS[fmt]["ext"]
            safe = "".join(ch if ch.isalnum() or ch in " -_" else " " for ch in name).split()
            out = os.path.join(folder, f"{base} - {' '.join(safe)}{ext}")
            label = f"{name} · " + (f"{proj.width}×{proj.height}" if fmt != "MP3 (audio)" else "audio")
            self._queue_job(proj, out, fmt, q, "", False, 16.0 if name.startswith("WhatsApp") else 0.0, label)

    def _queue_remove(self, rows):
        for r in sorted(rows, reverse=True):
            if 0 <= r < len(self.export_jobs) and self.export_jobs[r]["status"] != "Rendering…":
                del self.export_jobs[r]
        self._queue_show()

    def _queue_clear_done(self):
        self.export_jobs = [j for j in self.export_jobs if j["status"] in ("Waiting", "Rendering…")]
        self._queue_show()

    def start_queue(self, on_all_done=None):
        if self._queue_running:
            return
        if getattr(self, "_bg_export", None) is not None:
            self.statusBar().showMessage("Another export is running — start the queue when it has finished", 4000)
            return
        self._queue_stop = False
        self._queue_all_done = on_all_done
        self._queue_next()

    def _queue_next(self):
        job = None if self._queue_stop else next((j for j in self.export_jobs if j["status"] == "Waiting"), None)
        if job is None:
            self._queue_running = False
            self._queue_show()
            done = sum(j["status"] == "Done" for j in self.export_jobs)
            self.statusBar().showMessage(f"Export queue finished: {done} file(s) saved", 5000)
            cb, self._queue_all_done = getattr(self, "_queue_all_done", None), None
            if cb is not None:
                cb()
            return
        self._queue_running = True
        job["status"] = "Rendering…"
        self._queue_show()
        os.makedirs(os.path.dirname(job["out"]) or ".", exist_ok=True)

        def done(ok, enc):
            job["status"] = "Done" if ok else ("Cancelled" if enc == "cancelled" else "Failed")
            QTimer.singleShot(0, self._queue_next)
        self.run_export(job["proj"], job["out"], job["fmt"], job["quality"], job["encoder"], on_finished=done,
                        hevc=job["hevc"], target_mb=job["target_mb"], background=True)

    def run_export(self, proj, out, fmt, quality, encoder="", on_finished=None, hevc=False, target_mb=0.0,
                   background=False):
        """Render with ffmpeg and a progress dialog (or a status-bar bar when `background`).
        A failed GPU encode is retried on the CPU."""
        try:
            steps, scratch = E.export_steps(proj, out, fmt, quality, encoder=encoder, hevc=hevc,
                                            target_mb=target_mb)
        except Exception as ex:
            QMessageBox.critical(self, "Export failed", str(ex)); return
        log(f"export {fmt} {proj.width}x{proj.height} encoder={encoder or 'cpu'} "
            f"in {len(steps)} step(s) -> {out}")

        total = max(proj.duration, 0.01)
        # progress weights: each section counts its length; joining (copying) counts a tenth of the video
        weights = [sec for _a, _w, sec in steps]
        if len(steps) > 1:
            weights[-1] = total * 0.1
        wsum = max(sum(weights), 1e-6)
        if background:
            prog = ExportProgress(self)
            self.statusBar().addPermanentWidget(prog)
            self._bg_export = prog
        else:
            prog = QProgressDialog("Rendering…", "Cancel", 0, 1000, self)
            prog.setWindowTitle("Exporting")
            prog.setWindowModality(Qt.WindowModal)
            prog.setMinimumDuration(0)
        prog.setValue(0)
        log_lines = []
        state = {"cancelled": False, "step": 0, "done_w": 0.0, "proc": None}
        started = time.monotonic()

        def cleanup():
            if scratch:
                shutil.rmtree(scratch, ignore_errors=True)

        def finish(code):
            try: prog.canceled.disconnect()   # closing a QProgressDialog emits canceled()
            except (RuntimeError, TypeError): pass
            prog.close()
            if background:
                self._bg_export = None
            cleanup()
            if state["cancelled"]:
                try: os.remove(out)
                except OSError: pass
                self.statusBar().showMessage("Export cancelled", 3000)
                if on_finished is not None:
                    on_finished(False, "cancelled")
                return
            if code == 0 and on_finished is not None:      # scripted export (self-test)
                self.last_export = out
                on_finished(True, encoder)
            elif code == 0:
                self.last_export = out
                took = time.monotonic() - started
                box = QMessageBox(QMessageBox.Information, "Export complete",
                                  f"Saved to:\n{out}\n\nRendered in {int(took)} s"
                                  + (" on the graphics card." if encoder else "."), parent=self)
                play_b = box.addButton("Play video", QMessageBox.AcceptRole)
                folder_b = box.addButton("Show in folder", QMessageBox.ActionRole)
                box.addButton(QMessageBox.Ok)
                box.exec()
                from PySide6.QtGui import QDesktopServices
                if box.clickedButton() is play_b:
                    QDesktopServices.openUrl(QUrl.fromLocalFile(out))
                elif box.clickedButton() is folder_b:
                    if sys.platform == "win32":
                        QProcess.startDetached("explorer.exe", ["/select,", os.path.normpath(out)])
                    else:
                        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(out)))
            elif encoder:
                log("GPU export failed, retrying on CPU:\n" + "".join(log_lines)[-2000:])
                self.statusBar().showMessage("Graphics-card export failed — retrying on the CPU…", 5000)
                self.run_export(proj, out, fmt, quality, "", on_finished, hevc=hevc, target_mb=target_mb,
                                background=background)
            elif on_finished is not None:
                log("export failed:\n" + "".join(log_lines)[-2000:])
                on_finished(False, encoder)
            else:
                tail = "".join(log_lines)[-2500:]
                head = "FFmpeg could not be started." if code == -1 else f"FFmpeg exited with code {code}."
                QMessageBox.critical(self, "Export failed", f"{head}\n\n{tail}")

        def start_step():
            n = state["step"]
            args, workdir, sec = steps[n]
            proc = QProcess(self)
            proc.setWorkingDirectory(workdir)
            state["proc"] = proc

            def on_out():
                for line in bytes(proc.readAllStandardOutput()).decode("utf-8", "replace").splitlines():
                    s = E.parse_progress_seconds(line.strip())
                    if s is None:
                        continue
                    frac = min(1.0, (state["done_w"] + weights[n] * min(1.0, s / max(sec, 0.01))) / wsum)
                    prog.setValue(int(frac * 1000))
                    el = time.monotonic() - started
                    eta = el / frac - el if frac > 0.02 else 0
                    where = min(total, frac * total)
                    part = ""
                    if len(steps) > 1:
                        part = (f"  ·  part {n + 1} of {len(steps) - 1}" if n < len(steps) - 1
                                else "  ·  joining the parts")
                    prog.setLabelText(f"Rendering {os.path.basename(out)}\n"
                                      f"{fmt_time(where, False)} / {fmt_time(total, False)}  ·  "
                                      f"{int(frac * 100)}%" + part + (f"  ·  ~{int(eta)}s left" if eta else ""))

            def on_err():
                log_lines.append(bytes(proc.readAllStandardError()).decode("utf-8", "replace"))
                del log_lines[:-40]

            def on_done(code, _status):
                state["proc"] = None
                if code == 0 and not state["cancelled"] and n + 1 < len(steps):
                    state["done_w"] += weights[n]
                    state["step"] = n + 1
                    log_lines.clear()
                    start_step()
                    return
                finish(code)

            def on_error(err):
                if err == QProcess.FailedToStart:     # no finished() follows: end the export here
                    log_lines.append(f"Could not start FFmpeg ({args[0]}): {proc.errorString()}")
                    state["proc"] = None
                    finish(-1)

            proc.readyReadStandardOutput.connect(on_out)
            proc.readyReadStandardError.connect(on_err)
            proc.finished.connect(on_done)
            proc.errorOccurred.connect(on_error)
            proc.start(args[0], args[1:])

        def on_cancel():
            state["cancelled"] = True
            if state["proc"] is not None:
                state["proc"].kill()

        prog.canceled.connect(on_cancel)
        start_step()

    # ---------------------------------------------------------------- updates
    def check_updates(self, manual=False):
        """Ask GitHub for the newest release in the background; show the bar if it is newer."""
        if not manual and not PF.update_check_due(self.settings):
            log(f"update check: not due ({PF.get(self.settings, 'update_check')})")
            return
        self.settings.setValue("last_update_check", time.time())
        import threading
        res = {}

        def work():
            try:
                res["info"] = U.check_latest()
            except Exception as ex:
                res["error"] = str(ex)

        th = threading.Thread(target=work, daemon=True); th.start()

        def poll():
            if th.is_alive():
                QTimer.singleShot(250, poll); return
            info = res.get("info")
            if info is None:
                log(f"update check: {res.get('error', 'no release')}")
                if manual:
                    QMessageBox.information(self, "Check for updates",
                                            "Could not reach GitHub to check for updates. Are you online?")
                return
            newer = U.is_newer(info["tag"])
            log(f"update check: running {U.VERSION}, latest {info['tag']} (newer={newer})")
            skipped = self.settings.value("skip_version", "") == info["tag"]
            if newer and (manual or not skipped):
                self._update_info = info
                portable = not U.installed()
                self.update_lbl.setText(f"<b>ClipForge {info['version']} is available</b> — you have {U.VERSION}."
                                        + (" This copy was unzipped, not installed: download the new zip (or the"
                                           " installer) from the releases page." if portable else ""))
                # the installer can only replace an installed copy; an unzipped one would stay old
                self.update_now.setText("Download" if portable else "Update now")
                self.update_now.setVisible(sys.platform == "win32" and (portable or bool(info["setup_url"])))
                self.update_bar.setVisible(True)
                if (not portable and info["setup_url"] and sys.platform == "win32"
                        and PF.get(self.settings, "auto_download_updates")):
                    self._start_update_download()
            elif manual:
                QMessageBox.information(self, "Check for updates",
                                        f"You have the latest version ({U.VERSION})." if not newer and U.VERSION != "dev"
                                        else f"Latest release: {info['version']}. You are running from source ({U.VERSION}).")
        QTimer.singleShot(250, poll)

    def _skip_update(self):
        if self._update_info:
            self.settings.setValue("skip_version", self._update_info["tag"])
        if self._dl:
            self._dl["cancel"] = True
        self.update_bar.setVisible(False)

    def _start_update_download(self):
        """Fetch the new installer in the background while the user keeps editing. The bar shows how far it
        got; once it's in, it offers Restart to update. The partial file is kept, so a closed app, a dropped
        connection or a sleeping PC carry on where they stopped."""
        info = self._update_info
        if not info or not info.get("setup_url"):
            return None
        dl = self._dl
        if dl and dl["url"] == info["setup_url"] and (dl["th"].is_alive() or dl.get("path")):
            if not dl["th"].is_alive():
                QTimer.singleShot(0, self._update_bar_progress)   # done: show "ready" again
            return dl                                 # already running (or done)
        import threading
        import time as _time
        dl = {"url": info["setup_url"], "version": info["version"], "f": 0.0, "got": 0,
              "total": int(info.get("setup_size") or 0), "speed": 0.0, "t": _time.monotonic(), "cancel": False}

        def status(got, total, speed):
            dl["got"], dl["total"], dl["speed"], dl["t"] = got, total, speed, _time.monotonic()

        def work():
            try:
                dl["path"] = U.download(dl["url"], lambda f: dl.__setitem__("f", f), lambda: dl["cancel"],
                                        status=status, size=dl["total"])
            except Exception as ex:
                dl["error"] = str(ex)
            log(f"update download: {dl.get('path') or dl.get('error')}")

        log(f"update download (background): {dl['url']}")
        dl["th"] = threading.Thread(target=work, daemon=True)
        self._dl = dl
        dl["th"].start()
        QTimer.singleShot(1000, self._update_bar_progress)
        return dl

    def _update_bar_progress(self):
        dl, info = self._dl, self._update_info
        if not dl or not info or dl["url"] != info.get("setup_url"):
            return
        head = f"<b>ClipForge {info['version']} is available</b> — you have {U.VERSION}."
        if dl["th"].is_alive():
            got = U.describe(dl["got"], dl["total"], dl["speed"]) if dl["got"] else "starting…"
            self.update_lbl.setText(f"{head} Downloading it in the background: {got}")
            QTimer.singleShot(1000, self._update_bar_progress)
        elif dl.get("path"):
            self.update_lbl.setText(f"<b>ClipForge {info['version']} is ready to install.</b> Restart to update: "
                                    "it takes a few seconds, and ClipForge opens again by itself.")
            self.update_now.setText("Restart to update")
            self.update_bar.setVisible(True)
        elif not dl["cancel"]:
            self.update_lbl.setText(f"{head} The background download stopped; Update now carries on from "
                                    f"{U.describe(dl['got'], 0, 0)}.")

    def _update_notes(self):
        from PySide6.QtGui import QDesktopServices
        info = self._update_info or {}
        QDesktopServices.openUrl(QUrl(info.get("page") or U.RELEASES_PAGE))

    def install_update(self):
        info = self._update_info
        if not info or not info.get("setup_url") or not U.installed():
            return self._update_notes()
        if not self._confirm_discard():
            return
        import time as _time
        dl = self._dl
        if not (dl and dl["url"] == info["setup_url"] and (dl["th"].is_alive() or dl.get("path"))):
            dl = self._start_update_download()       # (again, after an error: it resumes)
        if dl.get("path"):
            if not self._run_installer(dl["path"]):
                QMessageBox.warning(self, "Update", "Could not start the installer.")
            return
        title = f"Downloading ClipForge {info['version']}…"
        prog = QProgressDialog(title + "\nConnecting to GitHub…", "Cancel", 0, 1000, self)
        prog.setWindowTitle("Update"); prog.setWindowModality(Qt.WindowModal); prog.setMinimumDuration(0)
        prog.setMinimumWidth(420)
        cancelled = {"v": False}

        def on_cancel():                  # stop waiting; with auto-download on, the download itself carries on
            cancelled["v"] = True
            if not self.settings.value("auto_download_updates", True, type=bool):
                dl["cancel"] = True
        prog.canceled.connect(on_cancel)

        def poll():
            if cancelled["v"]:
                return
            prog.setValue(int(dl["f"] * 1000))
            quiet = _time.monotonic() - dl["t"]
            if dl["got"]:
                line = U.describe(dl["got"], dl["total"], dl["speed"])
                if quiet > 4:
                    line += "\nThe connection is slow to respond: still trying…"
            else:
                line = "Connecting to GitHub…" if quiet < 8 else "Still waiting for GitHub to answer (slow connection?)…"
            prog.setLabelText(title + "\n" + line)
            if dl["th"].is_alive():
                QTimer.singleShot(200, poll); return
            prog.close()
            if "error" in dl:
                QMessageBox.warning(self, "Update", "Could not download the update:\n" + dl["error"]
                                    + "\n\nPress Update now again to carry on, or download it yourself from the"
                                    " releases page.")
                return
            if not self._run_installer(dl["path"]):
                QMessageBox.warning(self, "Update", "Could not start the installer.")
        QTimer.singleShot(150, poll)

    def _run_installer(self, path: str) -> bool:
        """Start the downloaded setup and get out of its way: it replaces ClipForge's files (which it can't
        while ClipForge is running), then starts the new version."""
        install_log = os.path.join(os.path.dirname(LOG_PATH), "update-install.log")
        log(f"running installer {path} (its log: {install_log})")
        # nothing of ours may keep a file in the install folder open: stop background work, then end every
        # helper process we started (FFmpeg from the app's own folder would block the update)
        try:
            self.pause()
            self._rp_init(); self._rp_stop_job()
            for p in self.findChildren(QProcess):
                if p.state() != QProcess.NotRunning:
                    p.kill(); p.waitForFinished(1500)
            for d in list(self.preview.decks) + list(self.preview.extra.values()):
                d.release()
        except Exception as ex:
            log(f"update: stopping background work: {ex}")
        try:
            n = U.end_child_processes()
            if n:
                log(f"update: ended {n} helper process(es)")
        except Exception as ex:
            log(f"update: could not end helper processes: {ex}")
        result_file = os.path.join(os.path.dirname(LOG_PATH), "update-result.txt")
        try:
            os.remove(result_file)
        except OSError:
            pass
        ok = False
        if sys.platform == "win32":
            # a helper waits until ClipForge has really closed, then runs the installer and notes how it went
            app_exe = sys.executable if getattr(sys, "frozen", False) else ""
            ok = U.start_helper(U.helper_script(path, os.getpid(), install_log, result_file, app_exe))
            log(f"update: helper started={ok}")
        if not ok:
            ok = QProcess.startDetached(path, U.SETUP_ARGS + [f"/LOG={install_log}"])
            if isinstance(ok, tuple):
                ok = ok[0]
        if not ok:
            return False
        self.settings.setValue("update_setup", path)
        self.settings.setValue("update_result", result_file)
        # remembered so the next start can tell whether the update went in
        self.settings.setValue("update_pending", (self._update_info or {}).get("version", "") or "?")
        self.settings.setValue("update_log", install_log)
        self.settings.sync()
        self.dirty = False
        self.clear_autosave()
        self.pause()
        import threading
        # if closing hangs (a media player, a stuck ffmpeg), the locked .exe would stop the update: force it
        threading.Timer(4.0, lambda: os._exit(0)).start()
        QApplication.quit()
        return True

    def check_update_result(self):
        """After Update now: did the new version go in? If not, say so (instead of nothing happening)."""
        want = self.settings.value("update_pending", "") or ""
        if not want:
            return
        self.settings.remove("update_pending")
        if want == "?":                     # started without a known target (CI's update test)
            return
        if not U.is_newer(want):          # running that version (or newer): it worked
            log(f"update to {want} installed")
            self.statusBar().showMessage(f"Updated to ClipForge {U.VERSION}", 6000)
            return
        ilog = self.settings.value("update_log", "") or ""
        setup = self.settings.value("update_setup", "") or ""
        code, msg = U.read_result(self.settings.value("update_result", "") or "")
        why = ""
        if code is None and not msg:
            why = "The installer never started (an antivirus or Windows may have stopped it)."
        elif code is None:
            why = "The installer was still waiting for ClipForge to close."
        elif code == -2:
            why = f"Windows would not start the installer: {msg}"
        elif code in (1, 2, 5):
            why = "The installer was cancelled (or permission to install was refused)."
        elif code:
            why = f"The installer stopped with error {code}."
        log(f"update result: code={code} msg={msg!r}")
        tail = ""
        try:
            with open(ilog, encoding="utf-8", errors="replace") as f:
                lines = [l.rstrip() for l in f if l.strip()]
            bad = [l for l in lines if any(k in l.lower() for k in ("error", "failed", "abort", "in use", "denied"))]
            tail = "\n".join((bad or lines)[-6:])
        except OSError:
            pass
        log(f"update to {want} did not install; installer log tail:\n{tail}")
        have_setup = bool(setup) and os.path.isfile(setup)
        box = QMessageBox(QMessageBox.Warning, "Update",
                          f"The update to ClipForge {want} did not finish — you still have {U.VERSION}.\n\n"
                          + (why + "\n\n" if why else "")
                          + ("Click “Run the installer” to install it with its own window (you'll see what it does)."
                             if have_setup else "You can run the installer yourself from the releases page.")
                          + (f"\n\nThe installer said:\n{tail}" if tail else ""), parent=self)
        run_b = box.addButton("Run the installer", QMessageBox.AcceptRole) if have_setup else None
        page_b = box.addButton("Open releases page", QMessageBox.AcceptRole if not have_setup else QMessageBox.ActionRole)
        log_b = box.addButton("Show installer log", QMessageBox.ActionRole) if ilog and os.path.exists(ilog) else None
        box.addButton(QMessageBox.Close)
        box.exec()
        from PySide6.QtGui import QDesktopServices
        if run_b is not None and box.clickedButton() is run_b:
            # the normal installer wizard (not silent), started like a double-click; ClipForge closes for it
            QDesktopServices.openUrl(QUrl.fromLocalFile(setup))
            self.settings.setValue("update_pending", want)
            self.settings.sync()
            QTimer.singleShot(800, self.close)
            return
        if box.clickedButton() is page_b:
            QDesktopServices.openUrl(QUrl(U.RELEASES_PAGE))
        elif log_b is not None and box.clickedButton() is log_b:
            QDesktopServices.openUrl(QUrl.fromLocalFile(ilog))

    # ---------------------------------------------------------------- first run
    def rename_project(self, name: str | None = None):
        """Give the project a title: shown above the preview and in the window title, and used as the file
        name when saving and exporting."""
        if name is None:
            from PySide6.QtWidgets import QInputDialog
            cur = getattr(self.project, "name", "") or (
                os.path.splitext(os.path.basename(self.project_path))[0] if self.project_path else "")
            name, ok = QInputDialog.getText(self, "Project name", "Name of this project:", text=cur)
            if not ok:
                return
        name = "".join(ch for ch in name.strip() if ch not in '<>:"/\\|?*').strip(" .")[:120]
        if name == (getattr(self.project, "name", "") or ""):
            return
        self.snapshot()
        self.project.name = name
        self.dirty = True
        self._update_title()
        self.statusBar().showMessage(f"Project named “{name}”" if name else "Project name cleared", 2500)

    def _default_name(self) -> str:
        n = getattr(self.project, "name", "") or ""
        if n:
            return n
        return os.path.splitext(os.path.basename(self.project_path))[0] if self.project_path else "my_video"

    def show_preferences(self):
        self.pause()
        PF.PreferencesDialog(self).exec()

    def _project_dir(self) -> str:
        return PF.get(self.settings, "project_dir") or self.settings.value("last_dir", "") or ""

    def project_settings(self):
        self.pause()
        dlg = PF.ProjectSettingsDialog(self, self.project)
        if dlg.exec() != QDialog.Accepted:
            return
        v = dlg.values()
        P = self.project
        if all(getattr(P, k) == x for k, x in v.items()):
            return
        self.snapshot()
        for k, x in v.items():
            setattr(P, k, x)
        self.dirty = True
        self.preview.set_canvas(P.width, P.height)
        self._sync_canvas_btn()
        self.bg_combo.setCurrentText("Blur" if P.bg_fill == "blur" else "Black")
        self._refresh_all()
        self.reload_preview()
        self._update_title()
        self.statusBar().showMessage(f"Project: {P.width}×{P.height}, {P.fps} fps, {P.sample_rate} Hz", 3000)

    def show_welcome(self, force=False):
        if not force and self.settings.value("welcomed", False, type=bool) \
                and not PF.get(self.settings, "welcome_every_start"):
            return
        home = getattr(self, "home", None)
        if not force and home is not None and home.isVisible():
            self._welcome_pending = True      # one greeting at a time: the guide waits until you leave the start screen
            return
        self.settings.setValue("welcomed", True)
        WelcomeDialog(self).exec()

    def use_light_copies_for_all(self):
        """From the PC check: every video plays from a light copy."""
        self.settings.setValue("proxy_all", True)
        if not B.USE_PROXIES:
            self.set_proxies(True)
        else:
            self.queue_proxies(list(self.media.values()))
        self.statusBar().showMessage("Every video now plays from a light copy (made in the background) — "
                                     "exports still use the originals", 5000)

    def pc_check(self):
        """Help → Check my PC: how fast this PC plays and exports video."""
        self.pause()
        if getattr(self, "pc_check_win", None) is None:
            self.pc_check_win = PCC.PCCheckDialog(self)
        self.pc_check_win.show(); self.pc_check_win.raise_()
        return self.pc_check_win

    def problem_report(self):
        """Help → Make a problem report: one zip with the log, PC details and the project, to send on."""
        self.pause()
        dlg = PCC.ProblemReportDialog(self)
        if getattr(self, "_testing", False):
            return dlg
        dlg.exec()
        return dlg

    def open_log(self):
        from PySide6.QtGui import QDesktopServices
        log("log opened from Help menu")
        QDesktopServices.openUrl(QUrl.fromLocalFile(LOG_PATH))

    def show_shortcuts(self):
        """F1: every shortcut, grouped. Single keys don't fire while you type in a text or number box."""
        from PySide6.QtWidgets import QTextBrowser, QDialogButtonBox
        html = ["<style>td{padding:2px 10px 2px 0;} td.k{color:#ffb38a;font-family:Consolas,monospace;"
                "white-space:nowrap;} h3{color:#e9e5dd;margin:12px 0 4px 0;}</style>"]
        for group, rows in SHORTCUTS:
            html.append(f"<h3>{group}</h3><table>")
            for k, what in rows:
                html.append(f"<tr><td class='k'>{k}</td><td>{what}</td></tr>")
            html.append("</table>")
        html.append("<p style='color:#a39d93'>Single-key shortcuts don't fire while you are typing in a text or "
                    "number box. Ctrl+mouse wheel zooms the timeline; middle-drag pans it.</p>")
        dlg = QDialog(self); dlg.setWindowTitle("Keyboard shortcuts"); dlg.resize(620, 680)
        lay = QVBoxLayout(dlg)
        tb = QTextBrowser(); tb.setHtml("".join(html)); lay.addWidget(tb)
        bb = QDialogButtonBox(QDialogButtonBox.Close); bb.rejected.connect(dlg.reject); lay.addWidget(bb)
        dlg.exec()


SHORTCUTS = [
    ("General", [
        ("Ctrl+N", "New project"), ("Ctrl+O", "Open project"), ("Ctrl+S", "Save project"),
        ("Ctrl+Shift+S", "Save as"), ("Ctrl+Shift+W", "Close project"), ("Ctrl+I", "Import media"), ("Ctrl+Alt+P", "Photo slideshow"),
        ("Ctrl+,", "Preferences"), ("Ctrl+Shift+,", "Project settings"), ("\\", "Compare with the original"),
        ("Ctrl+Z", "Undo"), ("Ctrl+Shift+Z / Ctrl+Y", "Redo"), ("Ctrl+M / Ctrl+E", "Export video"), ("Ctrl+Alt+Q", "Export queue"),
        ("Ctrl+Alt+S", "Save the current frame as an image"), ("Ctrl+R", "Record voice-over"), ("Ctrl+Alt+F", "Sound effects"), ("F1", "This list")]),
    ("Timeline editing", [
        ("Space", "Play / pause"), ("Ctrl+K / S", "Split clip at playhead"), ("Delete", "Delete selected clip"),
        ("Shift+Delete", "Ripple delete (closes the gap)"), ("Alt+drag", "Duplicate a clip as you drag it"),
        ("Ctrl+C / Ctrl+X / Ctrl+V", "Copy / cut / paste at the playhead"), ("Ctrl+D", "Duplicate clip"),
        ("Ctrl+A", "Select all"), ("Ctrl+Shift+A", "Deselect all"),
        ("Ctrl+G", "Group the selected clips (they select and move together)"), ("Ctrl+Shift+G", "Ungroup"),
        ("Ctrl+L", "Link audio and overlays to the clip under them"), ("M", "Add / remove marker"),
        ("N", "Toggle snapping"), (",", "Insert the media selected in the Media panel at the playhead"),
        ("Q / W", "Delete left / right of the playhead"), ("Ctrl+← / Ctrl+→", "Move clip earlier / later"),
        ("Ctrl+Alt+C / Ctrl+Alt+V", "Copy / paste effects"), ("Ctrl+Alt+L", "Add adjustment layer"),
        ("Shift+F", "Freeze frame"),
        ("Ctrl+Shift+R", "Reverse clip"), ("Ctrl+Shift+D", "Detach audio"),
        ("Ctrl+Shift+T", "Crossfade at the cut nearest the playhead"),
        ("Ctrl+Shift+X", "Remove silences & filler words")]),
    ("Playback & navigation", [
        ("J", "Play backwards (press again for faster)"), ("K", "Pause"), ("L", "Play forwards"),
        ("← / →", "Previous / next frame"), ("Shift+← / Shift+→", "5 frames back / forward"),
        ("↑ / ↓", "Previous / next edit point"), ("Home / End", "Beginning / end"),
        ("I / O", "Mark in / out"), ("Alt+X", "Clear in / out"), ("Ctrl+Shift+L", "Loop playback (between in and out)")]),
    ("Tools", [
        ("V", "Select tool"), ("B", "Split (blade) tool"), ("T", "Trim the nearer end of the clip to the playhead"),
        ("H", "Hand tool (drag to pan)"), ("Z", "Zoom tool (click in, Alt-click out)"), ("C", "Crop clip")]),
    ("Timeline zoom & tracks", [
        ("+ / −", "Zoom in / out"), ("Shift+Z", "Fit the whole timeline"), ("Alt+Z", "Zoom to selection"),
        ("Ctrl+↑ / Ctrl+↓", "Taller / shorter tracks"), ("Shift+W", "Show / hide audio waveforms"),
        ("Shift+T", "Show / hide video thumbnails"), ("Shift+M", "Mute the selected clip's track"),
        ("Shift+H", "Hide the selected clip's track"),
        ("Ctrl+Shift+K", "Lock the selected clip's track (press again to unlock)"), ("Ctrl+Shift+V", "Add video track"),
        ("Ctrl+Alt+A", "Add audio track")]),
    ("Text, captions & effects", [
        ("Ctrl+T", "Add text"), ("Ctrl+Shift+C", "Auto captions"), ("Ctrl+Alt+R", "Restyle all captions"), ("Ctrl+Alt+J", "Edit all captions"), ("Ctrl+Alt+E", "Edit by text"),
        ("Ctrl+Alt+T", "Text panel"), ("Ctrl+Shift+E", "Apply the last look again"),
        ("Ctrl+5 / Ctrl+6 / Ctrl+7", "Effects / transitions / fonts and titles"),
        ("K", "Add / remove a keyframe on the selected setting (one with a ◇ button)"),
        ("Shift+K", "Remove that keyframe"), ("Alt+← / Alt+→", "Previous / next keyframe of the clip"),
        ("Ctrl+Alt+K", "Colour scopes"), ("Ctrl+Alt+G", "Animation curves (graph editor)"),
        ("Ctrl+Alt+N", "Animate: in / out / loop presets"), ("Ctrl+Alt+Shift+C / V", "Copy / paste animation")]),
    ("Workspace", [
        ("Ctrl+1 / 2 / 3 / 4", "Media / effects / audio / text panel"),
        ("Ctrl+Shift+F / F11", "Fullscreen preview (Esc to leave)"), ("Ctrl+`", "Show / hide the timeline"),
        ("Ctrl+Shift+0", "Reset layout")]),
]


def install_error_handling(app, selftest: bool):
    """A windowed .exe has no console, so errors would vanish silently. Log them and show them."""
    import traceback
    from PySide6.QtCore import qInstallMessageHandler

    class _LogStream:
        def write(self, s):
            if s.strip():
                log(s)
        def flush(self):
            pass

    if sys.stdout is None:
        sys.stdout = _LogStream()
    if sys.stderr is None:
        sys.stderr = _LogStream()

    def qt_handler(_mode, _ctx, message):
        log("[qt] " + message)
    qInstallMessageHandler(qt_handler)

    showing = {"v": False}

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        log("ERROR\n" + text)
        if selftest:
            _SELFTEST_FAILURES.append(text)
            return
        if showing["v"]:
            return
        showing["v"] = True
        try:
            box = QMessageBox(QMessageBox.Critical, APP_NAME,
                              f"Something went wrong:\n\n{value}\n\n"
                              f"Details were saved to:\n{LOG_PATH}")
            box.setDetailedText(text)
            copy_b = box.addButton("Copy details", QMessageBox.ActionRole)
            box.addButton(QMessageBox.Ok)
            box.exec()
            if box.clickedButton() is copy_b:      # so it can be pasted into a bug report / chat
                from PySide6.QtGui import QGuiApplication
                QGuiApplication.clipboard().setText(f"ClipForge {U.VERSION}\n{text}")
        finally:
            showing["v"] = False
    sys.excepthook = hook


def main():
    selftest = "--selftest" in sys.argv
    if sys.platform == "win32":
        try:  # own taskbar icon/group instead of python.exe
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ClipForge.VideoEditor")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app._typing_guard = TypingGuard(app)
    app.installEventFilter(app._typing_guard)
    install_error_handling(app, selftest)
    log(f"---- {APP_NAME} start  python={sys.version.split()[0]}  frozen={getattr(sys, 'frozen', False)}")
    apply_dark_theme(app)
    app.setWindowIcon(QIcon(os.path.join(ASSETS, "clipforge.svg")))
    B.THUMBS = ThumbCache()
    B.STRIPS = FilmstripCache()
    try:
        log("ffmpeg: " + E.find_ffmpeg())
        PK.load_all(QSettings("ClipForge", "ClipForge"), log)
    except FileNotFoundError as ex:
        log(str(ex))
        QMessageBox.critical(None, APP_NAME, str(ex))
        return 1
    win = MainWindow()
    win.show()
    if selftest:
        import selftest
        selftest.run_selftest(app, win, sys.modules[__name__])
        return app.exec()
    if "--clicktest" in sys.argv:               # open every menu, click every button; exit 1 if anything crashed
        import clicktest

        def go():
            fails = clicktest.run_click_test(app, win, tempfile.mkdtemp(prefix="clipforge_click_"), log)
            win.dirty = False
            app.exit(1 if fails else 0)
        QTimer.singleShot(400, go)
        return app.exec()
    if "--selftest-update" in sys.argv:          # CI: run a setup exactly like "Update now" does
        i = sys.argv.index("--selftest-update")
        setup = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
        # like real use: an FFmpeg helper from the app's own folder is busy when Update now is pressed
        try:
            import subprocess
            busy = subprocess.Popen([E.find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                                     "testsrc2=size=320x240:rate=30", "-t", "600", "-f", "null", "-"],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=E._NO_WINDOW)
            log(f"update test: busy helper {E.find_ffmpeg()} (pid {busy.pid})")
        except Exception as ex:
            log(f"update test: could not start a busy helper: {ex}")
        QTimer.singleShot(1500, lambda: win._run_installer(setup) or log("update test: installer did not start"))
        return app.exec()
    QTimer.singleShot(300, win.check_update_result)
    QTimer.singleShot(400, win.offer_restore)
    if not selftest and not [a for a in sys.argv[1:] if os.path.exists(a)] and \
            win.settings.value("home_at_start", True, type=bool):
        win.home.open()
    QTimer.singleShot(700, win.show_welcome)
    QTimer.singleShot(6000, win.check_updates)
    if PF.get(win.settings, "temp_auto") and not selftest:
        import threading
        def _clean():
            n, b = PF.clean_temp(PF.get(win.settings, "temp_days"))
            if n:
                log(f"cleaned {n} old temporary item(s), {b / 1e6:.0f} MB")
        threading.Thread(target=_clean, daemon=True).start()
    args = [a for a in sys.argv[1:] if os.path.exists(a)]
    packs_ = [a for a in args if a.lower().endswith(".cfpack")]
    if packs_:
        QTimer.singleShot(300, lambda: win.install_packs(packs_))
        args = [a for a in args if a not in packs_]
    if args:
        if args[0].lower().endswith(".cfproj"):
            win.open_project(args[0])
        else:
            win.add_to_timeline(args)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
