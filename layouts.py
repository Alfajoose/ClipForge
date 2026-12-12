"""Project layouts ("templates"): ready-made starting points — the video shape, titles at the start, a name
strap, a call to action and an ending, a look over everything — that fit themselves to your clips.

File → New from template… (Ctrl+Shift+N) shows them as cards. Pick one, optionally pick your videos and
photos, and ClipForge builds the project; the titles at the end move to wherever your video ends."""
from __future__ import annotations

from ui_base import *  # noqa: F401,F403
import os
import ui_base as B
from PySide6.QtWidgets import QListWidget, QListWidgetItem
from PySide6.QtGui import QFontMetricsF

import engine as E

# where: ("start", seconds after the start) | ("end", seconds before the end) | ("frac", 0..1 of the length)
ORANGE = "#ff7a2c"


def _t(text, size, x=0.5, y=0.5, at=0.0, dur=4.0, **k):
    """One title of a template (white, shadowed, no box unless asked)."""
    d = dict(text=text, text_size=size, pip_x=x, pip_y=y, at=at, dur=dur, text_box=False, outline=0, shadow=True)
    d.update(k)
    return d


LAYOUTS = {
    "YouTube video": dict(
        size=(1920, 1080), fps=30,
        desc="“The complete creator workflow” intro, a name strap, a subscribe reminder and an ending.",
        items=[(("start", 0.0), [
                    _t("VIDEO CREATION", 40, 0.19, 0.2, dur=4.5, font="IBM Plex Sans",
                       text_color=ORANGE, text_anim="fade"),
                    _t("THE COMPLETE\nCREATOR\nWORKFLOW", 118, 0.25, 0.45, at=0.2, dur=4.3, font="Impact",
                       bold=False, outline=2, text_anim="slide")]),
               (("start", 4.5), "Lower third"), (("frac", 0.6), "Subscribe"), (("end", 4.0), "The end")]),
    "TikTok / Reels / Shorts": dict(
        size=(1080, 1920), fps=30,
        desc="Vertical 9:16 with a “Travel tips in 60 seconds” hook and a follow reminder at the end. "
             "Add auto captions next.",
        items=[(("start", 0.0), [
                    _t("TRAVEL TIPS", 130, 0.5, 0.7, dur=3.5, font="Impact", bold=False, outline=6,
                       text_anim="pop"),
                    _t("IN 60 SECONDS", 120, 0.5, 0.78, at=0.25, dur=3.25, font="Impact", bold=False, outline=6,
                       text_color=ORANGE, text_anim="pop", text_loop="pulse")]),
               (("end", 3.0), [_t("Follow for more", 84, 0.5, 0.8, dur=3.0, text_box=True, text_anim="pop")])]),
    "Instagram post": dict(
        size=(1080, 1350), fps=30, desc="4:5 portrait for the feed: a “Spring Looks” style title and a closing line.",
        items=[(("start", 0.0), [
                    _t("STYLE EDIT", 36, 0.27, 0.16, dur=4.0, font="IBM Plex Sans", text_anim="fade"),
                    _t("Spring\nLooks", 140, 0.3, 0.3, at=0.2, dur=3.8, font="Georgia", bold=False,
                       text_anim="slide"),
                    _t("OUTFIT IDEAS\n& ESSENTIALS", 34, 0.27, 0.45, at=0.5, dur=3.5, font="IBM Plex Sans",
                       bold=False, text_anim="fade")]),
               (("end", 3.0), [_t("Link in bio", 70, 0.5, 0.88, dur=3.0, text_box=True, text_anim="fade")])]),
    "Memories slideshow": dict(
        size=(1920, 1080), fps=30, look="Cinematic", transition="fade",
        desc="Soft crossfades, a cinematic look, an “Our Memories · A year in review” title and an ending.",
        items=[(("start", 0.0), [
                    _t("Our\nMemories", 150, 0.24, 0.38, dur=5.0, font="Georgia", bold=False, text_anim="fade"),
                    _t("A YEAR IN REVIEW", 40, 0.24, 0.6, at=0.6, dur=4.4, font="IBM Plex Sans",
                       text_anim="fade")]),
               (("end", 4.0), "The end")]),
    "Interview": dict(
        size=(1920, 1080), fps=25, desc="“Dr. Michael Reeves · Technology researcher” name strap, a quote card "
                                        "halfway and an ending.",
        items=[(("start", 1.0), [
                    _t("DR. MICHAEL REEVES", 50, 0.24, 0.8, dur=5.0, text_box=True, text_anim="slide"),
                    _t("TECHNOLOGY RESEARCHER", 32, 0.24, 0.87, at=0.3, dur=4.7, font="IBM Plex Sans",
                       text_box=True, text_color=ORANGE, text_anim="slide")]),
               (("frac", 0.5), "Quote"), (("end", 4.0), "The end")]),
    "Square promo": dict(
        size=(1080, 1080), fps=30,
        desc="1:1 square ad: a “Lumé Skincare · Radiant Skin” headline, a countdown and a call to action.",
        items=[(("start", 0.0), [
                    _t("LUMÉ\nSKINCARE", 40, 0.72, 0.2, dur=4.5, font="IBM Plex Sans", text_anim="fade"),
                    _t("Radiant\nSkin", 130, 0.72, 0.42, at=0.2, dur=4.3, font="Georgia", bold=False,
                       text_anim="slide"),
                    _t("NATURAL CARE\nFOR EVERYDAY GLOW", 32, 0.72, 0.62, at=0.5, dur=4.0, font="IBM Plex Sans",
                       bold=False, text_color="#f3e6d6", text_anim="fade")]),
               (("end", 7.0), "Countdown"),
               (("end", 3.0), [_t("SHOP NOW", 130, 0.5, 0.5, dur=3.0, font="Impact", bold=False, outline=6,
                                  text_color="#ffd84a", text_anim="pop", text_loop="pulse")])]),
}

