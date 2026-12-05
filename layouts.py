"""Project layouts ("templates"): ready-made starting points — the video shape, titles at the start, a name
strap, a call to action and an ending, a look over everything — that fit themselves to your clips.

File → New from template… (Ctrl+Shift+N) shows them as cards. Pick one, optionally pick your videos and
photos, and ClipForge builds the project; the titles at the end move to wherever your video ends."""
from __future__ import annotations

from ui_base import *  # noqa: F401,F403
import ui_base as B
from PySide6.QtWidgets import QListWidget, QListWidgetItem

import engine as E

# where: ("start", seconds after the start) | ("end", seconds before the end) | ("frac", 0..1 of the length)
LAYOUTS = {
    "YouTube video": dict(
        size=(1920, 1080), fps=30, desc="Intro title, a name strap, a subscribe reminder and an ending.",
        items=[(("start", 0.0), "Intro title"), (("start", 4.5), "Lower third"), (("frac", 0.6), "Subscribe"),
               (("end", 4.0), "The end")]),
    "TikTok / Reels / Shorts": dict(
        size=(1080, 1920), fps=30, desc="Vertical 9:16 with a big hook at the top and a follow reminder at the "
                                        "end. Add auto captions next.",
        items=[(("start", 0.0), [dict(text="WAIT FOR IT…", text_size=120, font="Impact", bold=False, outline=7,
                                      shadow=True, text_anim="pop", text_loop="pulse", pip_y=0.16, dur=3.0)]),
               (("end", 3.0), [dict(text="Follow for more", text_size=84, text_box=True, text_anim="pop",
                                    pip_y=0.8, dur=3.0)])]),
    "Instagram post": dict(
        size=(1080, 1350), fps=30, desc="4:5 portrait for the feed, with a title and a closing line.",
        items=[(("start", 0.0), [dict(text="NEW", text_size=72, text_box=True, text_color="#ffd84a",
                                      text_anim="slide", pip_y=0.1, dur=3.0),
                                 dict(text="Your headline", text_size=110, outline=5, shadow=True, text_anim="pop",
                                      pip_y=0.2, at=0.2, dur=2.8)]),
               (("end", 3.0), [dict(text="Link in bio", text_size=70, text_box=True, text_anim="fade",
                                    pip_y=0.88, dur=3.0)])]),
    "Memories slideshow": dict(
        size=(1920, 1080), fps=30, look="Cinematic", transition="fade",
        desc="Soft crossfades between every clip, a cinematic look over everything, a chapter title and an ending.",
        items=[(("start", 0.0), "Chapter"), (("end", 4.0), "The end")]),
    "Interview": dict(
        size=(1920, 1080), fps=25, desc="Name strap for the speaker, a quote card halfway and an ending.",
        items=[(("start", 1.0), "Lower third"), (("frac", 0.5), "Quote"), (("end", 4.0), "The end")]),
    "Square promo": dict(
        size=(1080, 1080), fps=30, desc="1:1 square ad: a headline, a countdown and a call to action.",
        items=[(("start", 0.0), "Breaking news"), (("end", 7.0), "Countdown"),
               (("end", 3.0), [dict(text="SHOP NOW", text_size=130, font="Impact", bold=False, outline=6,
                                    shadow=True, text_color="#ffd84a", text_anim="pop", text_loop="pulse",
                                    pip_y=0.5, dur=3.0)])]),
}

EMPTY_LENGTH = 20.0      # the layout's length while there are no clips yet


def items_of(spec):
    """The title dicts of one layout item (a TEXT_TEMPLATES name or a list of dicts)."""
    return list(B.TEXT_TEMPLATES[spec]) if isinstance(spec, str) else list(spec)


def item_span(spec) -> float:
    return max((d.get("at", 0.0) + d.get("dur", 3.0)) for d in items_of(spec))


def place_time(where, length: float, span: float) -> float:
    kind, v = where
    if kind == "start":
        t = v
    elif kind == "end":
        t = length - max(v, span)
    else:
        t = length * v
    return max(0.0, min(t, max(0.0, length - span)))


