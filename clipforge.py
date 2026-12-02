"""
ClipForge — a lightweight video editor for Windows.

Run:   python clipforge.py
Build: build.bat   (creates dist\\ClipForge\\ClipForge.exe)
"""
from __future__ import annotations

import copy
import hashlib
import os
import sys
import tempfile
import time

from PySide6.QtCore import (Qt, QTimer, QUrl, QRectF, QSizeF, QPointF, QObject, Signal,
                            QRunnable, QThreadPool, QProcess, QMimeData, QSettings)
from PySide6.QtGui import (QAction, QColor, QFont, QPainter, QPen, QBrush, QPixmap, QIcon,
                           QKeySequence, QPalette, QPainterPath, QLinearGradient, QFontMetrics, QTransform)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QListWidget,
    QListWidgetItem, QPushButton, QLabel, QFileDialog, QMessageBox, QGraphicsView,
    QGraphicsScene, QGraphicsPixmapItem, QGraphicsTextItem, QGraphicsRectItem, QFormLayout,
    QGraphicsPathItem, QGraphicsItem, QTabWidget, QMenu,
    QDoubleSpinBox, QSpinBox, QCheckBox, QComboBox, QLineEdit, QGroupBox, QScrollArea,
    QDialog, QDialogButtonBox, QProgressDialog, QToolButton, QSlider, QColorDialog, QStyle,
    QAbstractItemView, QSizePolicy, QFrame, QPlainTextEdit, QScrollBar)

import engine as E

APP_NAME = "ClipForge"
THUMB_DIR = os.path.join(tempfile.gettempdir(), "clipforge_thumbs")
os.makedirs(THUMB_DIR, exist_ok=True)

ACCENT = "#4f8cff"
CLIP_COLORS = {"video": QColor(58, 110, 200), "image": QColor(150, 90, 190), "audio": QColor(60, 160, 110)}


def fmt_time(t: float, frames: bool = True) -> str:
    t = max(0.0, t)
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    cs = int((t - int(t)) * 100)
    base = f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
    return f"{base}.{cs:02d}" if frames else base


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


# =========================================================================== media bin
class MediaBin(QListWidget):
    addRequested = Signal(str)

    def __init__(self):
        super().__init__()
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(QSizeF(144, 81).toSize())
        self.setGridSize(QSizeF(164, 130).toSize())
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setWordWrap(True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.itemDoubleClicked.connect(lambda it: self.addRequested.emit(it.data(Qt.UserRole)))
        THUMBS.updated.connect(self._thumb_ready)
        self.paths: dict[str, QListWidgetItem] = {}

    def add_media(self, info: E.MediaInfo):
        if info.path in self.paths:
            return
        label = os.path.basename(info.path)
        if len(label) > 22:
            label = label[:19] + "…"
        it = QListWidgetItem(f"{label}\n{fmt_time(info.duration, False)}")
        it.setData(Qt.UserRole, info.path)
        it.setToolTip(f"{info.path}\n{info.kind} · {info.width}x{info.height} · {info.duration:.2f}s")
        self.addItem(it)
        self.paths[info.path] = it
        if info.kind == "audio":
            it.setIcon(self.style().standardIcon(QStyle.SP_MediaVolume))
        else:
            it.setIcon(self.style().standardIcon(QStyle.SP_FileIcon))
            pm = THUMBS.get(info.path)
            if pm:
                it.setIcon(QIcon(pm))

    def _thumb_ready(self, path):
        it = self.paths.get(path)
        if it:
            it.setIcon(QIcon(THUMBS.pix[path]))

    def mimeData(self, items):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(i.data(Qt.UserRole)) for i in items])
        return md

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and e.source() is not self:
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls() and e.source() is not self:
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.source() is self:
            return
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        self.window().import_files(paths)
        e.acceptProposedAction()


# =========================================================================== transitions list
TRANSITION_MIME = "application/x-clipforge-transition"


class TransitionList(QListWidget):
    applyRequested = Signal(str)

    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setSpacing(2)
        for label, name in E.TRANSITIONS.items():
            if name == "none":
                continue
            it = QListWidgetItem("⇄  " + label)
            it.setData(Qt.UserRole, name)
            it.setSizeHint(QSizeF(100, 36).toSize())
            self.addItem(it)
        self.itemDoubleClicked.connect(lambda it: self.applyRequested.emit(it.data(Qt.UserRole)))

    def mimeData(self, items):
        md = QMimeData()
        if items:
            md.setData(TRANSITION_MIME, items[0].data(Qt.UserRole).encode())
        return md