EMPTY_LENGTH = 20.0      # the layout's length while there are no clips yet

# what the template window shows: a short name, a picture, and the groups it is listed under
CARDS = {
    "YouTube video": ("YouTube Video", "youtube", ("YouTube",)),
    "TikTok / Reels / Shorts": ("Short-form Video", "short", ("Social",)),
    "Instagram post": ("Instagram Post", "instagram", ("Social",)),
    "Memories slideshow": ("Memories Slideshow", "memories", ("Personal",)),
    "Interview": ("Interview", "interview", ("YouTube", "Business")),
    "Square promo": ("Square Promo", "promo", ("Business", "Social")),
}
GROUPS = ("All", "Social", "YouTube", "Business", "Personal")
CARD_W, CARD_H = 300, 160


def _ratio(name):
    from math import gcd
    cw, ch = LAYOUTS[name]["size"]
    k = gcd(cw, ch)
    return f"{cw // k}:{ch // k}"


def picture_card(name: str, w: int = CARD_W, h: int = CARD_H) -> QIcon:
    """A big card for the template window: its picture (or a sketch of where the titles go) and its shape."""
    path = os.path.join(B.ASSETS, "templates", CARDS.get(name, ("", "", ()))[1] + ".jpg")
    img = QPixmap(path) if os.path.isfile(path) else QPixmap()
    dpr = 2
    pm = QPixmap(w * dpr, h * dpr); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.scale(dpr, dpr)
    clip = QPainterPath(); clip.addRoundedRect(QRectF(0, 0, w, h), 6, 6)
    p.setClipPath(clip)
    p.fillRect(QRectF(0, 0, w, h), QColor("#1d1a17"))
    if img.isNull():
        p.drawPixmap(QRectF(0, 0, w, h), layout_card(name, w, h).pixmap(w * dpr, h * dpr),
                     QRectF(0, 0, w * dpr, h * dpr))
    else:
        iw, ih = img.width(), img.height()
        if iw / ih < 1.3:                       # tall picture: centred, with its own blurred colours at the sides
            g = QLinearGradient(0, 0, w, h)
            g.setColorAt(0, QColor("#2b2520")); g.setColorAt(1, QColor("#171513"))
            p.fillRect(QRectF(0, 0, w, h), g)
            dw = h * iw / ih
            p.drawPixmap(QRectF((w - dw) / 2, 0, dw, h), img, QRectF(0, 0, iw, ih))
        else:                                   # wide picture: fills the card
            s = max(w / iw, h / ih)
            sw, sh = w / s, h / s
            p.drawPixmap(QRectF(0, 0, w, h), img, QRectF((iw - sw) / 2, (ih - sh) / 2, sw, sh))
    # the video shape, bottom left
    f = QFont(B.UI_FONT); f.setPixelSize(12); f.setBold(True); p.setFont(f)
    t = _ratio(name)
    tw = QFontMetricsF(f).horizontalAdvance(t) + 14
    badge = QRectF(9, h - 31, tw, 22)
    p.setPen(QPen(QColor(255, 255, 255, 70), 1)); p.setBrush(QColor(15, 13, 11, 200))
    p.drawRoundedRect(badge, 5, 5)
    p.setPen(QColor("#f4efe6")); p.drawText(badge, Qt.AlignCenter, t)
    p.setClipping(False)
    p.setPen(QPen(QColor(255, 255, 255, 30), 1)); p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 6, 6)
    p.end()
    pm.setDevicePixelRatio(dpr)
    icon = QIcon()
    for mode in (QIcon.Normal, QIcon.Selected, QIcon.Active):   # no tint over the picture when it is picked
        icon.addPixmap(pm, mode)
    return icon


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
    """Pick a template (big picture cards, filtered by group) and, if you like, the videos and photos to put in it."""

    def __init__(self, parent=None, can_apply=False):
        super().__init__(parent)
        self.setWindowTitle("New from template")
        self.setMinimumSize(760, 560)
        self.resize(1060, 760)
        self.paths: list = []
        self.setStyleSheet(
            "QDialog { background:#1b1916; }"
            "QListWidget#tplList { background:transparent; border:none; outline:none; }"
            "QListWidget#tplList::item { color:#f1ede6; border:3px solid transparent; border-radius:9px;"
            " padding:3px 3px 6px 3px; }"
            "QListWidget#tplList::item:hover { border-color:#4a433c; }"
            f"QListWidget#tplList::item:selected {{ border-color:{B.ACCENT}; background:transparent; color:#ffffff; }}")
        lay = QVBoxLayout(self); lay.setContentsMargins(26, 22, 26, 18); lay.setSpacing(14)
        # header
        head = QHBoxLayout(); head.setSpacing(16)
        ico = QLabel(); ico.setFixedSize(56, 56); ico.setAlignment(Qt.AlignCenter)
        ico.setPixmap(make_icon("grid", "#ff8a4c").pixmap(30, 30))
        ico.setStyleSheet("background:#3a2418; border-radius:10px;")
        head.addWidget(ico, 0, Qt.AlignTop)
        tbox = QVBoxLayout(); tbox.setSpacing(2)
        t1 = QLabel("Create from a template"); t1.setStyleSheet("font-size:24px; font-weight:600; color:#f6f2ea;")
        t2 = QLabel("A ready-made start: the video shape, titles and an ending that fit themselves to your clips")
        t2.setStyleSheet("font-size:14px; color:#a39b8f;"); t2.setWordWrap(True)
        tbox.addWidget(t1); tbox.addWidget(t2)
        head.addLayout(tbox, 1)
        lay.addLayout(head)
        # filter chips
        chips = QHBoxLayout(); chips.setSpacing(8)
        self.chip_group = QButtonGroup(self)
        self.chips = {}
        for g in GROUPS:
            b = QPushButton(g); b.setCheckable(True); b.setChecked(g == "All")
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QPushButton { min-height:30px; padding:2px 18px; border-radius:15px; font-size:14px;"
                            " background:transparent; border:1px solid #4a433c; color:#e4dfd6; }"
                            "QPushButton:hover { border-color:#6a6157; }"
                            f"QPushButton:checked {{ background:{B.ACCENT}; border-color:{B.ACCENT}; color:white; }}")
            b.clicked.connect(lambda _=False, g=g: self.set_group(g))
            self.chip_group.addButton(b); self.chips[g] = b
            chips.addWidget(b)
        chips.addStretch(1)
        lay.addLayout(chips)
        # cards
        self.list = QListWidget(); self.list.setObjectName("tplList")
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(CARD_W, CARD_H)); self.list.setGridSize(QSize(CARD_W + 24, CARD_H + 52))
        self.list.setResizeMode(QListWidget.Adjust); self.list.setMovement(QListWidget.Static)
        self.list.setSpacing(4); self.list.setUniformItemSizes(True)
        f = self.list.font(); f.setPointSizeF(f.pointSizeF() * 1.25); f.setWeight(QFont.DemiBold); self.list.setFont(f)
        for n in LAYOUTS:
            it = QListWidgetItem(picture_card(n), CARDS.get(n, (n,))[0])
            it.setData(Qt.UserRole, n)
            it.setToolTip(LAYOUTS[n]["desc"])
            self.list.addItem(it)
        self.list.setCurrentRow(0)
        lay.addWidget(self.list, 1)
        line = QFrame(); line.setFixedHeight(1); line.setStyleSheet("background:#34302b;")
        lay.addWidget(line)
        # bottom: what is picked, and the buttons
        bottom = QHBoxLayout(); bottom.setSpacing(10)
        info = QVBoxLayout(); info.setSpacing(3)
        self.desc = QLabel(); self.desc.setWordWrap(True); self.desc.setStyleSheet("font-size:17px; color:#f1ede6;")
        self.desc2 = QLabel(); self.desc2.setWordWrap(True); self.desc2.setStyleSheet("font-size:13px; color:#a39b8f;")
        self.picked = QLabel("No media picked: you can drop it on the timeline afterwards.")
        self.picked.setWordWrap(True); self.picked.setStyleSheet("font-size:13px; color:#8d867b;")
        info.addWidget(self.desc); info.addWidget(self.desc2); info.addWidget(self.picked)
        bottom.addLayout(info, 1)
        add = QPushButton(make_icon("media"), "  Add my videos and photos…")
        add.clicked.connect(self._pick)
        c = QPushButton("Cancel"); c.clicked.connect(self.reject)
        self.ok = ok = QPushButton("Create project"); ok.setDefault(True); ok.clicked.connect(self.accept)
        for b in (add, c, ok):
            b.setMinimumHeight(42)
        add.setStyleSheet("QPushButton { min-height:40px; padding:0 18px; font-size:14px; border-radius:6px; }")
        c.setStyleSheet("QPushButton { min-height:40px; padding:0 22px; font-size:14px; border-radius:6px; }")
        ok.setStyleSheet(f"QPushButton {{ min-height:40px; padding:0 26px; font-size:15px; font-weight:600; border-radius:6px;"
                         f" background:{B.ACCENT}; color:white; }} QPushButton:hover {{ background:#ff8547; }}")
        bottom.addWidget(add, 0, Qt.AlignVCenter); bottom.addWidget(c, 0, Qt.AlignVCenter)
        bottom.addWidget(ok, 0, Qt.AlignVCenter)
        lay.addLayout(bottom)
        self.apply_here = QCheckBox("Add to the current project instead of starting a new one")
        self.apply_here.setVisible(can_apply)
        lay.addWidget(self.apply_here)
        self.list.currentItemChanged.connect(lambda *_: self._describe())
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        self._describe()

    def set_group(self, g):
        """Show only the templates in group g ("All" shows every one)."""
        self.chips[g].setChecked(True)
        first = None
        for i in range(self.list.count()):
            it = self.list.item(i)
            show = g == "All" or g in CARDS.get(it.data(Qt.UserRole), ("", "", ()))[2]
            it.setHidden(not show)
            if show and first is None:
                first = it
        cur = self.list.currentItem()
        if cur is None or cur.isHidden():
            self.list.setCurrentItem(first)
        if self.list.currentItem() is not None:
            self.list.scrollToItem(self.list.currentItem())
        self._describe()

    def _describe(self):
        n = self.name()
        self.ok.setEnabled(bool(n))
        if n:
            L = LAYOUTS[n]
            self.desc.setText(f"<b>{CARDS.get(n, (n,))[0]}</b> &nbsp;·&nbsp; {L['size'][0]} × {L['size'][1]}"
                              f" &nbsp;·&nbsp; {L['fps']} fps")
            self.desc2.setText(L["desc"])
        else:
            self.desc.setText(""); self.desc2.setText("")

    def _pick(self):
        exts = " ".join("*" + e for e in sorted(E.VIDEO_EXT | E.IMAGE_EXT))
        paths, _ = QFileDialog.getOpenFileNames(self, "Videos and photos for the template", "",
                                                f"Videos and photos ({exts})")
        if paths:
            self.paths = paths
            self.picked.setText(f"{len(paths)} file(s) picked — they go on the main track in this order.")

    def name(self) -> str:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it and not it.isHidden() else ""
