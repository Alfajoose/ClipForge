"""Shared building blocks of the ClipForge window: icons, fonts, theme, thumbnails and waveforms,
media and transition panels, logging. The other UI modules start with `from ui_base import *`."""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import shutil
import traceback
import json
import os
import re
import sys
import tempfile
import time

from PySide6.QtCore import (Qt, QTimer, QEvent, QEventLoop, QUrl, QRectF, QSizeF, QPointF, QPoint, QObject, Signal,
                            QRunnable, QThreadPool, QProcess, QMimeData, QSettings, QSize)
from PySide6.QtGui import (QAction, QColor, QFont, QPainter, QPen, QPixmap, QIcon,
                           QKeySequence, QPalette, QPainterPath, QLinearGradient, QFontMetrics, QTransform)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QListWidget,
    QListWidgetItem, QPushButton, QLabel, QFileDialog, QMessageBox, QGraphicsView,
    QGraphicsScene, QGraphicsPixmapItem, QGraphicsTextItem, QGraphicsRectItem, QFormLayout,
    QGraphicsPathItem, QGraphicsItem, QTabWidget, QMenu,
    QDoubleSpinBox, QSpinBox, QCheckBox, QComboBox, QScrollArea,
    QDialog, QDialogButtonBox, QProgressDialog, QTextEdit, QToolButton, QSlider, QColorDialog, QStyle,
    QAbstractItemView, QSizePolicy, QFrame, QGraphicsEffect, QPlainTextEdit, QScrollBar, QStyledItemDelegate,
    QWidgetAction, QInputDialog, QListView, QProgressBar, QAbstractSpinBox, QButtonGroup, QStackedWidget)

import engine as E
import speech as S
import cutout as X
import updater as U


APP_NAME = "ClipForge"
THUMB_DIR = os.path.join(tempfile.gettempdir(), "clipforge_thumbs")
os.makedirs(THUMB_DIR, exist_ok=True)

ACCENT = "#ff6b2c"
ACCENT_HOT = "#ffb27a"          # white-hot: the playhead line, hovers on the accent
CLIP_COLORS = {"video": QColor(150, 84, 52), "image": QColor(122, 88, 132), "audio": QColor(74, 122, 88),
               "text": QColor(176, 132, 58), "adjust": QColor(70, 104, 150)}
# the stripe on a track's header: what the track is for
ROLE_COLORS = {"text": QColor(214, 164, 64), "caption": QColor(72, 176, 170), "sticker": QColor(222, 104, 160)}


def fmt_time(t: float, frames: bool = True) -> str:
    t = max(0.0, t)
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    cs = int((t - int(t)) * 100)
    base = f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
    return f"{base}.{cs:02d}" if frames else base


# =========================================================================== icons & fonts
# Icons are the Lucide set (ISC licence, assets/icons); a QPainter drawing is the fallback.
ASSETS = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "assets")
UI_FONT = "Segoe UI"          # becomes "IBM Plex Sans" once the bundled fonts are loaded
MONO_FONT = "Consolas"        # IBM Plex Mono: timecode and numbers
COND_FONT = "Segoe UI"        # IBM Plex Sans Condensed: small-caps headings and tabs
_ICON_CACHE: dict = {}
ICON_FILES = {
    "add": "plus", "select": "mouse-pointer-2", "blade": "slice", "undo": "undo-2", "redo": "redo-2",
    "split": "scissors", "del_left": "arrow-left-to-line", "del_right": "arrow-right-to-line",
    "delete": "trash-2", "marker": "bookmark", "crop": "crop", "mirror": "flip-horizontal-2", "mic": "mic", "speech": "speech", "beat": "drum", "track": "scan-face", "edit_text": "text-cursor-input",
    "fx_copy": "clipboard-copy", "fx_paste": "clipboard-paste",
    "magnet": "magnet", "snap": "align-center-vertical", "link": "link", "hover": "eye",
    "fit": "unfold-horizontal", "hand": "hand", "lock": "lock", "unlock": "lock-open", "group": "group", "zoom_in": "zoom-in", "zoom_out": "zoom-out", "music": "music",
    "more": "ellipsis", "gear": "settings", "cc": "captions", "silence": "volume-off", "duck": "audio-lines",
    "import": "import", "title": "type", "grid": "layout-grid", "list": "list", "freeze": "snowflake",
    "reverse": "rewind", "detach": "unplug", "transition": "blend", "filter": "wand-sparkles",
    "media": "clapperboard", "proxy": "gauge", "play": "play", "pause": "pause", "start": "skip-back",
    "end": "skip-forward", "prev": "step-back", "next": "step-forward", "export": "download",
    "reset": "refresh-ccw", "keyframe": "diamond", "check": "check", "close": "x",
    "p_youtube": "monitor-play", "p_4k": "tv", "p_vertical": "smartphone", "p_portrait": "rectangle-vertical",
    "p_square": "square", "p_whatsapp": "message-circle", "p_gif": "image-play", "p_mp3": "music",
    "p_custom": "sliders-horizontal", "sticker": "sticker", "eye_off": "eye", "volume": "volume-off", "new": "plus", "open": "import", "save": "download",
}
_FILLED_ICONS = {"play", "pause", "start", "end"}
ICON_DISABLED = "#645e55"


def load_fonts() -> str:
    """Load the bundled IBM Plex fonts; returns the UI font family to use."""
    global UI_FONT, MONO_FONT, COND_FONT
    from PySide6.QtGui import QFontDatabase
    d = os.path.join(ASSETS, "fonts")

    def load(*files):
        fam = None
        for f in files:
            fid = QFontDatabase.addApplicationFont(os.path.join(d, f))
            if fid >= 0 and fam is None:
                fams = QFontDatabase.applicationFontFamilies(fid)
                fam = fams[0] if fams else None
        return fam
    UI_FONT = load("IBMPlexSans-Regular.ttf", "IBMPlexSans-Medium.ttf", "IBMPlexSans-SemiBold.ttf",
                   "IBMPlexSans-Bold.ttf") or UI_FONT
    MONO_FONT = load("IBMPlexMono-Regular.ttf", "IBMPlexMono-Medium.ttf") or MONO_FONT
    COND_FONT = load("IBMPlexSansCondensed-Medium.ttf", "IBMPlexSansCondensed-SemiBold.ttf") or UI_FONT
    return UI_FONT


def chamfer_path(r, c: float = 5.0) -> QPainterPath:
    """ClipForge's shape motif (from the logo): a rectangle with its corners cut off at 45°."""
    c = max(0.0, min(c, r.width() / 2, r.height() / 2))
    path = QPainterPath()
    path.moveTo(r.left() + c, r.top()); path.lineTo(r.right() - c, r.top()); path.lineTo(r.right(), r.top() + c)
    path.lineTo(r.right(), r.bottom() - c); path.lineTo(r.right() - c, r.bottom()); path.lineTo(r.left() + c, r.bottom())
    path.lineTo(r.left(), r.bottom() - c); path.lineTo(r.left(), r.top() + c); path.closeSubpath()
    return path


def label_font(px: float = 11.5, weight=QFont.DemiBold, spacing: float = 108) -> QFont:
    """The small-caps heading style: condensed, upper case, a little letter-spaced."""
    f = QFont(COND_FONT); f.setPixelSize(round(px)); f.setWeight(weight)
    f.setCapitalization(QFont.AllUppercase); f.setLetterSpacing(QFont.PercentageSpacing, spacing)
    return f


def mono_font(px: float = 13, weight=QFont.Normal) -> QFont:
    f = QFont(MONO_FONT); f.setPixelSize(round(px)); f.setWeight(weight)
    return f


def _svg_pixmap(name: str, color: str, size: int):
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtCore import QByteArray
    # ClipForge's own "forge" set first (square ends, sharp joins, tinted bodies); the Lucide originals are the fallback
    forge = os.path.join(ASSETS, "icons", "forge", name + ".svg")
    try:
        with open(forge, encoding="utf-8") as f:
            data = f.read().replace("currentColor", color)
    except OSError:
        try:
            with open(os.path.join(ASSETS, "icons", ICON_FILES[name] + ".svg"), encoding="utf-8") as f:
                data = f.read()
        except OSError:
            return None
        data = data.replace("currentColor", color).replace('stroke-width="2"', 'stroke-width="1.85"')
        if name in _FILLED_ICONS:
            data = data.replace('fill="none"', f'fill="{color}"')
    r = QSvgRenderer(QByteArray(data.encode()))
    if not r.isValid():
        return None
    pm = QPixmap(size, size); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); r.render(p); p.end()
    return pm


