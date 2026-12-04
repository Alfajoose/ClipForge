"""Animation curves for ClipForge: a studio-style graph editor for keyframes.

- EaseEditor: the shape of the motion between two keyframes, as a curve with two Bézier handles you drag
  (overshoot allowed), plus a ball that plays the motion.
- ValueGraph: every animated setting of a clip over time; click a piece of a curve to pick it, drag the
  keyframe dots to change their time and value.
- CurvesWindow: both, with a gallery of ready-made curves, your saved curves, and "apply to" choices.
"""
from __future__ import annotations

import math

from ui_base import *  # noqa: F401,F403
import ui_base as B
import engine as E
from PySide6.QtGui import QPolygonF, QBrush, QPixmap
from PySide6.QtCore import QElapsedTimer
from PySide6.QtWidgets import QLineEdit

PROP_INFO = {   # name, colour, how the value is shown
    "scale": ("Size", "#ff9f43", "pct"),
    "x": ("Position X", "#4cc9f0", "pct"),
    "y": ("Position Y", "#80ed99", "pct"),
    "opacity": ("Opacity", "#f7d046", "pct"),
    "angle": ("Rotation", "#c77dff", "deg"),
    "volume": ("Volume", "#ff6b9a", "pct"),
    "mask_x": ("Mask X", "#9aa5ff", "pct"),
    "mask_y": ("Mask Y", "#7bdff2", "pct"),
    "rx": ("Reframe X", "#b8f2e6", "pct"),
    "ry": ("Reframe Y", "#ffd6a5", "pct"),
}
SHORT = {"linear": "Linear", "smooth": "Ease in-out", "in": "Ease in", "out": "Ease out", "cubic_in": "Strong in",
         "cubic_out": "Strong out", "smoother": "Extra smooth", "back_in": "Wind up", "back_out": "Overshoot",
         "back_inout": "Wind && over", "elastic_out": "Elastic", "bounce_out": "Bounce", "hold": "Hold"}
PRESET_ORDER = ["linear", "smooth", "in", "out", "cubic_in", "cubic_out", "smoother",
                "back_in", "back_out", "back_inout", "elastic_out", "bounce_out", "hold"]


def prop_name(p):
    return PROP_INFO.get(p, (p, "#ffffff", "pct"))[0]


def prop_color(p):
    return QColor(PROP_INFO.get(p, (p, "#ffffff", "pct"))[1])


def fmt_value(p, v):
    if PROP_INFO.get(p, ("", "", "pct"))[2] == "deg":
        return f"{v:.1f}°"
    return f"{v * 100:.0f}%"


def ease_samples(kind, n=64):
    return [(i / n, E._ease(i / n, kind)) for i in range(n + 1)]


def ease_icon(kind, w=64, h=48, color="#ff7a2f", bg="#24211e"):
    """A small picture of a curve (for the preset gallery)."""
    pm = QPixmap(w, h); pm.fill(QColor(bg))
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    lo, hi = -0.45, 1.45
    m = 6
    def pt(u, y):
        return QPointF(m + u * (w - 2 * m), h - m - (y - lo) / (hi - lo) * (h - 2 * m))
    p.setPen(QPen(QColor(255, 255, 255, 30), 1))
    p.drawLine(pt(0, 0), pt(1, 0)); p.drawLine(pt(0, 1), pt(1, 1))
    path = QPainterPath()
    for i, (u, y) in enumerate(ease_samples(kind, 48)):
        (path.moveTo if i == 0 else path.lineTo)(pt(u, y))
    if kind == "hold":
        path = QPainterPath(); path.moveTo(pt(0, 0)); path.lineTo(pt(1, 0)); path.lineTo(pt(1, 1))
    p.setPen(QPen(QColor(color), 2)); p.drawPath(path)
    p.end()
    return QIcon(pm)


