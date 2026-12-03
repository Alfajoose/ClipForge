"""
ClipForge — a lightweight video editor for Windows.

Run:   python clipforge.py
Build: build.bat   (creates dist\\ClipForge\\ClipForge.exe)
"""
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

from PySide6.QtCore import (Qt, QTimer, QUrl, QRectF, QSizeF, QPointF, QObject, Signal,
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

ACCENT = "#4f8cff"
CLIP_COLORS = {"video": QColor(58, 110, 200), "image": QColor(150, 90, 190), "audio": QColor(60, 160, 110),
               "text": QColor(214, 128, 40)}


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
UI_FONT = "Segoe UI"          # becomes "Inter" once the bundled font is loaded
_ICON_CACHE: dict = {}
ICON_FILES = {
    "add": "plus", "select": "mouse-pointer-2", "blade": "slice", "undo": "undo-2", "redo": "redo-2",
    "split": "scissors", "del_left": "arrow-left-to-line", "del_right": "arrow-right-to-line",
    "delete": "trash-2", "marker": "bookmark", "crop": "crop", "mirror": "flip-horizontal-2", "mic": "mic", "speech": "speech", "beat": "drum", "track": "scan-face", "edit_text": "text-cursor-input",
    "fx_copy": "clipboard-copy", "fx_paste": "clipboard-paste",
    "magnet": "magnet", "snap": "align-center-vertical", "link": "link", "hover": "eye",
    "fit": "unfold-horizontal", "zoom_in": "zoom-in", "zoom_out": "zoom-out", "music": "music",
    "more": "ellipsis", "gear": "settings", "cc": "captions", "silence": "volume-off", "duck": "audio-lines",
    "import": "import", "title": "type", "grid": "layout-grid", "list": "list", "freeze": "snowflake",
    "reverse": "rewind", "detach": "unplug", "transition": "blend", "filter": "wand-sparkles",
    "media": "clapperboard", "proxy": "gauge", "play": "play", "pause": "pause", "start": "skip-back",
    "end": "skip-forward", "prev": "step-back", "next": "step-forward", "export": "download",
    "reset": "refresh-ccw", "keyframe": "diamond", "check": "check", "close": "x",
    "p_youtube": "monitor-play", "p_4k": "tv", "p_vertical": "smartphone", "p_portrait": "rectangle-vertical",
    "p_square": "square", "p_whatsapp": "message-circle", "p_gif": "image-play", "p_mp3": "music",
    "p_custom": "sliders-horizontal", "sticker": "sticker",
}
_FILLED_ICONS = {"play", "pause", "start", "end"}
ICON_DISABLED = "#5d6370"


def load_fonts() -> str:
    """Load the bundled Inter font; returns the UI font family to use."""
    global UI_FONT
    from PySide6.QtGui import QFontDatabase
    fam = None
    d = os.path.join(ASSETS, "fonts")
    for f in ("Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf", "Inter-Bold.ttf"):
        fid = QFontDatabase.addApplicationFont(os.path.join(d, f))
        if fid >= 0 and fam is None:
            fams = QFontDatabase.applicationFontFamilies(fid)
            fam = fams[0] if fams else None
    if fam:
        UI_FONT = fam
    return UI_FONT


def _svg_pixmap(name: str, color: str, size: int):
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtCore import QByteArray
    path = os.path.join(ASSETS, "icons", ICON_FILES[name] + ".svg")
    try:
        with open(path, encoding="utf-8") as f:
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


def make_icon(name: str, color: str = "#dfe3ea") -> QIcon:
    key = (name, color)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    if name in ICON_FILES:
        icon = QIcon()
        ok = True
        for size in (16, 20, 22, 24, 32, 40, 48):
            for mode, state, col in ((QIcon.Normal, QIcon.Off, color), (QIcon.Active, QIcon.Off, "#ffffff"),
                                     (QIcon.Selected, QIcon.Off, "#ffffff"), (QIcon.Normal, QIcon.On, ACCENT),
                                     (QIcon.Active, QIcon.On, "#8fb5ff"), (QIcon.Selected, QIcon.On, ACCENT),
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
        p.setPen(QPen(QColor("#ff6b6b") if color != "#7b8190" else col, 9, Qt.SolidLine, Qt.FlatCap))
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
            pk = E.audio_peaks(self.path)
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
                key = hashlib.md5(f"{path}|{st.st_size}|{st.st_mtime}".encode("utf-8")).hexdigest()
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
        if pk is not None and len(pk):
            m = float(pk.max()) or 1.0
            self.peaks[path] = (pk / max(m, 0.05)).astype("float32")     # each file shown at full height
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
            count = int(min(60, max(6, duration / 2)))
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
    bg = QPainterPath(); bg.addRoundedRect(QRectF(0, 0, w, h), 8, 8)
    g = QLinearGradient(0, 0, w, h); g.setColorAt(0, QColor("#3b4660")); g.setColorAt(1, QColor("#2a2f3b"))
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
_STICKER_IMG: dict = {}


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
    out = os.path.join(d, re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower() + ".png")
    if not os.path.isfile(out):
        sticker_image(name).save(out)
    return out


def subprocess_run(args, cwd=None, timeout=60) -> int:
    """Run a command quietly (no console window); return its exit code."""
    import subprocess
    try:
        return subprocess.run(args, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=timeout, creationflags=E._NO_WINDOW).returncode
    except Exception:
        return -1


def text_preset_icon(name: str, w: int = 112, h: int = 64) -> QIcon:
    """A small card showing what a title style looks like."""
    st = TEXT_PRESETS[name]
    pm = QPixmap(w * 2, h * 2); pm.fill(Qt.transparent)     # drawn at 2× so it stays sharp when cards grow
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.scale(2, 2)
    bg = QPainterPath(); bg.addRoundedRect(QRectF(0, 0, w, h), 8, 8)
    p.fillPath(bg, QColor("#3a3f4b"))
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


def side_card_list(icon_w=112, icon_h=64, grid_w=128, grid_h=94) -> QListWidget:
    """An icon grid for the side panel (filters, text styles, stickers)."""
    lw = _FitGrid(icon_w, icon_h, grid_w, grid_h)
    lw.setViewMode(QListView.IconMode); lw.setMovement(QListView.Static); lw.setResizeMode(QListView.Adjust)
    lw.setIconSize(QSize(icon_w, icon_h)); lw.setGridSize(QSize(grid_w, grid_h)); lw.setWrapping(True)
    lw.setSpacing(2); lw.setUniformItemSizes(True); lw.setWordWrap(True)
    lw.setStyleSheet("QListWidget { background:#1b1c21; border:none; } QListWidget::item { color:#c9ceda; }"
                     "QListWidget::item:hover { background:#2a2d35; border-radius:6px; }"
                     "QListWidget::item:selected { background:#2b3f63; border-radius:6px; }")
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
        card = QPainterPath(); card.addRoundedRect(r, 8, 8)
        p.fillPath(card, QColor(44, 47, 56) if (sel or hov) else QColor(36, 38, 45))
        if self.bin.list_mode:
            th = QRectF(r.left() + 6, r.top() + 6, (r.height() - 12) * 16 / 9, r.height() - 12)
        else:
            th = QRectF(r.left() + 6, r.top() + 6, r.width() - 12, (r.width() - 12) * 9 / 16)
        tpath = QPainterPath(); tpath.addRoundedRect(th, 6, 6)
        p.fillPath(tpath, QColor(14, 15, 18))
        p.setClipPath(tpath)
        kind = info.kind if info else E.kind_for(path)
        if kind == "audio":
            g = QLinearGradient(th.topLeft(), th.bottomRight())
            g.setColorAt(0, QColor(40, 120, 90)); g.setColorAt(1, QColor(25, 70, 60))
            p.fillPath(tpath, g)
            # a simple waveform look
            p.setPen(QPen(QColor(190, 240, 215, 170), 2))
            n = 26
            for k in range(n):
                x = th.left() + th.width() * (k + 0.5) / n
                a = (0.25 + 0.75 * abs(((k * 37) % 11) / 10 - 0.5) * 2) * th.height() * 0.32
                p.drawLine(QPointF(x, th.center().y() - a), QPointF(x, th.center().y() + a))
        else:
            pm = THUMBS.pix.get(path)
            if pm is not None and not pm.isNull():
                sc = min(th.width() / pm.width(), th.height() / pm.height())
                w, h = pm.width() * sc, pm.height() * sc
                p.drawPixmap(QRectF(th.center().x() - w / 2, th.center().y() - h / 2, w, h), pm, QRectF(pm.rect()))
            else:
                p.setPen(QColor(90, 95, 105)); p.drawText(th, Qt.AlignCenter, "…")
        p.setClipping(False)
        # badges
        p.setFont(QFont(UI_FONT, 8, QFont.Bold))
        fm = QFontMetrics(p.font())
        if info and kind != "image":
            txt = fmt_time(info.duration, False)
            bw = fm.horizontalAdvance(txt) + 10
            br = QRectF(th.right() - bw - 4, th.bottom() - 20, bw, 16)
            bp = QPainterPath(); bp.addRoundedRect(br, 4, 4)
            p.fillPath(bp, QColor(0, 0, 0, 170))
            p.setPen(Qt.white); p.drawText(br, Qt.AlignCenter, txt)
        tag = {"video": "VIDEO", "image": "PHOTO", "audio": "AUDIO"}.get(kind, "")
        tw = fm.horizontalAdvance(tag) + 10
        tr = QRectF(th.left() + 4, th.top() + 4, tw, 16)
        tp = QPainterPath(); tp.addRoundedRect(tr, 4, 4)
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
        p.setPen(QColor(225, 228, 235))
        if self.bin.list_mode:
            tx = QRectF(th.right() + 10, r.top() + 6, r.right() - th.right() - 16, 20)
            p.drawText(tx, Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(name, Qt.ElideMiddle, int(tx.width())))
            if info:
                det = f"{kind} · {fmt_time(info.duration, False)}" + (f" · {info.width}×{info.height}" if info.width else "")
                p.setPen(QColor(130, 136, 150))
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
        self.setStyleSheet("QListWidget { background:#1b1c21; border:none; }")
        self.itemDoubleClicked.connect(self._double)
        self.itemClicked.connect(lambda it: it.data(Qt.UserRole) == self.IMPORT_KEY and self.importRequested.emit())
        THUMBS.updated.connect(self._thumb_ready)
        self.paths: dict[str, QListWidgetItem] = {}
        self._import_item = None
        self._zone_hover = False
        self._drag_over = False

    def _double(self, it):
        key = it.data(Qt.UserRole)
        if key != self.IMPORT_KEY:
            self.addRequested.emit(key)

    def media_count(self):
        return len(self.paths)

    def paint_import_zone(self, p, r, hover, compact=False):
        zone = QPainterPath(); zone.addRoundedRect(r, 10, 10)
        p.fillPath(zone, QColor(66, 70, 80) if hover or self._drag_over else QColor(52, 55, 63))
        p.setPen(QPen(QColor(ACCENT) if self._drag_over else QColor(90, 95, 108), 1.5,
                      Qt.DashLine if self._drag_over else Qt.SolidLine))
        p.drawPath(zone)
        big = QFont(UI_FONT, 11 if compact else 13, QFont.Bold)
        fm = QFontMetrics(big)
        rad = 10 if compact else 12
        label = "Import"
        tw = fm.horizontalAdvance(label)
        total = rad * 2 + 8 + tw
        cy = r.center().y() - (0 if compact else 10)
        cx0 = r.center().x() - total / 2
        p.setPen(Qt.NoPen); p.setBrush(QColor("#19c3d6"))
        p.drawEllipse(QPointF(cx0 + rad, cy), rad, rad)
        p.setPen(QPen(Qt.white, 2.2))
        p.drawLine(QPointF(cx0 + rad, cy - rad * 0.5), QPointF(cx0 + rad, cy + rad * 0.5))
        p.drawLine(QPointF(cx0 + rad * 0.5, cy), QPointF(cx0 + rad * 1.5, cy))
        p.setFont(big); p.setPen(QColor(235, 238, 243))
        p.drawText(QRectF(cx0 + rad * 2 + 8, cy - 14, tw + 4, 28), Qt.AlignLeft | Qt.AlignVCenter, label)
        if not compact:
            p.setFont(QFont(UI_FONT, 9)); p.setPen(QColor(150, 156, 170))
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

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self._zone_hover = False; self.viewport().update()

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
            p.fillRect(self.viewport().rect(), QColor("#1b1c21"))
            self.paint_import_zone(p, QRectF(self.viewport().rect()).adjusted(8, 8, -8, -8), self._zone_hover)
            p.end()
            return
        super().paintEvent(e)

    def add_media(self, info: E.MediaInfo):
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
        self.addItem(it)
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
        if paths:
            win.import_files(paths)


# =========================================================================== transitions list
TRANSITION_MIME = "application/x-clipforge-transition"


def _scene(p, w, h, which):
    """One of the two sample shots used in transition previews (A = cool sky, B = warm sunset)."""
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


def transition_frame(kind: str, t: float, w: int = 112, h: int = 64) -> QPixmap:
    """A picture of transition `kind` at progress t (0 = shot A, 1 = shot B)."""
    t = max(0.0, min(1.0, t))
    a = QPixmap(w, h); pa = QPainter(a); pa.setRenderHint(QPainter.Antialiasing); _scene(pa, w, h, "A"); pa.end()
    b = QPixmap(w, h); pb = QPainter(b); pb.setRenderHint(QPainter.Antialiasing); _scene(pb, w, h, "B"); pb.end()
    out = QPixmap(w, h); out.fill(Qt.black)
    p = QPainter(out); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
    if kind in ("fade", "dissolve"):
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
    path = QPainterPath(); path.addRoundedRect(QRectF(0, 0, w, h), 6, 6); q.setClipPath(path); q.drawPixmap(0, 0, out); q.end()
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
        self.setStyleSheet("QListWidget { background:#1b1c21; border:none; } QListWidget::item { color:#c9ceda; }"
                           "QListWidget::item:hover { background:#2a2d35; border-radius:6px; }"
                           "QListWidget::item:selected { background:#2b3f63; border-radius:6px; }")
        self.setCursor(Qt.PointingHandCursor)
        self.setDragEnabled(True); self.setDragDropMode(QListView.DragOnly)
        self.setMouseTracking(True)
        self._frames = {}                   # kind -> [QIcon] for the animation
        for label, name in E.TRANSITIONS.items():
            if name == "none":
                continue
            it = QListWidgetItem(QIcon(transition_frame(name, self._still(name), 192, 108)), label)
            it.setData(Qt.UserRole, name)
            it.setToolTip(f"{label}\nDrag onto a join between two clips, or double-click to add it at the playhead")
            self.addItem(it)
        self.itemDoubleClicked.connect(lambda it: self.applyRequested.emit(it.data(Qt.UserRole)))
        self._playing = None; self._step = 0
        self._timer = QTimer(self); self._timer.setInterval(45); self._timer.timeout.connect(self._tick)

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


class Timeline(QWidget):
    """Multi-track timeline.

    Rows, top to bottom: extra video tracks (top-most layer first), the main video track
    (clips play one after another, with transitions), extra audio tracks, the music bed.
    A clip is addressed by (track, index): track -1 is the main track, 0.. are project.tracks.
    """
    seekRequested = Signal(float)
    selectionChanged = Signal()
    edited = Signal()          # model changed (after undo snapshot was taken)
    aboutToEdit = Signal()     # take undo snapshot
    filesDropped = Signal(list, int, float)   # paths, track (-1 main, -2 music, -3 new track), index/time
    transitionRequested = Signal(int, str)    # cut index, xfade name ("" = open menu)
    addTrackRequested = Signal()
    trackAction = Signal(int, str)            # track index, "hide" | "mute" | "delete" | "rename"
    bladeRequested = Signal(int, int, float)  # track, clip index, timeline time (blade tool click)
    hoverTime = Signal(float)                 # hover-preview time, -1 when the mouse leaves
    zoomChanged = Signal()
    markersChanged = Signal()
    contextRequested = Signal(object)         # clip ref (or None) under a right-click
    keyMenuRequested = Signal(object, float)  # right-click on a keyframe ◆: (clip ref, key time in clip)

    RULER_H = 30
    HEADER = 128
    MAIN_H = 84
    VTRACK_H = 60
    ATRACK_H = 48
    MUSIC_H = 40
    GAP = 4
    EDGE = 7
    SNAP_PX = 9

    def __init__(self, project: E.Project):
        super().__init__()
        self.project = project
        self.pps = 60.0          # pixels per second
        self.offset = 0.0        # horizontal scroll in pixels
        self.voffset = 0.0       # vertical scroll in pixels
        self.playhead = 0.0
        self.render_state = []   # [(a, b, "ready" | "todo" | "busy" | "fail")]: smooth-playback strip
        self.multi = []          # all selected refs (Ctrl/Shift-click or box select)
        self._sel = None         # (track, index) or None — the "current" clip
        self._drag = None
        self._drop = None        # file drop target: (track, value)
        self._drop_cut = None
        self._hover_cut = None
        self._snap_x = None
        self.tool = "select"       # "select" | "blade"
        self.snap_enabled = True
        self.magnet = True         # main track: clips butt up against each other (no gaps)
        self.hover_preview = False
        self._hover_x = None
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(self.RULER_H + self.MAIN_H + self.MUSIC_H + 40)
        THUMBS.updated.connect(lambda _p: self.update())
        STRIPS.updated.connect(lambda _p: self.update())
        global WAVES
        if WAVES is None:
            WAVES = WaveCache()
        WAVES.updated.connect(lambda _p: self.update())
        self.hbar = QScrollBar(Qt.Horizontal, self)
        self.hbar.valueChanged.connect(self._bar_moved)
        self.hbar.setVisible(False)
        self.vbar = QScrollBar(Qt.Vertical, self)
        self.vbar.valueChanged.connect(self._vbar_moved)
        self.vbar.setVisible(False)

    # ---------- selection
    @property
    def sel(self):
        return self._sel

    @sel.setter
    def sel(self, ref):
        # setting the current clip directly drops any multi-selection it isn't part of
        self._sel = ref
        if ref is None or ref not in self.multi:
            self.multi = [ref] if ref else []

    @property
    def selected(self) -> int:
        """Index of the selected clip on the main track, or -1."""
        return self.sel[1] if self.sel and self.sel[0] == -1 else -1

    @selected.setter
    def selected(self, i: int):
        self.sel = (-1, i) if i is not None and i >= 0 else None

    def clip_of(self, ref):
        if not ref:
            return None
        tr, i = ref
        lst = self.project.clips if tr == -1 else (self.project.tracks[tr].clips if 0 <= tr < len(self.project.tracks) else [])
        return lst[i] if 0 <= i < len(lst) else None

    def clip_start(self, ref) -> float:
        tr, i = ref
        return self.project.start_of(i) if tr == -1 else self.clip_of(ref).start

    def _select(self, ref):
        changed = ref != self.sel or len(self.multi) > 1
        self.multi = [ref] if ref else []
        self._sel = ref
        if changed:
            self.selectionChanged.emit()

    def selection(self):
        """All selected clip refs."""
        refs = [r for r in self.multi if self.clip_of(r) is not None]
        if self.sel and self.clip_of(self.sel) is not None and self.sel not in refs:
            refs.append(self.sel)
        return refs

    def ref_of(self, clip):
        for i, c in enumerate(self.project.clips):
            if c is clip:
                return (-1, i)
        for ti, tr in enumerate(self.project.tracks):
            for i, c in enumerate(tr.clips):
                if c is clip:
                    return (ti, i)
        return None

    def select_clips(self, clips):
        refs = [r for r in (self.ref_of(c) for c in clips) if r]
        self.multi = refs
        self.sel = refs[-1] if refs else None
        self.selectionChanged.emit()
        self.update()

    def select_all(self):
        self.select_clips(list(self.project.clips) + [c for tr in self.project.tracks for c in tr.clips])

    def move_group(self, refs, dt):
        """Shift several clips in time. Main-track clips only move when the magnet is off."""
        objs = [self.clip_of(r) for r in refs]
        sel_obj = self.clip_of(self.sel)
        self.aboutToEdit.emit()
        proj = self.project
        mains = [c for r, c in zip(refs, objs) if r[0] == -1]
        for r, c in zip(refs, objs):
            if r[0] >= 0:
                c.start = max(0.0, c.start + dt)
        for tr in proj.tracks:
            tr.clips.sort(key=lambda x: x.start)
        if mains and not self.magnet:
            st = {id(c): s0 for s0, c in zip(proj.starts(), proj.clips)}
            order = sorted(mains, key=lambda c: st[id(c)], reverse=dt > 0)
            want = {id(c): max(0.0, st[id(c)] + dt) for c in mains}
            for c in order:
                place_main_clip(proj, c, want[id(c)])
        self.multi = [r for r in (self.ref_of(c) for c in objs) if r]
        self.sel = self.ref_of(sel_obj) if sel_obj is not None else None
        self.selectionChanged.emit()
        self.edited.emit()

    # ---------- geometry
    def x_of(self, t):
        return self.HEADER + 8 + t * self.pps - self.offset

    def t_of(self, x):
        return max(0.0, (x - self.HEADER - 8 + self.offset) / self.pps)

    def view_w(self):
        return self.width() - (self.vbar.width() if self.vbar.isVisible() else 0)

    def rows_bottom(self):
        return self.height() - (self.hbar.sizeHint().height() if self.hbar.isVisible() else 0)

    def rows(self):
        """[{kind, ti, y, h}] with y in screen coordinates."""
        out, y = [], self.RULER_H + 4 - self.voffset
        tracks = self.project.tracks
        for ti in reversed(range(len(tracks))):
            if tracks[ti].kind == "video":
                out.append({"kind": "video", "ti": ti, "y": y, "h": self.VTRACK_H}); y += self.VTRACK_H + self.GAP
        out.append({"kind": "main", "ti": -1, "y": y, "h": self.MAIN_H}); y += self.MAIN_H + self.GAP
        for ti in range(len(tracks)):
            if tracks[ti].kind == "audio":
                out.append({"kind": "audio", "ti": ti, "y": y, "h": self.ATRACK_H}); y += self.ATRACK_H + self.GAP
        out.append({"kind": "music", "ti": -2, "y": y, "h": self.MUSIC_H})
        return out

    def content_h(self):
        r = self.rows()[-1]
        return r["y"] + r["h"] + self.voffset - self.RULER_H + 8

    def row_for(self, ti):
        return next(r for r in self.rows() if r["ti"] == ti)

    def row_at(self, y):
        for r in self.rows():
            if r["y"] - self.GAP / 2 <= y < r["y"] + r["h"] + self.GAP / 2:
                return r
        return None

    def items(self):
        """[(ref, rect, clip)] for every clip, in drawing order."""
        out = []
        st = self.project.starts()
        for r in self.rows():
            if r["kind"] == "main":
                for i, (c, t) in enumerate(zip(self.project.clips, st)):
                    out.append(((-1, i), QRectF(self.x_of(t), r["y"] + 2, max(2.0, c.duration * self.pps), r["h"] - 4), c))
            elif r["kind"] in ("video", "audio"):
                for i, c in enumerate(self.project.tracks[r["ti"]].clips):
                    out.append(((r["ti"], i), QRectF(self.x_of(c.start), r["y"] + 2,
                                                     max(2.0, c.duration * self.pps), r["h"] - 4), c))
        return out

    def rect_of(self, ref):
        return next((rect for rf, rect, _c in self.items() if rf == ref), None)

    # ---------- volume line (drag the selected clip's volume, or its volume keyframes)
    def _vol_geom(self):
        """(ref, rect, clip, top, bottom) of the selected clip when its volume line is editable."""
        if self.sel is None or len(self.multi) > 1 or self.tool == "blade":
            return None
        for ref, rect, c in self.items():
            if ref == self.sel:
                if c.still or not c.has_audio or c.kind == "text":
                    return None
                return ref, rect, c, rect.top() + 22, rect.bottom() - 4
        return None

    @staticmethod
    def _vol_y(top, bot, v):
        return bot - max(0.0, min(2.0, v)) / 2.0 * (bot - top)

    @staticmethod
    def _vol_v(top, bot, y):
        return max(0.0, min(2.0, (bot - y) / max(1.0, bot - top) * 2.0))

    def vol_hit(self, pos):
        """("key", index) on a volume point, ("line", None) on the line, or None."""
        g = self._vol_geom()
        if g is None:
            return None
        _ref, r, c, top, bot = g
        if not r.adjusted(-4, 0, 4, 0).contains(pos) or pos.y() < top - 6:
            return None
        keys = sorted((c.keyframes or {}).get("volume") or [])
        for i, (kt, kv) in enumerate(keys):
            if abs(r.left() + kt * self.pps - pos.x()) <= 6 and abs(self._vol_y(top, bot, kv) - pos.y()) <= 6:
                return ("key", i)
        v = E.kf_value(c, "volume", (pos.x() - r.left()) / self.pps, c.volume)
        if abs(self._vol_y(top, bot, v) - pos.y()) <= 5:
            return ("line", None)
        return None

    def _vol_add_point(self, pos):
        _ref, r, c, top, bot = self._vol_geom()
        local = max(0.0, min(c.duration, (pos.x() - r.left()) / self.pps))
        if c.keyframes is None:
            c.keyframes = {}
        keys = c.keyframes.setdefault("volume", [])
        v = E.kf_value(c, "volume", local, c.volume)
        keys.append([round(local, 3), round(v, 3)])
        keys.sort(key=lambda k: k[0])
        return next(i for i, k in enumerate(keys) if abs(k[0] - round(local, 3)) < 1e-9)

    @staticmethod
    def key_times(c):
        """Distinct keyframe times inside a clip (drawn as ◆ on it)."""
        if not c.keyframes:
            return []
        ts = sorted({round(k[0], 2) for keys in c.keyframes.values() for k in keys})
        return [t for t in ts if -0.001 <= t <= c.duration + 0.001]

    def _paint_wave(self, p, c, r, W):
        """The clip's real waveform: the whole body for audio clips, a strip along the bottom for videos."""
        import numpy as np
        pk = WAVES.get(c.path)
        x0 = int(max(r.left() + 1, self.HEADER)); x1 = int(min(r.right() - 1, W))
        if x1 <= x0:
            return
        if c.kind == "audio":
            top, bot = r.top() + 19, r.bottom() - 3
            col = QColor(170, 235, 200, 190)
        else:
            top, bot = r.bottom() - 17, r.bottom() - 2
            p.fillRect(QRectF(x0, top, x1 - x0, bot - top), QColor(10, 14, 22, 150))
            col = QColor(150, 220, 255, 200)
        mid = (top + bot) / 2 if c.kind == "audio" else bot
        amp = (bot - top) / 2 if c.kind == "audio" else (bot - top)
        if pk is None:          # still being read: a faint line
            p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 70), 1))
            p.drawLine(QPointF(x0, mid), QPointF(x1, mid))
            return
        xs = np.arange(x0, x1 + 1, dtype=np.float64)
        loc = (xs - r.left()) / self.pps
        if c.ramp != "None":
            src = np.array([c.src_at(float(t)) for t in loc])
        else:
            src = c.in_point + loc * max(0.01, c.speed)
        idx = np.clip((src * E.WAVE_RATE).astype(np.int64), 0, len(pk) - 1)
        lo, hi = idx[:-1], np.minimum(np.maximum(idx[1:], idx[:-1] + 1), len(pk))
        vals = np.array([pk[a:b].max() if b > a else pk[a] for a, b in zip(lo, hi)], dtype=np.float32)
        gain = min(1.5, c.volume) if not c.muted else 0.0
        vals = np.minimum(1.0, np.sqrt(vals) * gain)        # sqrt: quiet parts stay visible
        path = QPainterPath()
        if c.kind == "audio":
            path.moveTo(x0, mid)
            for i, v in enumerate(vals):
                path.lineTo(x0 + i, mid - v * amp)
            for i in range(len(vals) - 1, -1, -1):
                path.lineTo(x0 + i, mid + vals[i] * amp)
        else:
            path.moveTo(x0, bot)
            for i, v in enumerate(vals):
                path.lineTo(x0 + i, bot - v * amp)
            path.lineTo(x0 + len(vals), bot)
        path.closeSubpath()
        p.setPen(Qt.NoPen); p.setBrush(col)
        p.drawPath(path)
        p.setBrush(Qt.NoBrush)

    def key_hit(self, pos):
        """(ref, clip-start, key time) when pos is on a keyframe ◆, else None."""
        for ref, rect, c in reversed(self.items()):
            if not rect.adjusted(-6, 0, 6, 0).contains(pos) or abs(pos.y() - (rect.bottom() - 7)) > 7:
                continue
            for kt in self.key_times(c):
                if abs(rect.left() + kt * self.pps - pos.x()) <= 6:
                    return ref, self.t_of(rect.left()), kt
        return None

    def item_at(self, pos):
        for ref, rect, _c in reversed(self.items()):
            if rect.contains(pos):
                return ref
        return None

    # main-track helpers (kept for transitions & file drops)
    def clip_rects(self):
        return [rect for ref, rect, _c in self.items() if ref[0] == -1]

    def index_at(self, x, y):
        ref = self.item_at(QPointF(x, y))
        return ref[1] if ref and ref[0] == -1 else -1

    def insert_index_at(self, x):
        t = self.t_of(x)
        for i, (c, s0) in enumerate(zip(self.project.clips, self.project.starts())):
            if t < s0 + c.duration / 2:
                return i
        return len(self.project.clips)

    def cut_rects(self):
        """[(i, rect)] for the join between main-track clip i and i+1 — where transitions go."""
        out = []
        st = self.project.starts()
        r = self.row_for(-1)
        for i in range(len(self.project.clips) - 1):
            d = self.project.transition_length(i)
            if d > 0:
                x0, x1 = self.x_of(st[i + 1]), self.x_of(st[i + 1] + d)
            else:
                xc = self.x_of(st[i + 1]); x0, x1 = xc - 9, xc + 9
            if x1 - x0 < 18:
                xc = (x0 + x1) / 2; x0, x1 = xc - 9, xc + 9
            hh = 24      # centred on the join, over the middle of the clips
            out.append((i, QRectF(x0, r["y"] + (r["h"] - hh) / 2 + 6, x1 - x0, hh)))
        return out

    def cut_at(self, x, y=None):
        best, bd = -1, 1e9
        for i, r in self.cut_rects():
            if y is not None and not r.adjusted(-4, -60, 4, 4).contains(x, y):
                continue
            dd = abs(r.center().x() - x)
            if dd < bd:
                best, bd = i, dd
        return best

    def header_buttons(self, row):
        """Clickable buttons in a track header: [(action, rect, label, active)]."""
        if row["kind"] not in ("video", "audio"):
            return []
        tr = self.project.tracks[row["ti"]]
        y = row["y"] + row["h"] - 26
        out, x = [], 8
        if tr.kind == "video":
            out.append(("hide", QRectF(x, y, 30, 22), "◉" if not tr.hidden else "○", not tr.hidden)); x += 34
        out.append(("mute", QRectF(x, y, 30, 22), "🔊" if not tr.muted else "🔇", not tr.muted)); x += 34
        if tr.kind == "audio":
            out.append(("duck", QRectF(x, y, 30, 22), "↓♪", tr.duck)); x += 34
        out.append(("delete", QRectF(self.HEADER - 36, y, 28, 22), "✕", True))
        return out

    def add_track_rect(self):
        return QRectF(6, 3, self.HEADER - 12, self.RULER_H - 6)

    # ---------- zoom & scroll
    def fit_pps(self):
        return max(0.5, (self.view_w() - self.HEADER - 40) / max(self.project.duration, 1.0))

    def max_offset(self):
        content = 8 + self.project.duration * self.pps + 160
        return max(0.0, content - (self.view_w() - self.HEADER))

    def max_voffset(self):
        avail = self.rows_bottom() - self.RULER_H
        return max(0.0, self.content_h() - avail)

    def _clamp(self):
        self.offset = min(max(0.0, self.offset), self.max_offset())
        self.voffset = min(max(0.0, self.voffset), self.max_voffset())

    def _sync_bar(self):
        bar = self.hbar
        bar.blockSignals(True)
        bar.setRange(0, int(self.max_offset()))
        bar.setPageStep(max(1, self.view_w() - self.HEADER))
        bar.setSingleStep(40)
        bar.setValue(int(self.offset))
        bar.setVisible(self.max_offset() > 0)
        bar.blockSignals(False)
        vb = self.vbar
        vb.blockSignals(True)
        vb.setRange(0, int(self.max_voffset()))
        vb.setPageStep(max(1, int(self.rows_bottom() - self.RULER_H)))
        vb.setSingleStep(20)
        vb.setValue(int(self.voffset))
        vb.setVisible(self.max_voffset() > 0)
        vb.blockSignals(False)
        self._place_bars()

    def _place_bars(self):
        hh = self.hbar.sizeHint().height()
        vw = self.vbar.sizeHint().width()
        right = self.width() - (vw if self.vbar.isVisible() else 0)
        self.hbar.setGeometry(self.HEADER, self.height() - hh, max(10, right - self.HEADER), hh)
        self.vbar.setGeometry(self.width() - vw, self.RULER_H,
                              vw, self.height() - self.RULER_H - (hh if self.hbar.isVisible() else 0))

    def _bar_moved(self, v):
        self.offset = float(v)
        self.update()

    def _vbar_moved(self, v):
        self.voffset = float(v)
        self.update()

    def zoom(self, factor, anchor_x=None):
        """Zoom keeping the time under anchor_x fixed on screen.
        Buttons/keys anchor on the playhead so it never jumps out of view."""
        vw = self.view_w()
        if anchor_x is None:
            px = self.x_of(self.playhead)
            if self.HEADER <= px <= vw:
                anchor_x, t = px, self.playhead
            else:                                   # playhead off-screen: bring it to the middle
                anchor_x, t = (self.HEADER + vw) / 2, self.playhead
        else:
            t = self.t_of(anchor_x)
        lo, hi = self.fit_pps() * 0.5, 800.0        # never shrink the video below half the view
        self.pps = min(hi, max(lo, self.pps * factor))
        self.offset = self.HEADER + 8 + t * self.pps - anchor_x
        self._clamp()
        self._sync_bar()
        self.update()
        self.zoomChanged.emit()

    def zoom_range(self):
        return self.fit_pps() * 0.5, 800.0

    def set_pps(self, pps):
        if abs(pps - self.pps) > 1e-6:
            self.zoom(pps / self.pps)

    def zoom_to_fit(self):
        self.pps = self.fit_pps()
        self.offset = 0
        self._sync_bar()
        self.update()
        self.zoomChanged.emit()

    def ensure_visible(self, t):
        x = self.x_of(t)
        vw = self.view_w()
        if x > vw - 30:
            self.offset += x - (vw - 80)
        elif x < self.HEADER + 10:
            self.offset -= (self.HEADER + 10 - x) + 50
        self._clamp()
        self._sync_bar()

    def ensure_row_visible(self, ti):
        r = self.row_for(ti)
        if r["y"] < self.RULER_H:
            self.voffset -= self.RULER_H - r["y"] + 4
        elif r["y"] + r["h"] > self.rows_bottom():
            self.voffset += r["y"] + r["h"] - self.rows_bottom() + 4
        self._clamp(); self._sync_bar(); self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._clamp()
        self._sync_bar()
        self.zoomChanged.emit()

    def marker_at(self, x):
        for i, m in enumerate(self.project.markers):
            if abs(self.x_of(m) - x) <= 7:
                return i
        return -1

    # ---------- snapping
    def snap_start(self, t0, dur, exclude=None):
        """Snap a clip starting at t0 to the playhead, 0 and other clips' edges."""
        if not self.snap_enabled:
            self._snap_x = None
            return max(0.0, t0)
        thr = self.SNAP_PX / self.pps
        cands = [0.0, self.playhead] + list(self.project.markers)
        st = self.project.starts()
        for i, c in enumerate(self.project.clips):
            if (-1, i) != exclude:
                cands += [st[i], st[i] + c.duration]
        for ti, tr in enumerate(self.project.tracks):
            for i, c in enumerate(tr.clips):
                if (ti, i) != exclude:
                    cands += [c.start, c.start + c.duration]
        best, bd, snap_at = t0, thr, None
        for cnd in cands:
            for edge, off in ((t0, 0.0), (t0 + dur, dur)):
                if abs(edge - cnd) < bd:
                    best, bd, snap_at = cnd - off, abs(edge - cnd), cnd
        self._snap_x = self.x_of(snap_at) if snap_at is not None else None
        return max(0.0, best)

    # ---------- painting
    def _paint_clip(self, p, c, r, selected, W, ghost=False):
        if r.right() < self.HEADER or r.left() > W:
            return
        path = QPainterPath()
        path.addRoundedRect(r.adjusted(1, 0, -1, 0), 6, 6)
        base = CLIP_COLORS.get(c.kind, CLIP_COLORS["video"])
        p.save()
        if ghost:
            p.setOpacity(0.6)
        p.fillPath(path, base.darker(160))
        p.save()
        p.setClipPath(path)
        th = int(r.height() - 20)
        strip = STRIPS.get(c.path, c.src_duration) if c.kind == "video" else None
        pm = None if strip or c.kind in ("audio", "text") else THUMBS.get(c.path)
        if (strip or pm) and r.width() > 20 and th > 8:
            p.setOpacity(0.9 if not ghost else 0.5)
            if strip:
                tiles = STRIPS.scaled_frames(c.path, th)
                times = [t for t, _pm in strip]
                tw = max(20, tiles[0].width())
                x = r.left() + 1
                if x < self.HEADER:  # skip tiles scrolled out of view, keeping them aligned to the clip
                    x += int((self.HEADER - x) // (tw + 1)) * (tw + 1)
                while x < min(r.right(), W):
                    local = (x + tw / 2 - r.left()) / self.pps      # which moment does this tile show?
                    src_t = c.src_at(local)
                    j = min(range(len(times)), key=lambda k: abs(times[k] - src_t))
                    p.drawPixmap(QPointF(x, r.top() + 19), tiles[j])
                    x += tw + 1
            else:
                sp = pm.scaledToHeight(th, Qt.SmoothTransformation)
                x = r.left() + 1
                while x < min(r.right(), W):
                    p.drawPixmap(QPointF(x, r.top() + 19), sp)
                    x += sp.width() + 1
            p.setOpacity(1 if not ghost else 0.6)
        if c.kind == "audio" or (c.kind == "video" and c.has_audio and not c.muted):
            self._paint_wave(p, c, r, W)
        if c.kind == "text":
            f = QFont(c.font, 11); f.setBold(c.bold)
            p.setFont(f); p.setPen(QColor(255, 236, 214))
            body = QRectF(max(r.left(), self.HEADER) + 8, r.top() + 18, r.width() - 12, r.height() - 18)
            p.drawText(body, Qt.AlignVCenter | Qt.AlignLeft,
                       QFontMetrics(f).elidedText(" ".join(c.text.split()) or "Text", Qt.ElideRight, int(max(0, body.width()))))
        band = QRectF(r.left(), r.top(), r.width(), 18)
        p.fillRect(band, base)
        p.setPen(Qt.white)
        p.setFont(QFont(UI_FONT, 10))
        label = c.name
        badges = []
        if abs(c.speed - 1) > 1e-3 and not c.still:
            badges.append(f"{c.speed:g}×")
        if c.muted:
            badges.append("muted")
        if c.text.strip() and c.kind != "text":
            badges.append("T")
        if c.reversed_from:
            badges.append("◀◀")
        if badges:
            label = "[" + " ".join(badges) + "] " + label
        fm = QFontMetrics(QFont(UI_FONT, 10))
        p.drawText(band.adjusted(6, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft,
                   fm.elidedText(label, Qt.ElideRight, int(max(0, r.width() - 10))))
        p.setPen(QPen(QColor(255, 255, 255, 160), 1.5))
        if c.fade_in > 0:
            fx = min(r.width(), c.fade_in * self.pps)
            p.drawLine(QPointF(r.left(), r.bottom()), QPointF(r.left() + fx, r.top() + 18))
        if c.fade_out > 0:
            fx = min(r.width(), c.fade_out * self.pps)
            p.drawLine(QPointF(r.right() - fx, r.top() + 18), QPointF(r.right(), r.bottom()))
        kts = self.key_times(c)
        if kts:
            p.setPen(QPen(QColor(0, 0, 0, 160), 1))
            p.setBrush(QColor(255, 194, 74))
            yb = r.bottom() - 7
            for kt in kts:
                x = r.left() + kt * self.pps
                if r.left() - 1 <= x <= r.right() + 1:
                    p.drawPolygon([QPointF(x, yb - 5), QPointF(x + 5, yb), QPointF(x, yb + 5), QPointF(x - 5, yb)])
        if selected and not ghost and not c.still and c.has_audio and c.kind != "text":
            top, bot = r.top() + 22, r.bottom() - 4
            keys = sorted((c.keyframes or {}).get("volume") or [])
            pts = [QPointF(r.left(), self._vol_y(top, bot, E.kf_value(c, "volume", 0.0, c.volume)))]
            pts += [QPointF(r.left() + kt * self.pps, self._vol_y(top, bot, kv)) for kt, kv, *_e in keys]
            pts.append(QPointF(r.right(), self._vol_y(top, bot, E.kf_value(c, "volume", c.duration, c.volume))))
            p.setPen(QPen(QColor(0, 0, 0, 150), 4))
            p.drawPolyline(pts)
            p.setPen(QPen(QColor(255, 214, 90), 2))
            p.drawPolyline(pts)
            p.setBrush(QColor(255, 214, 90)); p.setPen(QPen(QColor(0, 0, 0), 1))
            for pt in pts[1:-1]:
                p.drawEllipse(pt, 4.5, 4.5)
        p.restore()
        pen = QPen(QColor(ACCENT) if selected else QColor(0, 0, 0, 120), 2.5 if selected else 1)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        if selected and not ghost:  # trim handles
            p.fillRect(QRectF(r.left() + 1, r.top() + 18, 4, r.height() - 18), QColor(ACCENT))
            p.fillRect(QRectF(r.right() - 5, r.top() + 18, 4, r.height() - 18), QColor(ACCENT))
        p.restore()

    def update(self, *args):
        """Anything but the playhead changed: the cached picture of the tracks is drawn again."""
        self._static_dirty = True
        super().update(*args)

    def playhead_changed(self):
        """Only the playhead moved (playback): reuse the cached tracks, just draw the red line."""
        QWidget.update(self)

    def paintEvent(self, _e):
        if self.offset > self.max_offset() or self.voffset > self.max_voffset():
            self._clamp()
            self._sync_bar()
        dpr = self.devicePixelRatioF()
        key = (self.width(), self.height(), dpr, self.offset, self.voffset, self.pps)
        cache = getattr(self, "_static_pm", None)
        if cache is None or getattr(self, "_static_dirty", True) or getattr(self, "_static_key", None) != key:
            cache = QPixmap(max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr)))
            cache.setDevicePixelRatio(dpr)
            cp = QPainter(cache)
            self._paint_static(cp)
            cp.end()
            self._static_pm, self._static_key, self._static_dirty = cache, key, False
        p = QPainter(self)
        p.drawPixmap(0, 0, cache)
        p.setRenderHint(QPainter.Antialiasing)
        W, HB = self.view_w(), self.rows_bottom()
        x = self.x_of(self.playhead)
        p.save()
        p.setClipRect(QRectF(self.HEADER, self.RULER_H, W - self.HEADER, HB - self.RULER_H))
        p.setPen(QPen(QColor("#ff5050"), 2))
        p.drawLine(QPointF(x, self.RULER_H), QPointF(x, HB))
        p.restore()
        p.save()
        p.setClipRect(QRectF(self.HEADER, 0, W - self.HEADER, self.RULER_H))
        tri = QPainterPath()
        tri.moveTo(x - 7, 0); tri.lineTo(x + 7, 0); tri.lineTo(x + 7, 10); tri.lineTo(x, 17); tri.lineTo(x - 7, 10)
        tri.closeSubpath()
        p.fillPath(tri, QColor("#ff5050"))
        p.setPen(QPen(QColor("#ff5050"), 2))
        p.drawLine(QPointF(x, 10), QPointF(x, self.RULER_H))
        p.restore()

    def _paint_static(self, p):
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.view_w(), self.height()
        HB = self.rows_bottom()
        p.fillRect(self.rect(), QColor(24, 25, 29))
        rows = self.rows()

        # ---- track area (clipped below the ruler and right of the headers)
        p.save()
        p.setClipRect(QRectF(self.HEADER, self.RULER_H, W - self.HEADER, HB - self.RULER_H))
        for r in rows:
            shade = {"main": QColor(32, 34, 40), "video": QColor(29, 31, 38),
                     "audio": QColor(27, 32, 30), "music": QColor(27, 30, 29)}[r["kind"]]
            p.fillRect(QRectF(self.HEADER, r["y"], W, r["h"]), shade)
        for ref, rect, c in self.items():
            self._paint_clip(p, c, rect, ref == self.sel or ref in self.multi, W)
            tr = self.project.tracks[ref[0]] if ref[0] >= 0 else None
            if tr is not None and (tr.hidden or tr.muted and tr.kind == "audio"):
                p.fillRect(rect, QColor(20, 20, 24, 150))

        # transition markers on the main track
        fm = QFontMetrics(QFont(UI_FONT, 9, QFont.Bold))
        for i, r in self.cut_rects():
            c = self.project.clips[i]
            has = self.project.transition_length(i) > 0
            path = QPainterPath(); path.addRoundedRect(r, 6, 6)
            hl = self._hover_cut == i
            p.fillPath(path, QColor("#ffb020") if has else QColor(20, 22, 26, 200 if hl else 140))
            p.setPen(QPen(QColor("#ffd27a") if (has or hl) else QColor(120, 125, 135), 1.5))
            p.drawPath(path)
            p.setPen(QColor(20, 20, 20) if has else QColor(200, 205, 215))
            p.setFont(QFont(UI_FONT, 9, QFont.Bold))
            ic = make_icon("transition", "#1b1c21" if has else ("#ffffff" if hl else "#c8cdd8")).pixmap(16, 16)
            if has and r.width() > 70:
                label = fm.elidedText(E.TRANSITION_LABEL.get(c.transition, c.transition), Qt.ElideRight,
                                      int(r.width() - 30))
                tw = fm.horizontalAdvance(label); x = r.center().x() - (tw + 20) / 2
                p.drawPixmap(QPointF(x, r.center().y() - 8), ic)
                p.drawText(QRectF(x + 20, r.y(), tw + 2, r.height()), Qt.AlignVCenter | Qt.AlignLeft, label)
            else:
                p.drawPixmap(QPointF(r.center().x() - 8, r.center().y() - 8), ic)

        main = self.row_for(-1)
        if not self.project.clips:
            p.setPen(QColor(120, 125, 135))
            p.setFont(QFont(UI_FONT, 10))
            p.drawText(QRectF(self.HEADER, main["y"], W - self.HEADER, main["h"]), Qt.AlignCenter,
                       "Drag clips here from the Media panel or Windows Explorer")
        for r in rows:
            if r["kind"] in ("video", "audio") and not self.project.tracks[r["ti"]].clips:
                p.setPen(QColor(95, 100, 112))
                p.setFont(QFont(UI_FONT, 9))
                p.drawText(QRectF(self.x_of(0) + 6, r["y"], 600, r["h"]), Qt.AlignVCenter,
                           "Drop media or drag a clip here")

        # music bed
        mrow = rows[-1]
        if self.project.music_path:
            mr = QRectF(self.x_of(0), mrow["y"] + 3, max(2.0, self.project.duration * self.pps), mrow["h"] - 6)
            path = QPainterPath(); path.addRoundedRect(mr, 5, 5)
            p.fillPath(path, CLIP_COLORS["audio"].darker(130))
            p.setPen(Qt.white)
            p.drawText(mr.adjusted(8, 0, 0, 0), Qt.AlignVCenter,
                       f"♪ {os.path.basename(self.project.music_path)}  ({int(self.project.music_volume * 100)}%)")
        else:
            p.setPen(QColor(90, 95, 105))
            p.drawText(QRectF(self.x_of(0), mrow["y"], 800, mrow["h"]), Qt.AlignVCenter,
                       "♪ Background music — drop an audio file here")

        # drag ghost / drop indicators
        d = self._drag
        if d and d["mode"] == "move" and d.get("target") is not None:
            tgt = d["target"]
            c = self.clip_of(d["ref"])
            if tgt["kind"] == "main_free":
                gx = self.x_of(tgt["time"])
            elif tgt["kind"] == "main":
                x = self.x_of(self.project.start_of(tgt["index"]))
                p.setPen(QPen(QColor("#ffd84f"), 3))
                p.drawLine(QPointF(x, tgt["row"]["y"] - 2), QPointF(x, tgt["row"]["y"] + tgt["row"]["h"] + 2))
                gx = d["pos"].x() - d["grab_px"]
            elif tgt["kind"] == "new":
                gx = self.x_of(tgt["time"])
                p.setPen(QPen(QColor("#ffd84f"), 2, Qt.DashLine)); p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(QRectF(self.HEADER + 4, tgt["y"], W - self.HEADER - 8, 40), 6, 6)
                p.drawText(QRectF(self.HEADER + 12, tgt["y"], 400, 40), Qt.AlignVCenter, "＋ New track")
            else:
                gx = self.x_of(tgt["time"])
            gy = tgt["row"]["y"] + 2 if tgt.get("row") else tgt["y"]
            gh = (tgt["row"]["h"] - 4) if tgt.get("row") else 36
            self._paint_clip(p, c, QRectF(gx, gy, max(2.0, c.duration * self.pps), gh), True, W, ghost=True)
        if d and d["mode"] == "group":
            dtp = d.get("dt", 0.0) * self.pps
            for r in d["refs"]:
                if r[0] == -1 and self.magnet:
                    continue
                rr = self.rect_of(r)
                if rr is not None:
                    self._paint_clip(p, self.clip_of(r), rr.translated(dtp, 0), True, W, ghost=True)
        if d and d["mode"] == "box":
            p.setPen(QPen(QColor(ACCENT), 1.5, Qt.DashLine)); p.setBrush(QColor(79, 140, 255, 40))
            p.drawRect(d["rect"])
        if self._snap_x is not None and d and d["mode"] in ("move", "trim", "group"):
            p.setPen(QPen(QColor("#7fe3ff"), 1.5, Qt.DashLine))
            p.drawLine(QPointF(self._snap_x, self.RULER_H), QPointF(self._snap_x, HB))
        if self._drop_cut is not None and self._drop_cut >= 0:
            for i, r in self.cut_rects():
                if i == self._drop_cut:
                    p.setPen(QPen(QColor("#ffd84f"), 3)); p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(r.adjusted(-3, -3, 3, 3), 7, 7)
        if self._drop is not None:
            tr, val = self._drop
            if tr == -1:
                x = self.x_of(self.project.start_of(int(val)))
                ry = main
            elif tr == -3:
                x = self.x_of(val)
                ry = {"y": rows[-1]["y"] + rows[-1]["h"] + 4, "h": 40}
                p.setPen(QPen(QColor("#ffd84f"), 2, Qt.DashLine)); p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(QRectF(self.HEADER + 4, ry["y"], W - self.HEADER - 8, 40), 6, 6)
                p.drawText(QRectF(self.HEADER + 12, ry["y"], 400, 40), Qt.AlignVCenter, "＋ New track")
            elif tr == -2:
                x = self.x_of(0); ry = rows[-1]
            else:
                x = self.x_of(val); ry = self.row_for(tr)
            p.setPen(QPen(QColor("#ffd84f"), 3))
            p.drawLine(QPointF(x, ry["y"] - 2), QPointF(x, ry["y"] + ry["h"] + 2))

        # markers (thin lines through the tracks)
        for m in self.project.markers:
            mx = self.x_of(m)
            p.setPen(QPen(QColor(255, 196, 0, 110), 1, Qt.DashLine))
            p.drawLine(QPointF(mx, self.RULER_H), QPointF(mx, HB))
        # hover preview / blade guide
        if self._hover_x is not None and not d:
            if self.tool == "blade":
                p.setPen(QPen(QColor("#ff9d2e"), 2))
            else:
                p.setPen(QPen(QColor(220, 220, 230, 140), 1.5))
            p.drawLine(QPointF(self._hover_x, self.RULER_H), QPointF(self._hover_x, HB))
        p.restore()

        # ---- ruler
        p.fillRect(QRectF(0, 0, self.width(), self.RULER_H), QColor(34, 36, 42))
        p.save()
        p.setClipRect(QRectF(self.HEADER, 0, W - self.HEADER, self.RULER_H))
        step = next(s for s in (0.1, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600) if s * self.pps >= 70)
        sub = step / 5
        k = int(self.t_of(self.HEADER) / sub)
        p.setFont(QFont(UI_FONT, 9))
        while self.x_of(k * sub) < W:
            t = round(k * sub, 3)
            xx = self.x_of(t)
            major = k % 5 == 0
            p.setPen(QColor(150, 155, 165) if major else QColor(80, 84, 94))
            p.drawLine(QPointF(xx, self.RULER_H - (12 if major else 5)), QPointF(xx, self.RULER_H))
            if major:
                p.drawText(QPointF(xx + 3, 12), fmt_time(t + 1e-6, step < 1))
            k += 1
        for a, b, st in self.render_state:     # smooth playback: green = ready to play smoothly
            col = {"ready": QColor(70, 190, 110), "busy": QColor(230, 180, 60), "fail": QColor(200, 70, 70)}.get(
                st, QColor(70, 74, 84))
            xa, xb = self.x_of(a), self.x_of(b)
            if xb > self.HEADER and xa < W:
                p.fillRect(QRectF(xa, self.RULER_H - 3, max(1.0, xb - xa - 1), 3), col)
        for m in self.project.markers:
            mx = self.x_of(m)
            flag = QPainterPath()
            flag.moveTo(mx - 6, 15); flag.lineTo(mx + 6, 15); flag.lineTo(mx + 6, 23); flag.lineTo(mx, 29)
            flag.lineTo(mx - 6, 23); flag.closeSubpath()
            p.fillPath(flag, QColor("#ffc400"))
        p.restore()

        # ---- track headers
        p.save()
        p.setClipRect(QRectF(0, self.RULER_H, self.HEADER, HB - self.RULER_H))
        p.fillRect(QRectF(0, self.RULER_H, self.HEADER, H), QColor(30, 32, 37))
        for r in rows:
            hr = QRectF(2, r["y"], self.HEADER - 6, r["h"])
            sel_track = self.sel is not None and self.sel[0] == r["ti"]
            p.fillRect(hr, QColor(40, 43, 50) if sel_track else QColor(35, 37, 43))
            accent = {"main": QColor(ACCENT), "video": QColor(150, 90, 190), "audio": QColor(60, 160, 110),
                      "music": QColor(60, 160, 110)}[r["kind"]]
            p.fillRect(QRectF(2, r["y"], 4, r["h"]), accent)
            if r["kind"] == "main":
                name, sub = "Video 1", "main track"
            elif r["kind"] == "music":
                name, sub = "Music", "background"
            else:
                tr = self.project.tracks[r["ti"]]
                name, sub = tr.name or ("Video" if tr.kind == "video" else "Audio"), ""
            p.setPen(QColor(225, 228, 235))
            p.setFont(QFont(UI_FONT, 10, QFont.Bold))
            p.drawText(QRectF(12, r["y"] + 3, self.HEADER - 18, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(p.font()).elidedText(name, Qt.ElideRight, self.HEADER - 20))
            if sub:
                p.setPen(QColor(120, 126, 138)); p.setFont(QFont(UI_FONT, 8))
                p.drawText(QRectF(12, r["y"] + 22, self.HEADER - 18, 16), Qt.AlignLeft | Qt.AlignVCenter, sub)
            for action, br, label, active in self.header_buttons(r):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(55, 59, 68) if active else QColor(90, 40, 40))
                p.drawRoundedRect(br, 4, 4)
                p.setPen(QColor(230, 232, 238))
                p.setFont(QFont("Segoe UI Emoji" if action == "mute" else UI_FONT, 9))
                p.drawText(br, Qt.AlignCenter, label)
        p.restore()

        # corner "add track" button
        ar = self.add_track_rect()
        p.setPen(Qt.NoPen); p.setBrush(QColor(ACCENT))
        p.drawRoundedRect(ar, 5, 5)
        p.setPen(Qt.white); p.setFont(QFont(UI_FONT, 9, QFont.Bold))
        p.drawText(ar, Qt.AlignCenter, "＋ Add track")
        p.setPen(QColor(18, 19, 22))
        p.drawLine(QPointF(self.HEADER - 1, 0), QPointF(self.HEADER - 1, H))

    # ---------- mouse
    def _hit_edge(self, pos):
        if not self.sel or self.clip_of(self.sel) is None:
            return None
        r = self.rect_of(self.sel)
        if r is None or not (r.top() + 18 <= pos.y() <= r.bottom()):
            return None
        if abs(pos.x() - r.left()) <= self.EDGE:
            return "left"
        if abs(pos.x() - r.right()) <= self.EDGE:
            return "right"
        return None

    def mousePressEvent(self, e):
        pos = e.position()
        if e.button() not in (Qt.LeftButton, Qt.RightButton):
            return
        if pos.y() < self.RULER_H:
            if pos.x() < self.HEADER:
                if self.add_track_rect().contains(pos):
                    self.addTrackRequested.emit()
                return
            mi = self.marker_at(pos.x())
            if mi >= 0:
                if e.button() == Qt.RightButton:
                    self._marker_menu(mi)
                else:
                    self.seekRequested.emit(self.project.markers[mi])
                return
            self._drag = {"mode": "scrub"}
            self.seekRequested.emit(self.t_of(pos.x()))
            return
        if pos.x() < self.HEADER:
            row = self.row_at(pos.y())
            if row and row["kind"] in ("video", "audio"):
                for action, br, _l, _a in self.header_buttons(row):
                    if br.contains(pos):
                        self.trackAction.emit(row["ti"], action)
                        return
            return
        vh = self.vol_hit(pos) if not e.modifiers() else None
        if vh is not None:
            g = self._vol_geom()
            c = g[2]
            if e.button() == Qt.RightButton:
                if vh[0] == "key":
                    self.aboutToEdit.emit()
                    keys = sorted(c.keyframes["volume"])
                    kt, kv = keys.pop(vh[1])
                    if keys:
                        c.keyframes["volume"] = keys
                    else:
                        c.keyframes.pop("volume", None)
                        c.volume = kv
                    self.edited.emit(); self.update()
                return
            self.aboutToEdit.emit()
            if vh[0] == "key":
                self._drag = {"mode": "vol", "i": vh[1]}
            elif E.has_kf(c, "volume"):
                self._drag = {"mode": "vol", "i": self._vol_add_point(pos)}
            else:
                self._drag = {"mode": "vol", "i": None}
            self.setCursor(Qt.SizeVerCursor)
            return
        if e.button() == Qt.LeftButton and self.tool != "blade" and not e.modifiers():
            hit = self.key_hit(pos)
            if hit is not None:
                ref, st, kt = hit
                self._select(ref)
                self.seekRequested.emit(st + kt)
                return
        if e.button() == Qt.LeftButton and self.tool == "blade":
            ref = self.item_at(pos)
            if ref is not None:
                self._select(ref)
                self.bladeRequested.emit(ref[0], ref[1], self.t_of(pos.x()))
            else:
                self._drag = {"mode": "scrub"}
                self.seekRequested.emit(self.t_of(pos.x()))
            return
        if e.button() == Qt.LeftButton:
            for i, r in self.cut_rects():
                if r.contains(pos):
                    self._drag = None
                    self.transitionRequested.emit(i, "")
                    return
            edge = self._hit_edge(pos)
            if edge:
                c = self.clip_of(self.sel)
                self.aboutToEdit.emit()
                self._drag = {"mode": "trim", "edge": edge, "x0": pos.x(), "in": c.in_point,
                              "out": c.out_point, "start": c.start, "dur": c.duration, "gap": c.gap_before,
                              "kf": copy.deepcopy(c.keyframes or {})}
                if self.sel[0] == -1 and self.sel[1] + 1 < len(self.project.clips):
                    self._drag["next_gap"] = self.project.clips[self.sel[1] + 1].gap_before
                return
        ref = self.item_at(pos)
        mods = e.modifiers()
        if e.button() == Qt.LeftButton and ref is not None and mods & (Qt.ControlModifier | Qt.ShiftModifier):
            cur = self.selection()
            if ref in cur:
                cur.remove(ref)
            else:
                cur.append(ref)
            self.multi = cur
            self.sel = cur[-1] if cur else None
            self.selectionChanged.emit()
            self.update()
            return
        if e.button() == Qt.RightButton and self.key_hit(pos) is not None:
            kref, _st, kt = self.key_hit(pos)
            self._select(kref)
            self.keyMenuRequested.emit(kref, kt)
            return
        if e.button() == Qt.RightButton:
            if ref is not None and ref not in self.selection():
                self._select(ref)
            self.update()
            self.contextRequested.emit(ref)
            return
        group = ref is not None and ref in self.selection() and len(self.selection()) > 1
        if group:
            self.multi = self.selection()
            self.sel = ref
            self.selectionChanged.emit()
        else:
            self._select(ref)
        if ref is None:
            self._drag = {"mode": "maybe_box", "p0": pos}
        elif e.button() == Qt.LeftButton:
            grab_px = pos.x() - self.rect_of(ref).left()
            self._drag = {"mode": "maybe_move", "x0": pos.x(), "y0": pos.y(), "ref": ref,
                          "grab_px": grab_px, "pos": pos, "click_t": self.t_of(pos.x()),
                          "group": self.selection() if group else None}
        self.update()

    def _marker_menu(self, mi):
        from PySide6.QtGui import QCursor
        menu = QMenu(self)
        menu.addAction("Go to marker", lambda: self.seekRequested.emit(self.project.markers[mi]))
        menu.addAction("Delete marker", lambda: self._remove_marker(mi))
        menu.addAction("Delete all markers", lambda: self._remove_marker(None))
        menu.exec(QCursor.pos())

    def _remove_marker(self, mi):
        self.aboutToEdit.emit()
        if mi is None:
            self.project.markers.clear()
        else:
            self.project.markers.pop(mi)
        self.markersChanged.emit()
        self.update()

    def leaveEvent(self, _e):
        if self._hover_x is not None:
            self._hover_x = None
            self.hoverTime.emit(-1.0)
            self.update()

    def mouseDoubleClickEvent(self, e):
        pos = e.position()
        if e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            return              # a quick second Ctrl/Shift-click already toggled on press
        if pos.x() < self.HEADER and pos.y() > self.RULER_H:
            row = self.row_at(pos.y())
            if row and row["kind"] in ("video", "audio"):
                if not any(br.contains(pos) for _a, br, _l, _x in self.header_buttons(row)):
                    self.trackAction.emit(row["ti"], "rename")
                return
        vh = self.vol_hit(pos)
        if vh is not None and vh[0] == "line":
            self.aboutToEdit.emit()
            g = self._vol_geom()
            c = g[2]
            if not E.has_kf(c, "volume"):
                c.keyframes = dict(c.keyframes or {})
                c.keyframes["volume"] = []
            self._drag = {"mode": "vol", "i": self._vol_add_point(pos)}
            self.edited.emit(); self.update()
            return
        self.mousePressEvent(e)

    def _move_target(self, pos, ref):
        """Where would the dragged clip land? Returns a dict or None (not allowed)."""
        c = self.clip_of(ref)
        row = self.row_at(pos.y())
        rows = self.rows()
        is_audio = c.kind == "audio"
        left_x = pos.x() - self._drag["grab_px"]
        t0 = max(0.0, (left_x - self.HEADER - 8 + self.offset) / self.pps)
        if row is None:
            below = rows[-1]["y"] + rows[-1]["h"]
            if pos.y() >= below - 2:
                t = self.snap_start(t0, c.duration, exclude=ref)
                return {"kind": "new", "time": t, "y": below + 4, "row": None}
            return None
        if row["kind"] == "main":
            if is_audio or c.kind == "text":
                return None
            if not self.magnet:      # free placement: leaves gaps on the main track
                t = self.snap_start(t0, c.duration, exclude=ref)
                return {"kind": "main_free", "time": t, "row": row}
            self._snap_x = None
            return {"kind": "main", "index": self.insert_index_at(pos.x()), "row": row}
        if row["kind"] == "music":
            return None
        tr = self.project.tracks[row["ti"]]
        if (tr.kind == "audio") != is_audio:
            return None
        t = self.snap_start(t0, c.duration, exclude=ref)
        return {"kind": "track", "ti": row["ti"], "time": t, "row": row}

    def mouseMoveEvent(self, e):
        pos = e.position()
        d = self._drag
        if d and d["mode"] == "vol":
            g = self._vol_geom()
            if g is None:
                return
            _ref, r, c, top, bot = g
            v = round(self._vol_v(top, bot, pos.y()), 3)
            if abs(v - 1.0) < 0.04:
                v = 1.0                    # snap to 100%
            if d["i"] is None:
                c.volume = v
            else:
                keys = sorted(c.keyframes["volume"])
                i = min(d["i"], len(keys) - 1)
                lo = keys[i - 1][0] + 0.02 if i > 0 else 0.0
                hi = keys[i + 1][0] - 0.02 if i < len(keys) - 1 else c.duration
                kt = max(lo, min(hi, (pos.x() - r.left()) / self.pps))
                keys[i] = [round(kt, 3), v]
                c.keyframes["volume"] = keys
            from PySide6.QtWidgets import QToolTip
            QToolTip.showText(e.globalPosition().toPoint(), f"Volume {int(round(v * 100))}%", self)
            self.edited.emit()
            self.update()
            return
        if not d:
            edge = self._hit_edge(pos)
            hov = next((i for i, r in self.cut_rects() if r.contains(pos)), None) if pos.x() > self.HEADER else None
            if hov != self._hover_cut:
                self._hover_cut = hov
                self.update()
            in_ruler = pos.y() < self.RULER_H and pos.x() > self.HEADER
            over_clip = self.item_at(pos) is not None
            self.setCursor(Qt.SizeHorCursor if (edge or in_ruler) else
                           Qt.PointingHandCursor if hov is not None else
                           Qt.OpenHandCursor if over_clip else Qt.ArrowCursor)
            if self.tool == "blade" and pos.x() > self.HEADER and pos.y() > self.RULER_H:
                self.setCursor(Qt.SplitHCursor if over_clip else Qt.ArrowCursor)
                self.setToolTip("Click a clip to cut it here" if over_clip else "")
            else:
                self.setToolTip("Click to choose a transition" if hov is not None else
                                "Drag to move (to another track too)" if over_clip else "")
                if over_clip and not edge and self.vol_hit(pos) is not None:
                    self.setCursor(Qt.SizeVerCursor)
                    self.setToolTip("Volume: drag up/down · double-click to add a point · "
                                    "right-click a point to remove it")
            hx = None
            if pos.x() > self.HEADER and pos.y() > self.RULER_H and (
                    self.hover_preview or (self.tool == "blade" and over_clip)):
                hx = pos.x()
            if hx != self._hover_x:
                self._hover_x = hx
                if self.hover_preview:
                    self.hoverTime.emit(self.t_of(hx) if hx is not None else -1.0)
                self.update()
            return
        if d["mode"] == "scrub":
            self.seekRequested.emit(self.t_of(pos.x()))
            return
        if d["mode"] == "maybe_box" and (abs(pos.x() - d["p0"].x()) > 6 or abs(pos.y() - d["p0"].y()) > 6):
            d["mode"] = "box"
        if d["mode"] == "box":
            d["rect"] = QRectF(d["p0"], pos).normalized()
            self.multi = [ref for ref, rect, _c in self.items() if rect.intersects(d["rect"])]
            self.sel = self.multi[-1] if self.multi else None
            self.selectionChanged.emit()
            self.update()
            return
        if d["mode"] == "maybe_move" and d.get("group") and abs(pos.x() - d["x0"]) > 6:
            d["mode"] = "group"
            d["refs"] = d["group"]
            self.setCursor(Qt.ClosedHandCursor)
        if d["mode"] == "group":
            c = self.clip_of(d["ref"])
            s0 = self.clip_start(d["ref"])
            raw = s0 + (pos.x() - d["x0"]) / self.pps
            snapped = self.snap_start(max(0.0, raw), c.duration, exclude=d["ref"])
            d["dt"] = snapped - s0
            self.update()
            return
        if d["mode"] == "maybe_move" and (abs(pos.x() - d["x0"]) > 6 or abs(pos.y() - d["y0"]) > 10):
            d["mode"] = "move"
            self.setCursor(Qt.ClosedHandCursor)
        if d["mode"] == "move":
            d["pos"] = pos
            d["target"] = self._move_target(pos, d["ref"])
            self.setCursor(Qt.ClosedHandCursor if d["target"] else Qt.ForbiddenCursor)
            # auto-scroll near the edges
            if pos.x() > self.view_w() - 20:
                self.offset += 15; self._clamp(); self._sync_bar()
            elif pos.x() < self.HEADER + 10:
                self.offset -= 15; self._clamp(); self._sync_bar()
            self.update()
        elif d["mode"] == "trim":
            c = self.clip_of(self.sel)
            tr = self.sel[0]
            ds = (pos.x() - d["x0"]) / self.pps * (1.0 if c.still else c.speed)
            if d["edge"] == "left":
                if c.still:
                    new_out = max(0.2, d["out"] - ds)
                    if tr >= 0:
                        c.start = max(0.0, d["start"] + (d["out"] - new_out))
                    c.out_point = new_out
                else:
                    new_in = min(max(0.0, d["in"] + ds), c.out_point - 0.1)
                    if tr >= 0:
                        new_in = max(new_in, d["in"] - d["start"] * c.speed)   # don't go before 0:00
                        c.start = d["start"] + (new_in - d["in"]) / c.speed
                    c.in_point = new_in
            else:
                limit = 3600 if c.still else c.src_duration
                c.out_point = max(c.in_point + 0.1, min(limit, d["out"] + ds))
            if d["edge"] == "left" and d["kf"]:
                # keyframes stay glued to the picture: shift by how much was trimmed off the front
                c.keyframes = copy.deepcopy(d["kf"])
                E.shift_keyframes(c, -(d["dur"] - c.duration))
            if tr == -1 and not self.magnet:
                delta = d["dur"] - c.duration          # >0: clip got shorter
                if d["edge"] == "left":
                    if d["gap"] + delta < 0:          # can't grow into the previous clip
                        delta = -d["gap"]
                    c.gap_before = max(0.0, d["gap"] + delta)
                elif "next_gap" in d:
                    self.project.clips[self.sel[1] + 1].gap_before = max(0.0, d["next_gap"] + delta)
            self.edited.emit()
            self.update()

    def mouseReleaseEvent(self, e):
        d = self._drag
        self._drag = None
        self._snap_x = None
        self.setCursor(Qt.ArrowCursor)
        if d and d["mode"] == "maybe_move":
            self.seekRequested.emit(d["click_t"])
        if d and d["mode"] == "maybe_box":
            self.seekRequested.emit(self.t_of(d["p0"].x()))
        if d and d["mode"] == "group" and abs(d.get("dt", 0.0)) > 1e-6:
            self.move_group(d["refs"], d["dt"])
        if d and d["mode"] == "move" and d.get("target"):
            self.move_clip_to(d["ref"], d["target"])
        self.update()

    def move_clip_to(self, ref, target):
        """Move a clip to: {"kind": "main", "index"} | {"kind": "track", "ti", "time"} | {"kind": "new", "time"}."""
        src_tr, src_i = ref
        proj = self.project
        if target["kind"] == "main_free":
            self.aboutToEdit.emit()
            if src_tr == -1:
                clip = proj.clips[src_i]
            else:
                clip = proj.tracks[src_tr].clips.pop(src_i)
                clip.transition = "none"
                proj.clips.append(clip)
            place_main_clip(proj, clip, target["time"])
            self.sel = (-1, proj.clips.index(clip))
            self.selectionChanged.emit()
            self.edited.emit()
            return
        if target["kind"] == "main" and src_tr == -1:
            dst = target["index"]
            if dst > src_i:
                dst -= 1
            if dst == src_i:
                return
            self.aboutToEdit.emit()
            clip = proj.clips.pop(src_i)
            proj.clips.insert(dst, clip)
            self.sel = (-1, dst)
        else:
            self.aboutToEdit.emit()
            clip = proj.clips[src_i] if src_tr == -1 else proj.tracks[src_tr].clips[src_i]
            if target["kind"] == "new":
                kind = "audio" if clip.kind == "audio" else "video"
                n = sum(1 for t in proj.tracks if t.kind == kind) + (2 if kind == "video" else 1)
                proj.tracks.append(E.Track(kind=kind, name=f"{kind.capitalize()} {n}"))
                target = {"kind": "track", "ti": len(proj.tracks) - 1, "time": target["time"]}
            # remove from source
            if src_tr == -1:
                if not self.magnet and src_i + 1 < len(proj.clips):
                    proj.clips[src_i + 1].gap_before += clip.gap_before + clip.duration
                proj.clips.pop(src_i)
            else:
                proj.tracks[src_tr].clips.pop(src_i)
            if target["kind"] == "main":
                idx = min(target["index"], len(proj.clips))
                clip.start = 0.0
                clip.gap_before = 0.0
                proj.clips.insert(idx, clip)
                self.sel = (-1, idx)
            else:
                clip.start = max(0.0, target["time"])
                if src_tr == -1:
                    clip.transition = "none"
                lst = proj.tracks[target["ti"]].clips
                lst.append(clip)
                lst.sort(key=lambda c: c.start)
                self.sel = (target["ti"], lst.index(clip))
        self.selectionChanged.emit()
        self.edited.emit()

    def wheelEvent(self, e):
        dy, dx = e.angleDelta().y(), e.angleDelta().x()
        if e.modifiers() & Qt.ControlModifier:
            if dy:
                self.zoom(1.15 if dy > 0 else 1 / 1.15, max(self.HEADER, e.position().x()))
        elif e.modifiers() & Qt.ShiftModifier or (e.position().x() < self.HEADER):
            self.voffset -= dy or dx
            self._clamp(); self._sync_bar(); self.update()
        else:
            self.offset -= dx if abs(dx) > abs(dy) else dy
            self._clamp()
            self._sync_bar()
            self.update()
        e.accept()

    # ---------- drag & drop of files / transitions
    def _file_target(self, pos, paths):
        row = self.row_at(pos.y())
        kinds = {E.kind_for(p) for p in paths}
        t = self.t_of(max(pos.x(), self.HEADER))
        if row is None:
            rows = self.rows()
            if pos.y() >= rows[-1]["y"] + rows[-1]["h"] - 2:
                return (-3, t)
            return None
        if row["kind"] == "main":
            return (-2, 0.0) if kinds == {"audio"} else (-1, float(self.insert_index_at(pos.x())))
        if row["kind"] == "music":
            return (-2, 0.0)
        tr = self.project.tracks[row["ti"]]
        if tr.kind == "audio" and "audio" not in kinds and "video" not in kinds:
            return None
        if tr.kind == "video" and kinds == {"audio"}:
            return None
        return (row["ti"], t)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasFormat(TRANSITION_MIME):
            e.setDropAction(Qt.CopyAction); e.accept()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(TRANSITION_MIME):
            self._drop_cut = self.cut_at(e.position().x())
            self.update()
            e.acceptProposedAction()
        elif e.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            self._drop = self._file_target(e.position(), paths)
            self.update()
            if self._drop is not None:
                e.setDropAction(Qt.CopyAction); e.accept()
            else:
                e.ignore()

    def dragLeaveEvent(self, _e):
        self._drop = None
        self._drop_cut = None
        self.update()

    def dropEvent(self, e):
        if e.mimeData().hasFormat(TRANSITION_MIME):
            cut = self.cut_at(e.position().x())
            self._drop_cut = None
            if cut >= 0:
                kind = bytes(e.mimeData().data(TRANSITION_MIME)).decode()
                self.transitionRequested.emit(cut, kind)
            e.acceptProposedAction()
            self.update()
            return
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        target = self._file_target(e.position(), paths)
        self._drop = None
        if target is not None:
            e.setDropAction(Qt.CopyAction); e.accept()
            self.filesDropped.emit(paths, target[0], float(target[1]))
        self.update()