def make_icon(name: str, color: str = "#e7e4dd") -> QIcon:
    key = (name, color)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    if name in ICON_FILES:
        icon = QIcon()
        ok = True
        for size in (16, 20, 22, 24, 32, 40, 48):
            for mode, state, col in ((QIcon.Normal, QIcon.Off, color), (QIcon.Active, QIcon.Off, "#ffffff"),
                                     (QIcon.Selected, QIcon.Off, "#ffffff"), (QIcon.Normal, QIcon.On, ACCENT),
                                     (QIcon.Active, QIcon.On, "#ffa97e"), (QIcon.Selected, QIcon.On, ACCENT),
                                     (QIcon.Disabled, QIcon.Off, ICON_DISABLED), (QIcon.Disabled, QIcon.On, ICON_DISABLED)):
                pm = _svg_pixmap(name, col, size)
                if pm is None:
                    ok = False; break
                icon.addPixmap(pm, mode, state)
            if not ok:
                break
        if ok:
            _ICON_CACHE[key] = icon
            return icon
    S = 64
    pm = QPixmap(S, S); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    col = QColor(color)
    pen = QPen(col, 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen); p.setBrush(Qt.NoBrush)

    def poly(*pts, close=False, fill=False):
        path = QPainterPath(); path.moveTo(*pts[0])
        for pt in pts[1:]:
            path.lineTo(*pt)
        if close:
            path.closeSubpath()
        if fill:
            p.fillPath(path, col)
        p.drawPath(path)

    def scissors(cx, cy, sc=1.0):
        p.drawEllipse(QPointF(cx - 9 * sc, cy + 14 * sc), 6 * sc, 6 * sc)
        p.drawEllipse(QPointF(cx + 9 * sc, cy + 14 * sc), 6 * sc, 6 * sc)
        p.drawLine(QPointF(cx - 5 * sc, cy + 9 * sc), QPointF(cx + 8 * sc, cy - 16 * sc))
        p.drawLine(QPointF(cx + 5 * sc, cy + 9 * sc), QPointF(cx - 8 * sc, cy - 16 * sc))

    if name == "add":
        p.drawLine(32, 12, 32, 52); p.drawLine(12, 32, 52, 32)
    elif name == "select":       # arrow pointer
        poly((18, 8), (18, 50), (29, 40), (37, 56), (44, 52), (36, 37), (50, 36), close=True, fill=True)
    elif name == "blade":        # razor: a vertical cut line with a small blade
        p.drawLine(32, 6, 32, 58)
        poly((22, 14), (42, 14), (42, 30), (22, 30), close=True)
    elif name in ("undo", "redo"):
        p.save()
        if name == "redo":
            p.translate(S, 0); p.scale(-1, 1)
        path = QPainterPath(); path.moveTo(16, 26); path.lineTo(40, 26)
        path.cubicTo(58, 26, 58, 52, 40, 52); path.lineTo(24, 52)
        p.drawPath(path)
        poly((26, 14), (14, 26), (26, 38))
        p.restore()
    elif name == "split":
        p.drawLine(32, 8, 32, 56)
        p.setPen(QPen(col, 4)); p.drawRect(QRectF(8, 20, 18, 24)); p.drawRect(QRectF(38, 20, 18, 24))
    elif name in ("del_left", "del_right"):
        p.save()
        if name == "del_right":
            p.translate(S, 0); p.scale(-1, 1)
        p.drawLine(40, 8, 40, 56)                       # playhead line
        r = QRectF(8, 20, 26, 24)
        p.fillRect(r, QColor(col.red(), col.green(), col.blue(), 70))
        p.setPen(QPen(col, 4)); p.drawLine(QPointF(12, 24), QPointF(30, 40)); p.drawLine(QPointF(30, 24), QPointF(12, 40))
        p.setPen(QPen(col, 4)); p.drawRect(QRectF(44, 20, 14, 24))
        p.restore()
    elif name == "delete":       # trash can
        p.drawLine(12, 18, 52, 18); p.drawLine(26, 18, 26, 11); p.drawLine(26, 11, 38, 11); p.drawLine(38, 11, 38, 18)
        poly((17, 18), (20, 55), (44, 55), (47, 18))
        p.drawLine(27, 28, 27, 46); p.drawLine(37, 28, 37, 46)
    elif name == "marker":       # flag/pin
        poly((18, 10), (46, 10), (46, 38), (32, 50), (18, 38), close=True)
        p.drawLine(32, 50, 32, 58)
    elif name == "crop":
        p.drawLine(18, 6, 18, 46); p.drawLine(18, 46, 58, 46)
        p.drawLine(6, 18, 46, 18); p.drawLine(46, 18, 46, 58)
    elif name == "mirror":
        p.setPen(QPen(col, 3, Qt.DashLine)); p.drawLine(32, 6, 32, 58)
        p.setPen(pen)
        poly((26, 14), (8, 48), (26, 48), close=True, fill=True)
        poly((38, 14), (56, 48), (38, 48), close=True)
    elif name == "mic":
        p.drawRoundedRect(QRectF(23, 6, 18, 32), 9, 9)
        path = QPainterPath(); path.moveTo(14, 30); path.cubicTo(14, 52, 50, 52, 50, 30); p.drawPath(path)
        p.drawLine(32, 47, 32, 58); p.drawLine(22, 58, 42, 58)
    elif name == "magnet":
        path = QPainterPath(); path.moveTo(14, 10); path.lineTo(14, 32)
        path.cubicTo(14, 58, 50, 58, 50, 32); path.lineTo(50, 10)
        p.setPen(QPen(col, 9, Qt.SolidLine, Qt.FlatCap)); p.drawPath(path)
        p.setPen(QPen(QColor("#ff6b6b") if color != "#827b6f" else col, 9, Qt.SolidLine, Qt.FlatCap))
        p.drawLine(14, 8, 14, 18); p.drawLine(50, 8, 50, 18)
    elif name == "snap":         # two clips meeting at a guide line
        p.setPen(QPen(col, 3, Qt.DashLine)); p.drawLine(32, 4, 32, 60)
        p.setPen(pen)
        p.drawRect(QRectF(6, 16, 24, 14)); p.drawRect(QRectF(34, 34, 24, 14))
        poly((20, 50), (28, 50)); poly((24, 46), (28, 50), (24, 54))
    elif name == "link":
        p.save(); p.translate(32, 32); p.rotate(-45)
        p.drawRoundedRect(QRectF(-26, -9, 28, 18), 9, 9)
        p.drawRoundedRect(QRectF(-2, -9, 28, 18), 9, 9)
        p.restore()
    elif name == "hover":        # eye over a timeline
        path = QPainterPath(); path.moveTo(6, 28); path.cubicTo(20, 8, 44, 8, 58, 28)
        path.cubicTo(44, 48, 20, 48, 6, 28); p.drawPath(path)
        p.setBrush(col); p.drawEllipse(QPointF(32, 28), 7, 7); p.setBrush(Qt.NoBrush)
        p.drawLine(8, 56, 56, 56)
    elif name == "fit":
        for (x, y, dx, dy) in ((8, 8, 1, 1), (56, 8, -1, 1), (8, 56, 1, -1), (56, 56, -1, -1)):
            poly((x + 14 * dx, y), (x, y), (x, y + 14 * dy))
        p.drawRect(QRectF(22, 24, 20, 16))
    elif name in ("zoom_in", "zoom_out"):
        p.drawEllipse(QPointF(27, 27), 17, 17)
        p.setPen(QPen(col, 7, Qt.SolidLine, Qt.RoundCap)); p.drawLine(40, 40, 56, 56)
        p.setPen(pen); p.drawLine(19, 27, 35, 27)
        if name == "zoom_in":
            p.drawLine(27, 19, 27, 35)
    elif name == "music":
        p.drawLine(24, 46, 24, 12); p.drawLine(24, 12, 50, 6); p.drawLine(50, 6, 50, 40)
        p.setBrush(col); p.drawEllipse(QPointF(17, 46), 8, 6); p.drawEllipse(QPointF(43, 40), 8, 6)
    elif name == "more":
        p.setBrush(col)
        for x in (16, 32, 48):
            p.drawEllipse(QPointF(x, 32), 4.5, 4.5)
    elif name == "gear":
        p.drawEllipse(QPointF(32, 32), 9, 9)
        import math
        for k in range(8):
            a = k * math.pi / 4
            p.drawLine(QPointF(32 + 15 * math.cos(a), 32 + 15 * math.sin(a)),
                       QPointF(32 + 22 * math.cos(a), 32 + 22 * math.sin(a)))
        p.drawEllipse(QPointF(32, 32), 16, 16)
    elif name == "cc":
        p.drawRoundedRect(QRectF(6, 14, 52, 36), 7, 7)
        f = QFont("Arial"); f.setBold(True); f.setPixelSize(20); p.setFont(f)
        p.drawText(QRectF(6, 14, 52, 36), Qt.AlignCenter, "CC")
    elif name == "silence":
        for x, h in ((8, 14), (14, 26), (20, 18), (44, 22), (50, 30), (56, 12)):
            p.drawLine(x, 32 - h // 2, x, 32 + h // 2)
        pen2 = QPen(col, 3, Qt.DashLine); p.setPen(pen2)
        p.drawLine(27, 32, 37, 32)
        p.setPen(QPen(col, 4)); p.drawLine(27, 12, 37, 52); p.drawLine(37, 12, 27, 52)
    elif name == "duck":
        # a note with a down arrow: music dips under the voice
        p.drawLine(20, 42, 20, 12); p.drawLine(20, 12, 38, 8); p.drawLine(38, 8, 38, 36)
        p.setBrush(col); p.drawEllipse(QPointF(14, 42), 7, 5); p.drawEllipse(QPointF(32, 36), 7, 5)
        p.setBrush(Qt.NoBrush)
        p.drawLine(52, 22, 52, 54); poly((44, 46), (52, 56), (60, 46))
    elif name == "import":
        p.drawLine(32, 8, 32, 40); poly((20, 28), (32, 40), (44, 28))
        poly((10, 40), (10, 56), (54, 56), (54, 40))
    elif name == "title":
        p.drawLine(14, 12, 50, 12); p.drawLine(32, 12, 32, 54)
    elif name == "grid":
        for x in (10, 36):
            for y in (10, 36):
                p.drawRoundedRect(QRectF(x, y, 18, 18), 3, 3)
    elif name == "list":
        for y in (14, 32, 50):
            p.drawRect(QRectF(8, y - 5, 10, 10)); p.drawLine(26, y, 56, y)
    elif name == "freeze":       # snowflake
        import math
        for k in range(3):
            a = math.pi / 3 * k
            dx, dy = math.cos(a) * 24, math.sin(a) * 24
            p.drawLine(QPointF(32 - dx, 32 - dy), QPointF(32 + dx, 32 + dy))
            for sgn in (-1, 1):
                tx, ty = 32 + sgn * dx * 0.62, 32 + sgn * dy * 0.62
                b1, b2 = a + math.pi / 4 * 3, a - math.pi / 4 * 3
                if sgn < 0:
                    b1, b2 = b1 + math.pi, b2 + math.pi
                p.drawLine(QPointF(tx, ty), QPointF(tx + math.cos(b1) * 8, ty + math.sin(b1) * 8))
                p.drawLine(QPointF(tx, ty), QPointF(tx + math.cos(b2) * 8, ty + math.sin(b2) * 8))
    elif name == "reverse":      # two left-pointing play triangles
        poly((30, 14), (8, 32), (30, 50), close=True, fill=True)
        poly((56, 14), (34, 32), (56, 50), close=True, fill=True)
    elif name == "detach":       # film strip + note pulled apart
        p.drawRect(QRectF(6, 8, 30, 22))
        for x in (12, 21, 30):
            p.drawLine(x, 8, x, 12); p.drawLine(x, 26, x, 30)
        p.drawEllipse(QPointF(42, 52), 6, 5)
        p.drawLine(48, 52, 48, 34); p.drawLine(48, 34, 58, 38)
        p.setPen(QPen(col, 3, Qt.DashLine)); p.drawLine(10, 40, 30, 40)
    elif name == "transition":   # two frames crossing
        p.drawRect(QRectF(6, 14, 30, 30))
        p.setBrush(col); p.setOpacity(0.55); p.drawRect(QRectF(28, 22, 30, 30)); p.setOpacity(1.0)
        p.setBrush(Qt.NoBrush)
    elif name == "filter":       # three overlapping circles
        for cx, cy in ((24, 24), (40, 24), (32, 38)):
            p.drawEllipse(QPointF(cx, cy), 14, 14)
    elif name == "media":        # photo + play
        p.drawRoundedRect(QRectF(6, 10, 52, 44), 6, 6)
        poly((26, 22), (42, 32), (26, 42), close=True, fill=True)
    elif name == "proxy":        # small film frame with a fast arrow
        p.drawRect(QRectF(6, 14, 34, 36))
        poly((46, 22), (58, 32), (46, 42))
        p.drawLine(16, 32, 30, 32)
    p.end()
    icon = QIcon(pm)
    _ICON_CACHE[key] = icon
    return icon


# =========================================================================== thumbnails
class _ThumbSignals(QObject):
    done = Signal(str, str)


class ThumbJob(QRunnable):
    def __init__(self, path, out, signals):
        super().__init__()
        self.path, self.out, self.signals = path, out, signals

    def run(self):
        try:
            if E.make_thumbnail(self.path, self.out):
                self.signals.done.emit(self.path, self.out)
        except Exception:
            pass


class ThumbCache(QObject):
    updated = Signal(str)

    def __init__(self):
        super().__init__()
        self.pix: dict[str, QPixmap] = {}
        self.pending = set()
        self.sig = _ThumbSignals()
        self.sig.done.connect(self._done)
        self.pool = QThreadPool.globalInstance()

    def get(self, path: str) -> QPixmap | None:
        if path in self.pix:
            return self.pix[path]
        if path not in self.pending and E.kind_for(path) != "audio":
            self.pending.add(path)
            key = hashlib.md5(path.encode("utf-8")).hexdigest()
            out = os.path.join(THUMB_DIR, key + ".png")
            if os.path.exists(out):
                self._done(path, out)
            else:
                self.pool.start(ThumbJob(path, out, self.sig))
        return None

    def _done(self, path, out):
        pm = QPixmap(out)
        if not pm.isNull():
            self.pix[path] = pm
            self.updated.emit(path)


class _WaveSignals(QObject):
    done = Signal(str, object)


class WaveJob(QRunnable):
    def __init__(self, path, out, signals):
        super().__init__()
        self.path, self.out, self.signals = path, out, signals

    def run(self):
        pk = None
        try:
            import numpy as np
            pk = E.audio_levels(self.path)
            if pk is not None:
                np.save(self.out, pk)
        except Exception as ex:
            log(f"waveform failed for {self.path}: {ex}")
        self.signals.done.emit(self.path, pk)


class WaveCache(QObject):
    """Real waveforms of the sound in each file (made once in the background, kept on disk)."""
    updated = Signal(str)

    def __init__(self):
        super().__init__()
        self.peaks = {}
        self.pending = set()
        self.sig = _WaveSignals()
        self.sig.done.connect(self._done)
        self.pool = QThreadPool.globalInstance()

    def get(self, path: str):
        if path in self.peaks:
            return self.peaks[path]
        if path and path not in self.pending and os.path.isfile(path):
            self.pending.add(path)
            try:
                st = os.stat(path)
                key = hashlib.md5(f"{path}|{st.st_size}|{st.st_mtime}|levels{E.WAVE_RATE}".encode("utf-8")).hexdigest()
            except OSError:
                return None
            d = os.path.join(LOG_DIR, "waves"); os.makedirs(d, exist_ok=True)
            out = os.path.join(d, key + ".npy")
            if os.path.exists(out):
                try:
                    import numpy as np
                    self._done(path, np.load(out))
                    return self.peaks.get(path)
                except Exception:
                    pass
            self.pool.start(WaveJob(path, out, self.sig))
        return None

    def _done(self, path, pk):
        if pk is not None and len(pk) and getattr(pk, "ndim", 1) == 2:
            self.peaks[path] = pk.astype("float32")      # real levels: [peak, loudness] per step
            self.updated.emit(path)


class _StripSignals(QObject):
    done = Signal(str, object)


class StripJob(QRunnable):
    def __init__(self, path, duration, out_dir, count, signals):
        super().__init__()
        self.args = (path, duration, out_dir, count)
        self.signals = signals

    def run(self):
        try:
            frames = E.make_filmstrip(*self.args)
            self.signals.done.emit(self.args[0], frames)
        except Exception:
            pass


class FilmstripCache(QObject):
    """Frames from across each video, so the timeline shows how the clip changes over time."""
    updated = Signal(str)

    def __init__(self):
        super().__init__()
        self.frames: dict[str, list] = {}     # path -> [(source_t, QPixmap)]
        self.scaled: dict[tuple, list] = {}   # (path, height) -> [QPixmap]
        self.pending = set()
        self.sig = _StripSignals()
        self.sig.done.connect(self._done)
        self.pool = QThreadPool.globalInstance()

    def get(self, path: str, duration: float):
        if path in self.frames:
            return self.frames[path]
        if path not in self.pending and duration > 0:
            self.pending.add(path)
            count = int(min(60, max(24, duration / 2)))
            try:
                stamp = str(os.path.getmtime(path))
            except OSError:
                stamp = ""
            key = hashlib.md5(f"{path}|{stamp}|{count}".encode("utf-8")).hexdigest()
            self.pool.start(StripJob(path, duration, os.path.join(THUMB_DIR, "strip_" + key), count, self.sig))
        return None

    def scaled_frames(self, path: str, height: int):
        k = (path, height)
        if k not in self.scaled:
            self.scaled[k] = [pm.scaledToHeight(height, Qt.SmoothTransformation) for _t, pm in self.frames[path]]
        return self.scaled[k]

    def _done(self, path, frames):
        loaded = [(t, QPixmap(f)) for t, f in frames]
        loaded = [(t, pm) for t, pm in loaded if not pm.isNull()]
        if loaded:
            self.frames[path] = loaded
            self.scaled = {k: v for k, v in self.scaled.items() if k[0] != path}
            self.updated.emit(path)


THUMBS: ThumbCache | None = None
STRIPS: FilmstripCache | None = None
class LevelMeter(QWidget):
    """The mix's loudness while it plays: a dB bar (green, yellow, red near 0 dB) with the peak held for a
    moment, and a red CLIP light when the sound goes over full scale."""
    FLOOR = -48.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(170, 22)
        self.peak_db = self.rms_db = self.hold_db = self.FLOOR
        self.hold_t = 0.0
        self.clip_t = 0.0
        self.setToolTip("Level meter: how loud the mix is while it plays (dBFS). Keep the peaks out of the red; "
                        "a red CLIP light means the sound is too loud and will distort.")

    @staticmethod
    def to_db(v: float) -> float:
        import math
        return 20 * math.log10(v) if v > 1e-5 else -100.0

    def set_level(self, peak: float, rms: float):
        import time as _t
        now = _t.monotonic()
        p, r = self.to_db(peak), self.to_db(rms)
        # quick attack, slower fall (like a hardware meter)
        self.peak_db = p if p > self.peak_db else max(p, self.peak_db - 1.6)
        self.rms_db = r if r > self.rms_db else max(r, self.rms_db - 1.0)
        if p >= self.hold_db or now - self.hold_t > 1.2:
            self.hold_db, self.hold_t = p, now
        if peak >= 0.999:
            self.clip_t = now
        self.update()

    def reset(self):
        self.peak_db = self.rms_db = self.hold_db = self.FLOOR
        self.update()

    def _x(self, db, w):
        return max(0.0, min(1.0, (db - self.FLOOR) / -self.FLOOR)) * w

    def paintEvent(self, e):
        import time as _t
        p = QPainter(self)
        W, H = self.width() - 30, self.height()
        p.fillRect(QRectF(0, 0, W, H), QColor("#12100e"))
        bar = QRectF(1, 3, W - 2, H - 10)
        g = QLinearGradient(bar.left(), 0, bar.right(), 0)
        g.setColorAt(0.0, QColor("#2f9e5b")); g.setColorAt(self._x(-12, 1), QColor("#4cc46f"))
        g.setColorAt(self._x(-6, 1), QColor("#e3c34a")); g.setColorAt(self._x(-1, 1), QColor("#ff5a3c"))
        g.setColorAt(1.0, QColor("#ff3030"))
        pw = self._x(self.peak_db, bar.width())
        p.save(); p.setOpacity(0.45)
        p.fillRect(QRectF(bar.left(), bar.top(), pw, bar.height()), g)     # peak: lighter
        p.restore()
        p.fillRect(QRectF(bar.left(), bar.top(), self._x(self.rms_db, bar.width()), bar.height()), g)   # loudness
        hx = bar.left() + self._x(self.hold_db, bar.width())
        if self.hold_db > self.FLOOR + 1:
            p.fillRect(QRectF(hx - 1, bar.top(), 2, bar.height()), QColor("#f4efe6"))
        p.setPen(QColor("#6d665c"))
        f = p.font(); f.setPixelSize(8); p.setFont(f)
        for db in (-36, -24, -12, -6, 0):
            x = bar.left() + self._x(db, bar.width())
            p.drawLine(QPointF(x, bar.bottom() + 1), QPointF(x, bar.bottom() + 3))
        lit = _t.monotonic() - self.clip_t < 1.5
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ff3030") if lit else QColor("#3a2622"))
        p.drawRoundedRect(QRectF(W + 3, 3, 26, H - 6), 2, 2)
        p.setPen(QColor("#ffffff") if lit else QColor("#7a5a52"))
        f.setPixelSize(9); f.setBold(True); p.setFont(f)
        p.drawText(QRectF(W + 3, 3, 26, H - 6), Qt.AlignCenter, "CLIP")
        p.end()


_OFFLINE: dict = {}      # path -> (checked at, missing?)


def is_offline(c) -> bool:
    """The clip's file can't be found (moved, renamed, deleted, or on a drive that isn't plugged in)."""
    if c is None or c.kind not in ("video", "audio", "image") or not c.path:
        return False
    import time as _t
    now = _t.monotonic()
    hit = _OFFLINE.get(c.path)
    if hit is None or now - hit[0] > 2.0:
        hit = (now, not os.path.exists(c.path))
        _OFFLINE[c.path] = hit
    return hit[1]


def forget_offline():
    _OFFLINE.clear()


WAVES = None      # WaveCache, made with the first timeline


def dropped_paths(md, parent=None) -> list:
    """Local files (folders expanded) from a drag; explains when the drop isn't a file on this PC."""
    out = []
    for u in md.urls():
        if not u.isLocalFile():
            continue
        p = u.toLocalFile()
        if os.path.isdir(p):
            exts = E.VIDEO_EXT | E.IMAGE_EXT | E.AUDIO_EXT
            for root, _dirs, names in os.walk(p):
                out += [os.path.join(root, n) for n in sorted(names) if os.path.splitext(n)[1].lower() in exts]
        elif os.path.exists(p):
            out.append(p)
    if not out and parent is not None:
        log(f"drop without usable files: formats={md.formats()[:8]} urls={[u.toString()[:80] for u in md.urls()]}")
        QMessageBox.information(parent, "Drop files here",
                                "That didn't contain any files ClipForge can open.\n\n"
                                "Drag video, photo or audio files from File Explorer. Files on a phone, in a zip, "
                                "or in a web browser need to be saved to your PC first.")
    return out


# ready-made title styles for the Text panel: name -> clip settings
TEXT_PRESETS = {
    "Simple": dict(text_color="#ffffff", text_size=96, outline=0, shadow=True, text_box=False, text_anim="fade"),
    "Outlined": dict(text_color="#ffffff", text_size=100, outline=5, shadow=False, text_box=False, text_anim="pop"),
    "Bold yellow": dict(text_color="#ffd84a", text_size=110, outline=6, shadow=True, text_box=False, text_anim="pop"),
    "Boxed": dict(text_color="#ffffff", text_size=80, outline=0, shadow=False, text_box=True, text_anim="fade"),
    "Lower third": dict(text_color="#ffffff", text_size=60, outline=0, shadow=False, text_box=True, text_anim="slide",
                        pip_y=0.84, text="Name Surname"),
    "Neon": dict(text_color="#5ee7ff", text_size=104, outline=3, shadow=True, text_box=False, text_anim="fade"),
    "Typewriter": dict(text_color="#ffffff", text_size=84, outline=2, shadow=False, text_box=False, text_anim="type",
                       font="Courier New"),
    "Big title": dict(text_color="#ffffff", text_size=160, outline=7, shadow=True, text_box=False, text_anim="slide",
                      font="Impact", bold=False, text="TITLE"),
}


# ---- text templates: several animated titles placed together (offsets in seconds)
TEXT_TEMPLATES = {
    "Intro title": [dict(text="MY VIDEO", text_size=150, font="Impact", bold=False, outline=6, shadow=True,
                         text_anim="pop", pip_y=0.45, dur=4.0),
                    dict(text="a film by you", text_size=54, text_anim="fade", pip_y=0.6, at=0.5, dur=3.5)],
    "Lower third": [dict(text="Name Surname", text_size=64, text_box=True, text_anim="slide", pip_x=0.27, pip_y=0.79,
                         dur=4.0),
                    dict(text="Job title · Place", text_size=40, text_color="#ffd84a", text_anim="slide",
                         pip_x=0.27, pip_y=0.88, at=0.3, dur=3.7)],
    "Countdown": [dict(text=t, text_size=260, font="Impact", bold=False, outline=8, shadow=True, text_anim="pop",
                       at=float(i), dur=1.0, text_color=("#ffd84a" if t == "GO!" else "#ffffff"))
                  for i, t in enumerate(("3", "2", "1", "GO!"))],
    "Chapter": [dict(text="CHAPTER 1", text_size=50, text_color="#ffd84a", text_anim="fade", pip_y=0.41, dur=3.5),
                dict(text="The beginning", text_size=120, outline=4, shadow=True, text_anim="slide", pip_y=0.53,
                     at=0.3, dur=3.2)],
    "Quote": [dict(text="“Your quote goes here”", text_size=80, font="Georgia", shadow=True, text_anim="fade",
                   pip_y=0.45, dur=5.0),
              dict(text="— Author", text_size=48, text_color="#c9ceda", text_anim="fade", pip_y=0.6, at=0.8, dur=4.2)],
    "Breaking news": [dict(text="BREAKING NEWS", text_size=58, text_box=True, text_color="#ff5a5a", text_anim="slide",
                           pip_x=0.24, pip_y=0.78, dur=5.0),
                      dict(text="Something big just happened", text_size=46, text_box=True, text_anim="type",
                           pip_x=0.3, pip_y=0.87, at=0.4, dur=4.6)],
    "Subscribe": [dict(sticker="Subscribe", pip_x=0.5, pip_y=0.83, pip_scale=0.26, dur=4.0)],
    "The end": [dict(text="THE END", text_size=170, font="Impact", bold=False, outline=6, shadow=True,
                     text_anim="fade", pip_y=0.45, dur=4.0),
                dict(text="thanks for watching", text_size=52, text_anim="fade", pip_y=0.62, at=0.8, dur=3.2)],
}


def template_icon(name: str, w: int = 112, h: int = 64) -> QIcon:
    """A small card showing the template's titles where they appear on screen."""
    pm = QPixmap(w * 2, h * 2); pm.fill(Qt.transparent)     # drawn at 2× so it stays sharp when cards grow
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.scale(2, 2)
    bg = QPainterPath(); bg.addRoundedRect(QRectF(0, 0, w, h), 3, 3)
    g = QLinearGradient(0, 0, w, h); g.setColorAt(0, QColor("#604435")); g.setColorAt(1, QColor("#322e29"))
    p.fillPath(bg, g)
    items = TEXT_TEMPLATES[name]
    if name == "Countdown":
        items = items[:1]
    for it in items:
        if "sticker" in it:
            im = sticker_image(it["sticker"])
            sc = w * 0.55 / im.width()
            iw, ih = im.width() * sc, im.height() * sc
            p.drawImage(QRectF(w * it["pip_x"] - iw / 2, h * it["pip_y"] - ih / 2, iw, ih), im)
            continue
        f = QFont(it.get("font", "Arial")); f.setBold(it.get("bold", True))
        f.setPixelSize(max(6, int(it["text_size"] * h / 1080 * 1.25)))
        fm = QFontMetrics(f)
        tw = fm.horizontalAdvance(it["text"])
        x = w * it.get("pip_x", 0.5) - tw / 2
        y = h * it.get("pip_y", 0.5) + fm.ascent() / 2 - 1
        path = QPainterPath(); path.addText(x, y, f, it["text"])
        if it.get("text_box"):
            p.fillRect(path.boundingRect().adjusted(-3, -2, 3, 2), QColor(0, 0, 0, 150))
        if it.get("outline"):
            p.strokePath(path, QPen(QColor(0, 0, 0), 1.6))
        p.fillPath(path, QColor(it.get("text_color", "#ffffff")))
    p.end()
    return QIcon(pm)


# ---- stickers: coloured, white-bordered graphics added as picture overlays
STICKERS = [  # (name, lucide icon or None for a drawn badge, colour)
    ("Heart", "heart", "#ff4d6d"), ("Star", "star", "#ffd84a"), ("Like", "thumbs-up", "#4f8cff"),
    ("Fire", "flame", "#ff8a1f"), ("Zap", "zap", "#ffe14a"), ("Crown", "crown", "#ffc83d"),
    ("Subscribe", None, "#ff1f3d"), ("NEW!", None, "#ffd84a"), ("Wow!", None, "#ffffff"),
    ("Arrow", "arrow-big-right", "#ffd84a"), ("Arrow down", "arrow-big-down", "#ffd84a"), ("Circle", None, "#ff3b3b"),
    ("Check", "circle-check", "#2ecc71"), ("Cross", "circle-x", "#ff4d4d"), ("Pin", "map-pin", "#ff4d4d"),
    ("Bell", "bell", "#ffd84a"), ("Smile", "smile", "#ffd84a"), ("Laugh", "laugh", "#ffd84a"),
    ("Sparkles", "sparkles", "#fff3a0"), ("Gift", "gift", "#ff6fb1"), ("Party", "party-popper", "#ff9f43"),
]
# moving stickers: a sticker above, animated in a loop and saved as a GIF (name: (sticker, motion))
ANIMATED_STICKERS = {
    "Beating heart": ("Heart", "pulse"), "Spinning star": ("Star", "spin"), "Bouncing arrow": ("Arrow down", "bounce"),
    "Ringing bell": ("Bell", "rock"), "Twinkle": ("Sparkles", "twinkle"), "Fire flicker": ("Fire", "flicker"),
}
STICKERS += [(n, None, "#ffffff") for n in ANIMATED_STICKERS]
_STICKER_IMG: dict = {}
PACK_STICKERS: dict = {}     # sticker name -> picture file from a content pack
ANIM_FRAMES, ANIM_DELAY = 24, 0.05     # one loop of a moving sticker: 24 frames, 1.2 s


def animated_sticker_frame(name: str, k: int, S: int = 384):
    """Frame k of a moving sticker (transparent QImage S×S)."""
    import math
    from PySide6.QtGui import QImage
    base, motion = ANIMATED_STICKERS[name]
    src = sticker_image(base)
    u = k / ANIM_FRAMES                     # 0..1 around the loop
    img = QImage(S, S, QImage.Format_ARGB32_Premultiplied); img.fill(0)
    p = QPainter(img); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
    side = S * 0.66
    sc, ang, dy, op = 1.0, 0.0, 0.0, 1.0
    if motion == "pulse":                   # two quick beats, then rest
        sc = 1 + 0.16 * max(0.0, math.sin(u * 4 * math.pi)) * (1 if u < 0.5 else 0)
    elif motion == "spin":
        ang = 360 * u
    elif motion == "bounce":
        dy = -abs(math.sin(u * math.pi)) * S * 0.16
        sc = 1 + 0.05 * math.cos(u * 2 * math.pi)
    elif motion == "rock":
        ang = 18 * math.sin(u * 4 * math.pi) * (1 - u)
    elif motion == "twinkle":
        sc = 0.8 + 0.28 * (0.5 + 0.5 * math.cos(u * 2 * math.pi))    # GIFs are see-through or not: no fading
        ang = 10 * math.sin(u * 2 * math.pi)
    elif motion == "flicker":
        sc = 1 + 0.06 * math.sin(u * 6 * math.pi) + 0.03 * math.sin(u * 10 * math.pi)
        ang = 4 * math.sin(u * 8 * math.pi)
    p.setOpacity(op)
    p.translate(S / 2, S / 2 + dy)
    p.rotate(ang)
    p.scale(sc, sc)
    if motion == "flicker":                 # flames grow from the bottom
        p.translate(0, side * 0.5 * (1 - 1 / sc))
    p.drawImage(QRectF(-side / 2, -side / 2, side, side), src)
    p.end()
    return img


def _svg_layer(p, name, fill, stroke, width, rect):
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtCore import QByteArray
    try:
        with open(os.path.join(ASSETS, "icons", name + ".svg"), encoding="utf-8") as f:
            data = f.read()
    except OSError:
        return
    data = (data.replace('fill="none"', f'fill="{fill}"').replace("currentColor", stroke)
            .replace('stroke-width="2"', f'stroke-width="{width}"'))
    QSvgRenderer(QByteArray(data.encode())).render(p, rect)


def sticker_image(name: str):
    """The sticker as a transparent QImage (cached)."""
    from PySide6.QtGui import QImage
    if name in _STICKER_IMG:
        return _STICKER_IMG[name]
    if name in PACK_STICKERS:
        img = QImage(PACK_STICKERS[name])
        if img.isNull():
            img = QImage(64, 64, QImage.Format_ARGB32_Premultiplied); img.fill(0)
        elif max(img.width(), img.height()) > 1024:
            img = img.scaled(1024, 1024, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        _STICKER_IMG[name] = img
        return img
    if name in ANIMATED_STICKERS:
        img = animated_sticker_frame(name, 0)
        _STICKER_IMG[name] = img
        return img
    icon, col = next(((i, c) for n, i, c in STICKERS if n == name), (None, "#ffffff"))
    dark = QColor(col).darker(230).name()
    if icon:
        S = 512
        img = QImage(S, S, QImage.Format_ARGB32_Premultiplied); img.fill(0)
        p = QPainter(img); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(40, 40, S - 80, S - 80)
        _svg_layer(p, icon, "#00000055", "#00000055", 6.5, r.translated(0, 14))     # soft shadow
        _svg_layer(p, icon, "#ffffff", "#ffffff", 6.0, r)                         # white sticker border
        _svg_layer(p, icon, col, dark, 1.6, r)
        p.end()
    else:
        W, H = {"Subscribe": (620, 200), "NEW!": (460, 460), "Wow!": (520, 420), "Circle": (512, 512)}[name]
        img = QImage(W, H, QImage.Format_ARGB32_Premultiplied); img.fill(0)
        p = QPainter(img); p.setRenderHint(QPainter.Antialiasing)
        f = QFont(UI_FONT); f.setBold(True)
        if name == "Subscribe":
            body = QRectF(16, 16, W - 32, H - 40)
            p.setPen(Qt.NoPen); p.setBrush(QColor(0, 0, 0, 90)); p.drawRoundedRect(body.translated(0, 10), 34, 34)
            p.setPen(QPen(QColor("white"), 10)); p.setBrush(QColor(col)); p.drawRoundedRect(body, 34, 34)
            _svg_layer(p, "bell", "#ffffff", "#ffffff", 1.6, QRectF(56, H / 2 - 62, 96, 96))
            f.setPixelSize(82); p.setFont(f); p.setPen(QColor("white"))
            p.drawText(QRectF(160, 16, W - 190, H - 44), Qt.AlignCenter, "SUBSCRIBE")
        elif name == "NEW!":
            import math
            path = QPainterPath(); cx, cy, n = W / 2, H / 2, 16
            for k in range(n * 2):
                rr = (W / 2 - 18) if k % 2 == 0 else (W / 2 - 78)
                a = math.pi * k / n
                pt = QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a))
                path.moveTo(pt) if k == 0 else path.lineTo(pt)
            path.closeSubpath()
            p.setPen(QPen(QColor("white"), 12, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.setBrush(QColor(col))
            p.drawPath(path)
            f.setPixelSize(118); p.setFont(f); p.setPen(QColor("#e8202f"))
            p.save(); p.translate(cx, cy); p.rotate(-12)
            p.drawText(QRectF(-W / 2, -H / 2, W, H), Qt.AlignCenter, "NEW!"); p.restore()
        elif name == "Wow!":
            path = QPainterPath(); path.addEllipse(QRectF(20, 20, W - 40, H - 130))
            tail = QPainterPath(); tail.moveTo(W * 0.3, H - 160); tail.lineTo(W * 0.18, H - 22); tail.lineTo(W * 0.48, H - 128)
            tail.closeSubpath(); path = path.united(tail)
            p.setPen(QPen(QColor("#1b1c21"), 12, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.setBrush(QColor(col))
            p.drawPath(path)
            f.setPixelSize(120); p.setFont(f); p.setPen(QColor("#1b1c21"))
            p.drawText(QRectF(20, 20, W - 40, H - 130), Qt.AlignCenter, "Wow!")
        else:  # Circle: a hand-drawn style ring to point at something
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("white"), 34, Qt.SolidLine, Qt.RoundCap)); p.drawEllipse(QRectF(40, 52, W - 80, H - 104))
            p.setPen(QPen(QColor(col), 20, Qt.SolidLine, Qt.RoundCap)); p.drawEllipse(QRectF(40, 52, W - 80, H - 104))
        p.end()
    _STICKER_IMG[name] = img
    return img


def sticker_path(name: str) -> str:
    """The sticker saved as a PNG (so the export can use it), made once."""
    d = os.path.join(LOG_DIR, "stickers")
    os.makedirs(d, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower()
    if name in PACK_STICKERS and E.is_animated(PACK_STICKERS[name]):     # a pack's moving GIF: used as it is
        out = os.path.join(d, "pack_" + slug + ".gif")
        import shutil
        shutil.copyfile(PACK_STICKERS[name], out)
        return out
    if name in PACK_STICKERS:          # a pack's picture, saved as a PNG the export can always read
        out = os.path.join(d, "pack_" + slug + ".png")
        sticker_image(name).save(out)
        return out
    if name in ANIMATED_STICKERS:
        out = os.path.join(d, "anim_" + slug + ".gif")
        if not os.path.isfile(out) and not make_sticker_gif(name, out):
            out = os.path.join(d, "anim_" + slug + ".png")      # no GIF writer: a still one
            sticker_image(name).save(out)
        return out
    out = os.path.join(d, re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower() + ".png")
    if not os.path.isfile(out):
        sticker_image(name).save(out)
    return out


def make_sticker_gif(name: str, out: str) -> bool:
    """Write a moving sticker as a looping GIF (ffmpeg's palette tools keep it crisp and see-through)."""
    import shutil
    import tempfile
    wd = tempfile.mkdtemp(prefix="clipforge_sticker_")
    try:
        for k in range(ANIM_FRAMES):
            animated_sticker_frame(name, k).save(os.path.join(wd, f"f{k:03d}.png"))
        tmp = out + ".part.gif"
        rc = subprocess_run([E.find_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
                             "-framerate", f"{1 / ANIM_DELAY:g}", "-i", os.path.join(wd, "f%03d.png"),
                             "-filter_complex", "split[a][b];[a]palettegen=reserve_transparent=1:stats_mode=full[p];"
                                                "[b][p]paletteuse=alpha_threshold=96:dither=none",
                             "-loop", "0", tmp], timeout=60)
        if rc == 0 and os.path.isfile(tmp) and os.path.getsize(tmp) > 0:
            os.replace(tmp, out)
            return True
        return False
    finally:
        shutil.rmtree(wd, ignore_errors=True)


def subprocess_run(args, cwd=None, timeout=60) -> int:
    """Run a command quietly (no console window); return its exit code."""
    import subprocess
    try:
        return subprocess.run(args, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=timeout, creationflags=E._NO_WINDOW).returncode
    except Exception:
        return -1


class LookPreviews:
    """Small previews of every look on ONE frame of a clip, made in the background.

    The frame is grabbed once and each look is applied to that same picture, so every
    thumbnail shows the same moment. A newer request makes older work stop and be ignored,
    and each batch works in its own temporary folder, so pictures never mix."""

    def __init__(self, w: int, h: int, max_w: int):
        self.w, self.h, self.max_w = w, h, max_w
        self.cache: dict = {}
        self.key = None
        self.gen = 0

    @staticmethod
    def frame_time(c, local: float | None) -> float:
        """Where in the source to take the picture: under the playhead, else 1 s in."""
        if c.kind == "image":
            return 0.0
        if local is not None and 0.0 <= local < c.duration:
            return c.src_at(local)
        return c.src_at(min(1.0, c.duration / 2))

    def request(self, c, src_t: float, names: list, show) -> None:
        """show(name, QIcon | None) is called on the GUI thread for each look."""
        key = (c.path, c.kind, round(src_t, 2), c.rotation, c.flip_h)
        if key == self.key:
            return
        self.key = key
        self.gen += 1
        gen = self.gen
        todo = []
        for n in names:
            ic = self.cache.get(key + (n,))
            show(n, ic)
            if ic is None:
                todo.append(n)
        if not todo:
            return
        import queue
        import threading
        from PySide6.QtGui import QImage
        results: queue.Queue = queue.Queue()

        def run(args_wd) -> bool:
            args, wd = args_wd
            try:
                return subprocess_run(args, wd) == 0
            finally:
                shutil.rmtree(wd, ignore_errors=True)

        def work():
            wd = tempfile.mkdtemp(prefix="clipforge_looks_")
            try:
                base = os.path.join(wd, "frame.png")
                src = E.Clip(path=c.path, kind=c.kind, rotation=c.rotation, flip_h=c.flip_h)
                if not run(E.still_command(src, src_t, base, max_w=self.max_w)) or not os.path.isfile(base):
                    return
                for i, n in enumerate(todo):
                    if self.gen != gen:
                        return
                    out = os.path.join(wd, f"look{i}.png")
                    tmp = E.Clip(path=base, kind="image", filter=n)
                    if run(E.still_command(tmp, 0.0, out, max_w=self.max_w)) and os.path.isfile(out):
                        img = QImage(out)
                        if not img.isNull():
                            results.put((n, img))
            except Exception as ex:
                log(f"look previews: {ex}")
            finally:
                shutil.rmtree(wd, ignore_errors=True)
                results.put(None)

        threading.Thread(target=work, daemon=True).start()

        def poll():
            if self.gen != gen:
                return                      # a newer request took over
            while True:
                try:
                    item = results.get_nowait()
                except queue.Empty:
                    QTimer.singleShot(120, poll)
                    return
                if item is None:
                    return
                n, img = item
                pm = QPixmap.fromImage(img).scaled(self.w, self.h, Qt.KeepAspectRatioByExpanding,
                                                   Qt.SmoothTransformation)
                pm = pm.copy((pm.width() - self.w) // 2, (pm.height() - self.h) // 2, self.w, self.h)
                icon = QIcon(pm)
                if len(self.cache) > 400:
                    self.cache.pop(next(iter(self.cache)))
                self.cache[key + (n,)] = icon
                show(n, icon)
        QTimer.singleShot(120, poll)


def text_preset_icon(name: str, w: int = 112, h: int = 64) -> QIcon:
    """A small card showing what a title style looks like."""
    st = TEXT_PRESETS[name]
    pm = QPixmap(w * 2, h * 2); pm.fill(Qt.transparent)     # drawn at 2× so it stays sharp when cards grow
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.scale(2, 2)
    bg = QPainterPath(); bg.addRoundedRect(QRectF(0, 0, w, h), 3, 3)
    p.fillPath(bg, QColor("#413d37"))
    f = QFont(st.get("font", "Arial")); f.setBold(st.get("bold", True)); f.setPixelSize(22 if name != "Big title" else 26)
    word = "Aa" if name not in ("Lower third", "Big title") else ("Name" if name == "Lower third" else "TITLE")
    path = QPainterPath()
    fm = QFontMetrics(f)
    tw = fm.horizontalAdvance(word)
    y = h * (0.78 if name == "Lower third" else 0.5) + fm.ascent() / 2 - 2
    path.addText((w - tw) / 2, y, f, word)
    if st.get("text_box"):
        r = path.boundingRect().adjusted(-7, -5, 7, 5)
        p.fillRect(r, QColor(0, 0, 0, 150))
    if st.get("shadow"):
        p.fillPath(path.translated(2, 2), QColor(0, 0, 0, 150))
    if st.get("outline"):
        p.strokePath(path, QPen(QColor(0, 0, 0), min(5, st["outline"]), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.fillPath(path, QColor(st["text_color"]))
    p.end()
    return QIcon(pm)


class _FitGrid(QListWidget):
    """Icon grid whose columns always fill the width (cards grow a little rather than leave a gap)."""

    def __init__(self, icon_w, icon_h, grid_w, grid_h):
        super().__init__()
        self._base = (icon_w, icon_h, grid_w, grid_h)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._fit)

    def _fit(self):
        iw, ih, gw, gh = self._base
        avail = self.width() - self.verticalScrollBar().sizeHint().width() - 8
        cols = max(1, avail // gw)
        cw = avail // cols
        if cw == self.gridSize().width():
            return
        k = cw / gw
        self.setGridSize(QSize(cw, int(gh + (ih * k - ih))))
        self.setIconSize(QSize(int(iw * k), int(ih * k)))
        for i in range(self.count()):
            it = self.item(i)
            if it.sizeHint().isValid() and it.sizeHint().width() > 0:
                it.setSizeHint(QSize(cw - 4, int(gh + (ih * k - ih)) - 4))


class _DragCards(object):
    """Mix-in for a side-panel grid whose cards can be dragged out (mime type + the card's picture)."""
    drag_mime = ""

    def mimeData(self, items):
        md = QMimeData()
        if items:
            md.setData(self.drag_mime, str(items[0].data(Qt.UserRole)).encode())
        return md

    def startDrag(self, actions):
        items = self.selectedItems()
        if not items:
            return
        from PySide6.QtGui import QDrag
        drag = QDrag(self)
        drag.setMimeData(self.mimeData(items))
        pm = items[0].icon().pixmap(self.iconSize())
        if not pm.isNull():
            drag.setPixmap(pm)
            drag.setHotSpot(QPoint(pm.width() // 2, pm.height() // 2))
        drag.exec(Qt.CopyAction, Qt.CopyAction)


def side_card_list(icon_w=112, icon_h=64, grid_w=128, grid_h=94, drag_mime="") -> QListWidget:
    """An icon grid for the side panel (filters, text styles, stickers). With drag_mime its cards can
    be dragged out (the drop target reads the card's UserRole data from that mime type)."""
    if drag_mime:
        cls = type("_DragGrid", (_DragCards, _FitGrid), {"drag_mime": drag_mime})
        lw = cls(icon_w, icon_h, grid_w, grid_h)
        lw.setDragEnabled(True); lw.setDragDropMode(QAbstractItemView.DragOnly)
    else:
        lw = _FitGrid(icon_w, icon_h, grid_w, grid_h)
    lw.setViewMode(QListView.IconMode); lw.setMovement(QListView.Static); lw.setResizeMode(QListView.Adjust)
    lw.setIconSize(QSize(icon_w, icon_h)); lw.setGridSize(QSize(grid_w, grid_h)); lw.setWrapping(True)
    lw.setSpacing(2); lw.setUniformItemSizes(True); lw.setWordWrap(True)
    lw.setStyleSheet("QListWidget { background:#1e1b19; border:none; } QListWidget::item { color:#d3d0c9; }"
                     "QListWidget::item:hover { background:#2f2b27; border-radius:3px; }"
                     "QListWidget::item:selected { background:#633823; border-radius:3px; }")
    lw.setCursor(Qt.PointingHandCursor)
    return lw


# =========================================================================== media bin
class _CardDelegate(QStyledItemDelegate):
    """Draws a media item as a card: 16:9 letterboxed thumbnail, duration badge, name below."""

    def __init__(self, bin_):
        super().__init__(bin_)
        self.bin = bin_

    def sizeHint(self, option, index):
        return self.bin.card_size()

    def paint(self, p, option, index):
        from PySide6.QtWidgets import QStyle as _S
        path = index.data(Qt.UserRole)
        info = self.bin.infos.get(path)
        r = QRectF(option.rect).adjusted(4, 4, -4, -4)
        sel = bool(option.state & _S.State_Selected)
        hov = bool(option.state & _S.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if path == MediaBin.IMPORT_KEY:
            self.bin.paint_import_zone(p, r, hov, compact=True)
            p.restore()
            return
        card = chamfer_path(r, 7)
        p.fillPath(card, QColor(46, 41, 36) if (sel or hov) else QColor(34, 31, 27))
        if sel:
            p.setPen(QPen(QColor(ACCENT), 1.5)); p.drawPath(card); p.setPen(Qt.NoPen)
        th = self.bin.thumb_rect(r)
        tpath = QPainterPath(); tpath.addRoundedRect(th, 3, 3)
        p.fillPath(tpath, QColor(17, 15, 13))
        p.setClipPath(tpath)
        kind = info.kind if info else E.kind_for(path)
        if kind == "audio":
            g = QLinearGradient(th.topLeft(), th.bottomRight())
            g.setColorAt(0, QColor(40, 120, 90)); g.setColorAt(1, QColor(25, 70, 60))
            p.fillPath(tpath, g)
            # a simple waveform look
            p.setPen(QPen(QColor(218, 215, 208, 170), 2))
            n = 26
            for k in range(n):
                x = th.left() + th.width() * (k + 0.5) / n
                a = (0.25 + 0.75 * abs(((k * 37) % 11) / 10 - 0.5) * 2) * th.height() * 0.32
                p.drawLine(QPointF(x, th.center().y() - a), QPointF(x, th.center().y() + a))
        else:
            pm = THUMBS.pix.get(path)
            skim_t = self.bin.skim_time(path)
            if skim_t is not None:
                fr = STRIPS.frames.get(path) if STRIPS is not None else None
                if fr:            # the filmstrip frame nearest the mouse
                    pm = min(fr, key=lambda tf: abs(tf[0] - skim_t))[1]
            if pm is not None and not pm.isNull():
                sc = min(th.width() / pm.width(), th.height() / pm.height())
                w, h = pm.width() * sc, pm.height() * sc
                p.drawPixmap(QRectF(th.center().x() - w / 2, th.center().y() - h / 2, w, h), pm, QRectF(pm.rect()))
            else:
                p.setPen(QColor(96, 90, 81)); p.drawText(th, Qt.AlignCenter, "…")
        p.setClipping(False)
        skim_t = self.bin.skim_time(path) if kind == "video" else None
        if skim_t is not None and info and info.duration > 0:     # where in the clip the mouse is
            x = th.left() + th.width() * min(1.0, skim_t / info.duration)
            p.setPen(QPen(QColor(0, 0, 0, 150), 4)); p.drawLine(QPointF(x, th.top()), QPointF(x, th.bottom()))
            p.setPen(QPen(QColor(ACCENT), 2)); p.drawLine(QPointF(x, th.top()), QPointF(x, th.bottom()))
        # badges
        if info and kind != "image" and skim_t is not None:
            # skimming: a big, easy-to-read time where in the clip the mouse is, centred at the bottom
            p.setFont(mono_font(max(13.0, min(18.0, th.height() * 0.2)), QFont.Bold))
            fm = QFontMetrics(p.font())
            txt = fmt_time(skim_t, False)
            bw, bh = fm.horizontalAdvance(txt) + 16, fm.height() + 6
            br = QRectF(th.center().x() - bw / 2, th.bottom() - bh - 5, bw, bh)
            bp = QPainterPath(); bp.addRoundedRect(br, 3, 3)
            p.fillPath(bp, QColor(0, 0, 0, 200))
            p.setPen(Qt.white); p.drawText(br, Qt.AlignCenter, txt)
        elif info and kind != "image":
            p.setFont(mono_font(11, QFont.Medium))
            fm = QFontMetrics(p.font())
            txt = fmt_time(info.duration, False)
            bw = fm.horizontalAdvance(txt) + 10
            br = QRectF(th.right() - bw - 4, th.bottom() - 20, bw, 16)
            bp = QPainterPath(); bp.addRoundedRect(br, 2, 2)
            p.fillPath(bp, QColor(0, 0, 0, 170))
            p.setPen(Qt.white); p.drawText(br, Qt.AlignCenter, txt)
        p.setFont(label_font(10.5))
        fm = QFontMetrics(p.font())
        tag = {"video": "VIDEO", "image": "PHOTO", "audio": "AUDIO"}.get(kind, "")
        tw = fm.horizontalAdvance(tag) + 10
        tr = QRectF(th.left() + 4, th.top() + 4, tw, 16)
        tp = QPainterPath(); tp.addRoundedRect(tr, 2, 2)
        p.fillPath(tp, QColor(CLIP_COLORS.get(kind, CLIP_COLORS["video"])).darker(110))
        p.setPen(Qt.white); p.drawText(tr, Qt.AlignCenter, tag)
        if path in self.bin.used:
            ur = QRectF(th.right() - 22, th.top() + 4, 18, 18)
            up = QPainterPath(); up.addEllipse(ur)
            p.fillPath(up, QColor(ACCENT)); p.setPen(QPen(Qt.white, 2))
            p.drawLine(QPointF(ur.left() + 4, ur.center().y()), QPointF(ur.center().x() - 1, ur.bottom() - 5))
            p.drawLine(QPointF(ur.center().x() - 1, ur.bottom() - 5), QPointF(ur.right() - 4, ur.top() + 5))
        # name (+ details in list mode)
        name = os.path.basename(path)
        p.setFont(QFont(UI_FONT, 9))
        fm = QFontMetrics(p.font())
        p.setPen(QColor(232, 229, 222))
        if self.bin.list_mode:
            tx = QRectF(th.right() + 10, r.top() + 6, r.right() - th.right() - 16, 20)
            p.drawText(tx, Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(name, Qt.ElideMiddle, int(tx.width())))
            if info:
                det = f"{kind} · {fmt_time(info.duration, False)}" + (f" · {info.width}×{info.height}" if info.width else "")
                p.setPen(QColor(137, 129, 116))
                p.drawText(tx.translated(0, 20), Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(det, Qt.ElideRight, int(tx.width())))
        else:
            tx = QRectF(r.left() + 8, th.bottom() + 4, r.width() - 16, r.bottom() - th.bottom() - 6)
            p.drawText(tx, Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(name, Qt.ElideMiddle, int(tx.width())))
        if sel:
            p.setPen(QPen(QColor(ACCENT), 2)); p.setBrush(Qt.NoBrush); p.drawPath(card)
        p.restore()


class MediaBin(QListWidget):
    """Imported media shown as a grid of uniform cards (or a compact list).
    Empty: the whole panel is one big Import button / drop zone.
    Otherwise the first card is always a large "+ Import" tile."""
    addRequested = Signal(str)
    importRequested = Signal()
    IMPORT_KEY = "__import__"

    def __init__(self):
        super().__init__()
        self.list_mode = False
        self.infos: dict[str, E.MediaInfo] = {}
        self.used: set = set()
        self.setViewMode(QListWidget.IconMode)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setMouseTracking(True)
        self.setItemDelegate(_CardDelegate(self))
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.CopyAction)
        # a list with fixed (Static) items switches drops off on its viewport, which is where
        # Windows delivers files dragged from Explorer — switch them back on
        self.viewport().setAcceptDrops(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setStyleSheet("QListWidget { background:#1e1b19; border:none; }")
        self.itemDoubleClicked.connect(self._double)
        self.itemClicked.connect(lambda it: it.data(Qt.UserRole) == self.IMPORT_KEY and self.importRequested.emit())
        THUMBS.updated.connect(self._thumb_ready)
        self.paths: dict[str, QListWidgetItem] = {}
        self._import_item = None
        self._zone_hover = False
        self._drag_over = False
        self._skim = None                      # (path, seconds) of the video card under the mouse
        if STRIPS is not None:
            STRIPS.updated.connect(self._strip_ready)

    def thumb_rect(self, r: QRectF) -> QRectF:
        """The picture area of a card whose (inset) rectangle is r."""
        if self.list_mode:
            return QRectF(r.left() + 6, r.top() + 6, (r.height() - 12) * 16 / 9, r.height() - 12)
        return QRectF(r.left() + 6, r.top() + 6, r.width() - 12, (r.width() - 12) * 9 / 16)

    def skim_time(self, path):
        return self._skim[1] if self._skim is not None and self._skim[0] == path else None

    def _strip_ready(self, path):
        if self._skim is not None and self._skim[0] == path:
            self.viewport().update()

    def _update_skim(self, pos):
        """Hovering a video card skims through it: left edge = start, right edge = end."""
        skim = None
        it = self.itemAt(pos)
        if it is not None:
            path = it.data(Qt.UserRole)
            info = self.infos.get(path)
            if info is not None and info.kind == "video" and info.duration > 0:
                th = self.thumb_rect(QRectF(self.visualItemRect(it)).adjusted(4, 4, -4, -4))
                if th.contains(QPointF(pos)):
                    frac = max(0.0, min(1.0, (pos.x() - th.left()) / max(1.0, th.width())))
                    skim = (path, frac * info.duration)
                    if STRIPS is not None:
                        STRIPS.get(path, info.duration)       # starts making the frames if needed
        if skim != self._skim:
            old, self._skim = self._skim, skim
            for k in {x[0] for x in (old, skim) if x is not None}:
                item = self.paths.get(k)
                if item is not None:
                    self.viewport().update(self.visualItemRect(item))

    def _double(self, it):
        key = it.data(Qt.UserRole)
        if key != self.IMPORT_KEY:
            self.addRequested.emit(key)

    def media_count(self):
        return len(self.paths)

    def paint_import_zone(self, p, r, hover, compact=False):
        zone = QPainterPath(); zone.addRoundedRect(r, 3, 3)
        p.fillPath(zone, QColor(36, 32, 28) if hover or self._drag_over else QColor(25, 22, 19))
        pen = QPen(QColor(ACCENT) if (self._drag_over or hover) else QColor(88, 80, 70), 1.2, Qt.CustomDashLine)
        pen.setDashPattern([4, 3]); p.setPen(pen)
        p.drawPath(zone)
        big = label_font(14 if compact else 16)
        fm = QFontMetrics(big)
        rad = 10 if compact else 12
        label = "Import"
        tw = fm.horizontalAdvance(label)
        total = rad * 2 + 8 + tw
        cy = r.center().y() - (0 if compact else 10)
        cx0 = r.center().x() - total / 2
        p.setPen(Qt.NoPen); p.setBrush(QColor(ACCENT))
        p.drawRoundedRect(QRectF(cx0, cy - rad, rad * 2, rad * 2), 2, 2)
        p.setPen(QPen(Qt.white, 2.2))
        p.drawLine(QPointF(cx0 + rad, cy - rad * 0.5), QPointF(cx0 + rad, cy + rad * 0.5))
        p.drawLine(QPointF(cx0 + rad * 0.5, cy), QPointF(cx0 + rad * 1.5, cy))
        p.setFont(big); p.setPen(QColor(242, 239, 232))
        p.drawText(QRectF(cx0 + rad * 2 + 8, cy - 14, tw + 4, 28), Qt.AlignLeft | Qt.AlignVCenter, label)
        if not compact:
            p.setFont(QFont(UI_FONT, 9)); p.setPen(QColor(162, 159, 152))
            p.drawText(QRectF(r.left() + 10, cy + 16, r.width() - 20, 40), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                       "Drag and drop videos, photos, and audio files here")

    def _ensure_import_item(self):
        if self._import_item is None:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, self.IMPORT_KEY)
            it.setFlags(Qt.ItemIsEnabled)            # not selectable, not draggable
            it.setToolTip("Import videos, photos and audio (Ctrl+I)")
            self.insertItem(0, it)
            self._import_item = it

    def mousePressEvent(self, e):
        if not self.paths and e.button() == Qt.LeftButton:
            self.importRequested.emit()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        if not self.paths and not self._zone_hover:
            self._zone_hover = True; self.viewport().update()
        self._update_skim(e.position().toPoint() if e.buttons() == Qt.NoButton else QPoint(-1, -1))

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self._zone_hover = False
        self._skim = None
        self.viewport().update()

    def card_size(self):
        from PySide6.QtCore import QSize
        sb = 0 if self.verticalScrollBar().isVisible() else self.style().pixelMetric(QStyle.PM_ScrollBarExtent)
        vw = max(120, self.viewport().width() - sb - 4)
        if self.list_mode:
            return QSize(vw, 64)
        cols = max(1, vw // 125)
        w = vw // cols
        return QSize(w, int((w - 20) * 9 / 16) + 40)

    def set_list_mode(self, on: bool):
        self.list_mode = on
        self._relayout()

    def _relayout(self):
        if not self.viewport().acceptDrops():
            self.viewport().setAcceptDrops(True)
        sz = self.card_size()
        self.setGridSize(sz)
        for i in range(self.count()):
            self.item(i).setSizeHint(sz)
        self.doItemsLayout()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()

    def set_used(self, paths):
        paths = set(paths)
        if paths != self.used:
            self.used = paths
            self.viewport().update()

    def paintEvent(self, e):
        if not self.paths:
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.Antialiasing)
            p.fillRect(self.viewport().rect(), QColor("#1e1b19"))
            self.paint_import_zone(p, QRectF(self.viewport().rect()).adjusted(8, 8, -8, -8), self._zone_hover)
            p.end()
            return
        super().paintEvent(e)

    def ordered_paths(self) -> list:
        """The bin's media in the order they're shown."""
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())
                if self.item(i).data(Qt.UserRole) != self.IMPORT_KEY]

    def add_media(self, info: E.MediaInfo, row: int | None = None):
        """Add a card; row = position among the media (0 = first, right after Import), None = last."""
        if info.path in self.paths:
            return
        it = QListWidgetItem()
        it.setData(Qt.UserRole, info.path)
        it.setToolTip(f"{info.path}\n{info.kind} · {info.width}x{info.height} · {info.duration:.2f}s\n"
                      "Double-click to add to the timeline, or drag it onto a track")
        it.setSizeHint(self.card_size())
        self.infos[info.path] = info
        self.paths[info.path] = it          # register before asking for the thumbnail
        self._ensure_import_item()
        if row is None:
            self.addItem(it)
        else:
            self.insertItem(1 + max(0, min(row, len(self.paths) - 1)), it)
        if info.kind != "audio":
            THUMBS.get(info.path)
        self._relayout()

    def _thumb_ready(self, path):
        if path in self.paths:
            self.viewport().update()

    def mimeData(self, items):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(i.data(Qt.UserRole)) for i in items
                    if i.data(Qt.UserRole) != self.IMPORT_KEY])
        return md

    def startDrag(self, actions):
        # always a copy: a "move" would make Qt delete the dragged items from the bin
        items = [i for i in self.selectedItems() if i.data(Qt.UserRole) != self.IMPORT_KEY]
        if not items:
            return
        from PySide6.QtGui import QDrag
        drag = QDrag(self)
        drag.setMimeData(self.mimeData(items))
        pm = THUMBS.get(items[0].data(Qt.UserRole)) if THUMBS else None
        if pm is not None and not pm.isNull():
            drag.setPixmap(pm.scaledToWidth(120, Qt.SmoothTransformation))
        drag.exec(Qt.CopyAction, Qt.CopyAction)

    def dragEnterEvent(self, e):
        if (e.mimeData().hasUrls() or e.mimeData().formats()) and e.source() is not self:
            self._drag_over = True; self.viewport().update()
            e.setDropAction(Qt.CopyAction); e.accept()
        else:
            super().dragEnterEvent(e)

    def dragLeaveEvent(self, e):
        self._drag_over = False; self.viewport().update()
        super().dragLeaveEvent(e)

    def dragMoveEvent(self, e):
        if e.source() is not self and (e.mimeData().hasUrls() or e.mimeData().formats()):
            e.setDropAction(Qt.CopyAction); e.accept()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        self._drag_over = False; self.viewport().update()
        if e.source() is self:
            e.ignore()
            return
        e.setDropAction(Qt.CopyAction); e.accept()
        win = self.window()
        paths = dropped_paths(e.mimeData(), win)
        if paths:      # after the drop returns, so File Explorer isn't held up while the files are read
            QTimer.singleShot(0, lambda: win.import_files(paths))


# =========================================================================== transitions list
TRANSITION_MIME = "application/x-clipforge-transition"
STICKER_MIME = "application/x-clipforge-sticker"     # a sticker dragged from the Stickers panel


def _scene(p, w, h, which):
    """Drawn stand-in shot (A = cool sky, B = warm sunset), used if the sample pictures are missing."""
    g = QLinearGradient(0, 0, 0, h)
    if which == "A":
        g.setColorAt(0, QColor("#3c7bd9")); g.setColorAt(1, QColor("#173a73"))
    else:
        g.setColorAt(0, QColor("#ffb347")); g.setColorAt(1, QColor("#c2424e"))
    p.fillRect(QRectF(0, 0, w, h), g)
    p.setPen(Qt.NoPen)
    if which == "A":       # hills
        p.setBrush(QColor("#1f5a3a")); p.drawEllipse(QRectF(-w * 0.2, h * 0.62, w * 0.9, h * 0.8))
        p.setBrush(QColor("#2c7a4b")); p.drawEllipse(QRectF(w * 0.35, h * 0.68, w * 0.95, h * 0.8))
    else:                  # sun over the sea
        p.setBrush(QColor(255, 236, 170)); p.drawEllipse(QPointF(w * 0.62, h * 0.55), h * 0.2, h * 0.2)
        p.setBrush(QColor("#5a2140")); p.drawRect(QRectF(0, h * 0.66, w, h * 0.34))
    f = QFont(); f.setBold(True); f.setPixelSize(int(h * 0.3)); p.setFont(f)
    p.setPen(QColor(255, 255, 255, 215))
    p.drawText(QRectF(w * 0.06, h * 0.04, w * 0.4, h * 0.4), Qt.AlignLeft | Qt.AlignTop, which)


SAMPLE_SHOTS = ("treasure-goblin", "forest-goblin", "goblin-king", "goblin-inventor")
_SHOT_CACHE = {}


CARD_PICTURES: list = []      # the user's own two pictures for the transition cards ([] = the samples)


def set_card_pictures(paths) -> list:
    """Use these pictures (A, then B) on the transition cards; [] goes back to the samples."""
    CARD_PICTURES[:] = [p for p in (paths or []) if p and os.path.isfile(p)][:2]
    _SHOT_CACHE.clear()
    return list(CARD_PICTURES)


def _sample_shot(name: str, w: int, h: int):
    """A sample picture from assets/samples (or any picture file), filled to w×h (None if it can't be read)."""
    key = (name, w, h)
    if key not in _SHOT_CACHE:
        pm = QPixmap(name if os.path.isabs(name) else os.path.join(ASSETS, "samples", name + ".jpg"))
        if not pm.isNull():
            pm = pm.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            pm = pm.copy((pm.width() - w) // 2, (pm.height() - h) // 2, w, h)
        _SHOT_CACHE[key] = None if pm.isNull() else pm
    return _SHOT_CACHE[key]


def transition_shots(kind: str, w: int, h: int):
    """(shot A, shot B) for a transition card: two of the sample pictures, a different pair for neighbouring
    kinds (the drawn sky / sunset if the pictures are missing)."""
    import zlib
    i = zlib.crc32(kind.encode()) % len(SAMPLE_SHOTS)
    a = _sample_shot(SAMPLE_SHOTS[i], w, h)
    b = _sample_shot(SAMPLE_SHOTS[(i + 1 + zlib.crc32(kind[::-1].encode()) % (len(SAMPLE_SHOTS) - 1))
                                  % len(SAMPLE_SHOTS)], w, h)
    if CARD_PICTURES:                       # the user's own pictures (one picture: a sample is the other)
        a = _sample_shot(os.path.abspath(CARD_PICTURES[0]), w, h) or a
        if len(CARD_PICTURES) > 1:
            b = _sample_shot(os.path.abspath(CARD_PICTURES[1]), w, h) or b
    out = []
    for pm, which in ((a, "A"), (b, "B")):
        if pm is None:
            pm = QPixmap(w, h); q = QPainter(pm); q.setRenderHint(QPainter.Antialiasing); _scene(q, w, h, which); q.end()
        out.append(pm)
    return out[0], out[1]


def pack_mask(kind: str, p: float, w: int = 320, h: int = 180):
    """QImage alpha mask (white where the new clip shows) for a content-pack transition at progress p."""
    import numpy as np
    from PySide6.QtGui import QImage
    amt = E.PACK_TRANSITIONS[kind].amount(p, w, h)
    a = np.zeros((h, w, 4), np.uint8)
    a[..., :3] = 255
    a[..., 3] = (amt * 255 + 0.5).astype(np.uint8)
    return QImage(a.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


def pack_transition_image(kind, p, img_b, w, h):
    """img_b with the pack transition's mask applied (to draw over shot A)."""
    from PySide6.QtGui import QImage
    out = img_b.convertToFormat(QImage.Format_ARGB32_Premultiplied).scaled(w, h)
    q = QPainter(out)
    q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    q.drawImage(QRectF(0, 0, w, h), pack_mask(kind, p, max(16, w), max(9, h)))
    q.end()
    return out


def transition_frame(kind: str, t: float, w: int = 112, h: int = 64) -> QPixmap:
    """A picture of transition `kind` at progress t (0 = shot A, 1 = shot B)."""
    t = max(0.0, min(1.0, t))
    a, b = transition_shots(kind, w, h)
    out = QPixmap(w, h); out.fill(Qt.black)
    p = QPainter(out); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
    if kind in E.PACK_TRANSITIONS:       # a content-pack shape: the same maths as the export
        p.drawPixmap(0, 0, a)
        p.drawImage(QRectF(0, 0, w, h), pack_transition_image(kind, t, b.toImage(), w, h))
    elif kind in ("fade", "dissolve"):
        p.drawPixmap(0, 0, a); p.setOpacity(t); p.drawPixmap(0, 0, b)
        if kind == "dissolve" and 0 < t < 1:     # grain while dissolving
            import random
            r = random.Random(7); p.setOpacity(1.0); img = b.toImage()
            for _ in range(int(w * h * 0.05)):
                x, y = r.randrange(w), r.randrange(h)
                if r.random() < t:
                    p.fillRect(x, y, 2, 2, img.pixelColor(x, y))
    elif kind in ("fadeblack", "fadewhite"):
        p.fillRect(out.rect(), Qt.black if kind == "fadeblack" else Qt.white)
        if t < 0.5:
            p.setOpacity(1 - t * 2); p.drawPixmap(0, 0, a)
        else:
            p.setOpacity(t * 2 - 1); p.drawPixmap(0, 0, b)
    elif kind.startswith("wipe"):
        p.drawPixmap(0, 0, a)
        r = {"wipeleft": QRectF(w * (1 - t), 0, w * t, h), "wiperight": QRectF(0, 0, w * t, h),
             "wipeup": QRectF(0, h * (1 - t), w, h * t), "wipedown": QRectF(0, 0, w, h * t)}[kind]
        p.setClipRect(r); p.drawPixmap(0, 0, b)
    elif kind.startswith("slide"):
        dx, dy = {"slideleft": (-1, 0), "slideright": (1, 0), "slideup": (0, -1), "slidedown": (0, 1)}[kind]
        p.drawPixmap(QPointF(dx * w * t, dy * h * t), a)
        p.drawPixmap(QPointF(dx * w * (t - 1), dy * h * (t - 1)), b)
    elif kind in ("circleopen", "circleclose"):
        rad = (w * w + h * h) ** 0.5 / 2
        first, second, r = (a, b, rad * t) if kind == "circleopen" else (b, a, rad * (1 - t))
        p.drawPixmap(0, 0, first)
        path = QPainterPath(); path.addEllipse(QPointF(w / 2, h / 2), r, r)
        p.setClipPath(path); p.drawPixmap(0, 0, second)
    elif kind == "zoomin":
        if t < 0.5:
            z = 1 + t * 2
            p.translate(w / 2, h / 2); p.scale(z, z); p.translate(-w / 2, -h / 2); p.setOpacity(1 - t); p.drawPixmap(0, 0, a)
        else:
            p.drawPixmap(0, 0, a); p.setOpacity(t); p.drawPixmap(0, 0, b)
    elif kind == "pixelize":
        src = a if t < 0.5 else b
        k = 1 + int(14 * (1 - abs(t - 0.5) * 2))
        small = src.scaled(max(1, w // k), max(1, h // k), Qt.IgnoreAspectRatio, Qt.FastTransformation)
        p.drawPixmap(out.rect(), small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.FastTransformation))
    elif kind == "radial":
        p.drawPixmap(0, 0, a)
        path = QPainterPath(); c = QPointF(w / 2, h / 2); R = w + h
        path.moveTo(c); path.arcTo(QRectF(c.x() - R, c.y() - R, 2 * R, 2 * R), 90, -360 * t); path.closeSubpath()
        p.setClipPath(path); p.drawPixmap(0, 0, b)
    else:
        p.drawPixmap(0, 0, a if t < 0.5 else b)
    p.end()
    # rounded corners
    r = QPixmap(w, h); r.fill(Qt.transparent)
    q = QPainter(r); q.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath(); path.addRoundedRect(QRectF(0, 0, w, h), 3, 3); q.setClipPath(path); q.drawPixmap(0, 0, out); q.end()
    return r


class TransitionList(QListWidget):
    """Transitions as a grid of picture cards; the card under the mouse (or the selected one) plays."""
    applyRequested = Signal(str)
    STILL = 0.5      # the progress shown on a card at rest

    def __init__(self):
        super().__init__()
        self.setViewMode(QListView.IconMode); self.setMovement(QListView.Static); self.setResizeMode(QListView.Adjust)
        self.setIconSize(QSize(112, 64)); self.setGridSize(QSize(128, 94)); self.setWrapping(True)
        self.setSpacing(2); self.setUniformItemSizes(True); self.setWordWrap(True)
        self.setStyleSheet("QListWidget { background:#1e1b19; border:none; } QListWidget::item { color:#d3d0c9; }"
                           "QListWidget::item:hover { background:#2f2b27; border-radius:3px; }"
                           "QListWidget::item:selected { background:#633823; border-radius:3px; }")
        self.setCursor(Qt.PointingHandCursor)
        self.setDragEnabled(True); self.setDragDropMode(QListView.DragOnly)
        self.setMouseTracking(True)
        self._playing = None; self._step = 0
        self._timer = QTimer(self); self._timer.setInterval(45); self._timer.timeout.connect(self._tick)
        self.fill()
        self.itemDoubleClicked.connect(lambda it: self.applyRequested.emit(it.data(Qt.UserRole)))

    def fill(self):
        """(Re)build the cards from E.TRANSITIONS — also after content packs change."""
        self._timer.stop(); self._playing = None
        self.clear()
        self._frames = {}                   # kind -> [QIcon] for the animation
        for label, name in E.TRANSITIONS.items():
            if name == "none":
                continue
            it = QListWidgetItem(QIcon(transition_frame(name, self._still(name), 192, 108)), label)
            it.setData(Qt.UserRole, name)
            it.setToolTip(f"{label}\nDrag onto a join between two clips, or double-click to add it at the playhead")
            self.addItem(it)

    def _still(self, kind):
        return 0.3 if kind in ("fadeblack", "fadewhite") else self.STILL

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._fit_grid)

    def _fit_grid(self):
        sb = self.verticalScrollBar().sizeHint().width()
        avail = self.width() - sb - 8
        cols = max(2, avail // 130)
        cw = avail // cols
        if self.gridSize().width() == cw:
            return
        self.setGridSize(QSize(cw, int(cw * 0.56) + 30))
        self.setIconSize(QSize(cw - 14, int((cw - 14) * 0.5625)))

    def _frames_for(self, kind):
        if kind not in self._frames:
            n = 24
            self._frames[kind] = [QIcon(transition_frame(kind, i / (n - 1), 192, 108)) for i in range(n)]
        return self._frames[kind]

    def _play(self, it):
        if it is self._playing:
            return
        self._stop()
        self._playing = it; self._step = 0
        if it is not None:
            self._timer.start()

    def _stop(self):
        if self._playing is not None:
            try:
                self._playing.setIcon(QIcon(transition_frame(self._playing.data(Qt.UserRole), self._still(self._playing.data(Qt.UserRole)), 192, 108)))
            except RuntimeError:
                pass
        self._playing = None; self._timer.stop()

    def _tick(self):
        it = self._playing
        if it is None:
            return
        fr = self._frames_for(it.data(Qt.UserRole))
        n = len(fr); hold = 6                     # hold on A and on B for a moment
        cyc = self._step % (n + 2 * hold)
        i = 0 if cyc < hold else min(n - 1, cyc - hold)
        it.setIcon(fr[i]); self._step += 1

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        self._play(self.itemAt(e.position().toPoint()) or (self.selectedItems() or [None])[0])

    def leaveEvent(self, e):
        super().leaveEvent(e)
        sel = self.selectedItems()
        self._play(sel[0] if sel else None)

    def hideEvent(self, e):
        super().hideEvent(e); self._stop()

    def mimeData(self, items):
        md = QMimeData()
        if items:
            md.setData(TRANSITION_MIME, items[0].data(Qt.UserRole).encode())
        return md

    def startDrag(self, actions):
        items = self.selectedItems()
        if not items:
            return
        from PySide6.QtGui import QDrag
        drag = QDrag(self)
        drag.setMimeData(self.mimeData(items))
        drag.setPixmap(transition_frame(items[0].data(Qt.UserRole), self._still(items[0].data(Qt.UserRole)), 84, 48))
        drag.exec(Qt.CopyAction, Qt.CopyAction)


# =========================================================================== timeline
def place_main_clip(proj: E.Project, clip: E.Clip, t: float):
    """Put a main-track clip at absolute time t, keeping every other clip where it is.
    Used when the magnetic main track is off: gaps are stored as `gap_before`.
    A clip that would overlap the previous one is pushed to start right after it."""
    st = proj.starts()
    others = [(s0, c) for s0, c in zip(st, proj.clips) if c is not clip]
    want = sorted(others + [(max(0.0, t), clip)], key=lambda x: (x[0], x[1] is not clip))
    proj.clips[:] = [c for _s, c in want]
    for k, (s0, c) in enumerate(want):
        c.gap_before = 0.0
        for _ in range(2):    # twice: opening a gap also removes the transition into this clip
            c.gap_before = max(0.0, c.gap_before + s0 - proj.starts()[k])


PROXIES: dict = {}
USE_PROXIES = True


def preview_source(path: str) -> str:
    """The file the preview should play for `path` (its proxy when ready). Export never uses this."""
    if USE_PROXIES:
        p = PROXIES.get(os.path.abspath(path))
        if p and os.path.isfile(p):
            return p
    return path


def paint_mask(qi, c, local: float = 0.0):
    """Live preview of a clip's mask: blur inside the shape, or dim everything outside it."""
    from PySide6.QtGui import QImage
    if E.has_kf(c, "mask_x") or E.has_kf(c, "mask_y"):
        c = dataclasses.replace(c, mask_x=E.kf_value(c, "mask_x", local, c.mask_x),
                                mask_y=E.kf_value(c, "mask_y", local, c.mask_y))
    W, H = qi.width(), qi.height()
    x0, y0, w, h = E.mask_rect(c, full_frame=True)
    r = QRectF(x0 * W, y0 * H, max(2.0, w * W), max(2.0, h * H))
    path = QPainterPath()
    if c.mask == "Ellipse":
        path.addEllipse(r)
    else:
        path.addRect(r)
    out = qi.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    amt = max(0.05, min(1.0, c.mask_amount))
    if c.mask_mode == "Spotlight":
        outside = QPainterPath(); outside.addRect(QRectF(0, 0, W, H))
        p.fillPath(outside.subtracted(path), QColor(0, 0, 0, int(255 * amt)))
    else:
        ir = r.toAlignedRect().intersected(out.rect())
        if ir.width() > 1 and ir.height() > 1:
            k = max(2, int(min(ir.width(), ir.height()) * amt * 0.22))
            patch = out.copy(ir)
            small = patch.scaled(max(1, ir.width() // k), max(1, ir.height() // k),
                                 Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            blur = small.scaled(ir.width(), ir.height(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            p.setClipPath(path)
            p.drawImage(ir.topLeft(), blur)
    p.end()
    return out


# what "Copy effects" carries from one clip to another
EFFECT_FIELDS = ("brightness", "contrast", "saturation", "grayscale", "filter", "filter_strength", "lut_path",
                 "chroma_key", "key_color", "key_similarity", "key_blend",
                 "mask", "mask_mode", "mask_x", "mask_y", "mask_w", "mask_h", "mask_amount", "mask_feather",
                 "denoise", "voice_enhance", "voice_fx", "reverb", "bass", "treble",
                 "fade_in", "fade_out", "rotation", "flip_h", "bg_remove", "bg_color")

BG_FILLS = {"Black": "", "Blur (portrait mode)": "blur", "White": "#ffffff", "Green screen": "#00b140",
            "Blue screen": "#0047bb", "Dark grey": "#202228"}


def cutout_rgba(arr, matte, fill: str, blurred=None):
    """Live preview of background removal on an (h, w, 4) RGBA frame with an (h, w) matte."""
    import numpy as np
    a = matte.astype(np.float32)[..., None] / 255.0
    if not fill:
        out = arr.copy(); out[..., 3] = matte
        return out
    if fill == "blur" and blurred is not None:
        bg = blurred[..., :3].astype(np.float32)
    else:
        q = QColor(fill)
        bg = np.array([q.red(), q.green(), q.blue()], np.float32)
    out = np.empty_like(arr)
    out[..., :3] = (arr[..., :3].astype(np.float32) * a + bg * (1 - a)).astype(np.uint8)
    out[..., 3] = 255
    return out


def picture_aspect(c) -> float:
    """Width / height of a clip's picture after rotation and crop."""
    w, h = (c.src_w or 16), (c.src_h or 9)
    if c.rotation % 180 == 90:
        w, h = h, w
    l, r_, t_, b = (max(0.0, min(0.95, x)) for x in (c.crop_l, c.crop_r, c.crop_t, c.crop_b))
    return (w * max(0.05, 1 - l - r_)) / max(1e-6, h * max(0.05, 1 - t_ - b))


RESOLUTIONS = {
    "1080p  (1920×1080)": (1920, 1080),
    "720p  (1280×720)": (1280, 720),
    "4K  (3840×2160)": (3840, 2160),
    "1440p  (2560×1440)": (2560, 1440),
    "480p  (854×480)": (854, 480),
    "Vertical 9:16  (1080×1920)": (1080, 1920),
    "Square 1:1  (1080×1080)": (1080, 1080),
    "Portrait 4:5  (1080×1350)": (1080, 1350),
}


# =========================================================================== theme / main
def apply_dark_theme(app: QApplication):
    app.setStyle("Fusion")
    pal = QPalette()
    bg, base, text = QColor(36, 33, 29), QColor(27, 24, 22), QColor(233, 230, 223)
    pal.setColor(QPalette.Window, bg)
    pal.setColor(QPalette.WindowText, text)
    pal.setColor(QPalette.Base, base)
    pal.setColor(QPalette.AlternateBase, bg)
    pal.setColor(QPalette.ToolTipBase, QColor(50, 46, 41))
    pal.setColor(QPalette.ToolTipText, text)
    pal.setColor(QPalette.Text, text)
    pal.setColor(QPalette.Button, QColor(49, 45, 41))
    pal.setColor(QPalette.ButtonText, text)
    pal.setColor(QPalette.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.HighlightedText, Qt.white)
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(115, 108, 97))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(115, 108, 97))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor(115, 108, 97))
    app.setPalette(pal)
    load_fonts()
    f = QFont(UI_FONT); f.setPointSizeF(10.5 if UI_FONT == "IBM Plex Sans" else 11)
    app.setFont(f)
    app.setStyleSheet("""
        QToolTip { background: #322e29; color: #f4f1ea; border: 1px solid #444039; border-radius:3px; padding: 6px 9px; }
        QMenu { background: #2f2b27; color: #f1ede6; border: 1px solid #5a524a; border-radius:3px; padding: 5px; }
        QMenu::item { border-radius:3px; }
        QMenu::item:selected { background: #5a2f19; color: #ffffff; }
        QMenu#popMenu { background: #37322c; border: 2px solid #ff6b2c; padding: 6px; }
        QMenu#popMenu::item { padding: 10px 30px 10px 16px; font-size: 11.5pt; }
        QMenu#popMenu::item:selected { background: #ff6b2c; color: #1a1410; }
        QMenu#popMenu::item:disabled { color: #ffb27a; font-weight: 600; padding: 6px 16px 8px 16px; }
        QMenu::separator { height: 1px; background: #3b3732; margin: 5px 8px; }
        QMenuBar { background: #141210; border-bottom: 1px solid #2a2622; }
        QMenuBar::item { background: #221f1b; color: #bdb6aa; margin: 6px 1px 0px 1px;
                         border-top-left-radius: 3px; border-top-right-radius: 3px; border-bottom: 2px solid transparent; }
        QMenuBar::item:selected { background: #2f2a25; color: #ffffff; }
        QMenuBar::item:pressed { background: #2a1d15; color: #ffb27a; border-bottom: 2px solid #ff6b2c; }
        QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
        QScrollBar::handle:vertical { background: #403c36; border-radius: 3px; min-height: 30px; }
        QScrollBar::handle:vertical:hover { background: #514c45; }
        QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
        QScrollBar::handle:horizontal { background: #403c36; border-radius: 3px; min-width: 30px; }
        QScrollBar::handle:horizontal:hover { background: #514c45; }
        QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
        QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
        QPushButton:disabled { color: #746d63; background: #292622; border-color: #332f2a; }
        QPushButton { padding: 7px 14px; min-height: 24px; border: 1px solid #403c36; border-radius:3px; background: #312d29; }
        QAbstractSpinBox, QComboBox, QLineEdit { min-height: 28px; padding: 0 6px; }
        QCheckBox { min-height: 26px; }
        QCheckBox::indicator { width: 18px; height: 18px; }
        QSlider::groove:horizontal { height: 3px; background: #403c36; border-radius:1px; }
        QSlider::sub-page:horizontal { background: #ff6b2c; border-radius:1px; }
        QSlider::handle:horizontal { width: 10px; margin: -8px 0; border-radius: 2px; background: #e9e5dd; border: 1px solid #14110f; }
        QSlider::handle:horizontal:hover { background: #ffb27a; }
        QMenuBar::item { padding: 6px 16px; }
        QMenu::item { padding: 7px 28px 7px 20px; }
        QStatusBar { min-height: 26px; }
        QPushButton:hover { background: #3c3732; }
        QPushButton:pressed { background: #282421; }
        QGroupBox { border: 1px solid #3b3732; border-radius:3px; margin-top: 14px; padding-top: 6px; }
        QGroupBox::title { subcontrol-origin: margin; left: 8px; color: #99968f; }
        QListWidget { border: 1px solid #34302b; border-radius:3px; }
        QSplitter::handle { background: #12100e; }
        QScrollArea { border: none; }
        QAbstractSpinBox:focus, QComboBox:focus, QLineEdit:focus { border: 1px solid #ff6b2c; }
        QStatusBar { background: #171512; color: #99968f; }
        QStatusBar QLabel { color: #99968f; }
    """ + _arrow_qss())


def _arrow_qss() -> str:
    """Number-box steppers and drop-down arrows drawn as proper chevrons (the default ones are tiny)."""
    d = os.path.join(ASSETS, "icons", "ui").replace("\\", "/")
    u = lambda n: f'url("{d}/{n}.svg")'
    return f"""
        QAbstractSpinBox {{ padding-right: 24px; }}
        QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
            subcontrol-origin: border; width: 22px; border: none; border-left: 1px solid #3b3732; background: #2a2622; }}
        QAbstractSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 3px; }}
        QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 3px;
                                         border-top: 1px solid #34302b; }}
        QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: #3c3732; }}
        QAbstractSpinBox::up-button:pressed, QAbstractSpinBox::down-button:pressed {{ background: #4a2a18; }}
        QAbstractSpinBox::up-arrow {{ image: {u("chev_up")}; width: 11px; height: 11px; }}
        QAbstractSpinBox::down-arrow {{ image: {u("chev_down")}; width: 11px; height: 11px; }}
        QAbstractSpinBox::up-arrow:hover {{ image: {u("chev_up_hot")}; }}
        QAbstractSpinBox::down-arrow:hover {{ image: {u("chev_down_hot")}; }}
        QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off {{ image: {u("chev_up_off")}; }}
        QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off {{ image: {u("chev_down_off")}; }}
        QAbstractSpinBox[buttonSymbols="2"] {{ padding-right: 6px; }}
        QComboBox {{ padding-right: 28px; }}
        QComboBox::drop-down {{ subcontrol-origin: border; subcontrol-position: top right; width: 26px;
                               border: none; border-left: 1px solid #3b3732; }}
        QComboBox::drop-down:hover {{ background: #3c3732; }}
        QComboBox::down-arrow {{ image: {u("chev_down")}; width: 13px; height: 13px; }}
        QComboBox::down-arrow:on, QComboBox::down-arrow:hover {{ image: {u("chev_down_hot")}; }}
        QComboBox::down-arrow:disabled {{ image: {u("chev_down_off")}; }}
    """


# =========================================================================== logging & errors
LOG_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), APP_NAME)
LOG_PATH = os.path.join(LOG_DIR, "clipforge.log")
_SELFTEST_FAILURES: list[str] = []


def log(msg: str):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + str(msg).rstrip() + "\n")
    except Exception:
        pass


# everything here (underscore helpers too) is shared with the other UI modules
__all__ = [_n for _n in list(globals()) if not _n.startswith('__')]