class EaseEditor(QWidget):
    """The motion between two keyframes as a graph: time across, progress up. Drag the two handles."""
    changed = Signal(str)        # while dragging (live)
    committed = Signal(str)      # mouse released / preset picked
    aboutToEdit = Signal()

    LO, HI = -0.6, 1.6

    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind = "smooth"
        self.bez = E.EASE_BEZ["smooth"]
        self.color = QColor(ACCENT)
        self._drag = None
        self._hover = None
        self.setMouseTracking(True)
        self.setMinimumSize(220, 220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._t0 = 0.0
        self.anim = QTimer(self, interval=16, timeout=self.update)
        self._clock = QElapsedTimer(); self._clock.start()
        self.setToolTip("Drag the two round handles to shape the motion.\n"
                        "Steep = fast, flat = slow. Above the top line = overshoot.")

    def set_kind(self, kind, color=None):
        self.kind = kind or "linear"
        b = E.parse_bez(self.kind)
        self.bez = b if b is not None else E.EASE_BEZ.get(self.kind)
        if color is not None:
            self.color = QColor(color)
        self.update()

    def has_handles(self):
        return self.bez is not None

    def showEvent(self, e):
        self.anim.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.anim.stop()
        super().hideEvent(e)

    # geometry
    def plot(self):
        m = 18
        side = min(self.width() - 2 * m, self.height() - 2 * m - 34)
        return QRectF((self.width() - side) / 2, m, side, side)

    def to_px(self, u, y):
        r = self.plot()
        return QPointF(r.left() + u * r.width(), r.bottom() - (y - self.LO) / (self.HI - self.LO) * r.height())

    def from_px(self, pt):
        r = self.plot()
        return ((pt.x() - r.left()) / r.width(), self.LO + (r.bottom() - pt.y()) / r.height() * (self.HI - self.LO))

    def handles(self):
        if self.bez is None:
            return []
        x1, y1, x2, y2 = self.bez
        return [self.to_px(x1, y1), self.to_px(x2, y2)]

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(28, 26, 23))
        r = self.plot()
        p.fillRect(r, QColor(34, 31, 28))
        # grid
        p.setPen(QPen(QColor(255, 255, 255, 14), 1))
        for i in range(1, 10):
            x = r.left() + r.width() * i / 10
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        for yv in (-0.5, 0.25, 0.5, 0.75, 1.5):
            pt = self.to_px(0, yv); p.drawLine(QPointF(r.left(), pt.y()), QPointF(r.right(), pt.y()))
        p.setPen(QPen(QColor(255, 255, 255, 60), 1, Qt.DashLine))
        for yv in (0.0, 1.0):
            pt = self.to_px(0, yv); p.drawLine(QPointF(r.left(), pt.y()), QPointF(r.right(), pt.y()))
        p.setPen(QColor(140, 133, 122)); p.setFont(QFont(B.UI_FONT, 8))
        p.drawText(QRectF(r.left() + 3, self.to_px(0, 1).y() - 15, 120, 14), Qt.AlignLeft, "end value")
        p.drawText(QRectF(r.left() + 3, self.to_px(0, 0).y() + 1, 120, 14), Qt.AlignLeft, "start value")
        p.drawText(QRectF(r.left(), r.bottom() + 1, r.width(), 14), Qt.AlignCenter, "time →")
        # handles
        if self.bez is not None:
            h1, h2 = self.handles()
            p.setPen(QPen(QColor(236, 232, 224, 150), 1.2))
            p.drawLine(self.to_px(0, 0), h1); p.drawLine(self.to_px(1, 1), h2)
        # curve
        path = QPainterPath()
        if self.kind == "hold":
            path.moveTo(self.to_px(0, 0)); path.lineTo(self.to_px(1, 0)); path.lineTo(self.to_px(1, 1))
        else:
            for i, (u, y) in enumerate(ease_samples(self.kind, 120)):
                (path.moveTo if i == 0 else path.lineTo)(self.to_px(u, y))
        p.setPen(QPen(self.color, 3)); p.setBrush(Qt.NoBrush); p.drawPath(path)
        for u, y in ((0, 0), (1, 1)):
            p.setPen(Qt.NoPen); p.setBrush(QColor(236, 232, 224)); p.drawEllipse(self.to_px(u, y), 4, 4)
        for i, h in enumerate(self.handles()):
            on = self._drag == i or self._hover == i
            p.setPen(QPen(QColor(20, 18, 16), 1.5)); p.setBrush(QColor(ACCENT_HOT) if on else QColor(236, 232, 224))
            p.drawEllipse(h, 7 if on else 6, 7 if on else 6)
        # the motion, played: a ball across the strip under the graph, and a dot riding the curve
        ph = (self._clock.elapsed() / 1000.0) % 2.2
        u = min(1.0, ph / 1.6)
        y = E._ease(u, self.kind)
        p.setPen(Qt.NoPen); p.setBrush(self.color); p.drawEllipse(self.to_px(u, y), 4.5, 4.5)
        sy = r.bottom() + 24
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawLine(QPointF(r.left(), sy), QPointF(r.right(), sy))
        p.setPen(QPen(QColor(255, 255, 255, 70), 1, Qt.DashLine))
        for yv in (0.0, 1.0):
            x = r.left() + 10 + yv * (r.width() - 20); p.drawLine(QPointF(x, sy - 7), QPointF(x, sy + 7))
        bx = r.left() + 10 + y * (r.width() - 20)
        p.setPen(Qt.NoPen); p.setBrush(self.color); p.drawEllipse(QPointF(bx, sy), 7, 7)
        p.end()

    def _hit(self, pos):
        for i, h in enumerate(self.handles()):
            if (h.x() - pos.x()) ** 2 + (h.y() - pos.y()) ** 2 <= 12 ** 2:
                return i
        return None

    def mousePressEvent(self, e):
        pos = e.position()
        i = self._hit(pos)
        if i is None and self.bez is None and self.plot().contains(pos):
            # elastic / bounce / hold have no handles: start a custom curve from a plain ease
            self.bez = E.EASE_BEZ["smooth"]
            i = self._hit(pos)
        if i is None and self.bez is not None and self.plot().contains(pos):
            hs = self.handles()       # grab the nearer handle
            i = min(range(2), key=lambda k: (hs[k].x() - pos.x()) ** 2 + (hs[k].y() - pos.y()) ** 2)
        if i is not None:
            self.aboutToEdit.emit()
            self._drag = i
            self._move(pos)

    def _move(self, pos):
        u, y = self.from_px(pos)
        u = min(1.0, max(0.0, u)); y = min(self.HI - 0.05, max(self.LO + 0.05, y))
        if not QApplication.keyboardModifiers() & Qt.ShiftModifier:   # snap to tidy numbers (Shift = free)
            u, y = round(u * 20) / 20, round(y * 20) / 20
        x1, y1, x2, y2 = self.bez
        if self._drag == 0:
            x1, y1 = u, y
        else:
            x2, y2 = u, y
        self.bez = (x1, y1, x2, y2)
        self.kind = E.make_bez(*self.bez)
        self.update()
        self.changed.emit(self.kind)

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self._move(e.position())
            return
        h = self._hit(e.position())
        if h != self._hover:
            self._hover = h
            self.setCursor(Qt.SizeAllCursor if h is not None else Qt.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.committed.emit(self.kind)
            self.update()


class ValueGraph(QWidget):
    """Every animated setting of a clip over the clip's time, each in its own colour, scaled to fit
    ("normalised" like a studio graph editor). Click a curve piece to select it; drag dots to move keys."""
    segmentPicked = Signal(str, int)     # prop, key index the piece starts at
    aboutToEdit = Signal()
    edited = Signal()                    # while dragging
    committed = Signal()                 # drag finished
    seekRequested = Signal(float)        # clip time

    def __init__(self, parent=None):
        super().__init__(parent)
        self.clip = None
        self.props = []
        self.sel = None              # (prop, i)
        self.local_t = 0.0
        self._drag = None
        self._hover = None
        self.setMouseTracking(True)
        self.setMinimumHeight(220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_clip(self, clip, props):
        self.clip = clip
        self.props = list(props)
        if self.sel and (self.sel[0] not in self.props or not E.has_kf(clip, self.sel[0])):
            self.sel = None
        self.update()

    def keys(self, prop):
        ks = (self.clip.keyframes or {}).get(prop) or [] if self.clip else []
        ks.sort(key=lambda k: k[0])
        return ks

    def plot(self):
        return QRectF(46, 14, self.width() - 60, self.height() - 38)

    def dur(self):
        return max(0.05, self.clip.duration if self.clip else 1.0)

    def range_of(self, prop):
        vs = [k[1] for k in self.keys(prop)]
        if not vs:
            return 0.0, 1.0
        # include the overshoot of the curves
        ks = self.keys(prop)
        for k0, k1 in zip(ks, ks[1:]):
            for u, y in ease_samples(E.key_ease(k0), 24):
                vs.append(k0[1] + (k1[1] - k0[1]) * y)
        lo, hi = min(vs), max(vs)
        if hi - lo < 1e-6:
            pad = max(0.05, abs(hi) * 0.2)
            return lo - pad, hi + pad
        pad = (hi - lo) * 0.12
        return lo - pad, hi + pad

    def x_of(self, t):
        r = self.plot()
        return r.left() + t / self.dur() * r.width()

    def t_of(self, x):
        r = self.plot()
        return (x - r.left()) / r.width() * self.dur()

    def y_of(self, prop, v):
        r = self.plot()
        lo, hi = self.range_of(prop)
        return r.bottom() - (v - lo) / (hi - lo) * r.height()

    def v_of(self, prop, y, rng):
        r = self.plot()
        lo, hi = rng
        return lo + (r.bottom() - y) / r.height() * (hi - lo)

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(28, 26, 23))
        r = self.plot()
        p.fillRect(r, QColor(34, 31, 28))
        p.setFont(QFont(B.UI_FONT, 8))
        # time grid
        d = self.dur()
        step = next(s for s in (0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 300) if d / s <= 10)
        t = 0.0
        while t <= d + 1e-6:
            x = self.x_of(t)
            p.setPen(QPen(QColor(255, 255, 255, 16), 1)); p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            p.setPen(QColor(126, 119, 108))
            p.drawText(QRectF(x - 30, r.bottom() + 3, 60, 14), Qt.AlignCenter, f"{t:g}s")
            t += step
        if not self.clip or not self.props:
            p.setPen(QColor(150, 143, 132)); p.setFont(QFont(B.UI_FONT, 10))
            p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap,
                       "No animation on this clip yet.\nSet keyframes with the ◇ buttons in the settings panel "
                       "(or press K on a setting) at two different times — the curves show up here.")
            p.end(); return
        for prop in self.props:
            ks = self.keys(prop)
            if not ks:
                continue
            col = prop_color(prop)
            selp = self.sel is not None and self.sel[0] == prop
            path = QPainterPath()
            x0 = self.x_of(0)
            path.moveTo(x0, self.y_of(prop, ks[0][1]))
            path.lineTo(self.x_of(ks[0][0]), self.y_of(prop, ks[0][1]))
            for i, (k0, k1) in enumerate(zip(ks, ks[1:])):
                kind = E.key_ease(k0)
                n = max(8, int((self.x_of(k1[0]) - self.x_of(k0[0])) / 3))
                for j in range(1, n + 1):
                    u = j / n
                    if kind == "hold":
                        y = 0.0 if u < 1 else 1.0
                    else:
                        y = E._ease(u, kind)
                    path.lineTo(self.x_of(k0[0] + (k1[0] - k0[0]) * u), self.y_of(prop, k0[1] + (k1[1] - k0[1]) * y))
            path.lineTo(self.x_of(d), self.y_of(prop, ks[-1][1]))
            p.setPen(QPen(col if selp or self.sel is None else QColor(col.red(), col.green(), col.blue(), 110),
                          2.4 if selp else 1.6))
            p.setBrush(Qt.NoBrush); p.drawPath(path)
            if selp and self.sel[1] + 1 < len(ks):      # the picked piece, highlighted
                k0, k1 = ks[self.sel[1]], ks[self.sel[1] + 1]
                hl = QRectF(self.x_of(k0[0]), r.top(), self.x_of(k1[0]) - self.x_of(k0[0]), r.height())
                p.fillRect(hl, QColor(col.red(), col.green(), col.blue(), 22))
            for i, k in enumerate(ks):
                pt = QPointF(self.x_of(k[0]), self.y_of(prop, k[1]))
                on = (self._drag and self._drag["prop"] == prop and self._drag["i"] == i) or self._hover == (prop, i)
                s = 6.5 if on else 5
                poly = QPolygonF([QPointF(pt.x(), pt.y() - s), QPointF(pt.x() + s, pt.y()),
                                  QPointF(pt.x(), pt.y() + s), QPointF(pt.x() - s, pt.y())])
                p.setPen(QPen(QColor(20, 18, 16), 1.2)); p.setBrush(QColor(ACCENT_HOT) if on else col)
                p.drawPolygon(poly)
                if on:
                    p.setPen(QColor(236, 232, 224))
                    p.drawText(QRectF(pt.x() + 8, pt.y() - 20, 140, 14), Qt.AlignLeft,
                               f"{prop_name(prop)} {fmt_value(prop, k[1])} @ {k[0]:.2f}s")
        # playhead
        if 0 <= self.local_t <= d:
            x = self.x_of(self.local_t)
            p.setPen(QPen(QColor(ACCENT), 1.5)); p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        p.end()

    def key_hit(self, pos):
        for prop in reversed(self.props):
            for i, k in enumerate(self.keys(prop)):
                if abs(self.x_of(k[0]) - pos.x()) <= 8 and abs(self.y_of(prop, k[1]) - pos.y()) <= 8:
                    return prop, i
        return None

    def segment_hit(self, pos):
        t = self.t_of(pos.x())
        best = None
        for prop in self.props:
            ks = self.keys(prop)
            for i, (k0, k1) in enumerate(zip(ks, ks[1:])):
                if k0[0] <= t <= k1[0]:
                    u = (t - k0[0]) / max(1e-6, k1[0] - k0[0])
                    y = self.y_of(prop, k0[1] + (k1[1] - k0[1]) * E._ease(u, E.key_ease(k0)))
                    dist = abs(y - pos.y())
                    if dist < 14 and (best is None or dist < best[0]):
                        best = (dist, prop, i)
        return (best[1], best[2]) if best else None

    def mousePressEvent(self, e):
        pos = e.position()
        if not self.clip:
            return
        kh = self.key_hit(pos)
        if kh:
            prop, i = kh
            ks = self.keys(prop)
            self.aboutToEdit.emit()
            self._drag = {"prop": prop, "i": i, "rng": self.range_of(prop), "p0": pos, "t0": ks[i][0],
                          "v0": ks[i][1], "moved": False}
            seg = i if i + 1 < len(ks) else max(0, i - 1)
            if len(ks) > 1:
                self.sel = (prop, seg); self.segmentPicked.emit(prop, seg)
            self.update()
            return
        sh = self.segment_hit(pos)
        if sh:
            self.sel = sh
            self.segmentPicked.emit(*sh)
            self.update()
            return
        if self.plot().contains(pos):
            self.seekRequested.emit(max(0.0, min(self.dur(), self.t_of(pos.x()))))

    def mouseMoveEvent(self, e):
        pos = e.position()
        d = self._drag
        if d:
            ks = self.keys(d["prop"])
            i = d["i"]
            if i >= len(ks):
                return
            dx, dy = pos.x() - d["p0"].x(), pos.y() - d["p0"].y()
            if not d["moved"] and abs(dx) < 3 and abs(dy) < 3:
                return
            d["moved"] = True
            shift = bool(e.modifiers() & Qt.ShiftModifier)     # Shift: only up/down (keep the time)
            t = d["t0"] if shift else self.t_of(self.x_of(d["t0"]) + dx)
            lo = ks[i - 1][0] + 0.02 if i > 0 else 0.0
            hi = ks[i + 1][0] - 0.02 if i + 1 < len(ks) else self.dur()
            t = round(min(hi, max(lo, t)), 3)
            v = self.v_of(d["prop"], self.y_of(d["prop"], d["v0"]) + dy, d["rng"]) if True else d["v0"]
            if d["prop"] in ("opacity", "volume"):
                v = max(0.0, min(1.5 if d["prop"] == "volume" else 1.0, v))
            elif d["prop"] == "scale":
                v = max(0.01, v)
            ks[i] = [t, round(v, 4)] + list(ks[i][2:])
            self.edited.emit()
            self.update()
            return
        h = self.key_hit(pos)
        if h != self._hover:
            self._hover = h
            self.setCursor(Qt.SizeAllCursor if h else Qt.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, e):
        if self._drag:
            moved = self._drag["moved"]
            self._drag = None
            if moved:
                self.committed.emit()
            self.update()


