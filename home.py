"""Start screen: shown when ClipForge opens (and from File → Start screen). Start a new video in the right
shape, jump into a template / slideshow / voice-over, or pick up a recent project from its picture."""
from __future__ import annotations

import hashlib
import os
import time

from ui_base import *  # noqa: F401,F403
import ui_base as B
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QLineEdit, QMenu
from PySide6.QtGui import QDesktopServices

SHAPES = {   # shown name -> canvas size
    "16:9  Landscape (YouTube)": (1920, 1080),
    "9:16  Vertical (TikTok, Reels, Shorts)": (1080, 1920),
    "1:1  Square": (1080, 1080),
    "4:5  Portrait (Instagram feed)": (1080, 1350),
    "21:9  Cinema": (2560, 1080),
}
CARD_W, CARD_H = 224, 126


def thumb_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "ClipForge", "project_thumbs")
    os.makedirs(d, exist_ok=True)
    return d


def thumb_path(project_path: str) -> str:
    key = hashlib.md5(os.path.normcase(os.path.abspath(project_path)).encode("utf-8")).hexdigest()[:16]
    return os.path.join(thumb_dir(), key + ".jpg")


def save_thumb(project_path: str, pm: QPixmap):
    """Keep a small picture of the project for the start screen."""
    if pm is None or pm.isNull():
        return
    try:
        pm.scaled(CARD_W * 2, CARD_H * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(
            thumb_path(project_path), "JPG", 85)
    except Exception:
        pass


def _card(path: str) -> QIcon:
    """The project's picture on a 16:9 card (or a lettered placeholder), greyed when the file is gone."""
    W, H = CARD_W, CARD_H
    pm = QPixmap(W * 2, H * 2); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.scale(2, 2)
    clip = QPainterPath(); clip.addRoundedRect(QRectF(0, 0, W, H), 6, 6)
    p.setClipPath(clip)
    p.fillRect(QRectF(0, 0, W, H), QColor("#24201c"))
    tp = thumb_path(path)
    img = QPixmap(tp) if os.path.isfile(tp) else QPixmap()
    if not img.isNull():
        img = img.scaled(W * 2, H * 2, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawPixmap(QRectF(0, 0, W, H), img,
                     QRectF((img.width() - W * 2) / 2, (img.height() - H * 2) / 2, W * 2, H * 2))
    else:
        g = QLinearGradient(0, 0, W, H)
        g.setColorAt(0, QColor("#4a3326")); g.setColorAt(1, QColor("#2a3340"))
        p.fillRect(QRectF(0, 0, W, H), g)
        name = os.path.splitext(os.path.basename(path))[0] or "?"
        f = QFont(B.UI_FONT); f.setPixelSize(46); f.setBold(True); p.setFont(f)
        p.setPen(QColor(255, 255, 255, 170))
        p.drawText(QRectF(0, 0, W, H), Qt.AlignCenter, name[:1].upper())
    if not os.path.isfile(path):
        p.fillRect(QRectF(0, 0, W, H), QColor(0, 0, 0, 160))
        f = QFont(B.UI_FONT); f.setPixelSize(13); f.setBold(True); p.setFont(f)
        p.setPen(QColor("#ff8a7a"))
        p.drawText(QRectF(0, 0, W, H), Qt.AlignCenter, "File not found")
    p.end()
    return QIcon(pm)


def _when(t: float) -> str:
    d = time.time() - t
    if d < 3600:
        return f"{max(1, int(d // 60))} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    if d < 7 * 86400:
        return time.strftime("%A %H:%M", time.localtime(t))
    return time.strftime("%d %b %Y", time.localtime(t))


class StartScreen(QFrame):
    """Covers the editor until you start something."""

    def __init__(self, win):
        super().__init__(win.centralWidget())
        self.win = win
        self.setObjectName("home")
        self.setStyleSheet(
            "QFrame#home { background:#15120f; }"
            "QLabel { background:transparent; }"
            "QListWidget { background:transparent; border:none; outline:none; }"
            "QListWidget::item { color:#e7e4dd; border-radius:8px; padding:6px; }"
            "QListWidget::item:hover { background:#24201c; }"
            f"QListWidget::item:selected {{ background:#2f2924; border:1px solid {ACCENT}; }}"
            "QToolButton#quick { background:#211d19; border:1px solid #322e29; border-radius:8px; color:#e7e4dd;"
            " padding:10px 8px; font-size:13px; }"
            "QToolButton#quick:hover { background:#2b2621; border-color:#4a4239; }")
        v = QVBoxLayout(self); v.setContentsMargins(40, 26, 40, 18); v.setSpacing(16)

        top = QHBoxLayout()
        logo = QLabel()
        lp = os.path.join(ASSETS, "clipforge.svg")
        if os.path.isfile(lp):
            logo.setPixmap(QIcon(lp).pixmap(34, 34))
        title = QLabel(APP_NAME.upper()); title.setFont(label_font(20)); title.setStyleSheet("letter-spacing:2px;")
        top.addWidget(logo); top.addWidget(title); top.addStretch(1)
        self.open_b = QPushButton(make_icon("open"), "  Open project…"); self.open_b.clicked.connect(self._open)
        self.back_b = QPushButton(make_icon("close"), "  Back to the editor"); self.back_b.clicked.connect(self.hide)
        top.addWidget(self.open_b); top.addWidget(self.back_b)
        v.addLayout(top)

        hero = QFrame(); hero.setObjectName("hero")
        hero.setStyleSheet("QFrame#hero { background:qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #3a2416, "
                           f"stop:1 #1d2633); border-radius:12px; }}")
        hl = QHBoxLayout(hero); hl.setContentsMargins(28, 24, 28, 24); hl.setSpacing(18)
        col = QVBoxLayout(); col.setSpacing(6)
        h = QLabel("Start a new video"); h.setStyleSheet("font-size:24px; font-weight:700;")
        sub = QLabel("Pick the shape it will be watched in — you can change it any time in Project settings.")
        sub.setStyleSheet("color:#c9c2b6;"); sub.setWordWrap(True)
        col.addWidget(h); col.addWidget(sub)
        shape_row = QHBoxLayout()
        self.shape = QComboBox(); self.shape.addItems(SHAPES.keys()); self.shape.setMinimumWidth(300)
        last = win.settings.value("home_shape", "")
        if last in SHAPES:
            self.shape.setCurrentText(last)
        shape_row.addWidget(self.shape); shape_row.addStretch(1)
        col.addLayout(shape_row)
        hl.addLayout(col, 1)
        self.new_b = QPushButton("＋  New project")
        self.new_b.setMinimumSize(220, 64)
        self.new_b.setStyleSheet(f"QPushButton {{ background:{ACCENT}; color:white; font-size:19px; font-weight:700;"
                                 " border-radius:10px; padding:10px 26px; } QPushButton:hover { background:#ff8a3d; }")
        self.new_b.clicked.connect(self.new_project)
        hl.addWidget(self.new_b, 0, Qt.AlignVCenter)
        v.addWidget(hero)

        qrow = QHBoxLayout(); qrow.setSpacing(12)
        self.quick = {}
        for key, icon, text, tip in (
                ("template", "grid", "From a template", "Ready-made layouts that fit their titles to your video"),
                ("slideshow", "media", "Photo slideshow", "Photos and music in, a finished slideshow out"),
                ("import", "import", "Import media", "Start a new project with your videos, photos and music"),
                ("voice", "mic", "Record a voice-over", "Record your voice straight onto the timeline")):
            b = QToolButton(); b.setObjectName("quick"); b.setText(text); b.setToolTip(tip)
            b.setIcon(make_icon(icon, "#ffb27a")); b.setIconSize(QSize(26, 26))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); b.setMinimumHeight(78)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, k=key: self._quick(k))
            self.quick[key] = b
            qrow.addWidget(b)
        v.addLayout(qrow)

        rh = QHBoxLayout()
        rl = QLabel("Recent projects"); rl.setStyleSheet("font-size:16px; font-weight:600;")
        rh.addWidget(rl); rh.addStretch(1)
        self.search = QLineEdit(); self.search.setPlaceholderText("Search projects"); self.search.setFixedWidth(220)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        rh.addWidget(self.search)
        v.addLayout(rh)
        self.list = QListWidget(); self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(CARD_W, CARD_H)); self.list.setGridSize(QSize(CARD_W + 24, CARD_H + 66))
        self.list.setResizeMode(QListWidget.Adjust); self.list.setMovement(QListWidget.Static)
        self.list.setWordWrap(True); self.list.setUniformItemSizes(True)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.itemActivated.connect(lambda it: self._open(it.data(Qt.UserRole)))
        v.addWidget(self.list, 1)
        self.empty = QLabel("Projects you save show up here with a picture, so you can carry on where you left off.")
        self.empty.setStyleSheet("color:#99968f; padding:24px;"); self.empty.setAlignment(Qt.AlignCenter)
        v.addWidget(self.empty, 1)

        foot = QHBoxLayout()
        self.at_start = QCheckBox("Show this screen when ClipForge starts")
        self.at_start.setChecked(win.settings.value("home_at_start", True, type=bool))
        self.at_start.toggled.connect(lambda on: win.settings.setValue("home_at_start", on))
        foot.addWidget(self.at_start); foot.addStretch(1)
        guide = QPushButton("Quick start guide")
        guide.setToolTip("The four steps to making a video")
        guide.clicked.connect(lambda: win.show_welcome(force=True))
        foot.addWidget(guide)
        v.addLayout(foot)
        win.centralWidget().installEventFilter(self)
        self.hide()

    # ---- showing
    def eventFilter(self, obj, ev):
        try:
            if ev.type() == QEvent.Resize and obj is self.parentWidget():
                self.setGeometry(obj.rect())
        except RuntimeError:          # shutting down
            pass
        return False

    def showEvent(self, e):
        super().showEvent(e)
        mb = self.win.menuBar()          # the start screen is a page of its own: no menus over it
        if mb.isVisible():
            self._menu_was = True
            mb.setVisible(False)

    def hideEvent(self, e):
        super().hideEvent(e)
        try:
            if getattr(self, "_menu_was", False):
                self._menu_was = False
                self.win.menuBar().setVisible(True)
            if getattr(self.win, "_welcome_pending", False):
                self.win._welcome_pending = False
                QTimer.singleShot(400, self.win.show_welcome)
        except RuntimeError:
            pass

    def open(self):
        self.setGeometry(self.win.centralWidget().rect())
        self.refresh()
        self.back_b.setVisible(bool(self.win.project.clips or self.win.project.tracks or self.win.project_path))
        self.show(); self.raise_()
        self.new_b.setFocus()

    def paths(self) -> list:
        v = self.win.settings.value("recent_projects", []) or []
        if isinstance(v, str):
            v = [v]
        return [p for p in v if isinstance(p, str)]

    def refresh(self):
        self.list.clear()
        for p in self.paths():
            ok = os.path.isfile(p)
            name = os.path.splitext(os.path.basename(p))[0]
            sub = (_when(os.path.getmtime(p)) + f"  ·  {os.path.getsize(p) / 1024:.0f} KB") if ok else "missing"
            it = QListWidgetItem(_card(p), f"{name}\n{sub}")
            it.setData(Qt.UserRole, p); it.setToolTip(p)
            it.setSizeHint(QSize(CARD_W + 16, CARD_H + 58))
            self.list.addItem(it)
        self._filter(self.search.text())

    def _filter(self, text):
        t = text.strip().lower()
        shown = 0
        for i in range(self.list.count()):
            it = self.list.item(i)
            hide = bool(t) and t not in os.path.basename(it.data(Qt.UserRole)).lower()
            it.setHidden(hide)
            shown += not hide
        self.list.setVisible(shown > 0)
        self.empty.setVisible(shown == 0)
        self.empty.setText("No project matches that name." if t and self.list.count() else
                           "Projects you save show up here with a picture, so you can carry on where you left off.")

    # ---- actions
    def new_project(self):
        w = self.win
        if not w._confirm_discard():
            return
        w.dirty = False
        w.new_project()
        W, H = SHAPES[self.shape.currentText()]
        w.settings.setValue("home_shape", self.shape.currentText())
        w.project.width, w.project.height = W, H
        w.preview.set_canvas(W, H)
        w._sync_canvas_btn(); w._refresh_all(); w._update_title()
        self.hide()
        return True

    def _quick(self, key):
        w = self.win
        if key == "template":
            self.hide()
            w.new_from_template()
            return
        if not self.new_project():
            return
        if key == "slideshow":
            w.slideshow()
        elif key == "import":
            w.import_dialog()
        elif key == "voice":
            w.record_voice()

    def _open(self, path=None):
        if path and not os.path.isfile(path):
            if QMessageBox.question(self, APP_NAME, f"“{os.path.basename(path)}” isn't there any more.\n\n"
                                    "Remove it from the list?") == QMessageBox.Yes:
                self._forget(path)
            return
        before = self.win.project_path
        self.win.open_project(path)
        if self.win.project_path and (self.win.project_path != before or path):
            self.hide()

    def _forget(self, path):
        self.win.settings.setValue("recent_projects", [p for p in self.paths() if p != path])
        self.refresh()

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        if it is None:
            return
        p = it.data(Qt.UserRole)
        m = QMenu(self)
        m.addAction("Open", lambda: self._open(p)).setEnabled(os.path.isfile(p))
        m.addAction("Show in folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(p))))
        m.addSeparator()
        m.addAction("Remove from this list", lambda: self._forget(p))
        m.exec(self.list.mapToGlobal(pos))