# =========================================================================== timeline
class Timeline(QWidget):
    seekRequested = Signal(float)
    selectionChanged = Signal(int)
    edited = Signal()          # model changed (after undo snapshot was taken)
    aboutToEdit = Signal()     # take undo snapshot
    filesDropped = Signal(list, int)
    transitionRequested = Signal(int, str)   # cut index, xfade name ("" = open menu)

    RULER_H = 30
    TRACK_H = 90
    MUSIC_H = 42
    EDGE = 7

    def __init__(self, project: E.Project):
        super().__init__()
        self.project = project
        self.pps = 60.0          # pixels per second
        self.offset = 0.0        # horizontal scroll in pixels
        self.playhead = 0.0
        self.selected = -1
        self._drag = None
        self._drop_index = None
        self._drop_cut = None
        self._hover_cut = None
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(self.RULER_H + self.TRACK_H + self.MUSIC_H + 30)
        THUMBS.updated.connect(lambda _p: self.update())
        STRIPS.updated.connect(lambda _p: self.update())
        self.hbar = QScrollBar(Qt.Horizontal, self)
        self.hbar.valueChanged.connect(self._bar_moved)
        self.hbar.setVisible(False)

    # ---------- geometry
    def x_of(self, t):
        return 12 + t * self.pps - self.offset

    def t_of(self, x):
        return max(0.0, (x - 12 + self.offset) / self.pps)

    def clip_rects(self):
        rects = []
        y = self.RULER_H + 6
        for c, t in zip(self.project.clips, self.project.starts()):
            x0, x1 = self.x_of(t), self.x_of(t + c.duration)
            rects.append(QRectF(x0, y, max(2.0, x1 - x0), self.TRACK_H))
        return rects

    def index_at(self, x, y):
        rects = self.clip_rects()
        for i in reversed(range(len(rects))):   # later clips are drawn on top
            if rects[i].contains(x, y):
                return i
        return -1

    def insert_index_at(self, x):
        t = self.t_of(x)
        for i, (c, s0) in enumerate(zip(self.project.clips, self.project.starts())):
            if t < s0 + c.duration / 2:
                return i
        return len(self.project.clips)

    def cut_rects(self):
        """[(i, rect)] for the join between clip i and i+1 — where transitions go."""
        out = []
        st = self.project.starts()
        y = self.RULER_H + 6
        for i in range(len(self.project.clips) - 1):
            d = self.project.transition_length(i)
            if d > 0:
                x0, x1 = self.x_of(st[i + 1]), self.x_of(st[i + 1] + d)
            else:
                xc = self.x_of(st[i + 1]); x0, x1 = xc - 9, xc + 9
            if x1 - x0 < 18:
                xc = (x0 + x1) / 2; x0, x1 = xc - 9, xc + 9
            out.append((i, QRectF(x0, y + self.TRACK_H - 30, x1 - x0, 26)))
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

    # ---------- zoom & scroll
    def fit_pps(self):
        return max(0.5, (self.width() - 40) / max(self.project.duration, 1.0))

    def max_offset(self):
        content = 12 + self.project.duration * self.pps + 120
        return max(0.0, content - self.width())

    def _clamp(self):
        self.offset = min(max(0.0, self.offset), self.max_offset())

    def _sync_bar(self):
        bar = self.hbar
        bar.blockSignals(True)
        bar.setRange(0, int(self.max_offset()))
        bar.setPageStep(max(1, self.width()))
        bar.setSingleStep(40)
        bar.setValue(int(self.offset))
        bar.setVisible(self.max_offset() > 0)
        bar.blockSignals(False)

    def _bar_moved(self, v):
        self.offset = float(v)
        self.update()

    def zoom(self, factor, anchor_x=None):
        """Zoom keeping the time under anchor_x fixed on screen.
        Buttons/keys anchor on the playhead so it never jumps out of view."""
        if anchor_x is None:
            px = self.x_of(self.playhead)
            anchor_x = px if 0 <= px <= self.width() else self.width() / 2
            if not 0 <= px <= self.width():   # playhead off-screen: bring it to the middle
                t = self.playhead
            else:
                t = self.t_of(anchor_x)
        else:
            t = self.t_of(anchor_x)
        lo, hi = self.fit_pps() * 0.5, 800.0   # never shrink the video below half the view
        self.pps = min(hi, max(lo, self.pps * factor))
        self.offset = 12 + t * self.pps - anchor_x
        self._clamp()
        self._sync_bar()
        self.update()

    def zoom_to_fit(self):
        self.pps = self.fit_pps()
        self.offset = 0
        self._sync_bar()
        self.update()

    def ensure_visible(self, t):
        x = self.x_of(t)
        if x > self.width() - 30:
            self.offset += x - (self.width() - 80)
        elif x < 10:
            self.offset -= (10 - x) + 50
        self._clamp()
        self._sync_bar()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        h = self.hbar.sizeHint().height()
        self.hbar.setGeometry(0, self.height() - h, self.width(), h)
        self._clamp()
        self._sync_bar()

    # ---------- painting
    def paintEvent(self, _e):
        if self.offset > self.max_offset():   # timeline got shorter (delete/trim)
            self._clamp()
            self._sync_bar()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        p.fillRect(self.rect(), QColor(24, 25, 29))

        # ruler
        p.fillRect(QRectF(0, 0, W, self.RULER_H), QColor(34, 36, 42))
        step = next(s for s in (0.1, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600) if s * self.pps >= 70)
        sub = step / 5
        k = int(self.t_of(0) / sub)
        p.setFont(QFont("Segoe UI", 9))
        while self.x_of(k * sub) < W:
            t = round(k * sub, 3)
            x = self.x_of(t)
            major = k % 5 == 0
            p.setPen(QColor(150, 155, 165) if major else QColor(80, 84, 94))
            p.drawLine(QPointF(x, self.RULER_H - (12 if major else 5)), QPointF(x, self.RULER_H))
            if major:
                p.drawText(QPointF(x + 3, 12), fmt_time(t + 1e-6, step < 1))
            k += 1

        # track backgrounds
        ty = self.RULER_H + 6
        p.fillRect(QRectF(0, ty - 3, W, self.TRACK_H + 6), QColor(30, 32, 37))
        my = ty + self.TRACK_H + 10
        p.fillRect(QRectF(0, my, W, self.MUSIC_H), QColor(28, 30, 34))

        # clips
        fm = QFontMetrics(QFont("Segoe UI", 10))
        for i, (c, r) in enumerate(zip(self.project.clips, self.clip_rects())):
            if r.right() < 0 or r.left() > W:
                continue
            path = QPainterPath()
            path.addRoundedRect(r.adjusted(1, 0, -1, 0), 6, 6)
            base = CLIP_COLORS.get(c.kind, CLIP_COLORS["video"])
            p.fillPath(path, base.darker(160))
            p.save()
            p.setClipPath(path)
            th = int(r.height() - 20)
            strip = STRIPS.get(c.path, c.src_duration) if c.kind == "video" else None
            pm = None if strip else THUMBS.get(c.path)
            if (strip or pm) and r.width() > 20:
                p.setOpacity(0.9)
                if strip:
                    tiles = STRIPS.scaled_frames(c.path, th)
                    times = [t for t, _pm in strip]
                    tw = max(20, tiles[0].width())
                    x = r.left() + 1
                    if x < 0:  # skip tiles scrolled off the left edge, keeping them aligned to the clip
                        x += int(-x // (tw + 1)) * (tw + 1)
                    while x < min(r.right(), W):
                        # which moment of the source video does this tile represent?
                        local = (x + tw / 2 - r.left()) / self.pps
                        src_t = c.in_point + local * c.speed
                        j = min(range(len(times)), key=lambda k: abs(times[k] - src_t))
                        p.drawPixmap(QPointF(x, r.top() + 19), tiles[j])
                        x += tw + 1
                else:
                    sp = pm.scaledToHeight(th, Qt.SmoothTransformation)
                    x = r.left() + 1
                    while x < min(r.right(), W):
                        p.drawPixmap(QPointF(x, r.top() + 19), sp)
                        x += sp.width() + 1
                p.setOpacity(1)
            band = QRectF(r.left(), r.top(), r.width(), 18)
            p.fillRect(band, base)
            p.setPen(Qt.white)
            p.setFont(QFont("Segoe UI", 10))
            label = c.name
            badges = []
            if abs(c.speed - 1) > 1e-3 and c.kind != "image":
                badges.append(f"{c.speed:g}×")
            if c.muted:
                badges.append("muted")
            if c.text.strip():
                badges.append("T")
            if badges:
                label = "[" + " ".join(badges) + "] " + label
            p.drawText(band.adjusted(6, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(label, Qt.ElideRight, int(max(0, r.width() - 10))))
            # fades
            p.setPen(QPen(QColor(255, 255, 255, 160), 1.5))
            if c.fade_in > 0:
                fx = min(r.width(), c.fade_in * self.pps)
                p.drawLine(QPointF(r.left(), r.bottom()), QPointF(r.left() + fx, r.top() + 18))
            if c.fade_out > 0:
                fx = min(r.width(), c.fade_out * self.pps)
                p.drawLine(QPointF(r.right() - fx, r.top() + 18), QPointF(r.right(), r.bottom()))
            p.restore()
            pen = QPen(QColor(ACCENT) if i == self.selected else QColor(0, 0, 0, 120), 2.5 if i == self.selected else 1)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            if i == self.selected:  # trim handles
                p.fillRect(QRectF(r.left() + 1, r.top() + 18, 4, r.height() - 18), QColor(ACCENT))
                p.fillRect(QRectF(r.right() - 5, r.top() + 18, 4, r.height() - 18), QColor(ACCENT))

        # transition markers on each join
        for i, r in self.cut_rects():
            c = self.project.clips[i]
            has = self.project.transition_length(i) > 0
            path = QPainterPath(); path.addRoundedRect(r, 6, 6)
            hl = self._hover_cut == i
            p.fillPath(path, QColor("#ffb020") if has else QColor(20, 22, 26, 200 if hl else 140))
            p.setPen(QPen(QColor("#ffd27a") if (has or hl) else QColor(120, 125, 135), 1.5))
            p.drawPath(path)
            p.setPen(QColor(20, 20, 20) if has else QColor(200, 205, 215))
            p.setFont(QFont("Segoe UI", 9, QFont.Bold))
            label = "⇄"
            if has and r.width() > 70:
                label = "⇄ " + E.TRANSITION_LABEL.get(c.transition, c.transition)
            p.drawText(r, Qt.AlignCenter, fm.elidedText(label, Qt.ElideRight, int(r.width() - 4)))

        if not self.project.clips:
            p.setPen(QColor(120, 125, 135))
            p.setFont(QFont("Segoe UI", 10))
            p.drawText(QRectF(0, ty, W, self.TRACK_H), Qt.AlignCenter,
                       "Drag clips here from the Media panel or Windows Explorer")

        # music track
        if self.project.music_path:
            mr = QRectF(self.x_of(0), my + 3, max(2.0, self.project.duration * self.pps), self.MUSIC_H - 6)
            path = QPainterPath(); path.addRoundedRect(mr, 5, 5)
            p.fillPath(path, CLIP_COLORS["audio"].darker(130))
            p.setPen(Qt.white)
            p.drawText(mr.adjusted(8, 0, 0, 0), Qt.AlignVCenter,
                       f"♪ {os.path.basename(self.project.music_path)}  ({int(self.project.music_volume * 100)}%)")
        else:
            p.setPen(QColor(90, 95, 105))
            p.drawText(QRectF(12, my, W, self.MUSIC_H), Qt.AlignVCenter, "♪ Music track — drop an audio file here")

        # drop indicator
        if self._drop_cut is not None and self._drop_cut >= 0:
            for i, r in self.cut_rects():
                if i == self._drop_cut:
                    p.setPen(QPen(QColor("#ffd84f"), 3)); p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(r.adjusted(-3, -3, 3, 3), 7, 7)
        if self._drop_index is not None:
            x = self.x_of(self.project.start_of(self._drop_index))
            p.setPen(QPen(QColor("#ffd84f"), 3))
            p.drawLine(QPointF(x, ty - 2), QPointF(x, ty + self.TRACK_H + 2))

        # playhead
        x = self.x_of(self.playhead)
        p.setPen(QPen(QColor("#ff5050"), 2))
        p.drawLine(QPointF(x, 0), QPointF(x, H))
        tri = QPainterPath()
        tri.moveTo(x - 6, 0); tri.lineTo(x + 6, 0); tri.lineTo(x, 9); tri.closeSubpath()
        p.fillPath(tri, QColor("#ff5050"))

    # ---------- mouse
    def _hit_edge(self, pos):
        if self.selected < 0 or self.selected >= len(self.project.clips):
            return None
        r = self.clip_rects()[self.selected]
        if not (r.top() + 18 <= pos.y() <= r.bottom()):
            return None
        if abs(pos.x() - r.left()) <= self.EDGE:
            return "left"
        if abs(pos.x() - r.right()) <= self.EDGE:
            return "right"
        return None

    def mousePressEvent(self, e):
        pos = e.position()
        if e.button() != Qt.LeftButton:
            return
        if pos.y() < self.RULER_H or abs(pos.x() - self.x_of(self.playhead)) <= 6:
            # ruler, or grabbing the red playhead line itself → scrub
            self._drag = {"mode": "scrub"}
            self.seekRequested.emit(self.t_of(pos.x()))
            return
        for i, r in self.cut_rects():
            if r.contains(pos):
                self._drag = None
                self.transitionRequested.emit(i, "")
                return
        edge = self._hit_edge(pos)
        if edge:
            c = self.project.clips[self.selected]
            self.aboutToEdit.emit()
            self._drag = {"mode": "trim", "edge": edge, "x0": pos.x(), "in": c.in_point, "out": c.out_point}
            return
        idx = self.index_at(pos.x(), pos.y())
        if idx != self.selected:
            self.selected = idx
            self.selectionChanged.emit(idx)
        self.seekRequested.emit(self.t_of(pos.x()))
        if idx >= 0:
            self._drag = {"mode": "maybe_move", "x0": pos.x(), "idx": idx}
        else:
            self._drag = {"mode": "scrub"}
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        d = self._drag
        if not d:
            edge = self._hit_edge(pos)
            hov = next((i for i, r in self.cut_rects() if r.contains(pos)), None)
            if hov != self._hover_cut:
                self._hover_cut = hov
                self.update()
            on_head = abs(pos.x() - self.x_of(self.playhead)) <= 6 or pos.y() < self.RULER_H
            self.setCursor(Qt.SizeHorCursor if (edge or on_head) else
                           Qt.PointingHandCursor if hov is not None else Qt.ArrowCursor)
            if hov is not None:
                self.setToolTip("Click to choose a transition")
            else:
                self.setToolTip("")
            return
        if d["mode"] == "scrub":
            self.seekRequested.emit(self.t_of(pos.x()))
        elif d["mode"] == "maybe_move" and abs(pos.x() - d["x0"]) > 8:
            d["mode"] = "move"
            self.setCursor(Qt.ClosedHandCursor)
        if d["mode"] == "move":
            self._drop_index = self.insert_index_at(pos.x())
            self.update()
        elif d["mode"] == "trim":
            c = self.project.clips[self.selected]
            ds = (pos.x() - d["x0"]) / self.pps * (1.0 if c.kind == "image" else c.speed)
            if d["edge"] == "left":
                if c.kind == "image":
                    c.out_point = max(0.2, d["out"] - ds)
                else:
                    c.in_point = min(max(0.0, d["in"] + ds), c.out_point - 0.1)
            else:
                limit = 3600 if c.kind == "image" else c.src_duration
                c.out_point = max(c.in_point + 0.1, min(limit, d["out"] + ds))
            self.edited.emit()
            self.update()

    def mouseReleaseEvent(self, e):
        d = self._drag
        self._drag = None
        self.setCursor(Qt.ArrowCursor)
        if d and d["mode"] == "move" and self._drop_index is not None:
            src, dst = d["idx"], self._drop_index
            if dst > src:
                dst -= 1
            if dst != src:
                self.aboutToEdit.emit()
                clip = self.project.clips.pop(src)
                self.project.clips.insert(dst, clip)
                self.selected = dst
                self.selectionChanged.emit(dst)
                self.edited.emit()
        self._drop_index = None
        self.update()

    def wheelEvent(self, e):
        dy, dx = e.angleDelta().y(), e.angleDelta().x()
        if e.modifiers() & Qt.ControlModifier:
            if dy:
                self.zoom(1.15 if dy > 0 else 1 / 1.15, e.position().x())
        else:
            self.offset -= dx if abs(dx) > abs(dy) else dy
            self._clamp()
            self._sync_bar()
            self.update()
        e.accept()

    # ---------- drag & drop of files
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasFormat(TRANSITION_MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(TRANSITION_MIME):
            self._drop_cut = self.cut_at(e.position().x())
            self.update()
            e.acceptProposedAction()
        elif e.mimeData().hasUrls():
            self._drop_index = self.insert_index_at(e.position().x())
            self.update()
            e.acceptProposedAction()

    def dragLeaveEvent(self, _e):
        self._drop_index = None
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
        idx = self.insert_index_at(e.position().x())
        self._drop_index = None
        self.filesDropped.emit(paths, idx)
        e.acceptProposedAction()
        self.update()


# =========================================================================== preview
class Deck:
    """One layer of the preview: its own media player plus the items that draw one clip.
    Two decks let the preview blend the outgoing and incoming clip during a transition."""

    def __init__(self, preview: "Preview", z: float):
        self.preview = preview
        # container clips its children to its path, which is how wipes/circles are drawn
        self.container = QGraphicsPathItem()
        self.container.setPen(Qt.NoPen)
        self.container.setFlag(QGraphicsItem.ItemClipsChildrenToShape, True)
        self.container.setZValue(z)
        self.bg = QGraphicsRectItem(self.container)
        self.bg.setBrush(QColor(0, 0, 0)); self.bg.setPen(Qt.NoPen)
        self.video = QGraphicsVideoItem(self.container)
        self.video.setAspectRatioMode(Qt.KeepAspectRatio)
        self.image = QGraphicsPixmapItem(self.container)
        self.image.setTransformationMode(Qt.SmoothTransformation)
        self.text_bg = QGraphicsRectItem(self.container)
        self.text_bg.setPen(Qt.NoPen); self.text_bg.setBrush(QColor(0, 0, 0, 115))
        self.text = QGraphicsTextItem(self.container)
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
        if clip.kind != "image":
            url = QUrl.fromLocalFile(clip.path)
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
        self.bg.setRect(0, 0, W, H)
        if clip.kind == "image":
            self.video.setVisible(False)
            if self._img_path != clip.path:
                self._src_pm = QPixmap(clip.path)
                self._img_path = clip.path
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
        self._layout_text(clip)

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
        self.flash.setPen(Qt.NoPen); self.flash.setZValue(50); self.flash.setVisible(False)
        self.scene_.addItem(self.flash)
        self.placeholder = QGraphicsTextItem("No clip")
        self.placeholder.setDefaultTextColor(QColor(110, 110, 120))
        self.scene_.addItem(self.placeholder)
        self.set_canvas(1920, 1080)

    def set_canvas(self, w, h):
        self.W, self.H = w, h
        self.canvas.setRect(0, 0, w, h)
        self.flash.setRect(0, 0, w, h)
        self.scene_.setSceneRect(0, 0, w, h)
        f = QFont("Segoe UI"); f.setPixelSize(int(h * 0.05))
        self.placeholder.setFont(f)
        br = self.placeholder.boundingRect()
        self.placeholder.setPos((w - br.width()) / 2, (h - br.height()) / 2)
        for d in self.decks:
            d.clip_sig = None          # force re-layout at the new size
        self.refit()

    def refit(self):
        self.fitInView(self.scene_.sceneRect(), Qt.KeepAspectRatio)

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
        else:  # fade, dissolve, pixelize, radial…: show as a cross-dissolve
            c.setOpacity(p)


# =========================================================================== properties
class PropertiesPanel(QScrollArea):
    changed = Signal()
    aboutToChange = Signal()

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.clip: E.Clip | None = None
        self._loading = False
        body = QWidget(); self.setWidget(body)
        lay = QVBoxLayout(body); lay.setContentsMargins(8, 8, 8, 8)
        self.title = QLabel("No clip selected")
        self.title.setStyleSheet("font-weight:600; font-size:16px;")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)

        def dspin(lo, hi, step, dec=2, suffix=""):
            s = QDoubleSpinBox(); s.setRange(lo, hi); s.setSingleStep(step); s.setDecimals(dec)
            if suffix: s.setSuffix(suffix)
            s.setKeyboardTracking(False)
            return s

        g = QGroupBox("Timing"); f = QFormLayout(g)
        self.in_s = dspin(0, 36000, 0.1, 2, " s"); f.addRow("Start (in)", self.in_s)
        self.out_s = dspin(0, 36000, 0.1, 2, " s"); f.addRow("End (out)", self.out_s)
        self.speed = dspin(0.1, 16, 0.25, 2, "×"); f.addRow("Speed", self.speed)
        self.len_lbl = QLabel("-"); f.addRow("Duration", self.len_lbl)
        lay.addWidget(g)

        g = QGroupBox("Audio"); f = QFormLayout(g)
        self.vol = QSlider(Qt.Horizontal); self.vol.setRange(0, 200)
        self.vol_lbl = QLabel("100%")
        row = QHBoxLayout(); row.addWidget(self.vol); row.addWidget(self.vol_lbl)
        w = QWidget(); w.setLayout(row); row.setContentsMargins(0, 0, 0, 0)
        f.addRow("Volume", w)
        self.mute = QCheckBox("Mute clip"); f.addRow("", self.mute)
        lay.addWidget(g)
        self.audio_box = g

        g = QGroupBox("Transitions"); f = QFormLayout(g)
        self.fin = dspin(0, 30, 0.25, 2, " s"); f.addRow("Fade in", self.fin)
        self.fout = dspin(0, 30, 0.25, 2, " s"); f.addRow("Fade out", self.fout)
        lay.addWidget(g)

        g = QGroupBox("Transition to next clip"); f = QFormLayout(g)
        self.trans = QComboBox(); self.trans.addItems(E.TRANSITIONS.keys()); f.addRow("Type", self.trans)
        self.trans_d = dspin(0.1, 10, 0.25, 2, " s"); f.addRow("Length", self.trans_d)
        lay.addWidget(g)
        self.trans_box = g

        g = QGroupBox("Color && transform"); f = QFormLayout(g)
        self.bright = dspin(-1, 1, 0.05); f.addRow("Brightness", self.bright)
        self.contrast = dspin(0, 3, 0.05); f.addRow("Contrast", self.contrast)
        self.sat = dspin(0, 3, 0.05); f.addRow("Saturation", self.sat)
        self.gray = QCheckBox("Black && white"); f.addRow("", self.gray)
        self.rot = QComboBox(); self.rot.addItems(["0°", "90°", "180°", "270°"]); f.addRow("Rotate", self.rot)
        self.flip = QCheckBox("Mirror horizontally"); f.addRow("", self.flip)
        lay.addWidget(g)

        g = QGroupBox("Title / caption"); f = QFormLayout(g)
        self.text = QPlainTextEdit(); self.text.setPlaceholderText("Type text to overlay…")
        self.text.setFixedHeight(56); f.addRow(self.text)
        self.tsize = QSpinBox(); self.tsize.setRange(8, 400); self.tsize.setKeyboardTracking(False)
        f.addRow("Size", self.tsize)
        self.tpos = QComboBox(); self.tpos.addItems(["top", "center", "bottom"]); f.addRow("Position", self.tpos)
        self.tcolor = QPushButton(); self.tcolor.clicked.connect(self._pick_color); f.addRow("Color", self.tcolor)
        self.tbox = QCheckBox("Background box"); f.addRow("", self.tbox)
        lay.addWidget(g)
        lay.addStretch(1)

        for s in (self.in_s, self.out_s, self.speed, self.fin, self.fout, self.bright, self.contrast, self.sat):
            s.valueChanged.connect(self._commit)
        self.tsize.valueChanged.connect(self._commit)
        self.vol.valueChanged.connect(self._commit)
        for c in (self.mute, self.gray, self.flip, self.tbox):
            c.toggled.connect(self._commit)
        self.rot.currentIndexChanged.connect(self._commit)
        self.trans.currentIndexChanged.connect(self._commit)
        self.trans_d.valueChanged.connect(self._commit)
        self.tpos.currentIndexChanged.connect(self._commit)
        self._text_timer = QTimer(self, singleShot=True, interval=350, timeout=self._commit)
        self.text.textChanged.connect(self._text_timer.start)
        self._last_snap = 0.0
        self.set_clip(None)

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

    def set_clip(self, clip: E.Clip | None):
        self.clip = clip
        self.widget().setEnabled(clip is not None)
        self._loading = True
        if clip is None:
            self.title.setText("No clip selected — click a clip on the timeline to edit it")
            clip = E.Clip(path="")          # show neutral default values, not widget minimums
        else:
            self.title.setText(clip.name)
        img = clip.kind == "image"
        self.in_s.setEnabled(not img); self.speed.setEnabled(not img)
        self.audio_box.setEnabled(clip.has_audio and not img)
        lim = 3600 if img else clip.src_duration
        self.in_s.setMaximum(lim); self.out_s.setMaximum(lim)
        self.in_s.setValue(clip.in_point); self.out_s.setValue(clip.out_point)
        self.speed.setValue(clip.speed)
        self.vol.setValue(int(round(clip.volume * 100))); self.vol_lbl.setText(f"{int(clip.volume * 100)}%")
        self.mute.setChecked(clip.muted)
        self.fin.setValue(clip.fade_in); self.fout.setValue(clip.fade_out)
        self.bright.setValue(clip.brightness); self.contrast.setValue(clip.contrast); self.sat.setValue(clip.saturation)
        self.gray.setChecked(clip.grayscale)
        self.rot.setCurrentIndex((clip.rotation // 90) % 4)
        self.flip.setChecked(clip.flip_h)
        self.trans.setCurrentText(E.TRANSITION_LABEL.get(clip.transition, "None (cut)"))
        self.trans_d.setValue(clip.transition_duration)
        if self.text.toPlainText() != clip.text:
            self.text.setPlainText(clip.text)
        self.tsize.setValue(clip.text_size); self.tpos.setCurrentText(clip.text_pos)
        self.tbox.setChecked(clip.text_box)
        self._style_color()
        self.len_lbl.setText(fmt_time(clip.duration) if self.clip else "-")
        self._loading = False

    def _commit(self, *_):
        if self._loading or not self.clip:
            return
        now = time.monotonic()
        if now - self._last_snap > 1.0:   # coalesce rapid spin changes into one undo step
            self.aboutToChange.emit()
        self._last_snap = now
        c = self.clip
        c.in_point = min(self.in_s.value(), max(0.0, self.out_s.value() - 0.1))
        c.out_point = max(self.out_s.value(), c.in_point + 0.1)
        if c.kind != "image":
            c.speed = self.speed.value()
        c.volume = self.vol.value() / 100.0
        self.vol_lbl.setText(f"{self.vol.value()}%")
        c.muted = self.mute.isChecked()
        c.fade_in, c.fade_out = self.fin.value(), self.fout.value()
        c.brightness, c.contrast, c.saturation = self.bright.value(), self.contrast.value(), self.sat.value()
        c.grayscale = self.gray.isChecked()
        c.rotation = self.rot.currentIndex() * 90
        c.flip_h = self.flip.isChecked()
        c.transition = E.TRANSITIONS.get(self.trans.currentText(), "none")
        c.transition_duration = self.trans_d.value()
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


class ExportDialog(QDialog):
    def __init__(self, project: E.Project, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export video")
        self.setMinimumWidth(420)
        f = QFormLayout(self)
        self.fmt = QComboBox(); self.fmt.addItems(E.FORMATS.keys()); f.addRow("Format", self.fmt)
        self.res = QComboBox(); self.res.addItems(RESOLUTIONS.keys())
        cur = next((k for k, v in RESOLUTIONS.items() if v == (project.width, project.height)), None)
        if cur: self.res.setCurrentText(cur)
        f.addRow("Resolution", self.res)
        self.fps = QComboBox(); self.fps.addItems(["24", "25", "30", "50", "60"])
        self.fps.setCurrentText(str(project.fps)); f.addRow("Frame rate", self.fps)
        self.q = QComboBox(); self.q.addItems(E.QUALITY.keys()); self.q.setCurrentText("Balanced")
        f.addRow("Quality", self.q)
        self.info = QLabel(f"Length: {fmt_time(project.duration)}  ·  {len(project.clips)} clip(s)")
        self.info.setStyleSheet("color:#9aa;")
        f.addRow(self.info)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Export…")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        f.addRow(bb)

    def values(self):
        w, h = RESOLUTIONS[self.res.currentText()]
        return self.fmt.currentText(), w, h, int(self.fps.currentText()), self.q.currentText()


# =========================================================================== main window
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

        self._build_ui()
        self._build_actions()
        self.resize(1500, 920)
        self.showMaximized()
        self._refresh_all()

    # ---------------------------------------------------------------- UI
    def _build_ui(self):
        central = QWidget(); self.setCentralWidget(central)
        root = QVBoxLayout(central); root.setContentsMargins(6, 6, 6, 6); root.setSpacing(6)

        vsplit = QSplitter(Qt.Vertical)
        top = QSplitter(Qt.Horizontal)

        # media panel
        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 0, 0)
        hdr = QHBoxLayout()
        lbl = QLabel("MEDIA"); lbl.setStyleSheet("font-weight:700; color:#8a93a6; letter-spacing:1px;")
        hdr.addWidget(lbl); hdr.addStretch(1)
        b = QPushButton("+ Import"); b.clicked.connect(self.import_dialog); hdr.addWidget(b)
        ll.addLayout(hdr)
        self.bin = MediaBin()
        self.bin.addRequested.connect(lambda p: self.add_to_timeline([p]))
        ll.addWidget(self.bin, 1)
        hint = QLabel("Double-click or drag to the timeline.\nAudio files become background music.")
        hint.setStyleSheet("color:#6c7385; font-size:13px;")
        ll.addWidget(hint)
        trw = QWidget(); tl_ = QVBoxLayout(trw); tl_.setContentsMargins(0, 6, 0, 0)
        self.transitions = TransitionList()
        self.transitions.applyRequested.connect(self.apply_transition_here)
        tl_.addWidget(self.transitions, 1)
        th = QLabel("Drag a transition onto the join between two clips,\n"
                    "or double-click to add it at the playhead.\n"
                    "Click a ⇄ marker on the timeline to change it.")
        th.setStyleSheet("color:#6c7385; font-size:13px;")
        tl_.addWidget(th)
        self.left_tabs = QTabWidget()
        self.left_tabs.addTab(left, "Media")
        self.left_tabs.addTab(trw, "Transitions")
        top.addWidget(self.left_tabs)

        # preview + transport
        mid = QWidget(); ml = QVBoxLayout(mid); ml.setContentsMargins(0, 0, 0, 0)
        self.preview = Preview()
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
            btn = QToolButton(); btn.setIcon(self.style().standardIcon(icon)); btn.setToolTip(tip)
            btn.setIconSize(QSizeF(26, 26).toSize()); btn.setMinimumSize(44, 40)
            btn.clicked.connect(slot); btn.setAutoRaise(True); tr.addWidget(btn); return btn

        tb(QStyle.SP_MediaSkipBackward, "Go to start (Home)", lambda: self.seek(0))
        tb(QStyle.SP_MediaSeekBackward, "Previous frame (←)", lambda: self.step(-1))
        self.play_btn = tb(QStyle.SP_MediaPlay, "Play / Pause (Space)", self.toggle_play)
        self.play_btn.setIconSize(QSizeF(34, 34).toSize()); self.play_btn.setMinimumSize(56, 46)
        self.play_btn.setStyleSheet(f"QToolButton {{ background:{ACCENT}; border-radius:23px; }}"
                                    "QToolButton:hover { background:#6a9dff; }")
        tb(QStyle.SP_MediaSeekForward, "Next frame (→)", lambda: self.step(1))
        tb(QStyle.SP_MediaSkipForward, "Go to end (End)", lambda: self.seek(self.project.duration))
        self.time_lbl = QLabel("00:00.00 / 00:00.00")
        self.time_lbl.setStyleSheet("font-family:Consolas,monospace; font-size:17px; padding-left:6px;")
        self.canvas_combo = QComboBox(); self.canvas_combo.addItems(RESOLUTIONS.keys())
        self.canvas_combo.currentTextChanged.connect(self._canvas_changed)
        self.canvas_combo.setToolTip("Canvas size / aspect ratio of the video")
        right = QHBoxLayout(); right.addStretch(1); right.addWidget(QLabel("Canvas")); right.addWidget(self.canvas_combo)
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
        top.setSizes([300, 760, 360])
        top.setStretchFactor(1, 1)
        vsplit.addWidget(top)

        # timeline area
        tl = QWidget(); tll = QVBoxLayout(tl); tll.setContentsMargins(0, 0, 0, 0); tll.setSpacing(4)
        bar = QHBoxLayout()

        def bb(text, tip, slot):
            btn = QPushButton(text); btn.setToolTip(tip); btn.clicked.connect(slot); bar.addWidget(btn); return btn

        bb("✂ Split", "Split clip at playhead (S)", self.split)
        bb("⧉ Duplicate", "Duplicate clip (Ctrl+D)", self.duplicate)
        bb("🗑 Delete", "Delete clip (Del)", self.delete_clip)
        bb("⟵ Move left", "Move clip earlier (Ctrl+←)", lambda: self.move_clip(-1))
        bb("Move right ⟶", "Move clip later (Ctrl+→)", lambda: self.move_clip(1))
        bar.addSpacing(16)
        bb("♪ Music…", "Set background music", self.choose_music)
        self.music_vol = QSlider(Qt.Horizontal); self.music_vol.setRange(0, 150); self.music_vol.setFixedWidth(140)
        self.music_vol.setToolTip("Music volume")
        self.music_vol.valueChanged.connect(self._music_vol)
        bar.addWidget(self.music_vol)
        bb("✕", "Remove music", self.remove_music).setFixedWidth(40)
        bar.addStretch(1)
        bb("−", "Zoom out (Ctrl+−, or Ctrl+mouse wheel)", lambda: self.timeline.zoom(1 / 1.5)).setFixedWidth(40)
        bb("Fit", "Show the whole video (Ctrl+0)", lambda: self.timeline.zoom_to_fit())
        bb("+", "Zoom in (Ctrl+=, or Ctrl+mouse wheel)", lambda: self.timeline.zoom(1.5)).setFixedWidth(40)
        self.export_btn = QPushButton("⇪  Export")
        self.export_btn.setStyleSheet(f"background:{ACCENT}; color:white; font-weight:700; font-size:15px; padding:8px 26px;")
        self.export_btn.clicked.connect(self.export)
        bar.addWidget(self.export_btn)
        tll.addLayout(bar)
        self.timeline = Timeline(self.project)
        self.timeline.seekRequested.connect(self.seek)
        self.timeline.selectionChanged.connect(self._selection_changed)
        self.timeline.aboutToEdit.connect(self.snapshot)
        self.timeline.edited.connect(self._clip_edited)
        self.timeline.filesDropped.connect(lambda paths, idx: self.add_to_timeline(paths, idx))
        self.timeline.transitionRequested.connect(self.on_transition_request)
        tll.addWidget(self.timeline, 1)
        vsplit.addWidget(tl)
        vsplit.setSizes([560, 270])
        root.addWidget(vsplit)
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
        act(m, "Zoom timeline in", lambda: self.timeline.zoom(1.5), "Ctrl+=")
        act(m, "Zoom timeline out", lambda: self.timeline.zoom(1 / 1.5), "Ctrl+-")
        act(m, "Zoom timeline to fit", self.timeline.zoom_to_fit, "Ctrl+0")

        m = mb.addMenu("&Help")
        act(m, "Keyboard shortcuts", self.show_shortcuts, "F1")
        act(m, "Open error log", self.open_log)
        act(m, "About", lambda: QMessageBox.about(
            self, APP_NAME, f"<b>{APP_NAME}</b><br>A simple video editor for Windows.<br>"
                            f"Rendering powered by FFmpeg ({E.find_ffmpeg()})."))

    # ---------------------------------------------------------------- undo
    def snapshot(self):
        self.undo_stack.append(copy.deepcopy(self.project.to_dict()))
        if len(self.undo_stack) > 200:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self.dirty = True
        self._update_title()

    def _restore(self, d):
        sel = self.timeline.selected
        newp = E.Project.from_dict(d)
        self.project.__dict__.update(newp.__dict__)
        self.timeline.selected = min(sel, len(self.project.clips) - 1)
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
    def _update_title(self):
        name = os.path.basename(self.project_path) if self.project_path else "Untitled"
        self.setWindowTitle(f"{'*' if self.dirty else ''}{name} — {APP_NAME}")

    def _refresh_all(self):
        self.preview.set_canvas(self.project.width, self.project.height)
        key = next((k for k, v in RESOLUTIONS.items() if v == (self.project.width, self.project.height)), None)
        if key:
            self.canvas_combo.blockSignals(True); self.canvas_combo.setCurrentText(key); self.canvas_combo.blockSignals(False)
        self.music_vol.blockSignals(True)
        self.music_vol.setValue(int(self.project.music_volume * 100))
        self.music_vol.blockSignals(False)
        sel = self.timeline.selected
        self.props.set_clip(self.project.clips[sel] if 0 <= sel < len(self.project.clips) else None)
        self.t = min(self.t, self.project.duration)
        self.reload_preview()
        self._update_time()
        self._update_title()

    def _clip_edited(self):
        self.dirty = True
        self._update_title()
        sel = self.timeline.selected
        if 0 <= sel < len(self.project.clips) and self.sender() is self.timeline:
            self.props.set_clip(self.project.clips[sel])
        self.t = min(self.t, self.project.duration)
        self.reload_preview()      # so trims/speed/effects apply in the preview
        self._update_time()

    def _selection_changed(self, idx):
        self.props.set_clip(self.project.clips[idx] if 0 <= idx < len(self.project.clips) else None)

    def _canvas_changed(self, key):
        w, h = RESOLUTIONS[key]
        if (w, h) != (self.project.width, self.project.height):
            self.snapshot()
            self.project.width, self.project.height = w, h
            self.preview.set_canvas(w, h)
            self.reload_preview()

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
        return out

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
                # first clip is vertical → suggest a vertical canvas
                self.project.width, self.project.height = 1080, 1920
            self.timeline.selected = idx
        self._refresh_all()
        if added and self.project.duration * self.timeline.pps > self.timeline.width():
            self.timeline.zoom_to_fit()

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

    # ---------------------------------------------------------------- editing
    def _sel(self):
        i = self.timeline.selected
        return i if 0 <= i < len(self.project.clips) else -1

    def split(self):
        if not self.project.clips:
            return
        idx, start = self.project.clip_at(self.t)
        c = self.project.clips[idx]
        local = self.t - start
        if local < 0.05 or local > c.duration - 0.05:
            self.statusBar().showMessage("Move the playhead inside a clip to split it", 2500)
            return
        self.snapshot()
        sp = 1.0 if c.kind == "image" else c.speed
        cut = c.in_point + local * sp
        b = c.copy()
        if c.kind == "image":
            b.in_point = 0; b.out_point = c.out_point - local; c.out_point = local
        else:
            c.out_point = cut; b.in_point = cut
        c.fade_out = 0; b.fade_in = 0
        c.transition = "none"      # the outgoing transition stays at the end of the second half
        self.project.clips.insert(idx + 1, b)
        self.timeline.selected = idx + 1
        self._refresh_all()
        self.statusBar().showMessage("Clip split", 1500)

    def trim_start(self):
        if not self.project.clips:
            return
        idx, start = self.project.clip_at(self.t)
        c = self.project.clips[idx]
        local = self.t - start
        if 0.05 < local < c.duration - 0.05:
            self.snapshot()
            if c.kind == "image":
                c.out_point -= local
            else:
                c.in_point += local * c.speed
            self.timeline.selected = idx
            self.t = start
            self._refresh_all()

    def trim_end(self):
        if not self.project.clips:
            return
        idx, start = self.project.clip_at(self.t)
        c = self.project.clips[idx]
        local = self.t - start
        if 0.05 < local < c.duration - 0.05:
            self.snapshot()
            if c.kind == "image":
                c.out_point = local
            else:
                c.out_point = c.in_point + local * c.speed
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
        i = self._sel()
        if i < 0:
            return
        self.snapshot()
        self.project.clips.insert(i + 1, self.project.clips[i].copy())
        self.timeline.selected = i + 1
        self._refresh_all()

    def delete_clip(self):
        i = self._sel()
        if i < 0:
            return
        self.snapshot()
        self.project.clips.pop(i)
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

    def reload_preview(self):
        for d in self.preview.decks:
            d.clip_sig = None
        self.render(self.t, self.playing, exact=True)

    def render(self, t: float, playing: bool, exact: bool = False):
        """Make the preview show timeline time t (playing or paused)."""
        proj = self.project
        decks = self.preview.decks
        active = proj.active_at(t) if proj.clips else []
        self.preview.placeholder.setVisible(not active)
        used = set()
        for idx, start in active:
            deck = decks[idx % 2]
            used.add(id(deck))
            c = proj.clips[idx]
            deck.load(idx, c)
            if c.kind != "image":
                pos = int((c.in_point + (t - start) * c.speed) * 1000)
                pos = min(pos, int(c.out_point * 1000) - 1)
                deck.set_position(pos, playing, tolerance_ms=(250 if playing else (0 if exact else 15)))
        # preload the next clip so cuts and transitions start without a hiccup
        if active:
            nxt = active[-1][0] + 1
            if nxt < len(proj.clips) and t > proj.start_of(nxt) - 1.5:
                deck = decks[nxt % 2]
                if id(deck) not in used:
                    c = proj.clips[nxt]
                    deck.load(nxt, c)
                    if c.kind != "image":
                        deck.set_position(int(c.in_point * 1000), False, tolerance_ms=50)
                    deck.container.setVisible(False)
                    deck.audio.setVolume(0)
                    used.add(id(deck))
        for d in decks:
            if id(d) not in used:
                d.release()
        # visuals + audio levels
        def vol(c):
            return 0.0 if c.muted or c.kind == "image" else min(1.0, c.volume)
        if len(active) == 2:
            (i0, _s0), (i1, s1) = active
            d = proj.transition_length(i0)
            p = (t - s1) / d if d > 0 else 1.0
            self.preview.apply_transition(proj.clips[i0].transition, p, decks[i0 % 2], decks[i1 % 2])
            decks[i0 % 2].audio.setVolume(vol(proj.clips[i0]) * (1 - p))
            decks[i1 % 2].audio.setVolume(vol(proj.clips[i1]) * p)
        elif len(active) == 1:
            i = active[0][0]
            decks[i % 2].reset_effect()
            decks[i % 2].container.setZValue(2)
            self.preview.flash.setVisible(False)
            decks[i % 2].audio.setVolume(vol(proj.clips[i]))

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
        if not self.project.clips:
            return
        if self.t >= self.project.duration - 0.05:
            self.t = 0.0
        self.playing = True
        self.play_btn.setIcon(self.style().standardIcon(QStyle.SP_MediaPause))
        self._clock_ref = (time.monotonic(), self.t)
        self.render(self.t, True, exact=True)
        self.tick.start()

    def pause(self):
        was = self.playing
        self.playing = False
        self.play_btn.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))
        self.tick.stop()
        if was:
            self.render(self.t, False)

    def _on_tick(self):
        if not self.project.clips:
            self.pause(); return
        t0, base = self._clock_ref
        t = base + (time.monotonic() - t0)
        # if the main clip's media is still loading, hold the clock so audio/video don't jump
        idx, _ = self.project.clip_at(self.t)
        deck = self.preview.decks[idx % 2]
        if self.project.clips[idx].kind != "image" and deck.pending_pos is not None:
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

    def _update_time(self):
        self.timeline.playhead = self.t
        if not self.timeline._drag:      # don't fight the user while they drag in the timeline
            self.timeline.ensure_visible(self.t)
        self.timeline.update()
        dur = self.project.duration
        self.time_lbl.setText(f"{fmt_time(self.t)} / {fmt_time(dur)}")
        if not self.scrub.isSliderDown():
            self.scrub.blockSignals(True)
            self.scrub.setRange(0, max(1, int(dur * 1000)))
            self.scrub.setValue(int(self.t * 1000))
            self.scrub.blockSignals(False)

    # ---------------------------------------------------------------- project files
    def _confirm_discard(self) -> bool:
        if not self.dirty or not self.project.clips:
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
        missing = [c.path for c in p.clips if not os.path.exists(c.path)]
        self.pause()
        self.project.__dict__.update(p.__dict__)
        self.project_path = path
        self.undo_stack.clear(); self.redo_stack.clear()
        self.dirty = False
        self.import_files(sorted({c.path for c in p.clips if os.path.exists(c.path)}))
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
        self.statusBar().showMessage(f"Saved {path}", 3000)
        return True

    def closeEvent(self, e):
        if self._confirm_discard():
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
        src_t = c.in_point + (self.t - start) * (1 if c.kind == "image" else c.speed)
        path, _ = QFileDialog.getSaveFileName(self, "Save frame", "frame.png", "PNG (*.png);;JPEG (*.jpg)")
        if path:
            ok = E.export_frame(c, src_t, path)
            self.statusBar().showMessage("Frame saved" if ok else "Could not save frame", 3000)

    def export(self):
        if not self.project.clips:
            QMessageBox.information(self, APP_NAME, "Add some clips to the timeline first.")
            return
        self.pause()
        dlg = ExportDialog(self.project, self)
        if dlg.exec() != QDialog.Accepted:
            return
        fmt, w, h, fps, quality = dlg.values()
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
        try:
            args, workdir = E.build_export_command(proj, out, fmt, quality)
        except Exception as ex:
            QMessageBox.critical(self, "Export failed", str(ex)); return

        total = max(proj.duration, 0.01)
        prog = QProgressDialog("Rendering…", "Cancel", 0, 1000, self)
        prog.setWindowTitle("Exporting")
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        prog.setValue(0)
        proc = QProcess(self)
        proc.setWorkingDirectory(workdir)
        log = []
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
            log.append(bytes(proc.readAllStandardError()).decode("utf-8", "replace"))

        def on_done(code, _status):
            prog.canceled.disconnect()   # closing a QProgressDialog emits canceled()
            prog.close()
            if cancelled["v"]:
                try: os.remove(out)
                except OSError: pass
                self.statusBar().showMessage("Export cancelled", 3000)
                return
            if code == 0:
                r = QMessageBox.information(self, "Export complete", f"Saved to:\n{out}",
                                            QMessageBox.Open | QMessageBox.Ok)
                if r == QMessageBox.Open:
                    from PySide6.QtGui import QDesktopServices
                    QDesktopServices.openUrl(QUrl.fromLocalFile(out))
            else:
                tail = "".join(log)[-2500:]
                QMessageBox.critical(self, "Export failed", f"FFmpeg exited with code {code}.\n\n{tail}")

        proc.readyReadStandardOutput.connect(on_out)
        proc.readyReadStandardError.connect(on_err)
        proc.finished.connect(on_done)
        def on_cancel():
            cancelled["v"] = True
            proc.kill()

        prog.canceled.connect(on_cancel)
        proc.start(args[0], args[1:])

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
Q / W — Trim clip start / end to playhead
T — Add a crossfade at the cut nearest the playhead
Delete — Delete selected clip
Ctrl+D — Duplicate clip
Ctrl+← / Ctrl+→ — Move clip earlier / later
Ctrl+Z / Ctrl+Y — Undo / redo
Ctrl+I — Import media
Ctrl+E — Export video
Ctrl+S — Save project
Ctrl+mouse wheel — Zoom timeline

Timeline: drag clips to reorder, drag the blue edges of the
selected clip to trim, drag the ruler or the red playhead to scrub.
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
    app.setFont(QFont("Segoe UI", 11))
    app.setStyleSheet("""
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


# =========================================================================== self test
def run_selftest(app, win) -> None:
    """End-to-end check used by the CI build on real Windows. Exits the app with 0 = pass, 1 = fail."""
    import traceback
    work = tempfile.mkdtemp(prefix="clipforge_selftest_")
    ff = E.find_ffmpeg()
    log(f"SELFTEST start  ffmpeg={ff}  work={work}  python={sys.version.split()[0]}  frozen={getattr(sys, 'frozen', False)}")

    # Dialogs would block an unattended run, so record them instead.
    def fake_box(*a, **k):
        msg = " | ".join(str(x) for x in a[1:3])
        log("DIALOG: " + msg)
        if "fail" in msg.lower() or "could not" in msg.lower() or "wrong" in msg.lower():
            _SELFTEST_FAILURES.append("dialog: " + msg)
        return QMessageBox.Ok
    QMessageBox.warning = staticmethod(fake_box)
    QMessageBox.critical = staticmethod(fake_box)
    QMessageBox.information = staticmethod(fake_box)

    def check(cond, what):
        log(("PASS  " if cond else "FAIL  ") + what)
        if not cond:
            _SELFTEST_FAILURES.append(what)

    vid, img, mus = (os.path.join(work, n) for n in ("clip.mp4", "photo.png", "music.mp3"))
    E.run_quiet([ff, "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30", "-f", "lavfi",
                 "-i", "sine=f=440", "-t", "4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", vid])
    E.run_quiet([ff, "-y", "-f", "lavfi", "-i", "mandelbrot=size=800x600", "-frames:v", "1", img])
    E.run_quiet([ff, "-y", "-f", "lavfi", "-i", "sine=f=220", "-t", "6", mus])
    check(all(os.path.exists(p) for p in (vid, img, mus)), "generate test media with ffmpeg")

    state = {}

    def step1():
        infos = win.import_files([vid, img, mus])
        check(len(infos) == 3, f"import 3 files (got {len(infos)})")
        check(win.bin.count() == 3, f"media bin shows 3 items (got {win.bin.count()})")
        kinds = sorted(i.kind for i in infos)
        check(kinds == ["audio", "image", "video"], f"detected kinds {kinds}")
        v = next((i for i in infos if i.kind == "video"), None)
        check(v is not None and v.has_audio and abs(v.duration - 4) < 0.2,
              f"video probe {v}")
        win.add_to_timeline([vid, img])
        check(len(win.project.clips) == 2, f"add 2 clips to timeline (got {len(win.project.clips)})")
        win.add_to_timeline([mus])
        check(win.project.music_path == mus, "set background music")
        # timeline: select + split + undo + reorder
        win.timeline.selected = 0; win._selection_changed(0)
        win.seek(1.0); win.split()
        check(len(win.project.clips) == 3, "split clip")
        win.undo()
        check(len(win.project.clips) == 2, "undo split")
        win.timeline.selected = 0; win.move_clip(1)
        check(win.project.clips[1].kind == "video", "move clip right")
        win.move_clip(-1)
        # mute via the properties panel
        win.timeline.selected = 0; win._selection_changed(0)
        win.props.mute.setChecked(True)
        check(win.project.clips[0].muted, "mute checkbox mutes clip")
        win.seek(0.5)
        check(win.audio.volume() == 0, f"preview audio muted (volume={win.audio.volume()})")
        win.props.mute.setChecked(False)
        win.seek(0.5)
        check(win.audio.volume() > 0, f"preview audio unmuted (volume={win.audio.volume()})")
        win.play()
        state["t0"] = win.t
        QTimer.singleShot(2500, step2)

    def step2():
        log(f"player status={win.player.mediaStatus()} error={win.player.error()} '{win.player.errorString()}' "
            f"hasVideo={win.player.hasVideo()} pos={win.player.position()}")
        check(win.t > state["t0"] + 0.8, f"playback advances (t {state['t0']:.2f} -> {win.t:.2f})")
        check(win.player.error() == QMediaPlayer.NoError, f"media player error: {win.player.errorString()}")
        win.pause()
        check(vid in THUMBS.pix, "thumbnail generated")
        # scrubbing while paused must show the frame at that time
        win.seek(0.5)
        QTimer.singleShot(900, scrub_a)

    def frame_time(deck):
        f = deck.video.videoSink().videoFrame()
        return f.startTime() / 1e6 if f.isValid() and f.startTime() >= 0 else -1.0

    def scrub_a():
        deck = win.preview.decks[0]
        ft = frame_time(deck)
        check(abs(ft - 0.5) < 0.25, f"paused scrub to 0.5s shows frame at {ft:.2f}s")
        win.seek(3.0)
        QTimer.singleShot(900, scrub_b)

    def scrub_b():
        ft = frame_time(win.preview.decks[0])
        check(abs(ft - 3.0) < 0.25, f"paused scrub to 3.0s shows frame at {ft:.2f}s")
        win.scrub.setValue(1500)   # the seek bar under the preview
        check(abs(win.t - 1.5) < 0.01, f"seek bar moves playhead (t={win.t:.2f})")
        # timeline zoom keeps the playhead on screen and never scrolls into empty space
        tl = win.timeline
        win.seek(2.0); tl.zoom_to_fit()
        ok = True
        for f in [1.5] * 8 + [1 / 1.5] * 14:
            tl.zoom(f)
            x = tl.x_of(tl.playhead)
            ok &= (0 <= x <= tl.width()) and (0 <= tl.offset <= tl.max_offset() + 0.5)
        check(ok, f"zoom +/- keeps playhead visible (pps {tl.pps:.1f}, offset {tl.offset:.0f})")
        check(tl.pps >= tl.fit_pps() * 0.5 - 1e-6, "zoom out stops at a sensible minimum")
        # play controls centred under the preview
        pc = win.play_btn.mapTo(win, win.play_btn.rect().center()).x()
        vc = win.preview.mapTo(win, win.preview.rect().center()).x()
        check(abs(pc - vc) < 30, f"play button centred under preview ({pc} vs {vc})")
        # transitions
        win.set_transition(0, "fade", 1.0)
        st = win.project.starts()
        check(abs(st[1] - 3.0) < 0.01 and abs(win.project.duration - 8.0) < 0.01,
              f"crossfade overlaps clips (starts {st}, length {win.project.duration:.2f})")
        win.seek(3.5)
        d0, d1 = win.preview.decks
        both = d0.container.isVisible() and d1.container.isVisible()
        check(both and 0.3 < d1.container.opacity() < 0.7,
              f"preview blends both clips mid-transition (opacity {d1.container.opacity():.2f})")
        win.set_transition(0, "slideleft", 1.0)
        win.seek(3.5)
        check(d0.container.pos().x() < -100 and d1.container.pos().x() > 100,
              f"slide moves both clips ({d0.container.pos().x():.0f}, {d1.container.pos().x():.0f})")
        win.set_transition(0, "fade", 1.0)
        # play through the transition
        win.seek(2.5); win.play()
        QTimer.singleShot(2000, after_transition_play)

    def after_transition_play():
        check(win.t > 3.9, f"playback runs through the transition (t={win.t:.2f})")
        win.pause()
        frames = STRIPS.frames.get(vid, [])
        check(len(frames) >= 6, f"timeline filmstrip has {len(frames)} frames from across the video")
        # export, exactly as the Export button does it
        out = os.path.join(work, "export.mp4")
        args, wd = E.build_export_command(win.project, out, "MP4 (H.264)", "Balanced")
        r = E.run_quiet(args, cwd=wd)
        if r.returncode != 0:
            log(r.stderr.decode("utf-8", "replace")[-3000:])
        check(r.returncode == 0 and os.path.exists(out), f"export mp4 with transition (code {r.returncode})")
        if os.path.exists(out):
            d = E.probe(out).duration
            check(abs(d - win.project.duration) < 0.3, f"export duration {d:.2f} vs {win.project.duration:.2f}")
        finish()

    def finish():
        log("SELFTEST " + ("FAILED: " + "; ".join(f.splitlines()[-1] for f in _SELFTEST_FAILURES)
                           if _SELFTEST_FAILURES else "PASSED"))
        win.dirty = False
        app.exit(1 if _SELFTEST_FAILURES else 0)

    def guarded(fn):
        def run():
            try:
                fn()
            except Exception:
                _SELFTEST_FAILURES.append(traceback.format_exc())
                log("ERROR\n" + traceback.format_exc())
                finish()
        return run

    step2 = guarded(step2)
    scrub_a = guarded(scrub_a)
    scrub_b = guarded(scrub_b)
    after_transition_play = guarded(after_transition_play)
    QTimer.singleShot(500, guarded(step1))
    QTimer.singleShot(60000, lambda: (_SELFTEST_FAILURES.append("timeout"), finish()))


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
        run_selftest(app, win)
        return app.exec()
    args = [a for a in sys.argv[1:] if os.path.exists(a)]
    if args:
        if args[0].lower().endswith(".cfproj"):
            win.open_project(args[0])
        else:
            win.add_to_timeline(args)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