# =========================================================================== preview
# original file -> its ready proxy (a light 540p copy the preview plays instead of heavy 4K / HEVC)
PROXIES: dict = {}
USE_PROXIES = True


def preview_source(path: str) -> str:
    """The file the preview should play for `path` (its proxy when ready). Export never uses this."""
    if USE_PROXIES:
        p = PROXIES.get(os.path.abspath(path))
        if p and os.path.isfile(p):
            return p
    return path


class _TransitionFx(QGraphicsEffect):
    """Pixelize or dissolve-mask one preview layer while a transition plays (no-op otherwise)."""

    def __init__(self):
        super().__init__()
        self.mode, self.k, self.mask = "", 1, None

    def set(self, mode="", k=1, mask=None):
        changed = (mode, k) != (self.mode, self.k) or mask is not self.mask
        self.mode, self.k, self.mask = mode, k, mask
        on = bool(mode) and not (mode == "pixel" and k <= 1)
        if self.isEnabled() != on:
            self.setEnabled(on)        # off = the layer draws directly, no extra cost
        elif changed and on:
            self.update()

    def draw(self, p):
        if not self.mode or (self.mode == "pixel" and self.k <= 1):
            self.drawSource(p)
            return
        pm = self.sourcePixmap(Qt.DeviceCoordinates)
        off = self.sourceBoundingRect(Qt.DeviceCoordinates).topLeft().toPoint()
        if pm.isNull():
            return
        if self.mode == "pixel":
            small = pm.scaled(max(1, pm.width() // self.k), max(1, pm.height() // self.k),
                              Qt.IgnoreAspectRatio, Qt.FastTransformation)
            pm = small.scaled(pm.size(), Qt.IgnoreAspectRatio, Qt.FastTransformation)
        elif self.mode == "mask" and self.mask is not None:
            pm = QPixmap(pm)
            q = QPainter(pm)
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            q.drawImage(pm.rect(), self.mask)
            q.end()
        p.save(); p.setWorldTransform(QTransform()); p.drawPixmap(off, pm); p.restore()


_DISSOLVE_NOISE = None


def dissolve_mask(p: float):
    """A random-dots mask that lets through about p of the pixels (like ffmpeg's dissolve)."""
    global _DISSOLVE_NOISE
    import numpy as np
    from PySide6.QtGui import QImage
    if _DISSOLVE_NOISE is None:
        _DISSOLVE_NOISE = np.random.default_rng(11).random((180, 320), dtype=np.float32)
    a = np.zeros((180, 320, 4), np.uint8)
    a[..., 3] = (_DISSOLVE_NOISE < p) * 255
    return QImage(a.data, 320, 180, 320 * 4, QImage.Format_RGBA8888).copy()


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


class Deck:
    """One layer of the preview: its own media player plus the items that draw one clip.
    Two decks let the preview blend the outgoing and incoming clip during a transition."""

    def __init__(self, preview: "Preview", z: float, overlay: bool = False):
        self.preview = preview
        self.overlay = overlay     # overlay decks have no black background and can be resized/moved
        # container clips its children to its path, which is how wipes/circles are drawn
        self.container = QGraphicsPathItem()
        self.container.setPen(Qt.NoPen)
        self.container.setFlag(QGraphicsItem.ItemClipsChildrenToShape, True)
        self.container.setZValue(z)
        self.fx = _TransitionFx()
        self.container.setGraphicsEffect(self.fx)
        # `motion` holds the picture and its bars; zoom / pan (Ken Burns) transforms it
        self.motion = QGraphicsRectItem(self.container)
        self.motion.setPen(Qt.NoPen); self.motion.setBrush(Qt.NoBrush)
        self.bg = QGraphicsRectItem(self.motion)
        self.bg.setBrush(QColor(0, 0, 0)); self.bg.setPen(Qt.NoPen)
        # blurred copy of the picture behind it (canvas "Blur" background)
        self.blur_bg = QGraphicsPixmapItem(self.motion)
        self.blur_bg.setTransformationMode(Qt.SmoothTransformation)
        from PySide6.QtWidgets import QGraphicsBlurEffect
        eff = QGraphicsBlurEffect(); eff.setBlurRadius(28); eff.setBlurHints(QGraphicsBlurEffect.PerformanceHint)
        self.blur_bg.setGraphicsEffect(eff)
        self.blur_bg.setOpacity(0.85)
        self.blur_bg.setVisible(False)
        self._blur_key = None
        # the picture lives in `inner`, which clips + rescales it to show a crop
        self.inner = QGraphicsPathItem(self.motion)
        self.inner.setPen(Qt.NoPen)
        self.inner.setFlag(QGraphicsItem.ItemClipsChildrenToShape, True)
        self.video = QGraphicsVideoItem(self.inner)
        self.video.setAspectRatioMode(Qt.KeepAspectRatio)
        self.video.nativeSizeChanged.connect(lambda _s: self._recrop())
        self.image = QGraphicsPixmapItem(self.inner)
        self.image.setTransformationMode(Qt.SmoothTransformation)
        # graded frame from ffmpeg (look / LUT / colour / green screen), shown while paused
        self.still = QGraphicsPixmapItem(self.inner)
        self.still.setTransformationMode(Qt.SmoothTransformation)
        self.still.setVisible(False)
        self.still_key = None
        self._lut = None           # live colour grading while playing (see set_live_grade)
        self._live = False
        self._live_busy = False
        self.video.videoSink().videoFrameChanged.connect(self._on_frame)
        self.text_bg = QGraphicsRectItem(self.container)
        self.text_bg.setPen(Qt.NoPen); self.text_bg.setBrush(QColor(0, 0, 0, 115))
        self.text = QGraphicsTextItem(self.container)
        # text clips: box, shadow, outline and fill drawn from a text path
        self.tgroup = QGraphicsRectItem(self.container)
        self.tgroup.setPen(Qt.NoPen); self.tgroup.setBrush(Qt.NoBrush)
        self.tbox = QGraphicsRectItem(self.tgroup); self.tbox.setPen(Qt.NoPen)
        self.tbox.setBrush(QColor(0, 0, 0, 128))
        self.tshadow = QGraphicsPathItem(self.tgroup); self.tshadow.setPen(Qt.NoPen)
        self.tshadow.setBrush(QColor(0, 0, 0, 140))
        self.toutline = QGraphicsPathItem(self.tgroup); self.toutline.setBrush(Qt.NoBrush)
        self.tfill = QGraphicsPathItem(self.tgroup); self.tfill.setPen(Qt.NoPen)
        self.tgroup.setVisible(False)
        self.player = QMediaPlayer(preview)
        self.audio = QAudioOutput(preview)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.clip_index = -1       # which timeline clip this deck currently shows
        self.clip_sig = None       # snapshot of clip settings, to notice edits
        self.pending_pos = None    # position to apply once the media finishes loading
        self.want_play = False
        self._img_path = None
        self._src_pm = QPixmap()
        self._clip = None
        self.player.mediaStatusChanged.connect(self._status)

    # ---- media
    def _status(self, st):
        if st in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia) and self.pending_pos is not None:
            self.player.setPosition(self.pending_pos)
            self.pending_pos = None
            # play() or pause() is needed to leave StoppedState, otherwise no frame is drawn
            self.player.play() if self.want_play else self.player.pause()

    def is_ready(self):
        return self.player.mediaStatus() in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia,
                                             QMediaPlayer.BufferingMedia, QMediaPlayer.EndOfMedia)

    def set_rate(self, rate: float):
        """Speed ramps: follow the clip's current speed while it plays."""
        rate = round(max(0.1, min(16.0, rate)), 2)
        if abs(self.player.playbackRate() - rate) > 0.005:
            self.player.setPlaybackRate(rate)

    def set_position(self, ms: int, play: bool, tolerance_ms: int = 0):
        self.want_play = play
        if not self.is_ready():
            self.pending_pos = ms
            return
        playing = self.player.playbackState() == QMediaPlayer.PlayingState
        if not play:
            if abs(self.player.position() - ms) > tolerance_ms or self.pending_pos is not None:
                self.player.setPosition(ms)
            if self.player.playbackState() != QMediaPlayer.PausedState:
                self.player.pause()
        else:
            if not playing:
                self.player.setPosition(ms)
                self.player.play()
            elif abs(self.player.position() - ms) > tolerance_ms:
                self.player.setPosition(ms)   # resync drift

    def release(self):
        self.container.setVisible(False)
        self.want_play = False
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        self.audio.setVolume(0)

    def load(self, index: int, clip: E.Clip):
        sig = repr(sorted(clip.__dict__.items()))
        if index == self.clip_index and sig == self.clip_sig:
            return
        self.clip_index, self.clip_sig = index, sig
        if not clip.still:
            url = QUrl.fromLocalFile(preview_source(clip.path))
            if self.player.source() != url:
                self.pending_pos = int(clip.in_point * 1000)
                self.player.setSource(url)
            self.player.setPlaybackRate(clip.speed)
        else:
            self.player.pause()
        self.layout(clip)

    # ---- drawing
    def layout(self, clip: E.Clip):
        W, H = self.preview.W, self.preview.H
        self.set_live_grade(None)
        self.set_still(None)
        self.video.setOpacity(1.0)
        self.bg.setRect(0, 0, W, H)
        self.bg.setVisible(not self.overlay and clip.kind != "text")
        self.tgroup.setVisible(clip.kind == "text")
        if clip.kind != "text":
            self.blur_bg.setVisible(False) if self.overlay else None
        if clip.kind in ("audio", "text"):
            self.blur_bg.setVisible(False)
            self.inner.setPath(QPainterPath()); self.inner.setTransform(QTransform())
            self._clip = clip
            self.video.setVisible(False); self.image.setVisible(False)
            self.text.setVisible(False); self.text_bg.setVisible(False)
            return
        if clip.kind == "image":
            self.video.setVisible(False)
            ip = E.media_path(clip)
            if self._img_path != ip:
                self._src_pm = QPixmap(ip)
                self._img_path = ip
            pm = self._src_pm
            rot = clip.rotation % 360
            boxw, boxh = (H, W) if rot in (90, 270) else (W, H)
            if not pm.isNull():
                pm = pm.scaled(int(boxw), int(boxh), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.image.setPixmap(pm)
            self._place(self.image, pm.width(), pm.height(), clip, False)
            self.image.setVisible(True)
        else:
            self.image.setVisible(False)
            self._place(self.video, 0, 0, clip, True)
            self.video.setVisible(True)
        self._clip = clip
        self._apply_crop(clip)
        self._layout_text(clip)

    def text_frame(self, c: E.Clip, local: float):
        """Draw a text clip at `local` seconds into it, matching the export's animation."""
        from PySide6.QtGui import QFontMetricsF
        W, H = self.preview.W, self.preview.H
        dur = max(0.01, c.duration)
        A = min(0.5, dur / 3)
        alpha, size, dy = 1.0, float(c.text_size) * E.kf_value(c, "scale", local, 1.0), 0.0
        text = c.text if c.text.strip() else " "
        anim = c.text_anim
        if anim in ("fade", "slide", "pop", "type") and A > 0:
            alpha = local / A if local < A else ((dur - local) / A if local > dur - A else 1.0)
        if anim == "slide" and A > 0:
            dy = H * 0.06 * max(0.0, 1 - local / A)
        if anim == "pop" and A > 0:
            size *= 0.6 + 0.4 * min(1.0, max(0.0, local / A))
        if anim == "type":
            A2 = min(1.2, dur / 2)
            n = len(text)
            text = text[:max(1, min(n, int(max(0.0, local) / A2 * n) + 1))] if A2 > 0 else text
            alpha = 1.0
        font = QFont(c.font); font.setBold(c.bold); font.setPixelSize(max(4, int(size)))
        fm = QFontMetricsF(font)
        lines = text.split("\n")
        lh = fm.height()
        maxw = max(fm.horizontalAdvance(ln) for ln in lines)
        total = lh * len(lines)
        cx, cy = W * E.kf_value(c, "x", local, c.pip_x), H * E.kf_value(c, "y", local, c.pip_y) + dy
        path = QPainterPath()
        for i, ln in enumerate(lines):
            path.addText(cx - maxw / 2, cy - total / 2 + i * lh + fm.ascent(), font, ln)
        self.tfill.setPath(path); self.tfill.setBrush(QColor(c.text_color))
        self.toutline.setPath(path)
        self.toutline.setPen(QPen(QColor(0, 0, 0, 217), max(0, c.outline) * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        self.toutline.setVisible(c.outline > 0)
        self.tshadow.setPath(path.translated(4, 4)); self.tshadow.setVisible(c.shadow)
        self.tbox.setRect(cx - maxw / 2 - 18, cy - total / 2 - 18, maxw + 36, total + 36)
        self.tbox.setVisible(c.text_box)
        if E.has_kf(c, "opacity"):
            alpha *= E.kf_value(c, "opacity", local, c.opacity)
        self.tgroup.setOpacity(max(0.0, min(1.0, alpha)))
        self.tgroup.setVisible(True)

    def set_live_grade(self, lut):
        """Grade every video frame with a colour lookup table as it plays (None = off)."""
        if lut is None:
            if self._live:
                self._live = False
                self._lut = None
                self.video.setOpacity(1.0)
                if self.still_key is None:
                    self.still.setVisible(False)
            return
        self._lut = lut
        if not self._live:
            self._live = True
            self.video.setOpacity(0.0)     # keep it running (it feeds the frames), but draw ours instead

    def _on_frame(self, frame):
        if not self._live or self._lut is None or self._live_busy or self._clip is None:
            return
        self._live_busy = True
        try:
            import numpy as np
            from PySide6.QtGui import QImage
            img = frame.toImage()                # already upright (phone rotation applied)
            if img.isNull():
                return
            W, H = self.preview.W, self.preview.H
            vw = max(64, min(1280, int(self.preview.viewport().width() * 1.0)))
            if img.width() > vw:
                img = img.scaledToWidth(vw, Qt.FastTransformation)
            img = img.convertToFormat(QImage.Format_RGBA8888)
            w, h, bpl = img.width(), img.height(), img.bytesPerLine()
            arr = np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl // 4, 4)[:, :w]
            out = np.ascontiguousarray(E.apply_lut(arr, self._lut) if self._lut is not True else arr)
            c = self._clip
            if E.has_cutout(c) and c.kind == "video":
                m = self._live_matte(c, frame, w, h)
                if m is not None:
                    fill = c.bg_color or ("#000000" if self in self.preview.decks else "")
                    blurred = None
                    if fill == "blur":
                        sm = QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888)
                        bq = sm.scaled(max(2, w // 24), max(2, h // 24), Qt.IgnoreAspectRatio, Qt.SmoothTransformation) \
                               .scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation) \
                               .convertToFormat(QImage.Format_RGBA8888)
                        blurred = np.frombuffer(bq.constBits(), np.uint8,
                                                count=bq.bytesPerLine() * h).reshape(h, bq.bytesPerLine() // 4, 4)[:, :w]
                    out = np.ascontiguousarray(cutout_rgba(out, m, fill, blurred))
            qi = QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888).copy()
            rot = c.rotation % 360
            if rot or c.flip_h:
                tf = QTransform().rotate(rot)
                if c.flip_h:
                    tf = tf * QTransform().scale(-1, 1)
                qi = qi.transformed(tf)
            if E.has_mask(c):
                qi = paint_mask(qi, c, getattr(self, "mask_local", 0.0))
            pm = QPixmap.fromImage(qi)
            sc = min(W / pm.width(), H / pm.height())
            self.still.setPixmap(pm)
            self.still.setScale(sc)
            self.still.setPos((W - pm.width() * sc) / 2, (H - pm.height() * sc) / 2)
            self.still.setVisible(True)
            self.still_key = None
        except Exception as ex:
            log(f"live grade failed: {ex}")
            self.set_live_grade(None)
        finally:
            self._live_busy = False

    def _live_matte(self, c, frame, w, h):
        """The background-removal matte for this video frame, scaled to (w, h)."""
        import numpy as np
        from PySide6.QtGui import QImage
        if getattr(self, "_matte_key", None) != c.matte:
            self._matte_key = c.matte
            self._matte_pv = X.preview_matte(c.matte)
        pv = self._matte_pv
        if pv is None:
            return None
        arr, fps, start = pv
        st = frame.startTime()
        src = st / 1e6 if st is not None and st >= 0 else self.player.position() / 1000.0
        i = max(0, min(len(arr) - 1, int(round((src - start) * fps))))
        m = np.ascontiguousarray(arr[i])
        mq = QImage(m.data, m.shape[1], m.shape[0], m.shape[1], QImage.Format_Grayscale8) \
            .scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        bpl = mq.bytesPerLine()
        return np.frombuffer(mq.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)[:, :w].copy()

    def set_still(self, pm: QPixmap | None, key=None):
        """Show a graded frame in place of the live picture (None = back to live video)."""
        if pm is None or pm.isNull():
            if self.still.isVisible() and not self._live:
                self.still.setVisible(False)
                self.video.setOpacity(1.0)
                c = self._clip
                if c is not None:
                    self.video.setVisible(c.kind == "video")
                    self.image.setVisible(c.kind == "image")
            self.still_key = None
            return
        W, H = self.preview.W, self.preview.H
        sc = min(W / pm.width(), H / pm.height())
        self.still.setPixmap(pm)
        self.still.setScale(sc)
        self.still.setPos((W - pm.width() * sc) / 2, (H - pm.height() * sc) / 2)
        self.still.setVisible(True)
        if self.video.isVisible():
            self.video.setOpacity(0.0)
        self.image.setVisible(False)
        self.still_key = key

    def apply_motion(self, clip: E.Clip, local: float):
        """Zoom & pan of a main-track clip (static or keyframed), same maths as the export."""
        W, H = self.preview.W, self.preview.H
        if self.overlay or clip.kind not in ("video", "image"):
            self.motion.setTransform(QTransform())
            return
        tr = QTransform()
        if clip.reframe:
            S = picture_aspect(clip)
            if S > W / H:
                pw, ph = W, W / S
            else:
                pw, ph = H * S, H
            x0, y0, fw, fh = E.reframe_window(clip, S, W / H, local)
            zr = W / max(1e-6, fw * pw)
            tr = QTransform().scale(zr, zr).translate(-((W - pw) / 2 + x0 * pw), -((H - ph) / 2 + y0 * ph))
        z = max(1.0, E.kf_value(clip, "scale", local, clip.zoom))
        if z <= 1.0005:
            self.motion.setTransform(tr)
            return
        px = min(1.0, max(0.0, E.kf_value(clip, "x", local, clip.pan_x)))
        py = min(1.0, max(0.0, E.kf_value(clip, "y", local, clip.pan_y)))
        ox, oy = (W - W / z) * px, (H - H / z) * py
        self.motion.setTransform(tr * QTransform().scale(z, z).translate(-ox, -oy))

    def update_blur(self, clip: E.Clip, src_t: float, enabled: bool):
        """Fill the letterbox bars with a blurred, zoomed copy of the picture."""
        if not enabled or self.overlay or clip.kind not in ("video", "image"):
            self.blur_bg.setVisible(False)
            return
        W, H = self.preview.W, self.preview.H
        if clip.kind == "image":
            key, pm = (clip.path, -1), self._src_pm
        else:
            frames = STRIPS.frames.get(clip.path) or []
            if frames:
                j = min(range(len(frames)), key=lambda k: abs(frames[k][0] - src_t))
                key, pm = (clip.path, j), frames[j][1]
            else:
                key, pm = (clip.path, -2), THUMBS.pix.get(clip.path)
        key = key + (clip.rotation, clip.flip_h, W, H)
        if pm is None or pm.isNull():
            self.blur_bg.setVisible(False)
            return
        if key != self._blur_key:
            self._blur_key = key
            tf = QTransform().rotate(clip.rotation % 360)
            if clip.flip_h:
                tf = tf * QTransform().scale(-1, 1)
            src = pm.transformed(tf)
            sc = max(W / src.width(), H / src.height()) * 1.05
            small = src.scaled(max(2, int(src.width() * sc / 6)), max(2, int(src.height() * sc / 6)),
                               Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            self.blur_bg.setPixmap(small)
            self.blur_bg.setScale(6)
            self.blur_bg.setPos((W - small.width() * 6) / 2, (H - small.height() * 6) / 2)
        self.blur_bg.setVisible(True)

    def _recrop(self):
        if self._clip is not None and self._clip.kind == "video":
            self._apply_crop(self._clip)

    def _apply_crop(self, clip: E.Clip):
        """Show only the crop region of the picture, scaled up to fit the canvas (like the export)."""
        W, H = self.preview.W, self.preview.H
        full = QPainterPath(); full.addRect(0, 0, W, H)
        if not clip.cropped:
            self.inner.setPath(full)
            self.inner.setTransform(QTransform())
            return
        rot = clip.rotation % 360
        if clip.kind == "image":
            pm = self.image.pixmap()
            sw, sh = pm.width(), pm.height()
            if rot in (90, 270):
                sw, sh = sh, sw
        else:
            ns = self.video.nativeSize()
            # the probed size already accounts for phone rotation flags; the player's native size doesn't
            sw, sh = (clip.src_w, clip.src_h) if clip.src_w and clip.src_h else (
                (ns.width(), ns.height()) if ns.isValid() and ns.width() > 0 else (W, H))
            if not sw or not sh:
                sw, sh = W, H
            if rot in (90, 270):
                sw, sh = sh, sw
            sc = min(W / sw, H / sh)
            sw, sh = sw * sc, sh * sc
        if sw <= 0 or sh <= 0:
            self.inner.setPath(full); self.inner.setTransform(QTransform())
            return
        R = QRectF((W - sw) / 2, (H - sh) / 2, sw, sh)
        l, r_, t_, b = (max(0.0, min(0.95, x)) for x in (clip.crop_l, clip.crop_r, clip.crop_t, clip.crop_b))
        cr = QRectF(R.left() + l * R.width(), R.top() + t_ * R.height(),
                    max(1.0, R.width() * (1 - l - r_)), max(1.0, R.height() * (1 - t_ - b)))
        path = QPainterPath(); path.addRect(cr)
        self.inner.setPath(path)
        s = min(W / cr.width(), H / cr.height())
        self.inner.setTransform(QTransform().translate(W / 2, H / 2).scale(s, s)
                                .translate(-cr.center().x(), -cr.center().y()))

    def _place(self, item, w, h, clip: E.Clip, is_video: bool):
        """Fit content of size (w,h) into the canvas honoring rotation & mirror."""
        W, H = self.preview.W, self.preview.H
        rot = clip.rotation % 360
        boxw, boxh = (H, W) if rot in (90, 270) else (W, H)
        item.setRotation(0)
        item.setTransform(QTransform())
        if is_video:
            item.setSize(QSizeF(boxw, boxh))
            cw, ch = boxw, boxh
        else:
            cw, ch = w, h
        item.setTransformOriginPoint(cw / 2, ch / 2)
        item.setPos((W - cw) / 2, (H - ch) / 2)
        item.setRotation(rot)
        if clip.flip_h:
            item.setTransform(QTransform().translate(cw / 2, 0).scale(-1, 1).translate(-cw / 2, 0))

    def _layout_text(self, clip):
        W, H = self.preview.W, self.preview.H
        t = clip.text.strip()
        self.text.setVisible(bool(t))
        self.text_bg.setVisible(bool(t) and clip.text_box)
        if not t:
            return
        f = QFont("Arial"); f.setBold(True); f.setPixelSize(max(6, int(clip.text_size)))
        self.text.setFont(f)
        self.text.setDefaultTextColor(QColor(clip.text_color))
        self.text.setPlainText(clip.text)
        self.text.document().setDocumentMargin(0)
        br = self.text.boundingRect()
        x = (W - br.width()) / 2
        y = {"top": H * 0.07, "center": (H - br.height()) / 2}.get(clip.text_pos, H - br.height() - H * 0.07)
        self.text.setPos(x, y)
        self.text_bg.setRect(x - 14, y - 14, br.width() + 28, br.height() + 28)

    def apply_pip(self, clip: E.Clip, local: float = 0.0):
        """Position/size/opacity of an overlay clip (picture-in-picture), keyframes included."""
        W, H = self.preview.W, self.preview.H
        self.reset_effect()
        if clip.kind == "text":           # text positions itself (opacity keyframes in text_frame)
            self.container.setOpacity(1.0 if E.has_kf(clip, "opacity") else max(0.0, min(1.0, clip.opacity)))
            return
        c = self.container
        c.setScale(max(0.02, E.kf_value(clip, "scale", local, clip.pip_scale)))
        c.setPos((E.kf_value(clip, "x", local, clip.pip_x) - 0.5) * W,
                 (E.kf_value(clip, "y", local, clip.pip_y) - 0.5) * H)
        c.setOpacity(max(0.0, min(1.0, E.kf_value(clip, "opacity", local, clip.opacity))))

    def reset_effect(self):
        W, H = self.preview.W, self.preview.H
        c = self.container
        path = QPainterPath(); path.addRect(0, 0, W, H)
        c.setPath(path)
        c.setPos(0, 0)
        c.setOpacity(1.0)
        c.setTransformOriginPoint(W / 2, H / 2)
        c.setScale(1.0)
        c.setVisible(True)
        self.fx.set()


class Preview(QGraphicsView):
    def __init__(self):
        super().__init__()
        self.scene_ = QGraphicsScene(self)
        self.setScene(self.scene_)
        self.setBackgroundBrush(QColor(12, 12, 14))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.W, self.H = 1920, 1080
        self.canvas = QGraphicsRectItem()
        self.canvas.setBrush(QColor(0, 0, 0)); self.canvas.setPen(Qt.NoPen)
        self.scene_.addItem(self.canvas)
        self.decks = [Deck(self, 1), Deck(self, 2)]
        for d in self.decks:
            self.scene_.addItem(d.container)
            d.container.setVisible(False)
        self.flash = QGraphicsRectItem()          # used by fade-to-black / fade-to-white
        self.flash.setPen(Qt.NoPen); self.flash.setZValue(5); self.flash.setVisible(False)
        self.extra: dict = {}                     # (track, clip) -> Deck for clips on extra tracks
        self.spare: list = []
        self.scene_.addItem(self.flash)
        self.placeholder = QGraphicsTextItem("No clip")
        self.placeholder.setDefaultTextColor(QColor(110, 110, 120))
        self.scene_.addItem(self.placeholder)
        # outline + corner handles of the selected overlay / text (drag to move, corners or wheel to resize)
        self.host = None
        pen = QPen(QColor(ACCENT), 2); pen.setCosmetic(True)
        self.sel_box = QGraphicsRectItem(); self.sel_box.setPen(pen); self.sel_box.setBrush(Qt.NoBrush)
        self.sel_box.setZValue(1000); self.sel_box.setVisible(False)
        self.scene_.addItem(self.sel_box)
        self.handles = []
        for _ in range(4):
            h = QGraphicsRectItem(); h.setPen(pen); h.setBrush(QColor("white")); h.setZValue(1001); h.setVisible(False)
            self.scene_.addItem(h); self.handles.append(h)
        gpen = QPen(QColor(255, 80, 200), 1, Qt.DashLine); gpen.setCosmetic(True)
        self.guides = [QGraphicsRectItem() for _ in range(2)]   # centre lines shown while snapping
        for g in self.guides:
            g.setPen(gpen); g.setZValue(999); g.setVisible(False); self.scene_.addItem(g)
        self.setMouseTracking(True)
        self.setAcceptDrops(False)              # files dropped on the preview go to the window
        self.viewport().setAcceptDrops(False)
        self.set_canvas(1920, 1080)

    def px(self) -> float:
        """Scene units per screen pixel."""
        s = self.transform().m11()
        return 1.0 / s if s > 0 else 1.0

    def show_selection(self, rect):
        """Outline `rect` (scene coordinates) with corner handles; None hides it."""
        on = rect is not None and rect.width() > 0
        self.sel_box.setVisible(on)
        for h in self.handles:
            h.setVisible(on)
        if not on:
            return
        self.sel_box.setRect(rect)
        r = 5 * self.px()
        for h, p in zip(self.handles, (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight())):
            h.setRect(p.x() - r, p.y() - r, 2 * r, 2 * r)

    def show_guides(self, vx: bool, hy: bool):
        W, H = self.W, self.H
        self.guides[0].setRect(W / 2, 0, 0, H); self.guides[0].setVisible(vx)
        self.guides[1].setRect(0, H / 2, W, 0); self.guides[1].setVisible(hy)

    def mousePressEvent(self, e):
        if self.host is None or not self.host.preview_press(self.mapToScene(e.position().toPoint()), e):
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.host is None or not self.host.preview_move(self.mapToScene(e.position().toPoint()), e):
            super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.host is None or not self.host.preview_release(self.mapToScene(e.position().toPoint()), e):
            super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.host is None or not self.host.preview_double(self.mapToScene(e.position().toPoint()), e):
            super().mouseDoubleClickEvent(e)

    def wheelEvent(self, e):
        if self.host is None or not self.host.preview_wheel(self.mapToScene(e.position().toPoint()), e):
            super().wheelEvent(e)

    def set_canvas(self, w, h):
        self.W, self.H = w, h
        self.canvas.setRect(0, 0, w, h)
        self.flash.setRect(0, 0, w, h)
        self.scene_.setSceneRect(0, 0, w, h)
        f = QFont("Segoe UI"); f.setPixelSize(int(h * 0.05))
        self.placeholder.setFont(f)
        br = self.placeholder.boundingRect()
        self.placeholder.setPos((w - br.width()) / 2, (h - br.height()) / 2)
        for d in self.decks + list(self.extra.values()) + self.spare:
            d.clip_sig = None          # force re-layout at the new size
        self.refit()

    def refit(self):
        self.fitInView(self.scene_.sceneRect(), Qt.KeepAspectRatio)

    def overlay_deck(self, key):
        if key in self.extra:
            return self.extra[key]
        d = self.spare.pop() if self.spare else None
        if d is None:
            if len(self.extra) >= 8:     # keep the number of players bounded
                return None
            d = Deck(self, 10, overlay=True)
            self.scene_.addItem(d.container)
        d.clip_index, d.clip_sig = -1, None
        self.extra[key] = d
        return d

    def free_overlay(self, key):
        d = self.extra.pop(key, None)
        if d is not None:
            d.release()
            self.spare.append(d)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.refit()

    def apply_transition(self, kind: str, p: float, out_deck: Deck, in_deck: Deck):
        """Draw transition `kind` at progress p (0..1) between two decks, mirroring ffmpeg's xfade."""
        W, H = self.W, self.H
        p = max(0.0, min(1.0, p))
        out_deck.reset_effect(); in_deck.reset_effect()
        out_deck.container.setZValue(1); in_deck.container.setZValue(2)
        self.flash.setVisible(False)
        c = in_deck.container
        if kind in ("wipeleft", "wiperight", "wipeup", "wipedown"):
            r = {"wipeleft": QRectF(W * (1 - p), 0, W * p, H), "wiperight": QRectF(0, 0, W * p, H),
                 "wipeup": QRectF(0, H * (1 - p), W, H * p), "wipedown": QRectF(0, 0, W, H * p)}[kind]
            path = QPainterPath(); path.addRect(r); c.setPath(path)
        elif kind in ("slideleft", "slideright", "slideup", "slidedown"):
            dx, dy = {"slideleft": (-W, 0), "slideright": (W, 0), "slideup": (0, -H), "slidedown": (0, H)}[kind]
            out_deck.container.setPos(dx * p, dy * p)
            c.setPos(-dx * (1 - p), -dy * (1 - p))
        elif kind in ("circleopen", "circleclose"):
            R = (W ** 2 + H ** 2) ** 0.5 / 2
            if kind == "circleopen":
                path = QPainterPath(); path.addEllipse(QPointF(W / 2, H / 2), R * p, R * p)
            else:
                full = QPainterPath(); full.addRect(0, 0, W, H)
                hole = QPainterPath(); hole.addEllipse(QPointF(W / 2, H / 2), R * (1 - p), R * (1 - p))
                path = full.subtracted(hole)
            c.setPath(path)
        elif kind in ("fadeblack", "fadewhite"):
            self.flash.setBrush(QColor(0, 0, 0) if kind == "fadeblack" else QColor(255, 255, 255))
            self.flash.setOpacity(p * 2 if p < 0.5 else (1 - p) * 2)
            self.flash.setVisible(True)
            c.setVisible(p >= 0.5)
        elif kind == "zoomin":
            out_deck.container.setScale(1 + p)
            c.setOpacity(p)
        elif kind == "radial":          # a clock hand sweeping from 12 o'clock
            R = W + H
            path = QPainterPath(); ctr = QPointF(W / 2, H / 2)
            path.moveTo(ctr); path.arcTo(QRectF(ctr.x() - R, ctr.y() - R, 2 * R, 2 * R), 90, -360 * p)
            path.closeSubpath(); c.setPath(path)
        elif kind == "pixelize":        # blocks grow, swap at the middle, then shrink
            k = 1 + int(round(48 * (1 - abs(2 * p - 1))))
            out_deck.fx.set("pixel", k); in_deck.fx.set("pixel", k)
            c.setOpacity(min(1.0, max(0.0, (p - 0.35) / 0.3)))
        elif kind == "dissolve":
            in_deck.fx.set("mask", mask=dissolve_mask(p))
        else:  # fade
            c.setOpacity(p)


PROPS_STYLE = """
QTabBar::tab { padding:8px 10px; min-width:0; color:#a9afbd; font-weight:600; background:transparent;
               border:none; border-bottom:2px solid transparent; }
QTabBar::tab:selected { color:{ACCENT}; border-bottom:2px solid {ACCENT}; }
QTabBar::tab:hover { color:#ffffff; }
QFormLayout QLabel, QLabel { color:#c9ceda; }
QDoubleSpinBox, QSpinBox, QComboBox, QLineEdit { min-height:28px; background:#24272e; border:1px solid #353943;
               border-radius:6px; padding:0 6px; color:#eef0f4; }
QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus, QLineEdit:focus { border-color:{ACCENT}; }
QPlainTextEdit { background:#24272e; border:1px solid #353943; border-radius:6px; color:#eef0f4; }
QSlider::groove:horizontal { height:4px; background:#3a3e48; border-radius:2px; }
QSlider::sub-page:horizontal { background:#cfd5e1; border-radius:2px; }
QSlider::handle:horizontal { width:14px; height:14px; margin:-6px 0; border-radius:7px; background:#ffffff; }
QSlider::handle:horizontal:hover { background:{ACCENT}; }
QPushButton { min-height:28px; background:#2c2f38; border:1px solid #383c47; border-radius:6px; padding:0 12px; color:#eef0f4; }
QPushButton:hover { background:#363a45; }
QCheckBox { color:#dfe3ea; spacing:8px; }
""".replace("{ACCENT}", ACCENT)


# =========================================================================== properties
class Section(QFrame):
    """A settings section: header (optional on/off tick, title, ↺ reset, ◇ keyframe) above a form."""

    def __init__(self, title=""):
        super().__init__()
        self.setObjectName("section")
        self.setStyleSheet("QFrame#section { border:none; border-bottom:1px solid #2c2f38; }")
        v = QVBoxLayout(self); v.setContentsMargins(2, 6, 2, 12); v.setSpacing(8)
        hw = QWidget(); h = QHBoxLayout(hw); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(4)
        self._h = h
        self.lbl = QLabel(); self.lbl.setStyleSheet("font-weight:700; font-size:14px; color:#eef0f4;")
        h.addWidget(self.lbl); h.addStretch(1)

        def hbtn(text, tip):
            b = QToolButton(); b.setText(text); b.setToolTip(tip); b.setAutoRaise(True); b.setFixedSize(26, 26)
            b.setStyleSheet("QToolButton { color:#8d93a1; font-size:15px; border-radius:5px; }"
                            "QToolButton:hover { background:#2c2f38; color:white; }"
                            "QToolButton:checked { color:#ffc24a; }")
            b.setVisible(False)
            h.addWidget(b)
            return b
        self.reset_b = hbtn("", "Reset this section to its defaults")
        self.reset_b.setIcon(make_icon("reset", "#8d93a1")); self.reset_b.setIconSize(QSize(15, 15))
        self.key_b = hbtn("◇", "Keyframe everything in this section at the playhead")
        self.key_b.setCheckable(True)
        v.addWidget(hw)
        self.body = QWidget()
        self.form = QFormLayout(self.body)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setHorizontalSpacing(12); self.form.setVerticalSpacing(8)
        self.form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        v.addWidget(self.body)
        self.check = None
        self.fields, self.kf_props, self.kf_widgets = (), (), ()
        self.setTitle(title)

    def setTitle(self, t):
        self._title = t.replace("&&", "&")
        self.lbl.setText(self._title)
        if self.check is not None:
            self.check.setText(self._title)

    def title(self):
        return self._title

    def set_check(self, cb):
        """Put an on/off tick in the header (it replaces the title label)."""
        self.check = cb
        cb.setText(self._title)
        cb.setStyleSheet("QCheckBox { font-weight:700; font-size:14px; color:#eef0f4; }")
        self._h.insertWidget(0, cb)
        self.lbl.setVisible(False)
        cb.toggled.connect(self.body.setEnabled)


class PropertiesPanel(QWidget):
    """Settings of the selected clip, in tabs: Edit / Audio / Look / Motion / Text."""
    changed = Signal()
    aboutToChange = Signal()
    TABS = ("Edit", "Audio", "Look", "Motion", "Text")

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(330)
        self.clip: E.Clip | None = None
        self.where = "main"
        self._loading = False
        outer = QVBoxLayout(self); outer.setContentsMargins(4, 4, 0, 0); outer.setSpacing(6)
        self.title = QLabel("No clip selected")
        self.title.setStyleSheet("font-weight:600; font-size:16px; padding:4px 6px;")
        self.title.setWordWrap(True)
        outer.addWidget(self.title)
        self.hint = QLabel("Click a clip on the timeline to edit it.")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color:#8a93a6; padding:0 6px;")
        outer.addWidget(self.hint)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(False)
        self.setStyleSheet(PROPS_STYLE)
        outer.addWidget(self.tabs, 1)
        self.pages = {}
        for name in self.TABS:
            sa = QScrollArea(); sa.setWidgetResizable(True); sa.setFrameShape(QFrame.NoFrame)
            sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            w = QWidget(); vl = QVBoxLayout(w); vl.setContentsMargins(6, 8, 6, 8); vl.setSpacing(10)
            sa.setWidget(w)
            self.tabs.addTab(sa, name)
            self.pages[name] = vl
        self._want_tab = "Edit"
        self.tabs.currentChanged.connect(self._tab_changed)
        lay = QVBoxLayout()           # groups are built here, then moved into their tabs

        def dspin(lo, hi, step, dec=2, suffix=""):
            s = QDoubleSpinBox(); s.setRange(lo, hi); s.setSingleStep(step); s.setDecimals(dec)
            if suffix: s.setSuffix(suffix)
            s.setKeyboardTracking(False)
            return s

        def slid(spin, scale=1.0):
            """[slider ———●——] [number] for a spin box; the slider commits when let go."""
            w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(8)
            sl = QSlider(Qt.Horizontal)
            sl.setRange(int(round(spin.minimum() * scale)), int(round(spin.maximum() * scale)))
            spin.setFixedWidth(84); spin.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            spin.setButtonSymbols(QAbstractSpinBox.NoButtons)

            def from_spin(v):
                sl.blockSignals(True); sl.setValue(int(round(v * scale))); sl.blockSignals(False)

            def from_slider(v):
                if sl.isSliderDown():          # live number while dragging; commit on release
                    spin.blockSignals(True); spin.setValue(v / scale); spin.blockSignals(False)
                else:
                    spin.setValue(v / scale)
            spin.valueChanged.connect(from_spin)
            sl.valueChanged.connect(from_slider)
            sl.sliderReleased.connect(lambda: (spin.setValue(sl.value() / scale), spin.valueChanged.emit(spin.value())))
            h.addWidget(sl, 1); h.addWidget(spin)
            self.sliders[spin] = sl
            return w
        self.sliders = {}

        self.kf_btns = {}          # widget -> its keyframe ◆ button
        self.local_t = 0.0         # playhead time inside the selected clip

        def keyed(widget, tip_name, target=None):
            """widget + a ◆ button that adds / removes a keyframe at the playhead."""
            w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(4)
            h.addWidget(widget, 1)
            b = QToolButton(); b.setText("◇"); b.setCheckable(True); b.setAutoRaise(True)
            b.setFixedWidth(24)
            b.setToolTip(f"Keyframe {tip_name} here.\nSet keyframes at different times and "
                         f"{tip_name} animates between them. Click again to remove.")
            b.setStyleSheet("QToolButton{color:#8a93a6;font-size:15px;} QToolButton:checked{color:#ffc24a;}")
            target = target or widget
            b.clicked.connect(lambda _=False, wd=target: self._toggle_key(wd))
            h.addWidget(b)
            self.kf_btns[target] = b
            return w

        g = Section("Timing"); f = g.form
        self.timing_box = g
        self.timing_form = f
        self.start_s = dspin(0, 36000, 0.1, 2, " s"); f.addRow("Starts at", self.start_s)
        self.start_s.setToolTip("Where this clip begins on the timeline")
        self.in_s = dspin(0, 36000, 0.1, 2, " s"); f.addRow("Start (in)", self.in_s)
        self.out_s = dspin(0, 36000, 0.1, 2, " s"); f.addRow("End (out)", self.out_s)
        self.speed = dspin(0.1, 16, 0.25, 2, "×"); f.addRow("Speed", self.speed)
        self.ramp = QComboBox(); self.ramp.addItems(E.RAMPS.keys())
        self.ramp.setToolTip("Speed ramp: the speed changes smoothly over the clip (multiplies the speed above)")
        f.addRow("Speed ramp", self.ramp)
        self.len_lbl = QLabel("-"); f.addRow("Duration", self.len_lbl)
        self.exact_b = QToolButton(); self.exact_b.setText("▸  Exact in / out points")
        self.exact_b.setCheckable(True); self.exact_b.setAutoRaise(True)
        self.exact_b.setStyleSheet("color:#8a93a6;")
        self.exact_b.toggled.connect(self._show_exact)
        f.addRow(self.exact_b)
        lay.addWidget(g)

        g = Section("Audio"); f = g.form
        self.vol = QSlider(Qt.Horizontal); self.vol.setRange(0, 200)
        self.vol_lbl = QLabel("100%")
        row = QHBoxLayout(); row.addWidget(self.vol); row.addWidget(self.vol_lbl)
        w = QWidget(); w.setLayout(row); row.setContentsMargins(0, 0, 0, 0)
        f.addRow("Volume", keyed(w, "the volume", self.vol))
        self.mute = QCheckBox("Mute clip"); f.addRow("", self.mute)
        self.denoise = QSlider(Qt.Horizontal); self.denoise.setRange(0, 100)
        self.denoise.setToolTip("Removes steady background noise: hum, hiss, fans, wind")
        self.denoise_lbl = QLabel("Off")
        row = QHBoxLayout(); row.setContentsMargins(0, 0, 0, 0); row.addWidget(self.denoise); row.addWidget(self.denoise_lbl)
        w = QWidget(); w.setLayout(row)
        f.addRow("Noise reduction", w)
        self.enhance = QCheckBox("Enhance voice")
        self.enhance.setToolTip("Cuts low rumble, evens out loud and quiet words, adds clarity")
        f.addRow("", self.enhance)
        self.listen_b = QPushButton("▶  Listen")
        self.listen_b.setToolTip("Plays 8 seconds from the playhead with the clean-up applied")
        self.listen_b.clicked.connect(lambda: self.window().listen_clean())
        f.addRow("", self.listen_b)
        lay.addWidget(g)
        self.audio_box = g

        g = Section("Effects"); f = g.form
        self.fx_box = g
        self.voice_fx = QComboBox(); self.voice_fx.addItems(["None", *E.VOICE_FX.keys()])
        self.voice_fx.setToolTip("Voice changer and sound effects")
        f.addRow("Voice", self.voice_fx)
        def pct(lo, hi, tip):
            s_ = QSlider(Qt.Horizontal); s_.setRange(lo, hi); s_.setToolTip(tip)
            lb = QLabel("+0" if lo < 0 else "0%"); lb.setMinimumWidth(34)
            r = QHBoxLayout(); r.setContentsMargins(0, 0, 0, 0); r.addWidget(s_); r.addWidget(lb)
            w_ = QWidget(); w_.setLayout(r)
            s_.valueChanged.connect(lambda v, l_=lb: l_.setText(f"{v:+d}" if lo < 0 else f"{v}%"))
            return s_, w_
        self.reverb, w = pct(0, 100, "Room echo: makes it sound like a hall"); f.addRow("Reverb", w)
        self.bass, w = pct(-12, 12, "Boost or cut the low end (dB)"); f.addRow("Bass", w)
        self.treble, w = pct(-12, 12, "Boost or cut the highs (dB)"); f.addRow("Treble", w)
        self.fx_listen_b = QPushButton("▶  Listen")
        self.fx_listen_b.setToolTip("Plays 8 seconds from the playhead with the effects applied")
        self.fx_listen_b.clicked.connect(lambda: self.window().listen_clean())
        f.addRow("", self.fx_listen_b)
        lay.addWidget(g)

        g = Section("Fade"); f = g.form
        self.fade_box = g
        self.fin = dspin(0, 10, 0.25, 2, " s"); f.addRow("Fade in", slid(self.fin, 100))
        self.fout = dspin(0, 10, 0.25, 2, " s"); f.addRow("Fade out", slid(self.fout, 100))
        lay.addWidget(g)

        g = Section("Transition to next clip"); f = g.form
        self.trans = QComboBox(); self.trans.addItems(E.TRANSITIONS.keys()); f.addRow("Type", self.trans)
        self.trans_d = dspin(0.1, 10, 0.25, 2, " s"); f.addRow("Length", self.trans_d)
        lay.addWidget(g)
        self.trans_box = g

        g = Section("Position && size"); f = g.form
        self.pip_form = f
        self.pip_x = dspin(-50, 150, 1, 0, " %"); f.addRow("Horizontal", keyed(slid(self.pip_x), "the position", self.pip_x))
        self.pip_y = dspin(-50, 150, 1, 0, " %"); f.addRow("Vertical", keyed(slid(self.pip_y), "the position", self.pip_y))
        self.pip_s = dspin(2, 300, 5, 0, " %"); self._pip_s_row = keyed(slid(self.pip_s), "the size", self.pip_s)
        f.addRow("Size", self._pip_s_row)
        self.opac = dspin(0, 100, 5, 0, " %"); f.addRow("Opacity", keyed(slid(self.opac), "the opacity", self.opac))
        presets = QWidget(); pg = QHBoxLayout(presets); pg.setContentsMargins(0, 0, 0, 0); pg.setSpacing(4)
        for label, vals, tip in (("Full", (50, 50, 100), "Fill the frame"),
                                 ("↖", (19, 20, 33), "Top-left corner"), ("↗", (81, 20, 33), "Top-right corner"),
                                 ("↙", (19, 80, 33), "Bottom-left corner"), ("↘", (81, 80, 33), "Bottom-right corner")):
            b = QPushButton(label); b.setToolTip(tip); b.setMinimumWidth(36)
            b.clicked.connect(lambda _=False, v=vals: self._pip_preset(*v))
            pg.addWidget(b)
        self.pip_presets = presets
        f.addRow(presets)
        lay.addWidget(g)
        self.pip_box = g

        g = Section("Zoom && pan"); f = g.form
        self.zoom_box = g
        self.zoom_s = dspin(100, 400, 5, 0, " %"); f.addRow("Zoom", keyed(slid(self.zoom_s), "the zoom", self.zoom_s))
        self.panx = dspin(0, 100, 5, 0, " %"); f.addRow("Pan left/right", keyed(slid(self.panx), "the pan", self.panx))
        self.pany = dspin(0, 100, 5, 0, " %"); f.addRow("Pan up/down", keyed(slid(self.pany), "the pan", self.pany))
        zr = QWidget(); zh = QHBoxLayout(zr); zh.setContentsMargins(0, 0, 0, 0); zh.setSpacing(4)
        self.kenburns_b = QPushButton("Ken Burns"); self.kenburns_b.setToolTip("Slow zoom-in with a gentle drift across the whole clip")
        self.kenburns_b.clicked.connect(self._ken_burns)
        self.kenout_b = QPushButton("Zoom out"); self.kenout_b.setToolTip("Start zoomed in and slowly pull back")
        self.kenout_b.clicked.connect(lambda: self._ken_burns(out=True))
        zh.addWidget(self.kenburns_b); zh.addWidget(self.kenout_b)
        f.addRow(zr)
        self.clear_kf_b = QPushButton("Clear all keyframes")
        self.clear_kf_b.clicked.connect(self._clear_keys)
        f.addRow(self.clear_kf_b)
        lay.addWidget(g)

        g = Section("Reframe"); f = g.form
        self.reframe_box = g
        self.rf_on = QCheckBox("Fill the frame")
        self.rf_on.setToolTip("Crop the clip to the video's shape so it fills it (e.g. a 16:9 clip in a 9:16 Short)")
        g.set_check(self.rf_on)
        self.rf_auto = QPushButton(make_icon("track"), "  Follow the person")
        self.rf_auto.setToolTip("AI finds the person in the clip and moves the frame with them")
        self.rf_auto.clicked.connect(lambda: self.window().auto_reframe_clip())
        f.addRow(self.rf_auto)
        self.rf_x = dspin(0, 100, 1, 0, " %"); f.addRow("Left / right", keyed(slid(self.rf_x), "the framing", self.rf_x))
        self.rf_y = dspin(0, 100, 1, 0, " %"); f.addRow("Up / down", keyed(slid(self.rf_y), "the framing", self.rf_y))
        lay.addWidget(g)

        g = Section("Look"); f = g.form
        self.look_box = g
        self.looks = QListWidget()
        self.looks.setViewMode(QListView.IconMode)
        self.looks.setIconSize(QSize(84, 48))
        self.looks.setGridSize(QSize(96, 72))
        self.looks.setMovement(QListView.Static)
        self.looks.setResizeMode(QListView.Adjust)
        self.looks.setWrapping(True)
        self.looks.setFixedHeight(236)
        self.looks.setSpacing(2)
        for name in E.FILTERS:
            it = QListWidgetItem(name); it.setData(Qt.UserRole, name)
            it.setTextAlignment(Qt.AlignHCenter)
            self.looks.addItem(it)
        self.looks.setToolTip("One-click looks. Shown live in the preview when paused.")
        f.addRow(self.looks)
        self.fstrength = QSlider(Qt.Horizontal); self.fstrength.setRange(0, 100)
        self.fstrength_lbl = QLabel("100%")
        row = QHBoxLayout(); row.setContentsMargins(0, 0, 0, 0); row.addWidget(self.fstrength); row.addWidget(self.fstrength_lbl)
        sw = QWidget(); sw.setLayout(row); f.addRow("Strength", sw)
        lr = QWidget(); lh = QHBoxLayout(lr); lh.setContentsMargins(0, 0, 0, 0); lh.setSpacing(4)
        self.lut_b = QPushButton("Load LUT (.cube)…"); self.lut_b.clicked.connect(self._load_lut)
        self.lut_clear = QPushButton("✕"); self.lut_clear.setFixedWidth(28); self.lut_clear.setToolTip("Remove LUT")
        self.lut_clear.clicked.connect(self._clear_lut)
        lh.addWidget(self.lut_b, 1); lh.addWidget(self.lut_clear)
        f.addRow("LUT", lr)
        self.lut_lbl = QLabel(""); self.lut_lbl.setStyleSheet("color:#8a93a6;"); self.lut_lbl.setWordWrap(True)
        f.addRow("", self.lut_lbl)
        lay.addWidget(g)
        self._look_thumbs = {}          # (path, src_t, filter) -> QIcon
        self._look_queue = []
        self._look_proc = None

        g = Section("Green screen"); f = g.form
        self.key_box = g
        self.key_on = QCheckBox("Green screen")
        self.key_on.setToolTip("Remove a background colour: makes it transparent so the track below shows through")
        g.set_check(self.key_on)
        kr = QWidget(); kh = QHBoxLayout(kr); kh.setContentsMargins(0, 0, 0, 0); kh.setSpacing(4)
        self.key_col = QPushButton(); self.key_col.clicked.connect(self._pick_key_color)
        kh.addWidget(self.key_col, 1)
        for label, col in (("Green", "#00ff00"), ("Blue", "#0000ff")):
            b = QPushButton(label); b.clicked.connect(lambda _=False, c_=col: self._set_key_color(c_))
            kh.addWidget(b)
        f.addRow("Colour", kr)
        self.key_sim = QSlider(Qt.Horizontal); self.key_sim.setRange(1, 60)
        self.key_sim.setToolTip("How close a colour must be to the key colour to disappear")
        f.addRow("Similarity", self.key_sim)
        self.key_blend = QSlider(Qt.Horizontal); self.key_blend.setRange(0, 40)
        self.key_blend.setToolTip("Softness of the cut-out edge")
        f.addRow("Smoothness", self.key_blend)
        lay.addWidget(g)

        g = Section("Mask"); f = g.form
        self.mask_box = g
        self.mask_shape = QComboBox(); self.mask_shape.addItems(["None", "Rectangle", "Ellipse"])
        self.mask_shape.setToolTip("Blur a face or a number plate, or spotlight one part of the picture")
        f.addRow("Shape", self.mask_shape)
        self.mask_mode = QComboBox(); self.mask_mode.addItems(["Blur", "Spotlight"])
        self.mask_mode.setToolTip("Blur: hide what is inside the shape.  Spotlight: darken everything outside it.")
        f.addRow("Effect", self.mask_mode)
        self.mask_x = dspin(0, 100, 1, 0, " %")
        self.mask_y = dspin(0, 100, 1, 0, " %")
        self.mask_w = dspin(2, 100, 1, 0, " %")
        self.mask_h = dspin(2, 100, 1, 0, " %")
        self.mask_amt = dspin(0, 100, 5, 0, " %")
        self.mask_feather = dspin(0, 100, 5, 0, " %")
        self.track_b = QPushButton(make_icon("track"), "  Follow the object")
        self.track_b.setToolTip("Put the mask on a face or object at the playhead, then click: ClipForge follows it\n"
                                "to the end of the clip and keyframes the mask's position")
        self.track_b.clicked.connect(lambda: self.window().track_mask())
        self.mask_rows = [self.mask_mode,
                          f.addRow("Centre X", keyed(slid(self.mask_x), "the mask position", self.mask_x)) or self.mask_x,
                          f.addRow("Centre Y", keyed(slid(self.mask_y), "the mask position", self.mask_y)) or self.mask_y,
                          f.addRow("Width", slid(self.mask_w)) or self.mask_w,
                          f.addRow("Height", slid(self.mask_h)) or self.mask_h,
                          f.addRow("Strength", slid(self.mask_amt)) or self.mask_amt,
                          f.addRow("Soft edge", slid(self.mask_feather)) or self.mask_feather,
                          f.addRow("", self.track_b) or self.track_b]
        lay.addWidget(g)

        g = Section("Remove background"); f = g.form
        self.cut_box = g
        self.cut_on = QCheckBox("Remove background")
        self.cut_on.setToolTip("AI cut-out of the people in the clip, no green screen needed. Runs on your PC.")
        g.set_check(self.cut_on)
        self.cut_fill = QComboBox(); self.cut_fill.addItems(BG_FILLS.keys())
        self.cut_fill.setToolTip("What shows behind the person. On an overlay track the background is see-through.")
        f.addRow("Behind", self.cut_fill)
        self.cut_lbl = QLabel("Works best on people. Made once, then used in the preview and the export.")
        self.cut_lbl.setWordWrap(True); self.cut_lbl.setStyleSheet("color:#8a93a6;")
        f.addRow(self.cut_lbl)
        lay.addWidget(g)

        g = Section("Adjust colour"); f = g.form
        self.color_box = g
        self.bright = dspin(-1, 1, 0.05); f.addRow("Brightness", slid(self.bright, 100))
        self.contrast = dspin(0, 3, 0.05); f.addRow("Contrast", slid(self.contrast, 100))
        self.sat = dspin(0, 3, 0.05); f.addRow("Saturation", slid(self.sat, 100))
        self.gray = QCheckBox("Black && white"); f.addRow("", self.gray)
        lay.addWidget(g)

        g = Section("Rotate && crop"); f = g.form
        self.transform_box = g
        self.stab = QComboBox(); self.stab.addItems(["Off", "Light", "Medium", "Strong"])
        self.stab.setToolTip("Smooth out a shaky camera. ClipForge makes a steadied copy of the clip once\n"
                             "(it zooms in a little to hide the moving edges).")
        self.stab.activated.connect(lambda i: self.window().stabilize_clip(self.stab.itemText(i)))
        f.addRow("Stabilize", self.stab)
        self.rot = QComboBox(); self.rot.addItems(["0°", "90°", "180°", "270°"]); f.addRow("Rotate", self.rot)
        self.flip = QCheckBox("Mirror horizontally"); f.addRow("", self.flip)
        crow = QWidget(); ch = QHBoxLayout(crow); ch.setContentsMargins(0, 0, 0, 0)
        cb = QPushButton("Crop…"); cb.clicked.connect(lambda: self.window().crop_clip())
        cr = QPushButton("Reset crop"); cr.clicked.connect(self._reset_crop)
        ch.addWidget(cb); ch.addWidget(cr)
        f.addRow("Crop", crow)
        lay.addWidget(g)

        g = Section("Title / caption"); f = g.form
        self.title_box = g
        self.title_form = f
        self.text = QPlainTextEdit(); self.text.setPlaceholderText("Type text to overlay…")
        self.text.setFixedHeight(56); f.addRow(self.text)
        self.tfont = QComboBox(); self.tfont.addItems(E.TEXT_FONTS.keys()); f.addRow("Font", self.tfont)
        self.tbold = QCheckBox("Bold"); f.addRow("", self.tbold)
        self.toutline = QSpinBox(); self.toutline.setRange(0, 20); self.toutline.setSuffix(" px")
        self.toutline.setKeyboardTracking(False); f.addRow("Outline", self.toutline)
        self.tshadow = QCheckBox("Drop shadow"); f.addRow("", self.tshadow)
        self.tanim = QComboBox(); self.tanim.addItems(E.TEXT_ANIMS.keys()); f.addRow("Animation", self.tanim)
        self.text_only = [self.tfont, self.tbold, self.toutline, self.tshadow, self.tanim]
        self.tsize = QSpinBox(); self.tsize.setRange(8, 400); self.tsize.setKeyboardTracking(False)
        f.addRow("Size", self.tsize)
        self.tpos = QComboBox(); self.tpos.addItems(["top", "center", "bottom"]); f.addRow("Position", self.tpos)
        self.tcolor = QPushButton(); self.tcolor.clicked.connect(self._pick_color); f.addRow("Color", self.tcolor)
        self.tbox = QCheckBox("Background box"); f.addRow("", self.tbox)
        lay.addWidget(g)
        # ---- distribute the groups over the tabs
        self.trans_box.setTitle("Transition to the next clip")
        placement = {
            "Edit": [self.timing_box, self.fade_box, self.trans_box, self.transform_box],
            "Audio": [self.audio_box, self.fx_box],
            "Look": [self.look_box, self.color_box, self.cut_box, self.mask_box, self.key_box],
            "Motion": [self.reframe_box, self.pip_box, self.zoom_box],
            "Text": [self.title_box],
        }
        for tab, groups in placement.items():
            for g in groups:
                self.pages[tab].addWidget(g)
            self.pages[tab].addStretch(1)
        self.audio_box.setTitle("Sound")
        self.look_box.setTitle("Look")
        self.title_box.setTitle("Text style")
        # what each section's ↺ resets and which keyframes its ◇ sets
        S_ = {self.timing_box: (("speed", "ramp", "ramp_in", "ramp_out"), (), ()),
              self.fx_box: (("voice_fx", "reverb", "bass", "treble"), (), ()),
              self.mask_box: (("mask", "mask_mode", "mask_x", "mask_y", "mask_w", "mask_h",
                               "mask_amount", "mask_feather"), ("mask_x", "mask_y"), (self.mask_x, self.mask_y)),
              self.cut_box: (("bg_remove", "bg_color"), (), ()),
              self.reframe_box: (("reframe", "reframe_x", "reframe_y"), ("rx", "ry"), (self.rf_x, self.rf_y)),
              self.audio_box: (("volume", "muted", "denoise", "voice_enhance"), ("volume",), (self.vol,)),
              self.fade_box: (("fade_in", "fade_out"), (), ()),
              self.trans_box: (("transition", "transition_duration"), (), ()),
              self.pip_box: (("pip_x", "pip_y", "pip_scale", "opacity"), ("x", "y", "scale", "opacity"),
                             (self.pip_x, self.pip_y, self.pip_s, self.opac)),
              self.zoom_box: (("zoom", "pan_x", "pan_y"), ("scale", "x", "y"), (self.zoom_s, self.panx, self.pany)),
              self.look_box: (("filter", "filter_strength", "lut_path"), (), ()),
              self.key_box: (("chroma_key", "key_color", "key_similarity", "key_blend"), (), ()),
              self.color_box: (("brightness", "contrast", "saturation", "grayscale"), (), ()),
              self.transform_box: (("rotation", "flip_h", "crop_l", "crop_r", "crop_t", "crop_b"), (), ()),
              self.title_box: (("font", "bold", "outline", "shadow", "text_anim", "text_size", "text_color", "text_box"),
                               (), ())}
        for sec, (fields, props, widgets) in S_.items():
            sec.fields, sec.kf_props, sec.kf_widgets = fields, props, widgets
            sec.reset_b.setVisible(True)
            sec.reset_b.clicked.connect(lambda _=False, x=sec: self._reset_section(x))
            if widgets:
                sec.key_b.setVisible(True)
                sec.key_b.clicked.connect(lambda _=False, x=sec: self._section_key(x))
        self.sections = list(S_)

        for s in (self.in_s, self.out_s, self.speed, self.fin, self.fout, self.bright, self.contrast, self.sat,
                  self.start_s, self.pip_x, self.pip_y, self.pip_s, self.opac):
            s.valueChanged.connect(self._commit)
        self.tsize.valueChanged.connect(self._commit)
        self.vol.valueChanged.connect(self._commit)
        for w in (self.zoom_s, self.panx, self.pany):
            w.valueChanged.connect(self._commit)
        self.fstrength.valueChanged.connect(self._commit)
        for w in (self.reverb, self.bass, self.treble, self.mask_x, self.mask_y, self.mask_w, self.mask_h,
                  self.mask_amt, self.mask_feather):
            w.valueChanged.connect(self._commit)
        for w in (self.ramp, self.voice_fx, self.mask_shape, self.mask_mode, self.cut_fill):
            w.currentIndexChanged.connect(self._commit)
        self.cut_on.toggled.connect(self._commit)
        self.rf_on.toggled.connect(self._commit)
        self.rf_x.valueChanged.connect(self._commit); self.rf_y.valueChanged.connect(self._commit)
        self.denoise.valueChanged.connect(self._commit)
        self.enhance.toggled.connect(self._commit)
        self.key_on.toggled.connect(self._commit)
        self.key_sim.valueChanged.connect(self._commit)
        self.key_blend.valueChanged.connect(self._commit)
        self.looks.currentItemChanged.connect(lambda *_: self._commit())
        for c in (self.mute, self.gray, self.flip, self.tbox, self.tbold, self.tshadow):
            c.toggled.connect(self._commit)
        self.tfont.currentIndexChanged.connect(self._commit)
        self.tanim.currentIndexChanged.connect(self._commit)
        self.toutline.valueChanged.connect(self._commit)
        self.rot.currentIndexChanged.connect(self._commit)
        self.trans.currentIndexChanged.connect(self._commit)
        self.trans_d.valueChanged.connect(self._commit)
        self.tpos.currentIndexChanged.connect(self._commit)
        self._text_timer = QTimer(self, singleShot=True, interval=350, timeout=self._commit)
        self.text.textChanged.connect(self._text_timer.start)
        self._last_snap = 0.0
        self.set_clip(None)

    def _mask_rows_on(self, on):
        f = self.mask_box.form
        for w in self.mask_rows:
            fw = w
            while fw.parentWidget() is not None and f.indexOf(fw) < 0:   # climb to the widget the form holds
                fw = fw.parentWidget()
            if f.indexOf(fw) >= 0:
                f.setRowVisible(fw, on)

    def _cut_status(self, c):
        w = self.window()
        job = getattr(w, "_cut_job", None) if w is not None else None
        if job and job.get("path") == c.path and not job.get("done"):
            self.cut_lbl.setText(job.get("msg", "Working…"))
        elif c.bg_remove and not E.has_cutout(c):
            self.cut_lbl.setText("Waiting to analyse this clip…")
        elif c.bg_remove:
            self.cut_lbl.setText("Background removed ✓")
        else:
            self.cut_lbl.setText("Works best on people. Made once, then used in the preview and the export.")

    def _reset_crop(self):
        if self.clip and self.clip.cropped:
            self.aboutToChange.emit()
            self.clip.crop_l = self.clip.crop_r = self.clip.crop_t = self.clip.crop_b = 0.0
            self.changed.emit()

    def _pick_color(self):
        if not self.clip:
            return
        c = QColorDialog.getColor(QColor(self.clip.text_color), self, "Text color")
        if c.isValid():
            self.aboutToChange.emit()
            self.clip.text_color = c.name()
            self._style_color()
            self.changed.emit()

    def _style_color(self):
        col = self.clip.text_color if self.clip else "#ffffff"
        self.tcolor.setText(col)
        self.tcolor.setStyleSheet(f"background:{col}; color:{'#000' if QColor(col).lightness() > 128 else '#fff'};")

    def _pip_preset(self, x, y, size):
        if not self.clip:
            return
        self._loading = True
        self.pip_x.setValue(x); self.pip_y.setValue(y); self.pip_s.setValue(size)
        self._loading = False
        self._last_snap = 0
        self._commit()

    def _tab_changed(self, i):
        if not self._loading and 0 <= i < len(self.TABS):
            self._want_tab = self.TABS[i]

    def tab_visible(self, name) -> bool:
        return self.tabs.isTabVisible(self.TABS.index(name))

    def show_tab(self, name):
        self.tabs.setCurrentIndex(self.TABS.index(name))

    def _show_exact(self, on):
        self.exact_b.setText(("▾" if on else "▸") + "  Exact in / out points")
        is_text = self.where == "text"
        self.timing_form.setRowVisible(self.in_s, on and not is_text)
        self.timing_form.setRowVisible(self.out_s, on or is_text)

    def set_clip(self, clip: E.Clip | None, where: str = "main"):
        prev_where = self.where
        self.clip = clip
        self.where = where
        is_text = where == "text"
        kind = clip.kind if clip is not None else ""
        visible = {
            "Edit": True,
            "Audio": where in ("main", "overlay", "audio") and kind not in ("image", "text"),
            "Look": where in ("main", "overlay") and kind in ("video", "image"),
            "Motion": where in ("main", "overlay", "text") and kind != "audio",
            "Text": where != "audio",
        }
        self._loading = True
        for i, name in enumerate(self.TABS):
            self.tabs.setTabVisible(i, visible[name])
        self.tabs.setTabText(self.TABS.index("Text"), "Text" if is_text else "Caption")
        want = "Text" if is_text and prev_where != "text" else self._want_tab
        if not visible.get(want):
            want = "Text" if is_text else "Edit"
        self.tabs.setCurrentIndex(self.TABS.index(want))
        self._loading = False
        self.tabs.setVisible(clip is not None)
        self.hint.setVisible(clip is None)
        self.transform_box.setVisible(where in ("main", "overlay") and kind in ("video", "image"))
        self.fade_box.setVisible(True)
        self.pip_box.setVisible(where in ("overlay", "text"))
        self.pip_form.setRowVisible(self._pip_s_row, not is_text)
        self.pip_form.setRowVisible(self.pip_presets, not is_text)
        self.trans_box.setVisible(where == "main")
        self.color_box.setVisible(where not in ("audio", "text"))
        self.zoom_box.setVisible(where == "main")
        self.look_box.setVisible(where in ("main", "overlay"))
        self.key_box.setVisible(where == "overlay")
        self.title_box.setVisible(where != "audio")
        self.title_box.setTitle("Text" if is_text else "Title / caption")
        self.audio_box.setVisible(not is_text)
        self.fx_box.setVisible(not is_text)
        self.mask_box.setVisible(where in ("main", "overlay"))
        self.cut_box.setVisible(where in ("main", "overlay") and kind in ("video", "image"))
        self.reframe_box.setVisible(where == "main" and kind in ("video", "image"))
        self.cut_box.form.setRowVisible(self.cut_fill, where == "main")
        self.title_form.setRowVisible(self.tpos, not is_text)
        for w in self.text_only:
            self.title_form.setRowVisible(w, is_text)
        self.timing_form.setRowVisible(self.start_s, where != "main")
        self.timing_form.setRowVisible(self.speed, not is_text and kind != "image")
        self.timing_form.setRowVisible(self.ramp, not is_text and kind != "image")
        self.timing_form.setRowVisible(self.exact_b, not is_text)
        self._show_exact(self.exact_b.isChecked())
        lbl = self.timing_form.labelForField(self.out_s)
        if lbl is not None:
            lbl.setText("Length" if is_text else "End (out)")
        self.tabs.setEnabled(clip is not None)
        self._loading = True
        if clip is None:
            self.title.setText("No clip selected")
            clip = E.Clip(path="")          # show neutral default values, not widget minimums
        else:
            self.title.setText(clip.name)
        img = clip.still
        self.in_s.setEnabled(not img); self.speed.setEnabled(not img)
        self.audio_box.setEnabled(clip.has_audio and not img)
        self.fx_box.setEnabled((clip.has_audio and not img) or where == "audio")
        self.ramp.setEnabled(not img)
        lim = 3600 if img else clip.src_duration
        self.in_s.setMaximum(lim); self.out_s.setMaximum(lim)
        self.in_s.setValue(clip.in_point); self.out_s.setValue(clip.out_point)
        self.speed.setValue(clip.speed)
        self.ramp.setCurrentText(clip.ramp if clip.ramp in E.RAMPS else "None")
        self.voice_fx.setCurrentText(clip.voice_fx if clip.voice_fx in E.VOICE_FX else "None")
        self.reverb.setValue(int(round(clip.reverb * 100)))
        self.bass.setValue(int(round(clip.bass))); self.treble.setValue(int(round(clip.treble)))
        self.mask_shape.setCurrentText(clip.mask if clip.mask in ("Rectangle", "Ellipse") else "None")
        self.mask_mode.setCurrentText(clip.mask_mode)
        self.mask_x.setValue(clip.mask_x * 100); self.mask_y.setValue(clip.mask_y * 100)
        self.mask_w.setValue(clip.mask_w * 100); self.mask_h.setValue(clip.mask_h * 100)
        self.mask_amt.setValue(clip.mask_amount * 100); self.mask_feather.setValue(clip.mask_feather * 100)
        self._mask_rows_on(clip.mask != "None")
        self.track_b.setEnabled(clip.kind == "video")
        self.stab.setCurrentText(clip.stab_level if clip.stab_from and clip.stab_level else "Off")
        self.transform_box.form.setRowVisible(self.stab, clip.kind == "video")
        self.cut_on.setChecked(clip.bg_remove)
        self.rf_on.setChecked(clip.reframe)
        self.rf_x.setValue(clip.reframe_x * 100); self.rf_y.setValue(clip.reframe_y * 100)
        self.rf_auto.setEnabled(clip.kind == "video")
        self.cut_fill.setCurrentText(next((k for k, v in BG_FILLS.items() if v == clip.bg_color), "Black"))
        self._cut_status(clip)
        self.vol.setValue(int(round(clip.volume * 100))); self.vol_lbl.setText(f"{int(clip.volume * 100)}%")
        self.mute.setChecked(clip.muted)
        self.fin.setValue(clip.fade_in); self.fout.setValue(clip.fade_out)
        self.bright.setValue(clip.brightness); self.contrast.setValue(clip.contrast); self.sat.setValue(clip.saturation)
        self.gray.setChecked(clip.grayscale)
        self.rot.setCurrentIndex((clip.rotation // 90) % 4)
        self.flip.setChecked(clip.flip_h)
        self.trans.setCurrentText(E.TRANSITION_LABEL.get(clip.transition, "None (cut)"))
        self.trans_d.setValue(clip.transition_duration)
        self.start_s.setValue(clip.start)
        self.pip_x.setValue(clip.pip_x * 100); self.pip_y.setValue(clip.pip_y * 100)
        self.pip_s.setValue(clip.pip_scale * 100); self.opac.setValue(clip.opacity * 100)
        if where == "audio":
            self.audio_box.setEnabled(True)
        if self.text.toPlainText() != clip.text:
            self.text.setPlainText(clip.text)
        self.tsize.setValue(clip.text_size); self.tpos.setCurrentText(clip.text_pos)
        self.tbox.setChecked(clip.text_box)
        self.tfont.setCurrentText(clip.font); self.tbold.setChecked(clip.bold)
        self.toutline.setValue(clip.outline); self.tshadow.setChecked(clip.shadow)
        self.tanim.setCurrentText(next((k for k, v in E.TEXT_ANIMS.items() if v == clip.text_anim), "None"))
        self._style_color()
        self.len_lbl.setText(fmt_time(clip.duration) if self.clip else "-")
        self.denoise.setValue(int(round(clip.denoise * 100)))
        self.denoise_lbl.setText("Off" if clip.denoise <= 0 else f"{int(round(clip.denoise * 100))}%")
        self.enhance.setChecked(clip.voice_enhance)
        self.zoom_s.setValue(clip.zoom * 100); self.panx.setValue(clip.pan_x * 100); self.pany.setValue(clip.pan_y * 100)
        for i in range(self.looks.count()):
            if self.looks.item(i).data(Qt.UserRole) == (clip.filter or "None"):
                self.looks.setCurrentRow(i)
        self.fstrength.setValue(int(round(clip.filter_strength * 100)))
        self.fstrength_lbl.setText(f"{self.fstrength.value()}%")
        self.lut_lbl.setText(os.path.basename(clip.lut_path) if clip.lut_path else "No LUT")
        self.lut_clear.setVisible(bool(clip.lut_path))
        self.key_on.setChecked(clip.chroma_key)
        self._style_key_color(clip.key_color)
        self.key_sim.setValue(int(round(clip.key_similarity * 100)))
        self.key_blend.setValue(int(round(clip.key_blend * 100)))
        for w in (self.key_col, self.key_sim, self.key_blend):
            w.setEnabled(clip.chroma_key)
        self._loading = False
        self.set_time(self.local_t)
        self._look_thumbs_for(self.clip)

    # ---- keyframes
    def _kf_map(self):
        """widget -> (property, widget->value, value->widget) for the current kind of clip."""
        pct = (lambda v: v / 100.0, lambda v: v * 100.0)
        m = {self.vol: ("volume",) + pct}
        if self.where == "overlay":
            m.update({self.pip_x: ("x",) + pct, self.pip_y: ("y",) + pct,
                      self.pip_s: ("scale",) + pct, self.opac: ("opacity",) + pct})
        elif self.where == "text":
            m = {self.pip_x: ("x",) + pct, self.pip_y: ("y",) + pct, self.opac: ("opacity",) + pct}
        elif self.where == "main":
            m.update({self.zoom_s: ("scale",) + pct, self.panx: ("x",) + pct, self.pany: ("y",) + pct})
        if self.where in ("main", "overlay"):
            m.update({self.mask_x: ("mask_x",) + pct, self.mask_y: ("mask_y",) + pct})
        if self.where == "main":
            m.update({self.rf_x: ("rx",) + pct, self.rf_y: ("ry",) + pct})
        return m

    def _key_at(self, prop):
        """Index of the keyframe at the playhead (within a frame), or -1."""
        keys = (self.clip.keyframes or {}).get(prop) or []
        for i, (kt, _v, *_e) in enumerate(keys):
            if abs(kt - self.local_t) < 0.04:
                return i
        return -1

    def set_time(self, local: float):
        """Playhead moved: show animated values and which ◆ are on a keyframe."""
        self.local_t = max(0.0, local)
        self._sync_section_keys()
        m = self._kf_map() if self.clip else {}
        for w, b in self.kf_btns.items():
            b.setVisible(w in m)
            if w not in m:
                continue
            prop, _to, frm = m[w]
            on = self.clip is not None and E.has_kf(self.clip, prop)
            b.setChecked(on and self._key_at(prop) >= 0)
            b.setText("◆" if on else "◇")
            if on:
                default = self._base_value(prop)
                v = frm(E.kf_value(self.clip, prop, self.local_t, default))
                self._loading = True
                if isinstance(w, QSlider):
                    w.setValue(int(round(v)))
                    self.vol_lbl.setText(f"{int(round(v))}%")
                else:
                    w.setValue(v)
                self._loading = False

    def _base_value(self, prop):
        c = self.clip
        if prop in ("mask_x", "mask_y"):
            return getattr(c, prop)
        if prop in ("rx", "ry"):
            return c.reframe_x if prop == "rx" else c.reframe_y
        if prop == "volume":
            return c.volume
        if prop == "opacity":
            return c.opacity
        if self.where == "main":
            return {"scale": c.zoom, "x": c.pan_x, "y": c.pan_y}[prop]
        return {"scale": c.pip_scale, "x": c.pip_x, "y": c.pip_y}[prop]

    def _toggle_key(self, widget):
        m = self._kf_map()
        if not self.clip or widget not in m:
            return
        prop, to, _frm = m[widget]
        self.aboutToChange.emit()
        c = self.clip
        if c.keyframes is None:
            c.keyframes = {}
        keys = c.keyframes.setdefault(prop, [])
        i = self._key_at(prop)
        if i >= 0:
            keys.pop(i)
            if not keys:
                c.keyframes.pop(prop, None)
        else:
            if not keys:
                # first keyframe: also pin the current value at the start so there is something to animate from
                keys.append([0.0, self._base_value(prop), "smooth"])
            val = to(widget.value())
            keys[:] = [k for k in keys if abs(k[0] - self.local_t) >= 0.04]
            keys.append([round(self.local_t, 3), val, "smooth"])
            keys.sort(key=lambda k: k[0])
        self.set_time(self.local_t)
        self.changed.emit()

    def _reset_section(self, sec):
        c = self.clip
        if c is None:
            return
        d = E.Clip.text_clip() if c.kind == "text" else E.Clip(path="", kind=c.kind)
        props = set(sec.kf_props) if c.kind != "text" or sec is not self.pip_box else {"x", "y", "opacity"}
        if all(getattr(c, f) == getattr(d, f) for f in sec.fields) and not any(E.has_kf(c, p) for p in props):
            return
        self.aboutToChange.emit()
        for f in sec.fields:
            setattr(c, f, copy.deepcopy(getattr(d, f)))
        if sec is self.pip_box and self.where == "text":
            c.text_size = d.text_size
        for p in props:
            (c.keyframes or {}).pop(p, None)
        self.set_clip(c, self.where)
        self.changed.emit()

    def _section_key(self, sec):
        """◇ in a section header: keyframe every animatable value of the section at the playhead (or remove)."""
        m = self._kf_map()
        ws = [w for w in sec.kf_widgets if w in m]
        if not self.clip or not ws:
            return
        all_on = all(E.has_kf(self.clip, m[w][0]) and self._key_at(m[w][0]) >= 0 for w in ws)
        self.aboutToChange.emit()
        c = self.clip
        if c.keyframes is None:
            c.keyframes = {}
        for w in ws:
            prop, to, _frm = m[w]
            keys = c.keyframes.setdefault(prop, [])
            i = self._key_at(prop)
            if all_on:
                if i >= 0:
                    keys.pop(i)
                if not keys:
                    c.keyframes.pop(prop, None)
            elif i < 0:
                if not keys:
                    keys.append([0.0, self._base_value(prop), "smooth"])
                keys[:] = [k for k in keys if abs(k[0] - self.local_t) >= 0.04]
                keys.append([round(self.local_t, 3), to(w.value()), "smooth"])
                keys.sort(key=lambda k: k[0])
        self.set_time(self.local_t)
        self.changed.emit()

    def _sync_section_keys(self):
        m = self._kf_map() if self.clip else {}
        for sec in getattr(self, "sections", []):
            ws = [w for w in sec.kf_widgets if w in m]
            sec.key_b.setVisible(bool(ws))
            on = bool(ws) and all(E.has_kf(self.clip, m[w][0]) and self._key_at(m[w][0]) >= 0 for w in ws)
            any_k = bool(ws) and any(E.has_kf(self.clip, m[w][0]) for w in ws)
            sec.key_b.setChecked(on)
            sec.key_b.setText("◆" if any_k else "◇")

    def _clear_keys(self):
        if self.clip and self.clip.keyframes:
            self.aboutToChange.emit()
            self.clip.keyframes = {}
            self.set_clip(self.clip, self.where)
            self.changed.emit()

    def _ken_burns(self, out=False):
        if not self.clip:
            return
        import random
        self.aboutToChange.emit()
        c = self.clip
        d = max(0.1, c.duration)
        a, b = (1.25, 1.0) if out else (1.0, 1.25)
        x0, x1 = random.choice([(0.35, 0.65), (0.65, 0.35), (0.5, 0.5)])
        y0, y1 = random.choice([(0.4, 0.6), (0.6, 0.4), (0.5, 0.5)])
        kf = dict(c.keyframes or {})
        kf["scale"] = [[0.0, a], [round(d, 3), b]]
        kf["x"] = [[0.0, x0], [round(d, 3), x1]]
        kf["y"] = [[0.0, y0], [round(d, 3), y1]]
        c.keyframes = kf
        self.set_time(self.local_t)
        self.changed.emit()

    # ---- look / LUT / key
    def _load_lut(self):
        if not self.clip:
            return
        p, _ = QFileDialog.getOpenFileName(self, "Choose a LUT", os.path.expanduser("~"), "3D LUT (*.cube *.3dl)")
        if p:
            self.aboutToChange.emit()
            self.clip.lut_path = p
            self.set_clip(self.clip, self.where)
            self.changed.emit()

    def _clear_lut(self):
        if self.clip and self.clip.lut_path:
            self.aboutToChange.emit()
            self.clip.lut_path = ""
            self.set_clip(self.clip, self.where)
            self.changed.emit()

    def _style_key_color(self, col):
        self.key_col.setText(col)
        self.key_col.setStyleSheet(f"background:{col}; color:{'#000' if QColor(col).lightness() > 128 else '#fff'};")

    def _set_key_color(self, col):
        if self.clip:
            self.aboutToChange.emit()
            self.clip.key_color = col
            self._style_key_color(col)
            self.changed.emit()

    def _pick_key_color(self):
        if not self.clip:
            return
        c = QColorDialog.getColor(QColor(self.clip.key_color), self, "Colour to remove")
        if c.isValid():
            self._set_key_color(c.name())

    def _look_thumbs_for(self, clip):
        """Small previews of every look, rendered by ffmpeg in the background."""
        if clip is None or self.where not in ("main", "overlay") or clip.kind not in ("video", "image"):
            return
        src_t = 0.0 if clip.kind == "image" else clip.src_at(min(1.0, clip.duration / 2))
        self._look_queue = []
        for i in range(self.looks.count()):
            name = self.looks.item(i).data(Qt.UserRole)
            key = (clip.path, round(src_t, 1), clip.rotation, clip.flip_h, name)
            if key in self._look_thumbs:
                self.looks.item(i).setIcon(self._look_thumbs[key])
            else:
                self.looks.item(i).setIcon(QIcon())
                self._look_queue.append((i, key, src_t))
        self._next_look_thumb()

    def _next_look_thumb(self):
        if self._look_proc is not None or not self._look_queue:
            return
        i, key, src_t = self._look_queue.pop(0)
        path, _st, rot, flip, name = key
        tmp = E.Clip(path=path, kind="image" if path.lower().endswith(tuple(E.IMAGE_EXT)) else "video",
                     rotation=rot, flip_h=flip, filter=name)
        out = os.path.join(tempfile.gettempdir(), f"clipforge_look_{os.getpid()}_{i}.png")
        try:
            args, wd = E.still_command(tmp, src_t, out, max_w=168)
        except Exception:
            return
        proc = QProcess(self); proc.setWorkingDirectory(wd)
        self._look_proc = proc

        def done(code, _s):
            self._look_proc = None
            try:
                proc.deleteLater()
            except RuntimeError:       # app is closing
                return
            if code == 0 and os.path.isfile(out):
                pm = QPixmap(out)
                try: os.remove(out)
                except OSError: pass
                if not pm.isNull():
                    icon = QIcon(pm.scaled(84, 48, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                                 .copy(0, 0, 84, 48))
                    self._look_thumbs[key] = icon
                    if i < self.looks.count():
                        self.looks.item(i).setIcon(icon)
            self._next_look_thumb()
        proc.finished.connect(done)
        proc.start(args[0], args[1:])

    def _commit(self, *_):
        if self._loading or not self.clip:
            return
        sender = self.sender()
        kmap = self._kf_map()
        keyed = {w: v for w, v in kmap.items() if E.has_kf(self.clip, v[0])}
        now = time.monotonic()
        if now - self._last_snap > 1.0:   # coalesce rapid spin changes into one undo step
            self.aboutToChange.emit()
        self._last_snap = now
        c = self.clip
        c.in_point = min(self.in_s.value(), max(0.0, self.out_s.value() - 0.1))
        c.out_point = max(self.out_s.value(), c.in_point + 0.1)
        if not c.still:
            c.speed = self.speed.value()
            r = self.ramp.currentText()
            if r != c.ramp:
                c.ramp = r
                c.ramp_in, c.ramp_out = c.in_point, c.out_point   # the ramp spans the clip as it is now
        c.voice_fx = self.voice_fx.currentText()
        c.reverb = self.reverb.value() / 100.0
        c.bass, c.treble = float(self.bass.value()), float(self.treble.value())
        if self.where in ("main", "overlay"):
            c.mask = self.mask_shape.currentText()
            c.mask_mode = self.mask_mode.currentText()
            if self.mask_x not in keyed: c.mask_x = self.mask_x.value() / 100
            if self.mask_y not in keyed: c.mask_y = self.mask_y.value() / 100
            c.mask_w, c.mask_h = self.mask_w.value() / 100, self.mask_h.value() / 100
            c.mask_amount, c.mask_feather = self.mask_amt.value() / 100, self.mask_feather.value() / 100
            self._mask_rows_on(c.mask != "None")
            if self.where == "main" and c.kind in ("video", "image"):
                c.reframe = self.rf_on.isChecked()
                if self.rf_x not in keyed: c.reframe_x = self.rf_x.value() / 100
                if self.rf_y not in keyed: c.reframe_y = self.rf_y.value() / 100
            if c.kind in ("video", "image"):
                was = c.bg_remove
                c.bg_remove = self.cut_on.isChecked()
                c.bg_color = BG_FILLS.get(self.cut_fill.currentText(), "") if self.where == "main" else c.bg_color
                if c.bg_remove and (not was or not E.has_cutout(c)):
                    QTimer.singleShot(0, lambda c_=c: self.window().ensure_cutout(c_))
                self._cut_status(c)
        if self.vol not in keyed:
            c.volume = self.vol.value() / 100.0
        self.vol_lbl.setText(f"{self.vol.value()}%")
        c.muted = self.mute.isChecked()
        c.denoise = self.denoise.value() / 100.0
        c.voice_enhance = self.enhance.isChecked()
        self.denoise_lbl.setText("Off" if c.denoise <= 0 else f"{self.denoise.value()}%")
        c.fade_in, c.fade_out = self.fin.value(), self.fout.value()
        c.brightness, c.contrast, c.saturation = self.bright.value(), self.contrast.value(), self.sat.value()
        c.grayscale = self.gray.isChecked()
        c.rotation = self.rot.currentIndex() * 90
        c.flip_h = self.flip.isChecked()
        if self.where == "main":
            c.transition = E.TRANSITIONS.get(self.trans.currentText(), "none")
            c.transition_duration = self.trans_d.value()
        else:
            c.start = self.start_s.value()
        if self.where in ("overlay", "text"):
            if self.pip_x not in keyed: c.pip_x = self.pip_x.value() / 100
            if self.pip_y not in keyed: c.pip_y = self.pip_y.value() / 100
            if self.opac not in keyed: c.opacity = self.opac.value() / 100
        if self.where == "overlay":
            if self.pip_s not in keyed: c.pip_scale = self.pip_s.value() / 100
        if self.where in ("main", "overlay"):
            it = self.looks.currentItem()
            c.filter = it.data(Qt.UserRole) if it else "None"
            c.filter_strength = self.fstrength.value() / 100.0
            self.fstrength_lbl.setText(f"{self.fstrength.value()}%")
        if self.where == "main":
            if self.zoom_s not in keyed: c.zoom = self.zoom_s.value() / 100
            if self.panx not in keyed: c.pan_x = self.panx.value() / 100
            if self.pany not in keyed: c.pan_y = self.pany.value() / 100
        if self.where == "overlay":
            c.chroma_key = self.key_on.isChecked()
            c.key_similarity = self.key_sim.value() / 100.0
            c.key_blend = self.key_blend.value() / 100.0
            for w in (self.key_col, self.key_sim, self.key_blend):
                w.setEnabled(c.chroma_key)
        # moving a keyframed control sets (or adds) the keyframe at the playhead
        if sender in keyed:
            prop, to, _frm = keyed[sender]
            keys = c.keyframes.setdefault(prop, [])
            keys[:] = [k for k in keys if abs(k[0] - self.local_t) >= 0.04]
            keys.append([round(self.local_t, 3), to(sender.value()), "smooth"])
            keys.sort(key=lambda k: k[0])
            self.kf_btns[sender].setChecked(True)
        if self.where == "text":
            c.font, c.bold = self.tfont.currentText(), self.tbold.isChecked()
            c.outline, c.shadow = self.toutline.value(), self.tshadow.isChecked()
            c.text_anim = E.TEXT_ANIMS.get(self.tanim.currentText(), "none")
        c.text = self.text.toPlainText()
        c.text_size = self.tsize.value()
        c.text_pos = self.tpos.currentText()
        c.text_box = self.tbox.isChecked()
        self.len_lbl.setText(fmt_time(c.duration))
        self.changed.emit()


# =========================================================================== export dialog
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


class ScopeView(QWidget):
    """Draws one colour scope (image + its scale)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mode = "Waveform"
        self.img = None
        self.hist = None
        self.setMinimumSize(360, 220)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(10, 11, 13))
        W, H = self.width(), self.height()
        m = 34
        r = QRectF(m, 10, W - m - 10, H - 30)
        p.setFont(QFont(UI_FONT, 8))
        if self.mode == "Vectorscope":
            side = min(r.width(), r.height())
            r = QRectF(r.center().x() - side / 2, r.center().y() - side / 2, side, side)
            if self.img is not None:
                p.drawImage(r, self.img)
            p.setPen(QPen(QColor(90, 95, 105), 1))
            p.drawEllipse(r)
            p.drawEllipse(r.adjusted(side * .25, side * .25, -side * .25, -side * .25))
            p.drawLine(QPointF(r.left(), r.center().y()), QPointF(r.right(), r.center().y()))
            p.drawLine(QPointF(r.center().x(), r.top()), QPointF(r.center().x(), r.bottom()))
            # skin-tone line: faces sit along it whatever the skin colour
            import math
            a = math.radians(123)
            p.setPen(QPen(QColor(230, 170, 120, 170), 1, Qt.DashLine))
            p.drawLine(r.center(), QPointF(r.center().x() + math.cos(a) * side / 2, r.center().y() - math.sin(a) * side / 2))
            for name, (cb, cr) in SCOPE_TARGETS.items():
                x = r.center().x() + cb * side
                y = r.center().y() - cr * side
                p.setPen(QPen(QColor(200, 205, 215), 1)); p.setBrush(Qt.NoBrush)
                p.drawRect(QRectF(x - 5, y - 5, 10, 10))
                p.drawText(QPointF(x + 7, y + 4), name)
            p.setPen(QColor(150, 155, 165))
            p.drawText(QRectF(0, H - 18, W, 16), Qt.AlignCenter, "Colour: the further out, the more saturated. "
                                                                    "Skin should sit on the dashed line.")
            return
        if self.mode == "Histogram":
            if self.hist is not None:
                import numpy as np
                sq = {k: np.sqrt(v) for k, v in self.hist.items()}      # square-root scale: big flat areas
                mx = max(1.0, float(max(np.percentile(v, 99) for v in sq.values())) * 1.15)   # don't flatten the rest
                for name, col in (("Y", QColor(220, 220, 220, 120)), ("R", QColor(255, 70, 70, 170)),
                                  ("G", QColor(70, 230, 90, 170)), ("B", QColor(80, 140, 255, 190))):
                    h = sq[name]
                    path = QPainterPath(QPointF(r.left(), r.bottom()))
                    for i, v in enumerate(h):
                        path.lineTo(r.left() + i / 255 * r.width(), r.bottom() - min(1.0, v / mx) * r.height())
                    path.lineTo(r.right(), r.bottom())
                    fill = QColor(col); fill.setAlpha(45 if name != "Y" else 60)
                    p.fillPath(path, fill)
                    p.setPen(QPen(col, 1.3)); p.drawPath(path)
            p.setPen(QColor(150, 155, 165))
            p.drawText(QPointF(r.left(), H - 6), "dark")
            p.drawText(QRectF(r.left(), H - 18, r.width(), 16), Qt.AlignRight, "bright")
            return
        if self.img is not None:
            p.drawImage(r, self.img)
        # 0..100 % scale (studio range)
        for pct in (0, 25, 50, 75, 100):
            y = r.bottom() - pct / 100 * r.height()
            p.setPen(QPen(QColor(80, 85, 95, 160), 1, Qt.DashLine if pct not in (0, 100) else Qt.SolidLine))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor(150, 155, 165))
            p.drawText(QRectF(0, y - 8, m - 4, 16), Qt.AlignRight | Qt.AlignVCenter, f"{pct}")
        if self.mode == "RGB parade":
            p.setPen(QPen(QColor(60, 64, 72), 1))
            for k in (1, 2):
                x = r.left() + r.width() * k / 3
                p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        p.setPen(QColor(150, 155, 165))
        p.drawText(QRectF(0, H - 18, W, 16), Qt.AlignCenter,
                   "Brightness across the picture (left to right). Above 100 = blown out, at 0 = crushed black."
                   if self.mode == "Waveform" else "Red, green and blue levels. Even heights = neutral colour.")


# where pure 75 % colours land on the vectorscope (Cb, Cr)
SCOPE_TARGETS = {}
for _n, (_r, _g, _b) in {"R": (.75, 0, 0), "Mg": (.75, 0, .75), "B": (0, 0, .75), "Cy": (0, .75, .75),
                         "G": (0, .75, 0), "Yl": (.75, .75, 0)}.items():
    SCOPE_TARGETS[_n] = (-0.1146 * _r - 0.3854 * _g + 0.5 * _b, 0.5 * _r - 0.4542 * _g - 0.0458 * _b)


def scope_data(rgb, mode: str):
    """(QImage or None, histograms or None) for an RGB uint8 picture (h, w, 3)."""
    import numpy as np
    from PySide6.QtGui import QImage
    rgb = rgb.astype(np.float32)
    h, w = rgb.shape[:2]
    R, G, B = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    Y = 0.2126 * R + 0.7152 * G + 0.0722 * B
    if mode == "Histogram":
        return None, {k: np.bincount(np.clip(v, 0, 255).astype(np.int32).ravel(), minlength=256)[:256].astype(np.float32)
                      for k, v in (("R", R), ("G", G), ("B", B), ("Y", Y))}
    if mode == "Vectorscope":
        N = 256
        cb = -0.1146 * R - 0.3854 * G + 0.5 * B
        cr = 0.5 * R - 0.4542 * G - 0.0458 * B
        x = np.clip((cb / 255 + 0.5) * (N - 1), 0, N - 1).astype(np.int32).ravel()
        y = np.clip((0.5 - cr / 255) * (N - 1), 0, N - 1).astype(np.int32).ravel()
        idx = y * N + x
        cnt = np.bincount(idx, minlength=N * N).astype(np.float32)
        col = np.stack([np.bincount(idx, weights=c.ravel(), minlength=N * N) for c in (R, G, B)], -1)
        col = col / np.maximum(cnt, 1)[:, None]
        mx = col.max(axis=1, keepdims=True)
        col = np.where(mx > 0, col / np.maximum(mx, 1) * 255, 0)       # the colour, at full brightness
        a = np.clip(np.log1p(cnt) / max(1e-6, np.log1p(cnt.max())) * 1.6, 0, 1)
        out = (np.clip(col * a[:, None] + 40 * a[:, None], 0, 255)).astype(np.uint8).reshape(N, N, 3)
        out = np.ascontiguousarray(out)
        return QImage(out.data, N, N, N * 3, QImage.Format_RGB888).copy(), None
    BINS = 200
    def trace(v, cols):
        xs = np.repeat(np.arange(v.shape[1])[None, :] * cols // v.shape[1], v.shape[0], 0).ravel()
        ys = (BINS - 1 - np.clip(v * (BINS - 1) / 255, 0, BINS - 1)).astype(np.int32).ravel()
        c = np.bincount(ys * cols + xs, minlength=BINS * cols).astype(np.float32).reshape(BINS, cols)
        return np.clip(np.log1p(c) / max(1e-6, np.log1p(np.percentile(c[c > 0], 99) if (c > 0).any() else 1)), 0, 1)
    if mode == "RGB parade":
        cols = max(60, min(240, w // 3))
        parts = []
        for v, tint in ((R, (255, 80, 80)), (G, (80, 235, 100)), (B, (90, 150, 255))):
            t = trace(v, cols)
            parts.append(np.stack([t * tint[0], t * tint[1], t * tint[2]], -1))
        img = np.concatenate(parts, axis=1)
    else:
        cols = max(120, min(480, w))
        t = trace(Y, cols)
        img = np.stack([t * 150, t * 255, t * 160], -1)
    img = np.ascontiguousarray(np.clip(img, 0, 255).astype(np.uint8))
    return QImage(img.data, img.shape[1], img.shape[0], img.shape[1] * 3, QImage.Format_RGB888).copy(), None


class ScopesWindow(QDialog):
    """Colour scopes of what the preview shows (follows playback and edits)."""
    MODES = ("Waveform", "RGB parade", "Vectorscope", "Histogram")

    def __init__(self, win):
        super().__init__(win, Qt.Tool)
        self.win = win
        self.setWindowTitle("Colour scopes")
        self.resize(560, 380)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.mode = QComboBox(); self.mode.addItems(self.MODES)
        self.mode.setCurrentText(win.settings.value("scope_mode", "Waveform"))
        self.mode.currentTextChanged.connect(self._mode)
        top.addWidget(QLabel("Scope")); top.addWidget(self.mode); top.addStretch(1)
        lay.addLayout(top)
        self.view = ScopeView(self)
        self.view.mode = self.mode.currentText()
        lay.addWidget(self.view, 1)
        self.timer = QTimer(self, interval=200, timeout=self.refresh)

    def _mode(self, m):
        self.view.mode = m
        self.win.settings.setValue("scope_mode", m)
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self.timer.start(); self.refresh()

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def refresh(self):
        rgb = self.win.preview_rgb()
        if rgb is None:
            return
        try:
            self.view.img, self.view.hist = scope_data(rgb, self.view.mode)
        except Exception as ex:
            log(f"scopes: {ex}")
            return
        self.view.update()


class CaptionsDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("Auto captions")
        self.setMinimumWidth(440)
        f = QFormLayout(self)
        intro = QLabel("ClipForge listens to the speech in your timeline and writes captions on a new "
                       "<b>Captions</b> track. Everything runs on your PC — nothing is uploaded.")
        intro.setWordWrap(True)
        f.addRow(intro)
        self.style = QComboBox(); self.style.addItems(S.CAPTION_STYLES.keys())
        last = win.settings.value("caption_style", "")
        if last in S.CAPTION_STYLES:
            self.style.setCurrentText(last)
        f.addRow("Style", self.style)
        self.lang = QComboBox(); self.lang.addItems(S.LANGUAGES.keys()); f.addRow("Language", self.lang)
        self.model = QComboBox(); self.model.addItems(S.MODELS.keys()); f.addRow("Speed", self.model)
        self.note = QLabel(); self.note.setWordWrap(True); self.note.setStyleSheet("color:#8a93a6;")
        f.addRow(self.note)
        self.model.currentTextChanged.connect(self._note)
        self._note()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Create captions")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _note(self, *_):
        name = S.MODELS[self.model.currentText()]
        if S.model_ready(name):
            self.note.setText("Speech model is installed. Music on the background-music bed is ignored.")
        else:
            self.note.setText("The first time, the speech model is downloaded once "
                              f"({self.model.currentText().split(', ')[-1].rstrip(')')}). After that it works offline.")

    def values(self):
        return self.style.currentText(), S.LANGUAGES[self.lang.currentText()], S.MODELS[self.model.currentText()]


class TextEditDialog(QDialog):
    """Edit by text: the timeline's speech as a transcript. Delete words, and the video is cut to match."""
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Edit by text")
        self.setWindowFlag(Qt.Tool, True)
        self.resize(760, 620)
        self.words = []           # [(start, end, text)] in timeline time
        self.removed = set()
        self.pos = []             # [(char start, char end)] of each word in the text
        self.sig = None
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.lang = QComboBox(); self.lang.addItems(S.LANGUAGES.keys())
        self.model = QComboBox(); self.model.addItems(S.MODELS.keys())
        self.go = QPushButton("Transcribe"); self.go.clicked.connect(self.transcribe)
        top.addWidget(QLabel("Language")); top.addWidget(self.lang, 1)
        top.addWidget(QLabel("Accuracy")); top.addWidget(self.model, 1); top.addWidget(self.go)
        lay.addLayout(top)
        self.hint = QLabel("Select words and press Delete — they are crossed out. Click <b>Cut the video</b> and the "
                           "video, captions and other tracks are cut to match. Click a word to jump there.")
        self.hint.setWordWrap(True); self.hint.setStyleSheet("color:#8a93a6;")
        lay.addWidget(self.hint)
        self.view = QTextEdit()
        self.view.setReadOnly(True)
        self.view.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.view.setStyleSheet("QTextEdit { font-size:16px; line-height:150%; padding:10px; }")
        self.view.installEventFilter(self)
        self.view.viewport().installEventFilter(self)
        self.view.cursorPositionChanged.connect(self._clicked)
        lay.addWidget(self.view, 1)
        bot = QHBoxLayout()
        self.del_b = QPushButton(make_icon("delete"), "  Delete selected words"); self.del_b.clicked.connect(self.delete_selection)
        self.fill_b = QPushButton("Mark all um / uh"); self.fill_b.clicked.connect(self.mark_fillers)
        self.keep_b = QPushButton("Keep selected"); self.keep_b.clicked.connect(self.restore_selection)
        self.info = QLabel(""); self.info.setWordWrap(True); self.info.setStyleSheet("color:#8a93a6;")
        self.apply_b = QPushButton("  Cut the video"); self.apply_b.setIcon(make_icon("split", "#ffffff"))
        self.apply_b.setStyleSheet(f"QPushButton {{ background:{ACCENT}; color:white; padding:6px 16px; border-radius:6px; }}"
                                   "QPushButton:disabled { background:#3a3e48; color:#8a93a6; }")
        self.apply_b.clicked.connect(self.apply)
        for b in (self.del_b, self.keep_b, self.fill_b):
            bot.addWidget(b)
        bot.addWidget(self.info, 1); bot.addWidget(self.apply_b)
        lay.addLayout(bot)
        self.timer = QTimer(self, interval=150, timeout=self._follow)
        self.timer.start()
        self._cur = -1
        self._update_info()

    # ---- transcript
    @staticmethod
    def signature(project):
        return repr([(c.path, round(c.in_point, 3), round(c.out_point, 3), round(c.speed, 3), round(c.gap_before, 3))
                     for c in project.clips])

    def transcribe(self):
        lang = S.LANGUAGES.get(self.lang.currentText())
        model = S.MODELS.get(self.model.currentText(), "base")
        proj = copy.deepcopy(self.win.project)
        sig = self.signature(proj)

        def work(progress, cancel):
            progress(0.0, "Collecting the speech from your timeline…")
            path = S.voice_mix(proj, cancel)
            samples = S.load_audio(path)
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)
            return S.transcribe(samples, model, lang, progress, cancel, fillers=True)

        def done(r):
            self.set_words(r[0], sig)
        self.win.run_bg("Transcribe", work, done)

    def set_words(self, words, sig):
        self.words, self.removed, self.sig = list(words), set(), sig
        self.win._transcript = (self.words, sig)
        self._render()

    def _render(self):
        from PySide6.QtGui import QTextCursor, QTextCharFormat
        self.view.blockSignals(True)
        self.view.clear()
        cur = self.view.textCursor()
        normal = QTextCharFormat(); normal.setForeground(QColor("#e6e9ef"))
        gone = QTextCharFormat(); gone.setForeground(QColor("#ff6b6b")); gone.setFontStrikeOut(True)
        gone.setBackground(QColor(255, 80, 80, 40))
        filler = QTextCharFormat(); filler.setForeground(QColor("#ffc24a"))
        self.pos = []
        for i, (a, b, t) in enumerate(self.words):
            if i:
                gap = a - self.words[i - 1][1]
                cur.insertText("\n\n" if gap > 1.5 else ("  ·  " if gap > 0.7 else " "), normal)
            st = cur.position()
            fmt = gone if i in self.removed else (filler if S._bare(t) in S.FILLERS else normal)
            cur.insertText(t, fmt)
            self.pos.append((st, cur.position()))
        if not self.words:
            cur.insertText("No transcript yet — click Transcribe. (The first time, the speech model is downloaded.)", normal)
        self.view.blockSignals(False)
        self._update_info()

    def _update_info(self):
        n = len(self.removed)
        secs = sum(b - a for a, b in S.text_cut_spans(self.words, self.removed)) if n else 0.0
        self.info.setText(f"{n} word{'s' if n != 1 else ''} out\n{secs:.1f} s will be cut" if n else
                          (f"{len(self.words)} words" if self.words else ""))
        self.apply_b.setEnabled(n > 0)
        changed = self.sig is not None and self.sig != self.signature(self.win.project)
        if changed and self.words:
            self.hint.setText("<b>The timeline has changed since this transcript was made.</b> Click Transcribe "
                              "again before cutting, so the words line up with the video.")
            self.apply_b.setEnabled(False)

    def _selected_words(self):
        c = self.view.textCursor()
        a, b = c.selectionStart(), c.selectionEnd()
        if a == b:
            return []
        return [i for i, (s0, e0) in enumerate(self.pos) if e0 > a and s0 < b]

    def delete_selection(self):
        sel = self._selected_words()
        if not sel:
            return
        self.removed |= set(sel)
        self._render()

    def restore_selection(self):
        sel = self._selected_words()
        self.removed -= set(sel) if sel else set(self.removed)
        self._render()

    def mark_fillers(self):
        self.removed |= {i for i, w in enumerate(self.words) if S._bare(w[2]) in S.FILLERS}
        self._render()

    def eventFilter(self, obj, ev):
        if ev.type() == ev.Type.KeyPress and ev.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selection()
            return True
        return super().eventFilter(obj, ev)

    def _clicked(self):
        c = self.view.textCursor()
        if c.hasSelection() or not self.words:
            return
        p = c.position()
        for i, (s0, e0) in enumerate(self.pos):
            if s0 <= p <= e0:
                self.win.pause()
                self.win.seek(self.words[i][0])
                return

    def _follow(self):
        """Highlight the word being spoken at the playhead."""
        if not self.words or not self.isVisible():
            return
        t = self.win.t
        i = next((k for k, (a, b, _w) in enumerate(self.words) if a - 0.05 <= t < b + 0.05), -1)
        if i == self._cur:
            return
        self._cur = i
        sels = []
        if i >= 0:
            from PySide6.QtGui import QTextCursor
            es = QTextEdit.ExtraSelection()
            cur = QTextCursor(self.view.document())
            cur.setPosition(self.pos[i][0]); cur.setPosition(self.pos[i][1], QTextCursor.KeepAnchor)
            es.cursor = cur
            es.format.setBackground(QColor(ACCENT))
            es.format.setForeground(QColor("#ffffff"))
            sels.append(es)
            if self.win.playing:
                vc = QTextCursor(cur); vc.clearSelection()
                self.view.blockSignals(True); self.view.setTextCursor(vc); self.view.ensureCursorVisible()
                self.view.blockSignals(False)
        self.view.setExtraSelections(sels)

    def apply(self):
        spans = S.text_cut_spans(self.words, self.removed)
        results = S.spans_to_clip_cuts(self.win.project, spans)
        if not results:
            QMessageBox.information(self, "Edit by text", "Those words are not on the main track, so there is nothing "
                                    "to cut there. (Edit by text cuts the main track; the other tracks move with it.)")
            return
        self.win.apply_silence_cuts(results)
        self.set_words(S.shift_words(self.words, spans), self.signature(self.win.project))
        removed, cuts, _f = getattr(self.win, "_last_silence", (0, 0, 0))
        self.info.setText(f"Cut {removed:.1f} s — Ctrl+Z in the main window undoes it")


class SilenceDialog(QDialog):
    def __init__(self, win, n):
        super().__init__(win)
        self.setWindowTitle("Remove silences & filler words")
        self.setMinimumWidth(440)
        f = QFormLayout(self)
        intro = QLabel(f"Cuts the quiet pauses out of {'the selected clip' if n == 1 else f'{n} clips'}. "
                       "Everything after moves up so there are no gaps. Ctrl+Z undoes it.")
        intro.setWordWrap(True)
        f.addRow(intro)
        self.db = QSlider(Qt.Horizontal); self.db.setRange(-60, -20); self.db.setValue(-38)
        self.db_lbl = QLabel()
        row = QHBoxLayout(); row.setContentsMargins(0, 0, 0, 0); row.addWidget(self.db); row.addWidget(self.db_lbl)
        w = QWidget(); w.setLayout(row)
        self.db.setToolTip("Sounds quieter than this count as silence. Raise it if there is background noise.")
        f.addRow("Quieter than", w)
        self.db.valueChanged.connect(lambda v: self.db_lbl.setText(f"{v} dB"))
        self.db_lbl.setText(f"{self.db.value()} dB")
        self.minlen = QDoubleSpinBox(); self.minlen.setRange(0.2, 5); self.minlen.setSingleStep(0.1)
        self.minlen.setValue(0.6); self.minlen.setSuffix(" s")
        f.addRow("Pause longer than", self.minlen)
        self.pad = QDoubleSpinBox(); self.pad.setRange(0, 0.5); self.pad.setSingleStep(0.05)
        self.pad.setValue(0.12); self.pad.setSuffix(" s")
        self.pad.setToolTip("Breathing room kept around speech so words aren't clipped")
        f.addRow("Keep around speech", self.pad)
        self.fillers = QCheckBox("Also cut filler words (um, uh, erm…)")
        self.fillers.setToolTip("Uses offline speech recognition (downloads a 140 MB model the first time)")
        f.addRow(self.fillers)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Remove")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        f.addRow(bb)

    def values(self):
        return float(self.db.value()), self.minlen.value(), self.pad.value(), self.fillers.isChecked()


PRESET_CARDS = [  # (preset name, card label, icon)
    ("YouTube 1080p", "YouTube", "p_youtube"), ("YouTube 4K", "YouTube 4K", "p_4k"),
    ("TikTok / Reels / Shorts", "TikTok · Reels\nShorts", "p_vertical"),
    ("Instagram post (4:5)", "Instagram\n4:5", "p_portrait"), ("Instagram square", "Instagram\nsquare", "p_square"),
    ("WhatsApp / small file", "WhatsApp", "p_whatsapp"), ("Animated GIF", "GIF", "p_gif"),
    ("Audio only (MP3)", "MP3 audio", "p_mp3"), ("Custom", "Custom", "p_custom"),
]
SIZE_LIMITS = {"No limit": 0, "WhatsApp (16 MB)": 16, "Discord (10 MB)": 10, "Email (25 MB)": 25,
               "Discord Nitro (500 MB)": 500, "Custom size…": -1}

EXPORT_PRESETS = {
    # name: (format, resolution key or None = keep canvas, fps or None, quality)
    "Custom": None,
    "YouTube 1080p": ("MP4 (H.264)", "1080p  (1920×1080)", 30, "High"),
    "YouTube 4K": ("MP4 (H.264)", "4K  (3840×2160)", 30, "High"),
    "TikTok / Reels / Shorts": ("MP4 (H.264)", "Vertical 9:16  (1080×1920)", 30, "High"),
    "Instagram post (4:5)": ("MP4 (H.264)", "Portrait 4:5  (1080×1350)", 30, "High"),
    "Instagram square": ("MP4 (H.264)", "Square 1:1  (1080×1080)", 30, "High"),
    "WhatsApp / small file": ("MP4 (H.264)", "720p  (1280×720)", 30, "Small file"),
    "Animated GIF": ("GIF", "480p  (854×480)", 15, "Balanced"),
    "Audio only (MP3)": ("MP3 (audio)", None, None, "Balanced"),
}


class ExportDialog(QDialog):
    """Pick where the video is going (one click), then fine-tune. Shows the expected file size."""

    def __init__(self, project: E.Project, parent=None, gpus=None):
        super().__init__(parent)
        self.setWindowTitle("Export video")
        self.setMinimumWidth(600)
        self.project = project
        self._applying = False
        outer = QVBoxLayout(self); outer.setSpacing(12)
        hd = QLabel("Where is the video going?"); hd.setStyleSheet("font-size:15px; font-weight:700; color:#eef0f4;")
        outer.addWidget(hd)
        grid_w = QWidget(); from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout(grid_w); grid.setContentsMargins(0, 0, 0, 0); grid.setSpacing(8)
        self.cards = {}
        self._card_group = QButtonGroup(self); self._card_group.setExclusive(True)
        for i, (name, label, icon) in enumerate(PRESET_CARDS):
            b = QToolButton(); b.setText(label); b.setIcon(make_icon(icon)); b.setIconSize(QSize(26, 26))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); b.setCheckable(True)
            b.setMinimumSize(96, 76); b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setCursor(Qt.PointingHandCursor); b.setToolTip(name)
            b.setStyleSheet("QToolButton { background:#24272e; border:1px solid #353943; border-radius:10px;"
                            " color:#dfe3ea; font-size:12px; padding:4px; }"
                            "QToolButton:hover { background:#2c3039; border-color:#4a505d; }"
                            f"QToolButton:checked {{ background:#22324f; border:2px solid {ACCENT}; color:white; }}")
            b.clicked.connect(lambda _=False, n=name: self.preset.setCurrentText(n))
            self._card_group.addButton(b)
            grid.addWidget(b, i // 5, i % 5)
            self.cards[name] = b
        outer.addWidget(grid_w)

        box = QFrame(); box.setStyleSheet("QFrame#exbox { background:#1d1f25; border-radius:10px; }")
        box.setObjectName("exbox")
        f = QFormLayout(box); f.setContentsMargins(14, 12, 14, 12); f.setVerticalSpacing(8)
        self.preset = QComboBox(); self.preset.addItems(EXPORT_PRESETS.keys()); self.preset.setVisible(False)
        self.fmt = QComboBox(); self.fmt.addItems(E.FORMATS.keys()); f.addRow("Format", self.fmt)
        self.res = QComboBox(); self.res.addItems(RESOLUTIONS.keys())
        cur = next((k for k, v in RESOLUTIONS.items() if v == (project.width, project.height)), None)
        if cur: self.res.setCurrentText(cur)
        f.addRow("Resolution", self.res)
        self.fps = QComboBox(); self.fps.addItems(["15", "24", "25", "30", "50", "60"])
        self.fps.setCurrentText(str(project.fps)); f.addRow("Frame rate", self.fps)
        self.q = QComboBox(); self.q.addItems(E.QUALITY.keys()); self.q.setCurrentText("Balanced")
        f.addRow("Quality", self.q)
        self.codec = QComboBox()
        self.codec.addItems(["H.264 — plays everywhere", "H.265 — about half the size"])
        self.codec.setToolTip("H.265 (HEVC) makes much smaller files at the same quality. Plays on phones, "
                              "Windows 10/11, YouTube and most TVs; some older players can't open it.")
        self._hevc_ok = E.has_encoder("libx265") or any(
            E.has_encoder(E.GPU_ENCODERS.get(g, "").replace("h264_", "hevc_")) for g in (gpus or []))
        if not self._hevc_ok:
            self.codec.model().item(1).setEnabled(False)
        f.addRow("Codec", self.codec)
        lim = QWidget(); ll = QHBoxLayout(lim); ll.setContentsMargins(0, 0, 0, 0)
        self.limit = QComboBox(); self.limit.addItems(SIZE_LIMITS.keys())
        self.limit.setToolTip("Keeps the file under this size (the quality is lowered to fit)")
        self.limit_mb = QDoubleSpinBox(); self.limit_mb.setRange(1, 4000); self.limit_mb.setValue(50)
        self.limit_mb.setSuffix(" MB"); self.limit_mb.setVisible(False)
        ll.addWidget(self.limit, 1); ll.addWidget(self.limit_mb)
        f.addRow("Size limit", lim)
        self.loud = QComboBox(); self.loud.addItems(E.LOUDNESS.keys())
        cur_l = next((k for k, v in E.LOUDNESS.items() if abs(v - project.loudness) < 0.05), "Off")
        self.loud.setCurrentText(cur_l)
        self.loud.setToolTip("Makes the whole video as loud as the platform expects, so it isn't quiet "
                             "next to other videos (and isn't turned down by YouTube / TikTok)")
        f.addRow("Loudness", self.loud)
        self.enc = QComboBox()
        gpus = list(gpus or [])
        self.enc.addItem("Auto (fastest available)" if gpus else "CPU (x264)")
        for g in gpus:
            self.enc.addItem("GPU: " + g)
        if gpus:
            self.enc.addItem("CPU (x264)")
        self.enc.setToolTip("Graphics-card encoding (and decoding) is several times faster. "
                            "If it fails, ClipForge automatically retries on the CPU.")
        f.addRow("Encoder", self.enc)
        self.gpu_note = QLabel("No graphics-card encoder found — using the CPU." if not gpus else
                               f"Graphics card found: {', '.join(gpus)}")
        self.gpu_note.setStyleSheet("color:#8a93a6;")
        f.addRow("", self.gpu_note)
        self.blur = QCheckBox("Fill the empty bars with a blurred copy of the video")
        f.addRow("", self.blur)
        outer.addWidget(box)
        self.info = QLabel(); self.info.setWordWrap(True); self.info.setStyleSheet("color:#aab1bf;")
        outer.addWidget(self.info)
        self.bg = QCheckBox("Keep editing while it exports")
        self.bg.setChecked(True)
        self.bg.setToolTip("The export runs in the background with its progress in the status bar")
        outer.addWidget(self.bg)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok = bb.button(QDialogButtonBox.Ok); ok.setText("Export…"); ok.setIcon(make_icon("export", "#ffffff"))
        ok.setStyleSheet(f"QPushButton {{ background:{ACCENT}; color:white; border:none; font-weight:600; padding:7px 22px; }}"
                         "QPushButton:hover { background:#6a9dff; }")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        outer.addWidget(bb)
        self.gpus = gpus
        self.preset.currentTextChanged.connect(self._preset)
        for w in (self.fmt, self.res, self.fps, self.q, self.codec, self.limit):
            w.currentTextChanged.connect(self._info)
        for w in (self.fmt, self.res, self.fps, self.q, self.codec):
            w.activated.connect(lambda *_: self.preset.setCurrentText("Custom") if not self._applying else None)
        self.limit_mb.valueChanged.connect(self._info)
        self.cards["Custom"].setChecked(True)
        self._info()

    def _preset(self, name):
        if name in self.cards:
            self.cards[name].setChecked(True)
        p = EXPORT_PRESETS.get(name)
        if not p:
            return
        self._applying = True
        fmt, res, fps, q = p
        self.fmt.setCurrentText(fmt)
        if res:
            self.res.setCurrentText(res)
        if fps:
            self.fps.setCurrentText(str(fps))
        self.q.setCurrentText(q)
        self.limit.setCurrentText("WhatsApp (16 MB)" if name.startswith("WhatsApp") else "No limit")
        if name.startswith(("YouTube", "TikTok", "Instagram", "WhatsApp")):
            self.loud.setCurrentText("YouTube / TikTok / Instagram (−14 LUFS)")
        self._applying = False
        self._info()

    def _mismatch(self):
        w, h = RESOLUTIONS[self.res.currentText()]
        pw, ph = self.project.width, self.project.height
        return abs(w / h - pw / ph) > 0.05

    def _info(self, *_):
        fmt = self.fmt.currentText()
        audio = fmt == "MP3 (audio)"
        h26x = "libx264" in (E.FORMATS[fmt]["v"] or [])
        for wdg in (self.res, self.fps, self.q, self.enc):
            wdg.setEnabled(not audio)
        self.codec.setEnabled(h26x and self._hevc_ok)
        if not h26x:
            self.codec.setCurrentIndex(0)
        self.limit.setEnabled(not audio and fmt != "GIF")
        self.limit_mb.setVisible(self.limit.currentText() == "Custom size…")
        mism = self._mismatch() and not audio
        self.blur.setVisible(mism)
        if mism and not self.blur.isChecked() and self.project.bg_fill != "blur":
            self.blur.setChecked(True)
        probe = copy.copy(self.project)
        w, h = RESOLUTIONS[self.res.currentText()]
        probe.width, probe.height, probe.fps = w, h, int(self.fps.currentText())
        mb = E.estimate_mb(probe, fmt, self.q.currentText(), self.target_mb(), self.hevc())
        size = f"{mb:.0f} MB" if mb >= 10 else f"{mb:.1f} MB"
        txt = (f"Length {fmt_time(self.project.duration, False)}  ·  {len(self.project.clips)} clip(s)  ·  "
               f"about <b>{size}</b>")
        tm = self.target_mb()
        if tm > 0 and self.project.duration > 0:
            kb = E.video_kbps_for_size(tm, self.project.duration)
            if kb < 700:
                txt += "<br><span style='color:#ffb020'>That size limit is tight for this length: the picture will be soft. Try 720p.</span>"
        self.info.setText(txt)

    def loudness(self) -> float:
        return E.LOUDNESS.get(self.loud.currentText(), 0.0)

    def encoder(self) -> str:
        t = self.enc.currentText()
        if t.startswith("GPU: "):
            return E.GPU_ENCODERS.get(t[5:], "")
        if t.startswith("Auto") and self.gpus:
            return E.GPU_ENCODERS.get(self.gpus[0], "")
        return ""

    def hevc(self) -> bool:
        return self.codec.isEnabled() and self.codec.currentIndex() == 1

    def target_mb(self) -> float:
        if not self.limit.isEnabled():
            return 0.0
        v = SIZE_LIMITS.get(self.limit.currentText(), 0)
        return float(self.limit_mb.value()) if v < 0 else float(v)

    def fill_blur(self) -> bool:
        return self.blur.isVisible() and self.blur.isChecked()

    def background(self) -> bool:
        return self.bg.isChecked()

    def values(self):
        w, h = RESOLUTIONS[self.res.currentText()]
        return self.fmt.currentText(), w, h, int(self.fps.currentText()), self.q.currentText()


class ExportProgress(QWidget):
    """Export progress in the status bar (same calls as QProgressDialog), so editing can go on."""
    canceled = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        h = QHBoxLayout(self); h.setContentsMargins(0, 0, 4, 0); h.setSpacing(8)
        self.lbl = QLabel("Exporting…"); self.lbl.setStyleSheet("color:#c9ceda;")
        self.bar = QProgressBar(); self.bar.setRange(0, 1000); self.bar.setFixedWidth(180); self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.bar.setStyleSheet(f"QProgressBar {{ background:#2c2f38; border:none; border-radius:4px; }}"
                               f"QProgressBar::chunk {{ background:{ACCENT}; border-radius:4px; }}")
        self.btn = QToolButton(); self.btn.setIcon(make_icon("close")); self.btn.setAutoRaise(True)
        self.btn.setToolTip("Cancel the export"); self.btn.clicked.connect(self.canceled.emit)
        h.addWidget(self.lbl); h.addWidget(self.bar); h.addWidget(self.btn)

    def setValue(self, v):
        self.bar.setValue(int(v))

    def setLabelText(self, t):
        self.lbl.setText(t.replace("\n", "  ·  ", 1))

    def close(self):
        self.setParent(None); self.deleteLater()
        return True


# =========================================================================== main window
# =========================================================================== crop dialog
class CropCanvas(QWidget):
    """Shows a frame and a draggable crop rectangle (corners, edges, or drag inside to move)."""
    changed = Signal()

    def __init__(self, pm: QPixmap):
        super().__init__()
        self.pm = pm
        self.rect_n = [0.0, 0.0, 1.0, 1.0]      # x0, y0, x1, y1 as fractions of the frame
        self.ratio = None                        # width / height in pixels, or None = free
        self._drag = None
        self.setMinimumSize(560, 340)
        self.setMouseTracking(True)

    def img_rect(self):
        w, h = max(1, self.pm.width()), max(1, self.pm.height())
        sc = min((self.width() - 24) / w, (self.height() - 24) / h)
        return QRectF((self.width() - w * sc) / 2, (self.height() - h * sc) / 2, w * sc, h * sc)

    def crop_rect(self):
        ir = self.img_rect()
        x0, y0, x1, y1 = self.rect_n
        return QRectF(ir.left() + x0 * ir.width(), ir.top() + y0 * ir.height(),
                      (x1 - x0) * ir.width(), (y1 - y0) * ir.height())

    def set_ratio(self, ratio):
        """Largest centred rectangle with this aspect ratio (None = whole frame)."""
        self.ratio = ratio
        if ratio is None:
            self.rect_n = [0.0, 0.0, 1.0, 1.0]
        else:
            iw, ih = self.pm.width(), self.pm.height()
            w, h = iw, iw / ratio
            if h > ih:
                h, w = ih, ih * ratio
            fw, fh = w / iw, h / ih
            self.rect_n = [(1 - fw) / 2, (1 - fh) / 2, (1 + fw) / 2, (1 + fh) / 2]
        self.update(); self.changed.emit()

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(16, 17, 20))
        ir = self.img_rect()
        p.drawPixmap(ir, self.pm, QRectF(self.pm.rect()))
        cr = self.crop_rect()
        outside = QPainterPath(); outside.addRect(ir)
        inner = QPainterPath(); inner.addRect(cr)
        p.fillPath(outside.subtracted(inner), QColor(0, 0, 0, 160))
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        for k in (1, 2):
            p.drawLine(QPointF(cr.left() + cr.width() * k / 3, cr.top()), QPointF(cr.left() + cr.width() * k / 3, cr.bottom()))
            p.drawLine(QPointF(cr.left(), cr.top() + cr.height() * k / 3), QPointF(cr.right(), cr.top() + cr.height() * k / 3))
        p.setPen(QPen(Qt.white, 2)); p.setBrush(Qt.NoBrush); p.drawRect(cr)
        p.setPen(QPen(Qt.white, 5, Qt.SolidLine, Qt.FlatCap))
        L = 16
        for (x, y, dx, dy) in ((cr.left(), cr.top(), 1, 1), (cr.right(), cr.top(), -1, 1),
                               (cr.left(), cr.bottom(), 1, -1), (cr.right(), cr.bottom(), -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + L * dx, y)); p.drawLine(QPointF(x, y), QPointF(x, y + L * dy))

    def _hit(self, pos):
        cr = self.crop_rect(); m = 12
        l = abs(pos.x() - cr.left()) < m; r = abs(pos.x() - cr.right()) < m
        t = abs(pos.y() - cr.top()) < m; b = abs(pos.y() - cr.bottom()) < m
        inside_x = cr.left() - m < pos.x() < cr.right() + m
        inside_y = cr.top() - m < pos.y() < cr.bottom() + m
        edges = ""
        if l and inside_y: edges += "l"
        if r and inside_y and not l: edges += "r"
        if t and inside_x: edges += "t"
        if b and inside_x and not t: edges += "b"
        if edges:
            return edges
        return "move" if cr.contains(pos) else None

    def mousePressEvent(self, e):
        h = self._hit(e.position())
        if h:
            self._drag = (h, e.position(), list(self.rect_n))

    def mouseMoveEvent(self, e):
        pos = e.position()
        if not self._drag:
            h = self._hit(pos)
            cur = {None: Qt.ArrowCursor, "move": Qt.SizeAllCursor, "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor,
                   "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor, "lt": Qt.SizeFDiagCursor, "rb": Qt.SizeFDiagCursor,
                   "rt": Qt.SizeBDiagCursor, "lb": Qt.SizeBDiagCursor}.get(h, Qt.ArrowCursor)
            self.setCursor(cur)
            return
        h, p0, r0 = self._drag
        ir = self.img_rect()
        dx = (pos.x() - p0.x()) / ir.width(); dy = (pos.y() - p0.y()) / ir.height()
        x0, y0, x1, y1 = r0
        MIN = 0.05
        if h == "move":
            w, hh = x1 - x0, y1 - y0
            x0 = min(max(0.0, x0 + dx), 1 - w); y0 = min(max(0.0, y0 + dy), 1 - hh)
            x1, y1 = x0 + w, y0 + hh
        else:
            if "l" in h: x0 = min(max(0.0, x0 + dx), x1 - MIN)
            if "r" in h: x1 = max(min(1.0, x1 + dx), x0 + MIN)
            if "t" in h: y0 = min(max(0.0, y0 + dy), y1 - MIN)
            if "b" in h: y1 = max(min(1.0, y1 + dy), y0 + MIN)
            if self.ratio:
                iw, ih = self.pm.width(), self.pm.height()
                if h in ("t", "b"):        # height drives width
                    w = (y1 - y0) * ih * self.ratio / iw
                    cx = (x0 + x1) / 2
                    w = min(w, 1.0)
                    x0, x1 = max(0.0, min(cx - w / 2, 1 - w)), 0
                    x1 = x0 + w
                    y_h = w * iw / self.ratio / ih
                    if "t" in h: y0 = y1 - y_h
                    else: y1 = y0 + y_h
                else:                      # width drives height
                    hh = (x1 - x0) * iw / self.ratio / ih
                    if hh > 1.0:
                        hh = 1.0
                        w = hh * ih * self.ratio / iw
                        if "l" in h: x0 = x1 - w
                        else: x1 = x0 + w
                    if "t" in h:
                        y0 = y1 - hh
                    else:
                        y1 = y0 + hh
                    if y0 < 0: y0, y1 = 0.0, hh
                    if y1 > 1: y0, y1 = 1 - hh, 1.0
        self.rect_n = [x0, y0, x1, y1]
        self.update(); self.changed.emit()

    def mouseReleaseEvent(self, _e):
        self._drag = None


class CropDialog(QDialog):
    RATIOS = {"Free": None, "Original": "orig", "16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1.0, "4:3": 4 / 3,
              "3:4": 3 / 4, "4:5": 4 / 5, "21:9": 21 / 9}

    def __init__(self, clip: E.Clip, pm: QPixmap, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Crop")
        self.resize(820, 600)
        lay = QVBoxLayout(self)
        self.canvas = CropCanvas(pm)
        self.canvas.rect_n = [clip.crop_l, clip.crop_t, 1 - clip.crop_r, 1 - clip.crop_b]
        lay.addWidget(self.canvas, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Aspect ratio"))
        self.ratio = QComboBox(); self.ratio.addItems(self.RATIOS.keys())
        self.ratio.currentTextChanged.connect(self._ratio)
        row.addWidget(self.ratio)
        reset = QPushButton("Reset"); reset.clicked.connect(lambda: (self.ratio.setCurrentText("Free"),
                                                                    self.canvas.set_ratio(None)))
        row.addWidget(reset)
        self.info = QLabel(); self.info.setStyleSheet("color:#9aa3b5;")
        row.addStretch(1); row.addWidget(self.info)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.canvas.changed.connect(self._info)
        self._info()

    def _ratio(self, key):
        r = self.RATIOS[key]
        if r == "orig":
            r = self.canvas.pm.width() / max(1, self.canvas.pm.height())
        self.canvas.set_ratio(r)

    def _info(self):
        x0, y0, x1, y1 = self.canvas.rect_n
        pw, ph = self.canvas.pm.width(), self.canvas.pm.height()
        self.info.setText(f"{int((x1 - x0) * pw)} × {int((y1 - y0) * ph)} px")

    def values(self):
        x0, y0, x1, y1 = self.canvas.rect_n
        return x0, 1 - x1, y0, 1 - y1      # left, right, top, bottom


# =========================================================================== voice-over
class TTSDialog(QDialog):
    """Text to speech with the computer's own voices (offline)."""
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Text to speech")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Type what the voice should say. It runs on your PC — nothing is uploaded."))
        self.text = QPlainTextEdit(); self.text.setPlaceholderText("Welcome to my channel! Today we…")
        self.text.setMinimumHeight(110)
        lay.addWidget(self.text)
        f = QFormLayout()
        self.voice = QComboBox()
        for vid, label in S.tts_voices():
            self.voice.addItem(label, vid)
        if self.voice.count() == 0:
            self.voice.addItem("No voices found on this computer", "")
        f.addRow("Voice", self.voice)
        self.rate = QSlider(Qt.Horizontal); self.rate.setRange(-10, 10); self.rate.setValue(0)
        self.rate_lbl = QLabel("Normal")
        self.rate.valueChanged.connect(lambda v: self.rate_lbl.setText("Normal" if v == 0 else
                                                                       (f"Faster +{v}" if v > 0 else f"Slower {v}")))
        r = QHBoxLayout(); r.addWidget(self.rate, 1); r.addWidget(self.rate_lbl)
        f.addRow("Speed", r)
        self.caption = QCheckBox("Also add the text as a caption"); self.caption.setChecked(True)
        f.addRow("", self.caption)
        lay.addLayout(f)
        bb = QHBoxLayout()
        self.preview_b = QPushButton("▶  Preview"); self.preview_b.clicked.connect(self.preview)
        self.add_b = QPushButton("Add at playhead"); self.add_b.setDefault(True); self.add_b.clicked.connect(self.add)
        cancel = QPushButton("Close"); cancel.clicked.connect(self.reject)
        bb.addWidget(self.preview_b); bb.addStretch(1); bb.addWidget(cancel); bb.addWidget(self.add_b)
        lay.addLayout(bb)
        self.status = QLabel(""); self.status.setStyleSheet("color:#8a93a6;")
        lay.addWidget(self.status)
        self._player = None
        self.made = ""

    def _make(self) -> str:
        text = self.text.toPlainText().strip()
        if not text:
            self.status.setText("Type some text first")
            return ""
        d = os.path.join(LOG_DIR, "tts"); os.makedirs(d, exist_ok=True)
        key = hashlib.md5(f"{text}|{self.voice.currentData()}|{self.rate.value()}".encode()).hexdigest()[:12]
        out = os.path.join(d, f"voice_{key}.wav")
        if os.path.isfile(out) and os.path.getsize(out) > 100:
            return out
        self.status.setText("Speaking…"); QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        try:
            ok = S.synthesize(text, out, self.voice.currentData() or "", self.rate.value())
        finally:
            QApplication.restoreOverrideCursor()
        if not ok:
            self.status.setText("Could not make the speech — no text-to-speech voice is available")
            return ""
        self.status.setText("")
        return out

    def preview(self):
        out = self._make()
        if not out:
            return
        if self._player is None:
            self._player = QMediaPlayer(self); self._audio = QAudioOutput(self)
            self._player.setAudioOutput(self._audio)
        self._player.stop(); self._player.setSource(QUrl()); self._player.setSource(QUrl.fromLocalFile(out))
        self._player.play()

    def add(self):
        out = self._make()
        if not out:
            return
        if self._player is not None:
            self._player.stop()
        self.made = out
        self.accept()


class RecordDialog(QDialog):
    """Record a voice-over from the microphone while the timeline plays."""
    recorded = Signal(str, float)     # file path, timeline start time

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        from PySide6.QtMultimedia import QMediaDevices
        self.win = win
        self.setWindowTitle("Record voice-over")
        self.setMinimumWidth(440)
        self.rec = None
        self.session = None
        self.start_t = 0.0
        self._t0 = 0.0
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.dev = QComboBox()
        self.devices = list(QMediaDevices.audioInputs())
        for d in self.devices:
            self.dev.addItem(d.description())
        default = QMediaDevices.defaultAudioInput()
        for i, d in enumerate(self.devices):
            if d.id() == default.id():
                self.dev.setCurrentIndex(i)
        f.addRow("Microphone", self.dev)
        self.play_along = QCheckBox("Play the video while recording"); self.play_along.setChecked(True)
        f.addRow("", self.play_along)
        lay.addLayout(f)
        self.time = QLabel("Starts at " + fmt_time(win.t))
        self.time.setAlignment(Qt.AlignCenter)
        self.time.setStyleSheet("font-family:Consolas,monospace; font-size:22px; padding:10px;")
        lay.addWidget(self.time)
        self.btn = QPushButton("●  Record")
        self.btn.setMinimumHeight(48)
        self.btn.setStyleSheet("QPushButton { background:#e5484d; color:white; font-size:16px; font-weight:700;"
                               " border-radius:8px; } QPushButton:disabled { background:#5a3a3c; }")
        self.btn.clicked.connect(self.toggle)
        lay.addWidget(self.btn)
        self.note = QLabel("The recording is saved in Documents\\ClipForge\\Recordings and placed on an "
                           "audio track at the playhead.")
        self.note.setWordWrap(True); self.note.setStyleSheet("color:#8a93a6;")
        lay.addWidget(self.note)
        if not self.devices:
            self.btn.setEnabled(False)
            self.note.setText("No microphone was found. Plug one in and open this again.")
        self.timer = QTimer(self, interval=100, timeout=self._tick)

    def _out_path(self):
        from PySide6.QtCore import QStandardPaths
        docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or os.path.expanduser("~")
        folder = os.path.join(docs, "ClipForge", "Recordings")
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, time.strftime("voiceover_%Y%m%d_%H%M%S"))

    def toggle(self):
        if self.rec is None:
            self.start()
        else:
            self.stop()

    def start(self):
        from PySide6.QtMultimedia import QMediaCaptureSession, QAudioInput, QMediaRecorder, QMediaFormat
        self.session = QMediaCaptureSession(self)
        self.ain = QAudioInput(self.devices[self.dev.currentIndex()], self)
        self.session.setAudioInput(self.ain)
        self.rec = QMediaRecorder(self)
        self.session.setRecorder(self.rec)
        fmt = QMediaFormat()
        supported = fmt.supportedFileFormats(QMediaFormat.Encode)
        ext = ".m4a"
        for ff, e in ((QMediaFormat.Wave, ".wav"), (QMediaFormat.MPEG4, ".m4a"), (QMediaFormat.MP3, ".mp3")):
            if ff in supported:
                fmt.setFileFormat(ff); ext = e
                break
        self.rec.setMediaFormat(fmt)
        self.rec.setQuality(QMediaRecorder.HighQuality)
        self.rec.setOutputLocation(QUrl.fromLocalFile(self._out_path() + ext))
        self.rec.errorOccurred.connect(self._error)
        self.rec.recorderStateChanged.connect(self._state)
        self.start_t = self.win.t
        self.rec.record()
        self._t0 = time.monotonic()
        self.timer.start()
        self.btn.setText("■  Stop")
        self.dev.setEnabled(False)
        if self.play_along.isChecked():
            self.win.play()

    def stop(self):
        if self.rec is not None:
            self.rec.stop()
        self.timer.stop()
        self.win.pause()

    def _tick(self):
        self.time.setText("● REC  " + fmt_time(time.monotonic() - self._t0))

    def _error(self, _err, msg):
        log(f"recorder error: {msg}")
        self.timer.stop()
        QMessageBox.warning(self, APP_NAME, f"Recording failed:\n{msg}")
        self.rec = None
        self.btn.setText("●  Record"); self.dev.setEnabled(True)

    def _state(self, st):
        from PySide6.QtMultimedia import QMediaRecorder
        if st == QMediaRecorder.StoppedState and self.rec is not None:
            path = self.rec.actualLocation().toLocalFile()
            self.rec = None
            self.btn.setText("●  Record"); self.dev.setEnabled(True)
            if path and os.path.exists(path) and os.path.getsize(path) > 0:
                self.recorded.emit(path, self.start_t)
                self.accept()
            else:
                QMessageBox.warning(self, APP_NAME, "Nothing was recorded.")

    def reject(self):
        if self.rec is not None:
            self.stop()
            return            # closes itself once the file is written
        super().reject()


class WelcomeDialog(QDialog):
    """First-run guide: the four steps of making a video."""
    STEPS = [
        ("1", "Bring in your videos, photos and music",
         "Click <b>Import</b> (or drag files from Explorer onto the window). Phone videos, 4K and HEVC all work — "
         "heavy footage gets a light preview copy in the background so playback stays smooth."),
        ("2", "Put them on the timeline and cut",
         "Drag clips down to the timeline. Press <b>S</b> to split at the red playhead, <b>Delete</b> to remove a piece, "
         "and drag clip edges to trim. <b>Ctrl+Z</b> undoes anything."),
        ("3", "Make it yours",
         "<b>Text</b> adds a title — drag it around right on the preview, pull a corner to resize. "
         "<b>Captions</b> writes subtitles from the speech automatically. <b>Music</b> adds a soundtrack that "
         "gets quieter when people talk. Click a clip and use the tabs on the right for looks, colour, speed and sound."),
        ("4", "Export",
         "Click <b>Export</b>, pick where it's going (YouTube, TikTok, WhatsApp…) and you're done."),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Welcome to {APP_NAME}")
        self.setFixedWidth(660)
        lay = QVBoxLayout(self); lay.setContentsMargins(26, 22, 26, 18); lay.setSpacing(14)
        lay.setSizeConstraint(QVBoxLayout.SetFixedSize)
        h = QLabel(f"Welcome to {APP_NAME}"); h.setStyleSheet("font-size:22px; font-weight:700;")
        sub = QLabel("Making a video takes four steps:"); sub.setStyleSheet("color:#a9afbd;")
        lay.addWidget(h); lay.addWidget(sub)
        for num, title, body in self.STEPS:
            row = QHBoxLayout(); row.setSpacing(14)
            n = QLabel(num); n.setFixedSize(38, 38); n.setAlignment(Qt.AlignCenter)
            n.setStyleSheet(f"background:{ACCENT}; color:white; border-radius:19px; font-size:18px; font-weight:700;")
            row.addWidget(n, 0, Qt.AlignTop)
            col = QVBoxLayout(); col.setSpacing(2)
            t = QLabel(title); t.setStyleSheet("font-size:16px; font-weight:600;")
            b = QLabel(body); b.setWordWrap(True); b.setTextFormat(Qt.RichText); b.setStyleSheet("color:#c9ceda;")
            b.setFixedWidth(660 - 52 - 38 - 14)
            col.addWidget(t); col.addWidget(b)
            row.addLayout(col, 1)
            lay.addLayout(row)
        foot = QLabel("You can open this guide again from <b>Help → Quick start guide</b>. "
                      "Press <b>F1</b> for keyboard shortcuts.")
        foot.setStyleSheet("color:#8d93a1;"); foot.setWordWrap(True); foot.setFixedWidth(660 - 52)
        lay.addWidget(foot)
        btns = QHBoxLayout(); btns.addStretch(1)
        imp = QPushButton("Import media…"); imp.clicked.connect(self._import)
        go = QPushButton("Start editing")
        go.setStyleSheet(f"background:{ACCENT}; color:white; font-weight:700; padding:7px 22px;")
        go.clicked.connect(self.accept); go.setDefault(True)
        btns.addWidget(imp); btns.addWidget(go)
        lay.addLayout(btns)

    def _import(self):
        self.accept()
        p = self.parent()
        if p is not None:
            QTimer.singleShot(0, p.import_dialog)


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
        self.still_timer = QTimer(self, singleShot=True, interval=250, timeout=self.update_still)
        self._still_cache: dict = {}
        self._still_pending: dict = {}
        self._luts: dict = {}          # grade_key -> numpy LUT (or None while it is being made)
        self._proxy_queue: list = []   # MediaInfo still waiting for a proxy
        self._proxy_proc = None
        self._proxy_cur = None
        self._proxy_done = 0
        global USE_PROXIES
        USE_PROXIES = self.settings.value("proxies", True, type=bool)
        import threading
        def _detect():
            try:
                self.gpu_encoders = E.detect_gpu_encoders()
                log(f"GPU encoders: {self.gpu_encoders or 'none'}")
            except Exception as ex:
                log(f"GPU detection failed: {ex}")
        threading.Thread(target=_detect, daemon=True).start()

        self._build_ui()
        self.setAcceptDrops(True)
        self._build_actions()
        self.resize(1500, 920)
        self.showMaximized()
        self._refresh_all()

    # ---------------------------------------------------------------- UI
    def _build_ui(self):
        central = QWidget(); self.setCentralWidget(central)
        root = QVBoxLayout(central); root.setContentsMargins(6, 6, 6, 6); root.setSpacing(6)
        # "a new version is available" bar (hidden until the update check finds one)
        self.update_bar = QFrame()
        self.update_bar.setStyleSheet(f"QFrame {{ background:#1f3a66; border:1px solid {ACCENT}; border-radius:6px; }}"
                                      "QLabel { border:none; background:transparent; font-size:14px; }")
        ub = QHBoxLayout(self.update_bar); ub.setContentsMargins(12, 6, 8, 6)
        self.update_lbl = QLabel(); ub.addWidget(self.update_lbl, 1)
        self.update_now = QPushButton("Update now"); self.update_now.setStyleSheet(
            f"background:{ACCENT}; color:white; font-weight:700; padding:5px 16px;")
        self.update_now.clicked.connect(self.install_update)
        notes = QPushButton("What's new"); notes.clicked.connect(self._update_notes)
        later = QPushButton("Later"); later.clicked.connect(lambda: self.update_bar.setVisible(False))
        skip = QPushButton("Skip this version"); skip.clicked.connect(self._skip_update)
        for b in (self.update_now, notes, later, skip):
            ub.addWidget(b)
        self.update_bar.setVisible(False)
        root.addWidget(self.update_bar)
        self._update_info = None

        vsplit = QSplitter(Qt.Vertical)
        top = QSplitter(Qt.Horizontal)

        # media panel
        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 0, 0)
        hdr = QHBoxLayout()
        hdr.addStretch(1)
        self.bin = MediaBin()
        for mode, icon, tip in ((False, "grid", "Show as cards"), (True, "list", "Show as a list")):
            vb = QToolButton(); vb.setIcon(make_icon(icon)); vb.setToolTip(tip); vb.setAutoRaise(True)
            vb.setIconSize(QSizeF(18, 18).toSize())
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
        th.setWordWrap(True); th.setStyleSheet("color:#8d93a1; font-size:12px; padding:2px 6px 6px 6px;")
        tl_.addWidget(th)
        tl_.addWidget(self.transitions, 1)
        top.addWidget(self._build_side_panel(left, trw))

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
        ph = QFrame(); ph.setStyleSheet("QFrame { background:#202228; border-top-left-radius:6px;"
                                        " border-top-right-radius:6px; } QLabel { background:transparent; }")
        phl = QHBoxLayout(ph); phl.setContentsMargins(12, 6, 12, 6)
        pl = QLabel("Player"); pl.setStyleSheet("color:#c9ceda; font-weight:600;")
        self.project_lbl = QLabel("Untitled"); self.project_lbl.setStyleSheet("color:#8d93a1;")
        self.project_lbl.setAlignment(Qt.AlignCenter)
        phl.addWidget(pl); phl.addWidget(self.project_lbl, 1); phl.addSpacing(pl.sizeHint().width())
        ml.addWidget(ph)
        ml.addWidget(self.preview, 1)
        self.scrub = QSlider(Qt.Horizontal)
        self.scrub.setToolTip("Drag to scrub through the video")
        self.scrub.setRange(0, 1000)
        self.scrub.valueChanged.connect(lambda v: self.seek(v / 1000.0))
        self.scrub.sliderPressed.connect(self.pause)
        self.scrub.setStyleSheet("QSlider { min-height: 26px; }"
                                 "QSlider::groove:horizontal { height: 8px; background:#3a3e48; border-radius:4px; }"
                                 "QSlider::sub-page:horizontal { background:#4f8cff; border-radius:4px; }"
                                 "QSlider::handle:horizontal { width: 20px; margin: -7px 0; border-radius: 10px;"
                                 " background: white; }")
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
        self.play_btn.setStyleSheet(f"QToolButton {{ background:{ACCENT}; border-radius:23px; }}"
                                    "QToolButton:hover { background:#6a9dff; }")
        tb("next", "Next frame (→)", lambda: self.step(1))
        tb("end", "Go to end (End)", lambda: self.seek(self.project.duration))
        self.time_lbl = QLabel("00:00.00 / 00:00.00")
        self.time_lbl.setStyleSheet("font-family:Consolas,monospace; font-size:17px; padding-left:6px;")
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
        self.canvas_btn.setStyleSheet("QToolButton { padding:6px 12px; border:1px solid #3a3e48; border-radius:6px; }"
                                      "QToolButton:hover { background:#353944; } QToolButton::menu-indicator { image: none; width: 0; }")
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
        right = QHBoxLayout(); right.addStretch(1); right.addWidget(self.canvas_combo); right.addWidget(self.bg_combo)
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
            line = QFrame(); line.setFrameShape(QFrame.VLine); line.setStyleSheet("color:#3a3e48;")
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
                                      ("blade", "blade", "Split tool", "Split tool: click clips to cut them  (B)")):
            b = tool(icon, label, tip, checkable=True, checked=(key == "select"))
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            tg.addButton(b)
            self.tool_actions[key] = b
        sep()
        tool("undo", "Undo", "Undo  (Ctrl+Z)", self.undo)
        tool("redo", "Redo", "Redo  (Ctrl+Y)", self.redo)
        sep()
        tool("split", "Split", "Split at the playhead  (S)", self.split)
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
        music.setStyleSheet("QToolButton { padding:6px 14px; border-radius:8px; background:#2c2f38; font-size:14px; }"
                            "QToolButton:hover { background:#363a45; }")
        music.setIconSize(QSize(20, 20)); music.setMinimumHeight(40)
        music.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        music.setText("Music volume && auto-ducking ▾")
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
                              self.set_proxies, True, USE_PROXIES)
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
        self.export_btn.setIconSize(QSize(18, 18))
        self.export_btn.setStyleSheet(f"QPushButton {{ background:{ACCENT}; color:white; font-weight:600; font-size:14px;"
                                      " padding:5px 22px; border-radius:7px; border:none; }"
                                      "QPushButton:hover { background:#6a9dff; } QPushButton:pressed { background:#3f74d6; }")
        self.export_btn.clicked.connect(self.export)
        self.export_btn.setMinimumWidth(120)
        self.export_btn.setToolTip("Export the video (Ctrl+E)")
        corner = self._export_corner = QWidget(self); cl = QHBoxLayout(corner); cl.setContentsMargins(0, 3, 8, 3)
        cl.setSpacing(14)
        self.saved_lbl = QLabel("")
        self.saved_lbl.setStyleSheet("color:#8d93a1;")
        self.saved_lbl.setFixedWidth(150); self.saved_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        cl.addWidget(self.saved_lbl)
        cl.addWidget(self.export_btn)
        self.menuBar().setCornerWidget(corner, Qt.TopRightCorner)
        for b in self.toolbar_buttons.values():
            b.setStyleSheet("QToolButton { border-radius:6px; } QToolButton:hover { background:#353944; }"
                            "QToolButton:checked { background:#2b3f63; }"
                            "QToolButton::menu-indicator { subcontrol-position: bottom right; width:8px; }")
        bar.setContentsMargins(4, 2, 4, 2)
        tbar = QFrame(); tbar.setLayout(bar)
        tbar.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        tbar.setStyleSheet("QFrame { background:#202228; border-radius:6px; }")
        tll.addWidget(tbar)

        self.timeline = Timeline(self.project)
        self.timeline.seekRequested.connect(self.seek)
        self.timeline.selectionChanged.connect(self._selection_changed)
        self.timeline.aboutToEdit.connect(self.snapshot)
        self.timeline.edited.connect(self._clip_edited)
        self.timeline.filesDropped.connect(self.on_files_dropped)
        self.timeline.addTrackRequested.connect(self.add_track_menu)
        self.timeline.trackAction.connect(self.on_track_action)
        self.timeline.transitionRequested.connect(self.on_transition_request)
        self.timeline.bladeRequested.connect(self.on_blade)
        self.timeline.hoverTime.connect(self._on_hover)
        self.timeline.zoomChanged.connect(self._sync_zoom_slider)
        self.timeline.markersChanged.connect(self._refresh_all)
        self.timeline.contextRequested.connect(self.clip_menu)
        self.timeline.keyMenuRequested.connect(self.key_menu)
        self.clipboard = []
        self._fx_clip = None
        self._cut_job, self._cut_queue = None, []
        self._cut_timer = QTimer(self, interval=300, timeout=self._cut_poll)
        self.autosave_timer = QTimer(self, interval=60000, timeout=self.autosave)
        self.autosave_timer.start()
        self._link_cap = []
        tll.addWidget(self.timeline, 1)
        vsplit.addWidget(tl)
        vsplit.setSizes([560, 270])
        root.addWidget(vsplit)
        self.proxy_bar = QProgressBar()
        self.proxy_bar.setRange(0, 100); self.proxy_bar.setFixedWidth(240); self.proxy_bar.setMaximumHeight(16)
        self.proxy_bar.setTextVisible(True); self.proxy_bar.setVisible(False)
        self.statusBar().addPermanentWidget(self.proxy_bar)
        self.rp_lbl = QLabel("")
        self.rp_lbl.setStyleSheet("color:#8fd18f; padding-right:8px;")
        self.rp_lbl.setToolTip("ClipForge renders your timeline in the background so it plays smoothly, exactly as it "
                               "will export (Playback menu → Smooth playback)")
        self.statusBar().addPermanentWidget(self.rp_lbl)
        self.statusBar().showMessage("Ready — import media to get started (Ctrl+I)")

    def _build_actions(self):
        mb = self.menuBar()

        def act(menu, text, slot, shortcut=None):
            a = QAction(text, self)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            a.triggered.connect(slot)
            menu.addAction(a)
            self.addAction(a)
            return a

        m = mb.addMenu("&File")
        act(m, "&New project", self.new_project, "Ctrl+N")
        act(m, "&Open project…", self.open_project, "Ctrl+O")
        act(m, "&Save project", self.save_project, "Ctrl+S")
        act(m, "Save project &as…", lambda: self.save_project(True), "Ctrl+Shift+S")
        m.addSeparator()
        act(m, "&Import media…", self.import_dialog, "Ctrl+I")
        act(m, "&Export video…", self.export, "Ctrl+E")
        act(m, "Save current &frame as image…", self.save_frame, "Ctrl+Shift+F")
        act(m, "Export captions as subtitles (.srt)…", self.export_srt)
        m.addSeparator()
        act(m, "E&xit", self.close, "Alt+F4")

        m = mb.addMenu("&Edit")
        act(m, "&Undo", self.undo, "Ctrl+Z")
        act(m, "&Redo", self.redo, "Ctrl+Y")
        m.addSeparator()
        act(m, "&Split at playhead", self.split, "S")
        act(m, "&Duplicate clip", self.duplicate, "Ctrl+D")
        act(m, "De&lete clip", self.delete_clip, "Delete")
        act(m, "Move clip &left", lambda: self.move_clip(-1), "Ctrl+Left")
        act(m, "Move clip &right", lambda: self.move_clip(1), "Ctrl+Right")
        act(m, "Trim start to playhead", self.trim_start, "Q")
        act(m, "Trim end to playhead", self.trim_end, "W")
        act(m, "Cu&t", self.cut_clips, "Ctrl+X")
        act(m, "&Copy", self.copy_clips, "Ctrl+C")
        act(m, "&Paste at playhead", self.paste_clips, "Ctrl+V")
        act(m, "Copy e&ffects", self.copy_effects, "Ctrl+Alt+C")
        act(m, "Paste effe&cts", self.paste_effects, "Ctrl+Alt+V")
        act(m, "Select &all clips", lambda: self.timeline.select_all(), "Ctrl+A")
        m.addSeparator()
        act(m, "Add &text", self.add_text, "Ctrl+T")
        act(m, "Detach audio", self.detach_audio, "Ctrl+Shift+D")
        act(m, "Freeze frame", self.freeze_frame, "Shift+F")
        act(m, "Reverse clip", self.reverse_clip, "Ctrl+Shift+R")
        act(m, "Add / remove marker", self.toggle_marker, "M")
        act(m, "Crop clip…", self.crop_clip, "C")
        act(m, "Mirror clip", self.mirror_clip)
        act(m, "Record voice-over…", self.record_voice, "Ctrl+R")
        act(m, "Auto captions…", self.auto_captions, "Ctrl+Shift+C")
        act(m, "Remove silences && filler words…", self.remove_silences, "Ctrl+Shift+X")
        act(m, "Edit by text…", self.edit_by_text, "Ctrl+Shift+E")
        m.addSeparator()
        act(m, "Select tool", lambda: self.set_tool("select"), "V")
        act(m, "Split (blade) tool", lambda: self.set_tool("blade"), "B")
        act(m, "Toggle snapping", lambda: self.snap_btn.toggle(), "N")
        m.addSeparator()
        act(m, "Add video track", lambda: self.add_track("video"), "Ctrl+Shift+V")
        act(m, "Add audio track", lambda: self.add_track("audio"), "Ctrl+Shift+A")
        m.addSeparator()
        act(m, "Add crossfade at playhead", lambda: self.apply_transition_here("fade"), "T")
        act(m, "Crossfade between all clips", self.crossfade_all)
        act(m, "Remove all transitions", self.remove_all_transitions)

        m = mb.addMenu("&Playback")
        act(m, "Play / Pause", self.toggle_play, "Space")
        act(m, "Previous frame", lambda: self.step(-1), "Left")
        act(m, "Next frame", lambda: self.step(1), "Right")
        act(m, "Back 5 seconds", lambda: self.seek(self.t - 5), "J")
        act(m, "Forward 5 seconds", lambda: self.seek(self.t + 5), "L")
        act(m, "Go to start", lambda: self.seek(0), "Home")
        act(m, "Go to end", lambda: self.seek(self.project.duration), "End")
        m.addSeparator()
        self._rp_init()
        self.smooth_act = m.addAction("Smooth playback (prepares the preview in the background)")
        self.smooth_act.setCheckable(True); self.smooth_act.setChecked(self._rp_on)
        self.smooth_act.setToolTip("Renders the timeline in the background so it always plays smoothly, exactly as it "
                                   "will export. The green strip under the time ruler shows what is ready.")
        self.smooth_act.toggled.connect(self.set_smooth_playback)
        act(m, "Colour scopes (waveform, vectorscope, histogram)", self.show_scopes, "Ctrl+Shift+K")
        m.addSeparator()
        act(m, "Zoom timeline in", lambda: self.timeline.zoom(1.5), "Ctrl+=")
        act(m, "Zoom timeline out", lambda: self.timeline.zoom(1 / 1.5), "Ctrl+-")
        act(m, "Zoom timeline to fit", self.timeline.zoom_to_fit, "Ctrl+0")

        m = mb.addMenu("&Help")
        act(m, "Quick start guide", lambda: self.show_welcome(force=True))
        act(m, "Keyboard shortcuts", self.show_shortcuts, "F1")
        act(m, "Check for updates…", lambda: self.check_updates(manual=True))
        act(m, "Open error log", self.open_log)
        act(m, "About", lambda: QMessageBox.about(
            self, APP_NAME, f"<b>{APP_NAME} {U.VERSION}</b><br>A simple video editor for Windows.<br>"
                            f"Rendering powered by FFmpeg ({E.find_ffmpeg()}).<br>"
                            f"<a href='{U.RELEASES_PAGE}'>Latest version</a>"))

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
        self._refresh_all()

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
        cats = QFrame(); cats.setStyleSheet("QFrame { background:#202228; border-radius:6px; }")
        chl = QHBoxLayout(cats); chl.setContentsMargins(4, 4, 4, 4); chl.setSpacing(0)
        self.side_stack = QStackedWidget()
        self.side_btns = {}
        group = QButtonGroup(self); group.setExclusive(True)

        def big_button(text, icon, slot, primary=False):
            b = QPushButton(make_icon(icon, "#ffffff" if primary else "#dfe3ea"), "  " + text)
            b.setIconSize(QSize(20, 20)); b.setMinimumHeight(40); b.clicked.connect(slot)
            b.setStyleSheet(f"QPushButton {{ text-align:left; padding:6px 14px; border-radius:8px; font-size:14px;"
                            f" background:{ACCENT if primary else '#2c2f38'}; color:white; }}"
                            f"QPushButton:hover {{ background:{'#6a9dff' if primary else '#363a45'}; }}")
            return b

        def hint(text):
            h = QLabel(text); h.setWordWrap(True); h.setStyleSheet("color:#8d93a1; font-size:13px;")
            return h

        def page_box():
            w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6, 6, 6, 6); lay.setSpacing(8)
            return w, lay

        # Audio
        audio, al = page_box()
        al.addWidget(big_button("Add background music…", "music", self.choose_music, True))
        al.addWidget(big_button("Record a voice-over", "mic", self.record_voice))
        al.addWidget(big_button("Text to speech…", "speech", self.text_to_speech))
        al.addWidget(big_button("Mark the beats", "beat", self.mark_beats))
        al.addWidget(big_button("Clear all markers", "delete", self.clear_markers))
        al.addWidget(big_button("Add an audio track", "add", lambda: self.add_track("audio")))
        al.addWidget(big_button("Remove the music", "delete", self.remove_music))
        self._music_slot = QVBoxLayout(); self._music_slot.setContentsMargins(0, 0, 0, 0)
        al.addLayout(self._music_slot)      # the "Music volume & ducking" button goes here (made with the toolbar)
        al.addWidget(hint("Drop music or sound files onto the timeline, or import them in Media. "
                          "Auto-ducking lowers the music while people talk. Clean up noisy speech in the "
                          "clip's Audio tab on the right."))
        al.addStretch(1)
        # Text
        text, tl_ = page_box()
        tl_.addWidget(big_button("Add text", "title", self.add_text, True))
        tl_.addWidget(hint("Or pick a style — it's added at the playhead. Drag it on the preview to place it."))
        self.text_styles = side_card_list()
        for name in TEXT_PRESETS:
            it = QListWidgetItem(text_preset_icon(name), name); it.setData(Qt.UserRole, name)
            it.setSizeHint(QSize(128, 94))
            it.setToolTip(f"Add a “{name}” title at the playhead")
            self.text_styles.addItem(it)
        self.text_styles.itemClicked.connect(lambda it: self.add_text_preset(it.data(Qt.UserRole)))
        self.text_templates = side_card_list()
        for name in TEXT_TEMPLATES:
            it = QListWidgetItem(template_icon(name), name); it.setData(Qt.UserRole, name)
            it.setSizeHint(QSize(128, 94))
            it.setToolTip(f"Add the “{name}” template at the playhead (animated titles you can edit)")
            self.text_templates.addItem(it)
        self.text_templates.itemClicked.connect(lambda it: self.add_text_template(it.data(Qt.UserRole)))
        seg = QWidget(); sgl = QHBoxLayout(seg); sgl.setContentsMargins(0, 0, 0, 0); sgl.setSpacing(4)
        text_stack = QStackedWidget(); text_stack.addWidget(self.text_styles); text_stack.addWidget(self.text_templates)
        seg_group = QButtonGroup(self)
        for k, lbl in enumerate(("Styles", "Templates")):
            sb = QPushButton(lbl); sb.setCheckable(True); sb.setChecked(k == 0)
            sb.setStyleSheet("QPushButton { min-height:24px; padding:3px 14px; border-radius:13px; background:#2a2d35;"
                             " border:none; color:#c9ceda; }"
                             f"QPushButton:checked {{ background:{ACCENT}; color:white; }}")
            sb.clicked.connect(lambda _=False, k=k: text_stack.setCurrentIndex(k))
            seg_group.addButton(sb); sgl.addWidget(sb)
        sgl.addStretch(1)
        self.text_seg = seg_group
        tl_.addWidget(seg)
        tl_.addWidget(text_stack, 1)
        # Stickers
        stick, stl = page_box()
        stl.addWidget(hint("Click a sticker to add it at the playhead — it pops in. "
                           "Drag it on the preview to move it, use the corners or the mouse wheel to resize."))
        self.sticker_list = side_card_list(84, 84, 100, 112)
        for name, _i, _c in STICKERS:
            pm = QPixmap.fromImage(sticker_image(name)).scaled(168, 168, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            it = QListWidgetItem(QIcon(pm), name); it.setData(Qt.UserRole, name)
            it.setToolTip(f"Add a “{name}” sticker at the playhead")
            self.sticker_list.addItem(it)
        self.sticker_list.itemClicked.connect(lambda it: self.add_sticker(it.data(Qt.UserRole)))
        stl.addWidget(self.sticker_list, 1)
        # Captions
        caps, cl_ = page_box()
        cl_.addWidget(big_button("Auto captions", "cc", self.auto_captions, True))
        cl_.addWidget(hint("ClipForge listens to the speech in your video and writes timed captions on their own "
                           "track, in 20+ languages. It runs on your PC — nothing is uploaded."))
        cl_.addWidget(big_button("Edit by text…", "edit_text", self.edit_by_text))
        cl_.addWidget(hint("Read your video as text: delete words or sentences and the video is cut to match."))
        cl_.addWidget(big_button("Remove silences && filler words…", "silence", self.remove_silences))
        cl_.addWidget(big_button("Export captions as .srt…", "import", self.export_srt))
        cl_.addStretch(1)
        # Filters
        filt, fl = page_box()
        fl.addWidget(hint("Click a look to apply it to the selected clip. Fine-tune it in the Look tab on the right."))
        self.filter_list = side_card_list(96, 56, 112, 86)
        blank = QPixmap(96, 56); blank.fill(QColor("#2c2f38"))
        for name in E.FILTERS:
            it = QListWidgetItem(QIcon(blank), name); it.setData(Qt.UserRole, name)
            it.setSizeHint(QSize(112, 86)); it.setToolTip(f"Apply the “{name}” look to the selected clip")
            self.filter_list.addItem(it)
        self.filter_list.itemClicked.connect(lambda it: self.apply_look(it.data(Qt.UserRole)))
        fl.addWidget(self.filter_list, 1)
        self._filter_src = None

        pages = [("Media", "media", media_page), ("Audio", "music", audio), ("Text", "title", text),
                 ("Stickers", "sticker", stick), ("Captions", "cc", caps), ("Transitions", "transition", transitions_page),
                 ("Filters", "filter", filt)]
        for i, (label, icon, w) in enumerate(pages):
            b = QToolButton(); b.setText(label); b.setIcon(make_icon(icon)); b.setIconSize(QSize(22, 22))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); b.setCheckable(True); b.setAutoRaise(True)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed); b.setMinimumHeight(52)
            b.setStyleSheet("QToolButton { border-radius:6px; color:#c9ceda; font-size:12px; padding:2px 0px; }"
                            "QToolButton:hover { background:#2c2f38; }"
                            f"QToolButton:checked {{ color:{ACCENT}; background:#263247; }}")
            b.clicked.connect(lambda _=False, k=label: self.show_side(k))
            group.addButton(b); chl.addWidget(b)
            self.side_btns[label] = (b, i)
            self.side_stack.addWidget(w)
        self.side_btns["Media"][0].setChecked(True)
        sl.addWidget(cats)
        sl.addWidget(self.side_stack, 1)
        side.setMinimumWidth(350)
        return side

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

    def _place_overlay(self, c, label="Text"):
        """Put clip c (start already set) on a free video track, adding a track if every one is busy."""
        ti = self._free_track("video", c.start, c.duration)
        if ti is None:
            names = {tr.name for tr in self.project.tracks}
            n, name = 1, label
            while name in names:
                n += 1; name = f"{label} {n}"
            self.project.tracks.append(E.Track(kind="video", name=name))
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

    def add_sticker(self, name):
        self.pause()
        self.snapshot()
        c = self._sticker_clip(name, self.t)
        ref = self._place_overlay(c, "Stickers")
        self.timeline.sel = ref
        self._refresh_all()
        self.timeline.ensure_row_visible(ref[0])
        self.statusBar().showMessage(f"“{name}” sticker added — drag it on the preview to move it, "
                                     "corners or mouse wheel to resize", 5000)

    def add_text_template(self, name):
        self.pause()
        self.snapshot()
        t0 = self.t
        first = None
        for it in TEXT_TEMPLATES[name]:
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
            ref = self._place_overlay(c)
            first = first or ref
        self.timeline.sel = first
        self._refresh_all()
        self.timeline.ensure_row_visible(first[0])
        self.statusBar().showMessage(f"“{name}” template added — click each title to change its words", 5000)

    def _look_target(self):
        ref = self.timeline.sel
        c = self.timeline.clip_of(ref) if ref is not None else None
        if c is None and self.project.clips:
            idx, _st = self.project.clip_at(self.t)
            c = self.project.clips[idx] if idx >= 0 else None
        return c if c is not None and c.kind in ("video", "image") else None

    def apply_look(self, name):
        c = self._look_target()
        if c is None:
            self.statusBar().showMessage("Select a video or photo clip first, then click a look", 4000)
            return
        self.snapshot()
        c.filter = name
        self._show_props()
        self._clip_edited()
        self.statusBar().showMessage(f"Look “{name}” applied" if name != "None" else "Look removed", 2500)

    def _filter_thumbs(self):
        """Preview every look on a frame of the selected (or current) clip, in the background."""
        c = self._look_target()
        if c is None:
            return
        src_t = 0.0 if c.kind == "image" else c.src_at(min(1.0, c.duration / 2))
        key = (c.path, round(src_t, 1), c.rotation, c.flip_h)
        if key == self._filter_src:
            return
        self._filter_src = key
        import threading
        names = [self.filter_list.item(i).data(Qt.UserRole) for i in range(self.filter_list.count())]
        results = {}

        def work():
            for name in names:
                if self._filter_src != key:
                    return
                tmp = E.Clip(path=c.path, kind=c.kind, rotation=c.rotation, flip_h=c.flip_h, filter=name)
                out = os.path.join(tempfile.gettempdir(), f"clipforge_side_{os.getpid()}_{abs(hash(name))}.png")
                try:
                    args, wd = E.still_command(tmp, src_t, out, max_w=192)
                    r = subprocess_run(args, wd)
                    if r == 0 and os.path.isfile(out):
                        results[name] = out
                except Exception as ex:
                    log(f"filter thumb {name}: {ex}")
        th = threading.Thread(target=work, daemon=True); th.start()
        shown = set()

        def poll():
            for name, out in list(results.items()):
                if name in shown:
                    continue
                shown.add(name)
                pm = QPixmap(out)
                try:
                    os.remove(out)
                except OSError:
                    pass
                if pm.isNull():
                    continue
                pm = pm.scaled(192, 112, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation).copy(0, 0, 192, 112)
                for i in range(self.filter_list.count()):
                    if self.filter_list.item(i).data(Qt.UserRole) == name:
                        self.filter_list.item(i).setIcon(QIcon(pm))
            if th.is_alive() or len(shown) < len(results):
                QTimer.singleShot(150, poll)
        QTimer.singleShot(150, poll)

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
        projects = [p for p in paths if p.lower().endswith(".cfproj")]
        if projects:
            QTimer.singleShot(0, lambda: self.open_project(projects[0]))
            return
        QTimer.singleShot(0, lambda: self.add_to_timeline(paths))   # after the drag finishes

    def _update_title(self):
        name = os.path.basename(self.project_path) if self.project_path else "Untitled"
        ver = f" {U.VERSION}" if U.VERSION != "dev" else ""
        self.setWindowTitle(f"{'*' if self.dirty else ''}{name} — {APP_NAME}{ver}")
        if hasattr(self, "project_lbl"):
            self.project_lbl.setText(os.path.splitext(name)[0] + ("  •" if self.dirty else ""))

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

    def _clip_edited(self):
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
        self.props.local_t = max(0.0, self.t - self.clip_start(tl.sel))
        self.props.set_clip(c, where)

    def _selection_changed(self, *_):
        self._show_props()
        self.timeline.update()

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

    def import_files(self, paths) -> list[E.MediaInfo]:
        out, errors = [], []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for p in paths:
                p = os.path.abspath(p)
                if os.path.isdir(p):
                    continue
                if p in self.media:
                    out.append(self.media[p]); continue
                try:
                    info = E.probe(p)
                    self.media[p] = info
                    self.bin.add_media(info)
                    out.append(info)
                except Exception as ex:
                    errors.append(f"{os.path.basename(p)}: {ex}")
        finally:
            QApplication.restoreOverrideCursor()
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
        if not USE_PROXIES:
            return
        for info in infos:
            if not E.needs_proxy(info):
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
        if not self._proxy_queue or not USE_PROXIES:
            self._proxy_proc = self._proxy_cur = None
            self.proxy_bar.setVisible(False)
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
            self.proxy_bar.setFormat(f"Smooth preview copy {self._proxy_done + 1}/{n}  %p%")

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
        self.proxy_bar.setValue(0)
        self.proxy_bar.setFormat(f"Smooth preview copy {self._proxy_done + 1}/{n}  %p%")
        self.proxy_bar.setToolTip(f"Making a light copy of {os.path.basename(info.path)} so the preview plays smoothly.\n"
                                  "Export always uses the original file.")
        self.proxy_bar.setVisible(True)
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
        global USE_PROXIES
        USE_PROXIES = bool(on)
        self.settings.setValue("proxies", USE_PROXIES)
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
            self.proxy_bar.setVisible(False)
        self._reload_decks()
        self.statusBar().showMessage("Smooth preview on: heavy footage plays from light copies" if on
                                     else "Smooth preview off: the preview plays the original files", 3000)

    def clear_proxies(self):
        global USE_PROXIES
        was = USE_PROXIES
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
            USE_PROXIES = True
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

    def add_track(self, kind: str, snapshot: bool = True) -> int:
        if snapshot:
            self.snapshot()
        n = sum(1 for t in self.project.tracks if t.kind == kind) + (2 if kind == "video" else 1)
        self.project.tracks.append(E.Track(kind=kind, name=f"{'Video' if kind == 'video' else 'Audio'} {n}"))
        self._refresh_all()
        ti = len(self.project.tracks) - 1
        self.timeline.ensure_row_visible(ti)
        self.statusBar().showMessage(
            "Video track added — clips on it play on top of the main video (picture-in-picture, logos, B-roll)"
            if kind == "video" else "Audio track added — for voice-overs and sound effects", 5000)
        return ti

    def add_track_menu(self):
        from PySide6.QtGui import QCursor
        menu = QMenu(self)
        menu.addAction("🎞  Add video track  (overlay / picture-in-picture)", lambda: self.add_track("video"))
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

    def remove_music(self):
        if self.project.music_path:
            self.snapshot()
            self.project.music_path = ""
            self.timeline.update()

    def _music_vol(self, v):
        self.project.music_volume = v / 100.0
        self.dirty = True
        self.timeline.update()

    # ---------------------------------------------------------------- text, clipboard, clip tools
    def _app_dir(self, sub=""):
        d = os.path.join(LOG_DIR, sub) if sub else LOG_DIR
        os.makedirs(d, exist_ok=True)
        return d

    def _is_internal(self, path):
        return os.path.abspath(path).startswith(os.path.abspath(LOG_DIR))

    def _free_track(self, kind, t, dur, prefer=None):
        """Index of a `kind` track with nothing in [t, t+dur), or None."""
        order = list(range(len(self.project.tracks)))
        if prefer is not None and 0 <= prefer < len(order):
            order.remove(prefer); order.insert(0, prefer)
        for i in order:
            tr = self.project.tracks[i]
            if tr.kind == kind and all(c.start + c.duration <= t + 1e-3 or c.start >= t + dur - 1e-3
                                       for c in tr.clips):
                return i
        return None

    def add_text(self):
        self.pause()
        c = E.Clip.text_clip("Your text", 3.0)
        t = self.t
        self.snapshot()
        ti = self._free_track("video", t, c.duration)
        if ti is None:
            n = sum(1 for tr in self.project.tracks if tr.kind == "video") + 2
            self.project.tracks.append(E.Track(kind="video", name=f"Text {n}" if n > 2 else "Text"))
            ti = len(self.project.tracks) - 1
        c.start = t
        lst = self.project.tracks[ti].clips
        lst.append(c); lst.sort(key=lambda x: x.start)
        self.timeline.sel = (ti, lst.index(c))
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
        # main-track clips go in after the clip under the playhead, in their original order
        mains = [e for e in self.clipboard if e["kind"] == "main"]
        if mains:
            if proj.clips:
                idx, s0 = proj.clip_at(t)
                pos = idx + 1 if t > s0 + 0.01 else idx
            else:
                pos = 0
            for e in mains:
                c = e["clip"].copy(); c.gap_before = 0.0
                proj.clips.insert(pos, c); pos += 1
                pasted.append(c)
        for e in self.clipboard:
            if e["kind"] == "main":
                continue
            c = e["clip"].copy()
            c.start = t + e["offset"]
            ti = e["track"] if (0 <= e["track"] < len(proj.tracks) and proj.tracks[e["track"]].kind == e["kind"]) else None
            if ti is None or self._free_track(e["kind"], c.start, c.duration, prefer=ti) != ti:
                ti = self._free_track(e["kind"], c.start, c.duration, prefer=ti)
            if ti is None:
                n = sum(1 for tr in proj.tracks if tr.kind == e["kind"]) + (2 if e["kind"] == "video" else 1)
                proj.tracks.append(E.Track(kind=e["kind"], name=f"{e['kind'].capitalize()} {n}"))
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
        m = QMenu(self)
        hdr = m.addAction(f"Keyframe at {fmt_time(kt)} — motion after it:"); hdr.setEnabled(False)
        for name, label in E.EASES.items():
            a = m.addAction(label.replace("&&", "&"))
            a.setCheckable(True); a.setChecked(cur == {name})
            a.triggered.connect(lambda _=False, n=name: self._set_ease(c, kt, n))
        m.addSeparator()
        m.addAction(make_icon("delete"), "Delete this keyframe", lambda: self._delete_key(c, kt))
        m.exec(QCursor.pos())

    def _set_ease(self, c, kt, name):
        self.snapshot()
        for keys in c.keyframes.values():
            for i, k in enumerate(keys):
                if abs(round(k[0], 2) - kt) < 0.006:
                    keys[i] = [k[0], k[1]] if name == "linear" else [k[0], k[1], name]
        self._refresh_all()
        self.statusBar().showMessage(f"Motion after this keyframe: {E.EASES[name].replace('&&', '&')}", 2500)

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
            m.addAction(make_icon("split"), "Split at playhead", self.split)
            m.addAction("Copy" + (f" {n} clips" if n > 1 else ""), self.copy_clips)
            m.addAction("Cut", self.cut_clips)
        if self.clipboard:
            m.addAction("Paste at playhead", self.paste_clips)
        if ref is not None and c.kind != "text":
            m.addAction(make_icon("fx_copy"), "Copy effects", self.copy_effects)
        if ref is not None and self._fx_clip is not None:
            m.addAction(make_icon("fx_paste"), "Paste effects" + (f" to {n} clips" if n > 1 else ""), self.paste_effects)
        if ref is not None:
            m.addAction("Duplicate", self.duplicate)
            m.addAction(make_icon("delete"), "Delete" + (f" {n} clips" if n > 1 else ""), self.delete_clip)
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

    def freeze_frame(self, length: float = 2.0):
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
                     "saturation", "grayscale", "pip_x", "pip_y", "pip_scale", "opacity"):
            setattr(f, attr, getattr(c, attr))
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
                pr = subprocess.Popen(cmd, cwd=wd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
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
                if pr.returncode != 0:
                    job["rc"] = pr.returncode
                    job["err"] = pr.stderr.read()[-600:]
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
        self.import_files(sorted({m for m in media if os.path.exists(m) and not self._is_internal(m)}))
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
        self.make_captions(style, lang, model)

    def make_captions(self, style, lang, model):
        self.pause()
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

    def place_captions(self, words, style, lang=""):
        col, size, ypos, outline, box, anim, per, upper = S.CAPTION_STYLES.get(
            style, next(iter(S.CAPTION_STYLES.values())))
        W, H = self.project.width, self.project.height
        px = max(16, int(min(W, H) * size))
        max_chars = max(10, int(W * 0.88 / (px * 0.56)))
        caps = S.make_captions(words, max_chars=max_chars, per_caption=per, upper=upper)
        if not caps:
            QMessageBox.information(self, "Auto captions", "No speech was found in the timeline's audio.")
            return
        self.snapshot()
        tracks = self.project.tracks
        ti = next((i for i, t in enumerate(tracks) if t.kind == "video" and t.name == "Captions"), None)
        if ti is None:
            ti = self.add_track("video", snapshot=False)
            tracks[ti].name = "Captions"
        else:
            tracks[ti].clips.clear()
        for a, b, text in caps:
            c = E.Clip.text_clip(text, max(0.2, b - a))
            c.start = a
            c.text_color, c.text_size, c.pip_y = col, px, ypos
            c.outline, c.text_box, c.text_anim = outline, box, anim
            c.shadow, c.bold = not box, True
            tracks[ti].clips.append(c)
        self.dirty = True
        self._refresh_all()
        self.statusBar().showMessage(
            f"Added {len(caps)} captions" + (f" ({lang})" if lang else "") +
            " on the “Captions” track — click one to fix a word or restyle it", 6000)

    def caption_list(self):
        """[(start, end, text)] from the Captions track (or every text clip)."""
        tr = [t for t in self.project.tracks if t.kind == "video" and t.name == "Captions"] or \
             [t for t in self.project.tracks if t.kind == "video"]
        caps = [(c.start, c.start + c.duration, c.text) for t in tr for c in t.clips if c.kind == "text" and c.text.strip()]
        return sorted(caps)

    def export_srt(self):
        caps = self.caption_list()
        if not caps:
            QMessageBox.information(self, APP_NAME, "There are no captions yet — use Auto captions (CC) first.")
            return
        base = os.path.splitext(os.path.basename(self.project_path or "my_video"))[0]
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
                    words, _l = S.transcribe(
                        samples, "base", None,
                        lambda f, m, k=k: progress((k + 0.1 + 0.9 * f) / n, f"Listening for um / uh… ({name})"),
                        cancel, fillers=True)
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
        proc.start(args[0], args[1:])

    def set_tool(self, tool):
        self.timeline.tool = tool
        if tool in self.tool_actions:
            self.tool_actions[tool].setChecked(True)
        self.tool_chip.setVisible(False)
        self.timeline.update()
        self.statusBar().showMessage("Split tool: click any clip to cut it there (V = back to select)"
                                     if tool == "blade" else "Select tool", 3000)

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

    def mark_beats(self):
        """Put a marker on every beat of the music, so cuts snap to the rhythm."""
        c = self.timeline.clip_of(self.timeline.sel) if self.timeline.sel else None
        if c is not None and c.kind in ("audio", "video") and c.has_audio and self.timeline.sel[0] >= 0:
            path, a, b = c.path, c.in_point, c.out_point
            to_tl = lambda bt: c.start + (c.duration * (bt / max(0.01, b - a)) if c.ramp != "None"
                                          else bt / max(0.01, c.speed))
            what = c.name
        elif self.project.music_path:
            path, a = self.project.music_path, 0.0
            b = max(1.0, self.project.duration or 60.0)
            to_tl = lambda bt: bt
            what = "the background music"
        else:
            self.statusBar().showMessage("Add background music, or select a music clip on an audio track, first", 4000)
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.statusBar().showMessage(f"Listening for the beat in {what}…"); QApplication.processEvents()
        try:
            bpm, beats = E.detect_beats(path, a, b - a)
        except Exception as ex:
            log(f"beat detection failed: {ex}"); bpm, beats = 0.0, []
        finally:
            QApplication.restoreOverrideCursor()
        if not beats:
            self.statusBar().showMessage("Could not find a steady beat in this music", 4000)
            return
        self.snapshot()
        end = max(self.project.duration, 1.0)
        new = sorted({round(to_tl(bt), 3) for bt in beats if 0 <= to_tl(bt) <= end + 30})
        keep = [m for m in self.project.markers if all(abs(m - n) > 0.05 for n in new)]
        self.project.markers = sorted(keep + new)
        self.timeline.update()
        self.statusBar().showMessage(f"{len(new)} beat markers added ({bpm:.0f} BPM) — cuts and clips now snap to "
                                     "the beat. Right-click a marker on the ruler to delete it.", 6000)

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

    def place_recording(self, path, t):
        """Put a recorded voice-over on a free audio track at time t."""
        info = self.import_files([path])
        if not info:
            return
        dur = info[0].duration
        ti = None
        for i, tr in enumerate(self.project.tracks):
            if tr.kind == "audio" and all(c.start + c.duration <= t + 1e-3 or c.start >= t + dur - 1e-3
                                          for c in tr.clips):
                ti = i
                break
        if ti is None:
            self.snapshot()
            ti = self.add_track("audio", snapshot=False)
            self.add_to_track([path], ti, t, snapshot=False)
        else:
            self.add_to_track([path], ti, t)
        self.statusBar().showMessage(f"Voice-over added on {self.project.tracks[ti].name}", 4000)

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
            self.render(self.t, False, exact=True)
        else:
            self.render(min(t, self.project.duration), False)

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
        if sel and sel[0] >= 0:
            c = self.timeline.clip_of(sel)
            if c and c.start + 0.05 < self.t < c.start + c.duration - 0.05:
                return sel, c
        return None, None

    def split(self):
        sel, c = self._extra_sel_at_playhead()
        if c is None:
            # a clip on an extra track under the playhead? (top-most first)
            for ti, ci, cc in reversed(self.project.track_clips_at(self.t)):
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
            lst = self.project.tracks[sel[0]].clips
            lst.insert(sel[1] + 1, b)
            self.timeline.sel = (sel[0], sel[1] + 1)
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
        sp = 1.0 if c.still else c.speed
        cut = c.in_point + local * sp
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
        self.timeline.selected = idx + 1
        self._refresh_all()
        self.statusBar().showMessage("Clip split — drag either piece to move it", 2500)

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
    def set_transition(self, cut: int, kind: str, duration: float | None = None):
        if not (0 <= cut < len(self.project.clips) - 1):
            return
        self.snapshot()
        c = self.project.clips[cut]
        c.transition = kind
        if duration is not None:
            c.transition_duration = duration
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

    def apply_transition_here(self, kind: str):
        cut = self.nearest_cut(self.t)
        if cut < 0:
            self.statusBar().showMessage("Add at least two clips to use transitions", 3000)
            return
        self.set_transition(cut, kind)

    def on_transition_request(self, cut: int, kind: str):
        if kind:
            self.set_transition(cut, kind)
            return
        from PySide6.QtGui import QCursor
        c = self.project.clips[cut]
        menu = QMenu(self)
        menu.addSection("Transition")
        for label, name in E.TRANSITIONS.items():
            a = menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(c.transition == name or (name == "none" and c.transition in ("", "none")))
            a.triggered.connect(lambda _=False, n=name: self.set_transition(cut, n))
        menu.addSection("Duration")
        for d in (0.5, 1.0, 1.5, 2.0, 3.0):
            a = menu.addAction(f"{d:g} s")
            a.setCheckable(True)
            a.setChecked(abs(c.transition_duration - d) < 1e-6)
            a.triggered.connect(lambda _=False, dd=d: self.set_transition(
                cut, c.transition if c.transition not in ("", "none") else "fade", dd))
        menu.exec(QCursor.pos())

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
            b = c.copy(); b.start = c.start + c.duration
            lst = self.project.tracks[sel[0]].clips
            lst.append(b); lst.sort(key=lambda x: x.start)
            self.timeline.sel = (sel[0], lst.index(b))
            self._refresh_all()
            return
        i = self._sel()
        if i < 0:
            return
        self.snapshot()
        dup = self.project.clips[i].copy(); dup.gap_before = 0.0
        self.project.clips.insert(i + 1, dup)
        self.timeline.selected = i + 1
        self._refresh_all()

    def delete_clip(self):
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
        for k in list(self.preview.extra):
            self.preview.free_overlay(k)       # clip indexes may have changed
        for d in self.preview.decks + self.preview.spare:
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
            if c.muted or c.still:
                return 0.0
            return max(0.0, min(1.0, E.kf_value(c, "volume", t - starts[i], c.volume)))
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
            self._apply_live(decks[i % 2], proj.clips[i])
            f = E.fade_gain(proj.clips[i], t - st)          # clip fade in / out (to black)
            if f < 1.0:
                ct = decks[i % 2].container
                ct.setOpacity(ct.opacity() * f)
                decks[i % 2].audio.setVolume(decks[i % 2].audio.volume() * f)
        self.render_tracks(t, playing, exact)
        self.render_music(t, playing)
        if playing:
            self.still_timer.stop()
            for d in list(decks) + list(self.preview.extra.values()):
                if d._clip is not None and d._clip.kind == "image" and E.needs_grade(d._clip):
                    continue          # a graded photo doesn't change while playing
                d.set_still(None)
        else:
            self.still_timer.start()
        self.preview.placeholder.setVisible(not active and not self.preview.extra)
        if self._pdrag is None:
            self._update_sel_box()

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
            if tr.kind == "audio" and tr.muted:
                continue
            wanted[(ti, ci)] = c
        for key in list(pv.extra):
            if key not in wanted:
                pv.free_overlay(key)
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
                self._apply_live(deck, c)
                if c.kind == "text":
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

    def render_music(self, t, playing):
        """Background music bed in the preview (looped, with ducking and the end fade)."""
        proj = self.project
        mp = self.music_player
        if not proj.music_path or not os.path.isfile(proj.music_path) or t >= proj.duration:
            if mp.playbackState() == QMediaPlayer.PlayingState:
                mp.pause()
            self.music_out.setVolume(0)
            return
        url = QUrl.fromLocalFile(proj.music_path)
        if mp.source() != url:
            mp.setSource(url)
        mdur = mp.duration() / 1000.0
        pos = t % mdur if mdur > 0.5 else t
        vol = proj.music_volume * E.duck_gain(proj, t)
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
    def _lut_for(self, c):
        """The clip's colour LUT if it is ready; otherwise start making it (in the background)."""
        key = E.grade_key(c)
        if key in self._luts:
            return self._luts[key]
        self._luts[key] = None
        cc = c.copy()
        import threading

        def work():
            try:
                lut = E.grade_lut(cc)
            except Exception as ex:
                log(f"grade LUT failed: {ex}"); lut = None
            if lut is not None:
                if len(self._luts) > 30:
                    self._luts.pop(next(iter(self._luts)), None)
                self._luts[key] = lut
        threading.Thread(target=work, daemon=True).start()
        return None

    def _apply_live(self, deck, c):
        if c.kind == "video" and E.needs_grade(c):
            only_mask = not E.needs_grade(dataclasses.replace(c, mask="None", bg_remove=False))
            lut = True if only_mask else self._lut_for(c)
            if lut is not None:
                deck.set_live_grade(lut)
        else:
            deck.set_live_grade(None)

    # ---- graded still while paused (looks, LUTs, colour, green screen)
    def update_still(self):
        """When paused on a clip with colour work, ask ffmpeg for the exact graded frame."""
        if self.playing:
            return
        t = self.t
        proj = self.project
        jobs = []
        for idx, st in proj.active_at(t) if proj.clips else []:
            c = proj.clips[idx]
            jobs.append((self.preview.decks[idx % 2], c, c.src_at(t - st)))
        for (ti, ci), deck in self.preview.extra.items():
            if ti < len(proj.tracks) and ci < len(proj.tracks[ti].clips):
                c = proj.tracks[ti].clips[ci]
                if c.start <= t < c.start + c.duration:
                    jobs.append((deck, c, c.src_at(t - c.start)))
        for deck, c, src_t in jobs:
            if not E.needs_grade(c):
                deck.set_still(None)
                continue
            if E.has_kf(c, "mask_x") or E.has_kf(c, "mask_y"):
                lt = c.local_at(src_t)
                c = dataclasses.replace(c, mask_x=E.kf_value(c, "mask_x", lt, c.mask_x),
                                        mask_y=E.kf_value(c, "mask_y", lt, c.mask_y), keyframes={})
            if E.has_cutout(c) and not c.bg_color and deck in self.preview.decks:
                c = dataclasses.replace(c, bg_color="#000000")
            key = (repr(sorted(c.__dict__.items())), round(src_t, 2) if c.kind != "image" else 0)
            if deck.still_key == key:
                continue
            pm = self._still_cache.get(key)
            if pm is not None:
                deck.set_still(pm, key)
                continue
            self._request_still(deck, c, src_t, key)

    def _request_still(self, deck, c, src_t, key):
        if key in self._still_pending:
            return
        out = os.path.join(tempfile.gettempdir(), f"clipforge_still_{hashlib.md5(repr(key).encode()).hexdigest()[:12]}.png")
        try:
            args, wd = E.still_command(c, src_t, out)
        except Exception as ex:
            log(f"still failed: {ex}"); return
        proc = QProcess(self)
        proc.setWorkingDirectory(wd)
        self._still_pending[key] = proc

        def done(code, _st):
            self._still_pending.pop(key, None)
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
        proc.start(args[0], args[1:])

    def seek(self, t: float):
        t = max(0.0, min(t, self.project.duration))
        self.t = t
        self._clock_ref = (time.monotonic(), t)
        self.render(t, self.playing, exact=not self.playing)
        self._update_time()

    def step(self, frames):
        self.pause()
        self.seek(self.t + frames / max(1, self.project.fps))

    def toggle_play(self):
        if self.playing:
            self.pause()
        else:
            self.play()

    def play(self):
        if self.project.duration <= 0:
            return
        if self.t >= self.project.duration - 0.05:
            self.t = 0.0
        self.playing = True
        self.play_btn.setIcon(make_icon("pause"))
        self._clock_ref = (time.monotonic(), self.t)
        if self._rp_ready():
            self._rp_enter()
        self.render(self.t, True, exact=True)
        self.tick.start()

    def pause(self):
        was = self.playing
        self.playing = False
        self.play_btn.setIcon(make_icon("play"))
        self.tick.stop()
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
        if t >= self.project.duration:
            self.t = self.project.duration
            self.pause()
            self.seek(self.project.duration)
            return
        self.t = t
        self.render(t, True)
        self._update_time()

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
        self.project.__dict__.update(E.Project().__dict__)
        self.project_path = None
        self.undo_stack.clear(); self.redo_stack.clear()
        self.dirty = False
        self.timeline.selected = -1
        self.t = 0
        self._refresh_all()
        self.clear_autosave()

    def open_project(self, path=None):
        if not self._confirm_discard():
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open project", self.settings.value("last_dir", ""),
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
        self.undo_stack.clear(); self.redo_stack.clear()
        self.dirty = False
        self.import_files(sorted({m for m in media if os.path.exists(m) and not self._is_internal(m)}))
        self.timeline.selected = 0 if p.clips else -1
        self.t = 0
        self._refresh_all()
        self.timeline.zoom_to_fit()
        if missing:
            QMessageBox.warning(self, "Missing media", "These files could not be found:\n" + "\n".join(missing))

    def save_project(self, save_as=False) -> bool:
        path = self.project_path
        if save_as or not path:
            path, _ = QFileDialog.getSaveFileName(self, "Save project", self.settings.value("last_dir", ""),
                                                  "ClipForge project (*.cfproj)")
            if not path:
                return False
            if not path.lower().endswith((".cfproj", ".json")):
                path += ".cfproj"
        try:
            self.project.save(path)
        except Exception as ex:
            QMessageBox.critical(self, "Save failed", str(ex)); return False
        self.project_path = path
        self.dirty = False
        self._update_title()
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
        dlg = ExportDialog(self.project, self, self.gpu_encoders)
        if dlg.exec() != QDialog.Accepted:
            return
        if getattr(self, "_bg_export", None) is not None:
            QMessageBox.information(self, APP_NAME, "An export is already running — wait for it to finish, "
                                    "or cancel it in the status bar.")
            return
        fmt, w, h, fps, quality = dlg.values()
        encoder = dlg.encoder()
        opts = {"hevc": dlg.hevc(), "target_mb": dlg.target_mb(), "background": dlg.background()}
        if abs(dlg.loudness() - self.project.loudness) > 0.01:
            self.project.loudness = dlg.loudness(); self.dirty = True
        ext = E.FORMATS[fmt]["ext"]
        base = os.path.splitext(os.path.basename(self.project_path or "my_video"))[0]
        default = os.path.join(self.settings.value("export_dir", os.path.expanduser("~/Videos")), base + ext)
        out, _ = QFileDialog.getSaveFileName(self, "Export to", default, f"{fmt} (*{ext})")
        if not out:
            return
        if not out.lower().endswith(ext):
            out += ext
        self.settings.setValue("export_dir", os.path.dirname(out))
        proj = copy.deepcopy(self.project)
        proj.width, proj.height, proj.fps = w, h, fps
        if dlg.fill_blur():
            proj.bg_fill = "blur"
        self.run_export(proj, out, fmt, quality, encoder, **opts)

    def run_export(self, proj, out, fmt, quality, encoder="", on_finished=None, hevc=False, target_mb=0.0,
                   background=False):
        """Render with ffmpeg and a progress dialog (or a status-bar bar when `background`).
        A failed GPU encode is retried on the CPU."""
        try:
            args, workdir = E.build_export_command(proj, out, fmt, quality, encoder=encoder, hevc=hevc,
                                                   target_mb=target_mb)
        except Exception as ex:
            QMessageBox.critical(self, "Export failed", str(ex)); return
        log(f"export {fmt} {proj.width}x{proj.height} encoder={encoder or 'cpu'} -> {out}")

        total = max(proj.duration, 0.01)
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
        proc = QProcess(self)
        proc.setWorkingDirectory(workdir)
        log_lines = []
        cancelled = {"v": False}
        started = time.monotonic()

        def on_out():
            for line in bytes(proc.readAllStandardOutput()).decode("utf-8", "replace").splitlines():
                s = E.parse_progress_seconds(line.strip())
                if s is not None:
                    frac = min(1.0, s / total)
                    prog.setValue(int(frac * 1000))
                    el = time.monotonic() - started
                    eta = el / frac - el if frac > 0.02 else 0
                    prog.setLabelText(f"Rendering {os.path.basename(out)}\n"
                                      f"{fmt_time(s, False)} / {fmt_time(total, False)}  ·  "
                                      f"{int(frac * 100)}%" + (f"  ·  ~{int(eta)}s left" if eta else ""))

        def on_err():
            log_lines.append(bytes(proc.readAllStandardError()).decode("utf-8", "replace"))

        def on_done(code, _status):
            prog.canceled.disconnect()   # closing a QProgressDialog emits canceled()
            prog.close()
            if background:
                self._bg_export = None
            if cancelled["v"]:
                try: os.remove(out)
                except OSError: pass
                self.statusBar().showMessage("Export cancelled", 3000)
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
                QMessageBox.critical(self, "Export failed", f"FFmpeg exited with code {code}.\n\n{tail}")

        proc.readyReadStandardOutput.connect(on_out)
        proc.readyReadStandardError.connect(on_err)
        proc.finished.connect(on_done)
        def on_cancel():
            cancelled["v"] = True
            proc.kill()

        prog.canceled.connect(on_cancel)
        proc.start(args[0], args[1:])

    # ---------------------------------------------------------------- updates
    def check_updates(self, manual=False):
        """Ask GitHub for the newest release in the background; show the bar if it is newer."""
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
                self.update_lbl.setText(f"<b>ClipForge {info['version']} is available</b> — you have {U.VERSION}.")
                self.update_now.setVisible(bool(info["setup_url"]) and sys.platform == "win32")
                self.update_bar.setVisible(True)
            elif manual:
                QMessageBox.information(self, "Check for updates",
                                        f"You have the latest version ({U.VERSION})." if not newer and U.VERSION != "dev"
                                        else f"Latest release: {info['version']}. You are running from source ({U.VERSION}).")
        QTimer.singleShot(250, poll)

    def _skip_update(self):
        if self._update_info:
            self.settings.setValue("skip_version", self._update_info["tag"])
        self.update_bar.setVisible(False)

    def _update_notes(self):
        from PySide6.QtGui import QDesktopServices
        info = self._update_info or {}
        QDesktopServices.openUrl(QUrl(info.get("page") or U.RELEASES_PAGE))

    def install_update(self):
        info = self._update_info
        if not info or not info.get("setup_url"):
            return self._update_notes()
        if not self._confirm_discard():
            return
        st = {"f": 0.0}
        cancel = {"v": False}
        import threading

        def work():
            try:
                st["path"] = U.download(info["setup_url"], lambda f: st.__setitem__("f", f), lambda: cancel["v"])
            except Exception as ex:
                st["error"] = str(ex)

        prog = QProgressDialog(f"Downloading ClipForge {info['version']}…", "Cancel", 0, 100, self)
        prog.setWindowTitle("Update"); prog.setWindowModality(Qt.WindowModal); prog.setMinimumDuration(0)
        prog.canceled.connect(lambda: cancel.__setitem__("v", True))
        th = threading.Thread(target=work, daemon=True); th.start()

        def poll():
            prog.setValue(int(st["f"] * 100))
            if th.is_alive():
                QTimer.singleShot(150, poll); return
            prog.close()
            if cancel["v"]:
                return
            if "error" in st:
                QMessageBox.warning(self, "Update", "Could not download the update:\n" + st["error"]
                                    + "\n\nYou can download it yourself from the releases page.")
                return self._update_notes()
            log(f"running installer {st['path']}")
            # the installer closes ClipForge, replaces it, and starts the new version
            ok = QProcess.startDetached(st["path"], ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"])
            if isinstance(ok, tuple):
                ok = ok[0]
            if not ok:
                QMessageBox.warning(self, "Update", "Could not start the installer.")
                return
            self.dirty = False
            self.clear_autosave()
            QApplication.quit()
        QTimer.singleShot(150, poll)

    # ---------------------------------------------------------------- first run
    def show_welcome(self, force=False):
        if not force and self.settings.value("welcomed", False, type=bool):
            return
        self.settings.setValue("welcomed", True)
        WelcomeDialog(self).exec()

    def open_log(self):
        from PySide6.QtGui import QDesktopServices
        log("log opened from Help menu")
        QDesktopServices.openUrl(QUrl.fromLocalFile(LOG_PATH))

    def show_shortcuts(self):
        QMessageBox.information(self, "Keyboard shortcuts", """
Space — Play / pause
← / → — Previous / next frame
J / L — Back / forward 5 seconds
Home / End — Start / end of timeline
S — Split clip at playhead
Q / W — Delete left / right of the playhead
V / B — Select tool / split (blade) tool
M — Add or remove a marker
C — Crop clip
N — Toggle snapping
Ctrl+R — Record voice-over
Ctrl+Shift+C — Auto captions
Ctrl+Shift+X — Remove silences & filler words
Ctrl+Shift+E — Edit by text
Ctrl+Shift+V / A — Add video / audio track
Ctrl+T — Add text
Ctrl+C / Ctrl+X / Ctrl+V — Copy / cut / paste at the playhead
Ctrl+A — Select all clips (Ctrl/Shift-click to add one)
Ctrl+Shift+D — Detach audio
Shift+F — Freeze frame
Ctrl+Shift+R — Reverse clip
T — Add a crossfade at the cut nearest the playhead
Delete — Delete selected clip
Ctrl+D — Duplicate clip
Ctrl+Alt+C / Ctrl+Alt+V — Copy / paste effects
Ctrl+← / Ctrl+→ — Move clip earlier / later
Ctrl+Z / Ctrl+Y — Undo / redo
Ctrl+I — Import media
Ctrl+E — Export video
Ctrl+S — Save project
Ctrl+mouse wheel — Zoom timeline

Timeline: drag clips to reorder, drag the blue edges of the
selected clip to trim, drag the ruler to scrub. Drag a clip onto another
track to move it there. Drag over empty space to select several clips.
Right-click a clip for more actions.
Click a ⇄ marker between clips to pick a transition.""".strip())


# =========================================================================== theme / main
def apply_dark_theme(app: QApplication):
    app.setStyle("Fusion")
    pal = QPalette()
    bg, base, text = QColor(32, 34, 39), QColor(24, 25, 29), QColor(226, 229, 235)
    pal.setColor(QPalette.Window, bg)
    pal.setColor(QPalette.WindowText, text)
    pal.setColor(QPalette.Base, base)
    pal.setColor(QPalette.AlternateBase, bg)
    pal.setColor(QPalette.ToolTipBase, QColor(45, 48, 55))
    pal.setColor(QPalette.ToolTipText, text)
    pal.setColor(QPalette.Text, text)
    pal.setColor(QPalette.Button, QColor(44, 47, 54))
    pal.setColor(QPalette.ButtonText, text)
    pal.setColor(QPalette.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.HighlightedText, Qt.white)
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(110, 114, 124))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(110, 114, 124))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor(110, 114, 124))
    app.setPalette(pal)
    load_fonts()
    f = QFont(UI_FONT); f.setPointSizeF(10.5 if UI_FONT == "Inter" else 11)
    if UI_FONT == "Inter":
        f.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(f)
    app.setStyleSheet("""
        QToolTip { background: #2c2f38; color: #eef0f4; border: 1px solid #3d424e; border-radius: 6px; padding: 6px 9px; }
        QMenu { background: #24262d; border: 1px solid #353943; border-radius: 8px; padding: 5px; }
        QMenu::item { border-radius: 5px; }
        QMenu::item:selected { background: #2f4a78; }
        QMenu::separator { height: 1px; background: #353943; margin: 5px 8px; }
        QMenuBar { background: #1b1c21; }
        QMenuBar::item { border-radius: 5px; }
        QMenuBar::item:selected { background: #2c2f38; }
        QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
        QScrollBar::handle:vertical { background: #3a3e48; border-radius: 3px; min-height: 30px; }
        QScrollBar::handle:vertical:hover { background: #4a4f5c; }
        QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
        QScrollBar::handle:horizontal { background: #3a3e48; border-radius: 3px; min-width: 30px; }
        QScrollBar::handle:horizontal:hover { background: #4a4f5c; }
        QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
        QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
        QPushButton:disabled { color: #6e7280; background: #25272d; border-color: #2e3138; }
        QPushButton { padding: 7px 14px; min-height: 24px; border: 1px solid #3a3e48; border-radius: 6px; background: #2c2f36; }
        QAbstractSpinBox, QComboBox, QLineEdit { min-height: 28px; padding: 0 6px; }
        QCheckBox { min-height: 26px; }
        QCheckBox::indicator { width: 18px; height: 18px; }
        QSlider::groove:horizontal { height: 6px; background: #3a3e48; border-radius: 3px; }
        QSlider::handle:horizontal { width: 18px; margin: -7px 0; border-radius: 9px; background: #4f8cff; }
        QMenuBar::item { padding: 6px 12px; }
        QMenu::item { padding: 7px 28px 7px 20px; }
        QStatusBar { min-height: 26px; }
        QPushButton:hover { background: #363a43; }
        QPushButton:pressed { background: #23262c; }
        QGroupBox { border: 1px solid #353943; border-radius: 6px; margin-top: 14px; padding-top: 6px; }
        QGroupBox::title { subcontrol-origin: margin; left: 8px; color: #8a93a6; }
        QListWidget { border: 1px solid #2f323a; border-radius: 6px; }
        QSplitter::handle { background: #1c1d21; }
        QScrollArea { border: none; }
    """)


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
            box.exec()
        finally:
            showing["v"] = False
    sys.excepthook = hook


def main():
    global THUMBS, STRIPS
    selftest = "--selftest" in sys.argv
    if sys.platform == "win32":
        try:  # own taskbar icon/group instead of python.exe
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ClipForge.VideoEditor")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    install_error_handling(app, selftest)
    log(f"---- {APP_NAME} start  python={sys.version.split()[0]}  frozen={getattr(sys, 'frozen', False)}")
    apply_dark_theme(app)
    THUMBS = ThumbCache()
    STRIPS = FilmstripCache()
    try:
        log("ffmpeg: " + E.find_ffmpeg())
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
    QTimer.singleShot(400, win.offer_restore)
    QTimer.singleShot(700, win.show_welcome)
    QTimer.singleShot(6000, win.check_updates)
    args = [a for a in sys.argv[1:] if os.path.exists(a)]
    if args:
        if args[0].lower().endswith(".cfproj"):
            win.open_project(args[0])
        else:
            win.add_to_timeline(args)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