def layout_card(name: str, w: int = 150, h: int = 100) -> QIcon:
    """A card: the layout's video shape with where its titles go."""
    L = LAYOUTS[name]
    pm = QPixmap(w * 2, h * 2); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.scale(2, 2)
    bg = QPainterPath(); bg.addRoundedRect(QRectF(0, 0, w, h), 4, 4)
    p.fillPath(bg, QColor("#2a2622"))
    cw, ch = L["size"]
    s = min((w - 16) / cw, (h - 16) / ch)
    fr = QRectF((w - cw * s) / 2, (h - ch * s) / 2, cw * s, ch * s)
    g = QLinearGradient(fr.topLeft(), fr.bottomRight())
    g.setColorAt(0, QColor("#6a4a38")); g.setColorAt(1, QColor("#2f3b4a"))
    p.fillRect(fr, g)
    p.setPen(Qt.NoPen)
    for _where, spec in L["items"]:
        for d in items_of(spec)[:2]:
            y = fr.top() + fr.height() * d.get("pip_y", 0.5)
            x = fr.left() + fr.width() * d.get("pip_x", 0.5)
            bw = fr.width() * (0.35 if d.get("text_size", 80) < 70 else 0.6)
            p.setBrush(QColor("#ffd84a") if d.get("text_color") == "#ffd84a" else QColor(255, 255, 255, 210))
            p.drawRoundedRect(QRectF(x - bw / 2, y - 2.5, bw, 5), 2, 2)
    p.setPen(QColor("#f4efe6"))
    f = QFont(); f.setPixelSize(9); f.setBold(True); p.setFont(f)
    from math import gcd
    k = gcd(cw, ch)
    p.drawText(QRectF(fr.left() + 3, fr.bottom() - 13, fr.width(), 12), Qt.AlignLeft, f"{cw // k}:{ch // k}")
    p.end()
    return QIcon(pm)


class LayoutDialog(QDialog):
    """Pick a layout and (optionally) the videos and photos to put in it."""

    def __init__(self, parent=None, can_apply=False):
        super().__init__(parent)
        self.setWindowTitle("New from template")
        self.setMinimumSize(640, 520)
        self.paths: list = []
        lay = QVBoxLayout(self)
        intro = QLabel("Pick a starting layout. Its titles fit themselves to your video: the ending always lands "
                       "on the last seconds. Change any words by clicking the title.")
        intro.setWordWrap(True); intro.setStyleSheet("color:#99968f;")
        lay.addWidget(intro)
        self.list = QListWidget(); self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(150, 100)); self.list.setGridSize(QSize(176, 140))
        self.list.setResizeMode(QListWidget.Adjust); self.list.setMovement(QListWidget.Static)
        self.list.setWordWrap(True)
        for n in LAYOUTS:
            it = QListWidgetItem(layout_card(n), n); it.setData(Qt.UserRole, n)
            it.setToolTip(LAYOUTS[n]["desc"])
            self.list.addItem(it)
        self.list.setCurrentRow(0)
        lay.addWidget(self.list, 1)
        self.desc = QLabel(); self.desc.setWordWrap(True)
        lay.addWidget(self.desc)
        self.list.currentItemChanged.connect(lambda *_: self._describe())
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        r = QHBoxLayout()
        b = QPushButton("Add my videos and photos…"); b.clicked.connect(self._pick)
        self.picked = QLabel("No media picked: you can drop it on the timeline afterwards.")
        self.picked.setStyleSheet("color:#99968f;")
        r.addWidget(b); r.addWidget(self.picked, 1)
        lay.addLayout(r)
        row = QHBoxLayout()
        self.apply_here = QCheckBox("Add to the current project instead of starting a new one")
        self.apply_here.setVisible(can_apply)
        row.addWidget(self.apply_here); row.addStretch(1)
        ok = QPushButton("Create"); ok.setDefault(True); ok.clicked.connect(self.accept)
        c = QPushButton("Cancel"); c.clicked.connect(self.reject)
        row.addWidget(ok); row.addWidget(c)
        lay.addLayout(row)
        self._describe()

    def _describe(self):
        n = self.name()
        if n:
            L = LAYOUTS[n]
            self.desc.setText(f"<b>{n}</b> — {L['size'][0]}×{L['size'][1]}, {L['fps']} fps. {L['desc']}")

    def _pick(self):
        exts = " ".join("*" + e for e in sorted(E.VIDEO_EXT | E.IMAGE_EXT))
        paths, _ = QFileDialog.getOpenFileNames(self, "Videos and photos for the template", "",
                                                f"Videos and photos ({exts})")
        if paths:
            self.paths = paths
            self.picked.setText(f"{len(paths)} file(s) picked — they go on the main track in this order.")

    def name(self) -> str:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else ""