class CurvesWindow(QDialog):
    """The graph editor window. It works on the clip the main window has selected."""
    APPLY = ("This piece only", "Every piece of this setting", "Every keyframe on this clip")

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Animation curves")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(1080, 560)
        self.clip = None
        self.ref = None
        self._editing = False
        v = QVBoxLayout(self); v.setContentsMargins(10, 10, 10, 10); v.setSpacing(8)
        top = QHBoxLayout()
        self.title = QLabel("Select a clip with keyframes"); self.title.setStyleSheet("font-size:14px;font-weight:600;")
        top.addWidget(self.title, 1)
        self.hint = QLabel("Click a curve piece to edit its motion · drag ◆ to move keys (Shift: value only)")
        self.hint.setStyleSheet("color:#8f887d;")
        top.addWidget(self.hint)
        v.addLayout(top)
        body = QHBoxLayout(); body.setSpacing(10)
        v.addLayout(body, 1)

        # left: settings list
        left = QVBoxLayout()
        left.addWidget(QLabel("Animated settings"))
        self.plist = QListWidget(); self.plist.setFixedWidth(150)
        self.plist.itemChanged.connect(lambda _i: self._refresh_graph())
        self.plist.itemClicked.connect(lambda it: self._prop_clicked(it, None))
        left.addWidget(self.plist, 1)
        body.addLayout(left)

        # middle: value graph
        self.graph = ValueGraph()
        self.graph.segmentPicked.connect(self._segment_picked)
        self.graph.aboutToEdit.connect(self._snapshot)
        self.graph.edited.connect(self._live)
        self.graph.committed.connect(self._commit)
        self.graph.seekRequested.connect(self._seek)
        body.addWidget(self.graph, 3)

        # right: curve editor + presets
        right = QVBoxLayout(); right.setSpacing(6)
        self.seg_label = QLabel("Motion between two keyframes")
        self.seg_label.setStyleSheet("font-weight:600;")
        right.addWidget(self.seg_label)
        self.ease = EaseEditor()
        self.ease.aboutToEdit.connect(self._snapshot)
        self.ease.changed.connect(lambda k: self._apply_ease(k, live=True))
        self.ease.committed.connect(lambda k: self._apply_ease(k, live=False))
        right.addWidget(self.ease, 3)
        row = QHBoxLayout()
        row.addWidget(QLabel("Apply to:"))
        self.apply_to = QComboBox(); self.apply_to.addItems(self.APPLY)
        row.addWidget(self.apply_to, 1)
        right.addLayout(row)
        self.bez_edit = QLineEdit(); self.bez_edit.setPlaceholderText("cubic-bezier(x1, y1, x2, y2)")
        self.bez_edit.setToolTip("The curve as numbers (the same as CSS cubic-bezier). Paste numbers here and press Enter.")
        self.bez_edit.returnPressed.connect(self._typed_bez)
        right.addWidget(self.bez_edit)
        self.presets = QListWidget()
        self.presets.setViewMode(QListView.IconMode); self.presets.setIconSize(QSize(64, 48))
        self.presets.setGridSize(QSize(92, 78)); self.presets.setMovement(QListView.Static)
        self.presets.setResizeMode(QListView.Adjust); self.presets.setWordWrap(True)
        self.presets.setMinimumHeight(170)
        self.presets.itemClicked.connect(self._preset_clicked)
        self.presets.setContextMenuPolicy(Qt.CustomContextMenu)
        self.presets.customContextMenuRequested.connect(self._preset_menu)
        right.addWidget(self.presets, 2)
        btns = QHBoxLayout()
        self.save_b = QPushButton("Save to my curves"); self.save_b.clicked.connect(self._save_curve)
        btns.addWidget(self.save_b)
        btns.addStretch(1)
        btns.addWidget(QPushButton("Close", clicked=self.close))
        right.addLayout(btns)
        rw = QWidget(); rw.setLayout(right); rw.setFixedWidth(330)
        body.addWidget(rw)
        self._fill_presets()
        self._set_editor_enabled(False)

    # ---- data
    def _my_curves(self):
        try:
            v = self.main.settings.value("my_curves", []) or []
            return [x for x in (v if isinstance(v, list) else [v]) if E.parse_bez(x) is not None]
        except Exception:
            return []

    def _fill_presets(self):
        self.presets.clear()
        for k in PRESET_ORDER:
            it = QListWidgetItem(ease_icon(k), SHORT.get(k, E.ease_label(k)).replace("&&", "&"))
            it.setData(Qt.UserRole, k); it.setToolTip(E.ease_label(k))
            self.presets.addItem(it)
        for i, k in enumerate(self._my_curves()):
            it = QListWidgetItem(ease_icon(k, color="#4cc9f0"), f"My curve {i + 1}")
            it.setData(Qt.UserRole, k); it.setToolTip(f"{k[4:]}\nRight-click to delete")
            self.presets.addItem(it)

    def anim_props(self, c):
        return [p for p in E.KF_PROPS if c is not None and E.has_kf(c, p)]

    def follow(self, ref=None, prop=None, kt=None):
        """Show the main window's selected clip (or ref)."""
        tl = self.main.timeline
        ref = ref if ref is not None else tl.sel
        c = tl.clip_of(ref) if ref is not None else None
        self.ref, self.clip = ref, c
        shown = {self.plist.item(i).data(Qt.UserRole) for i in range(self.plist.count())
                 if self.plist.item(i).checkState() == Qt.Checked}
        self.plist.blockSignals(True); self.plist.clear()
        props = self.anim_props(c)
        for p_ in props:
            it = QListWidgetItem(prop_name(p_)); it.setData(Qt.UserRole, p_)
            it.setForeground(prop_color(p_))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if (not shown or p_ in shown or p_ == prop) else Qt.Unchecked)
            self.plist.addItem(it)
        self.plist.blockSignals(False)
        if c is None:
            self.title.setText("Select a clip on the timeline")
        else:
            nm = c.text if c.kind == "text" else os.path.basename(c.path or "") or c.kind
            self.title.setText(f"{(nm or '').splitlines()[0][:60] if nm else c.kind}  ·  {len(props)} animated setting(s)")
        self._refresh_graph()
        if prop and c is not None and E.has_kf(c, prop):
            ks = self.graph.keys(prop)
            i = 0
            if kt is not None:
                i = min(range(len(ks)), key=lambda j: abs(ks[j][0] - kt))
                if i == len(ks) - 1 and i > 0:
                    i -= 1
            if len(ks) > 1:
                self._segment_picked(prop, i)
                return
        if self.graph.sel is None and c is not None:
            for p_ in props:                  # pick the first piece so the editor shows something
                if len(self.graph.keys(p_)) > 1:
                    self._segment_picked(p_, 0)
                    return
        if self.graph.sel is None:
            self._set_editor_enabled(False)
        else:
            self._segment_picked(*self.graph.sel)

    def _refresh_graph(self):
        shown = [self.plist.item(i).data(Qt.UserRole) for i in range(self.plist.count())
                 if self.plist.item(i).checkState() == Qt.Checked]
        self.graph.set_clip(self.clip, shown)
        self.set_time(getattr(self.main.props, "local_t", 0.0))

    def set_time(self, local_t):
        self.graph.local_t = local_t
        self.graph.update()

    def _prop_clicked(self, cur, _prev):
        if cur is None:
            return
        p_ = cur.data(Qt.UserRole)
        if len(self.graph.keys(p_)) > 1:
            if cur.checkState() != Qt.Checked:
                cur.setCheckState(Qt.Checked)
            self._segment_picked(p_, 0)

    def _set_editor_enabled(self, on):
        for w in (self.ease, self.apply_to, self.bez_edit, self.presets, self.save_b):
            w.setEnabled(on)
        if not on:
            self.seg_label.setText("Motion between two keyframes — pick a curve piece")

    def _segment_picked(self, prop, i):
        ks = self.graph.keys(prop)
        if i + 1 >= len(ks):
            return
        self.graph.sel = (prop, i)
        self.graph.update()
        k0, k1 = ks[i], ks[i + 1]
        self.seg_label.setText(f"{prop_name(prop)}: {fmt_value(prop, k0[1])} → {fmt_value(prop, k1[1])}   "
                               f"({k0[0]:.2f}s – {k1[0]:.2f}s)")
        self.ease.set_kind(E.key_ease(k0), prop_color(prop))
        self._show_kind(E.key_ease(k0))
        self._set_editor_enabled(True)

    def _show_kind(self, kind):
        b = E.parse_bez(kind) or E.EASE_BEZ.get(kind)
        self.bez_edit.setText("cubic-bezier(" + ", ".join(f"{x:.3g}" for x in b) + ")" if b else E.ease_label(kind))
        for i in range(self.presets.count()):
            it = self.presets.item(i)
            if it.data(Qt.UserRole) == kind:
                self.presets.setCurrentItem(it); break
        else:
            self.presets.clearSelection()

    # ---- editing
    def _snapshot(self):
        self.main.snapshot()

    def _targets(self):
        """[(prop, key index)] the curve goes onto, by "Apply to"."""
        if not self.graph.sel or self.clip is None:
            return []
        prop, i = self.graph.sel
        mode = self.apply_to.currentIndex()
        if mode == 0:
            return [(prop, i)]
        props = [prop] if mode == 1 else self.anim_props(self.clip)
        return [(p_, j) for p_ in props for j in range(len(self.graph.keys(p_)) - 1)]

    def _apply_ease(self, kind, live):
        if self.clip is None:
            return
        for p_, j in self._targets():
            ks = self.graph.keys(p_)
            k = ks[j]
            ks[j] = [k[0], k[1]] if kind == "linear" else [k[0], k[1], kind]
        self._show_kind(kind)
        self.graph.update()
        self._live() if live else self._commit()

    def _preset_clicked(self, it):
        if not self.graph.sel:
            return
        self._snapshot()
        kind = it.data(Qt.UserRole)
        self.ease.set_kind(kind)
        self._apply_ease(kind, live=False)

    def _typed_bez(self):
        import re
        nums = re.findall(r"-?\d*\.?\d+", self.bez_edit.text())
        if len(nums) != 4 or not self.graph.sel:
            self.main.statusBar().showMessage("Type four numbers, like 0.25, 0.1, 0.25, 1", 3000)
            return
        self._snapshot()
        kind = E.make_bez(*(float(n) for n in nums))
        self.ease.set_kind(kind)
        self._apply_ease(kind, live=False)

    def _save_curve(self):
        k = self.ease.kind
        if E.parse_bez(k) is None:
            b = E.EASE_BEZ.get(k)
            if b is None:
                self.main.statusBar().showMessage("Only curves with handles can be saved — drag a handle first", 3000)
                return
            k = E.make_bez(*b)
        mine = self._my_curves()
        if k not in mine:
            mine.append(k)
            self.main.settings.setValue("my_curves", mine)
        self._fill_presets()
        self._show_kind(self.ease.kind)
        self.main.statusBar().showMessage("Curve saved to your curves", 2500)

    def _preset_menu(self, pos):
        it = self.presets.itemAt(pos)
        if it is None or it.data(Qt.UserRole) not in self._my_curves():
            return
        m = QMenu(self)
        m.addAction("Delete this curve", lambda: self._delete_curve(it.data(Qt.UserRole)))
        m.exec(self.presets.mapToGlobal(pos))

    def _delete_curve(self, k):
        self.main.settings.setValue("my_curves", [x for x in self._my_curves() if x != k])
        self._fill_presets()

    def _live(self):
        """While dragging: refresh the preview, cheaply."""
        self.main.after_curve_edit(final=False)

    def _commit(self):
        self.main.after_curve_edit(final=True)
        if self.graph.sel:
            self._segment_picked(*self.graph.sel)

    def _seek(self, local):
        ref = self.ref
        if ref is None or self.clip is None:
            return
        self.main.seek(self.main.clip_start(ref) + local)
