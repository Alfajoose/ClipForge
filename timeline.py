"""The timeline widget: tracks, clips, trimming, dragging, markers, keyframes."""
from __future__ import annotations

from ui_base import *  # noqa: F401,F403
import ui_base as B
from PySide6.QtGui import QPolygonF, QBrush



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
    stickerDropped = Signal(str, int, float)  # sticker name, track (-3 = a sticker track of its own), time
    trackTransitionRequested = Signal(int, int, str)   # track, clip index, xfade name ("" = open menu)
    addTrackRequested = Signal()
    trackAction = Signal(int, str)            # track index, "hide" | "mute" | "delete" | "rename"
    bladeRequested = Signal(int, int, float)  # track, clip index, timeline time (blade tool click)
    hoverTime = Signal(float)                 # hover-preview time, -1 when the mouse leaves
    zoomChanged = Signal()
    markersChanged = Signal()
    contextRequested = Signal(object)         # clip ref (or None) under a right-click
    joinMenuRequested = Signal(object)        # right-click on a transition tag: its join key
    musicMenuRequested = Signal()             # right-click / double-click on the background music
    headerToggled = Signal(str)               # main / music header button: "sound_mute" | "main_hide" | ...
    musicVolumeChanged = Signal()             # the Music row's volume slider moved (project already changed)
    keyMenuRequested = Signal(object, float)
    lockedClicked = Signal(int)               # a click landed on a clip of a locked track  # right-click on a keyframe ◆: (clip ref, key time in clip)

    RULER_H = 30
    HEADER = 128
    MAIN_H = 84
    VTRACK_H = 66
    ATRACK_H = 58
    MUSIC_H = 54
    GAP = 4
    EDGE = 9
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
        self._tr_drag = False    # a transition is being dragged over the timeline: show where it can go
        self._hover_cut = None
        self.sel_join = None     # the transition tag clicked last (Delete removes that transition)
        self._snap_x = None
        self.tool = "select"       # "select" | "blade" | "hand" | "zoom"
        self.show_waves = True     # Shift+W
        self.show_thumbs = True    # Shift+T
        self.mark_in = None        # I / O: the in and out points (loop playback plays between them)
        self.mark_out = None
        self.track_scale = 1.0     # Ctrl+Up / Ctrl+Down
        self.snap_enabled = True
        self.magnet = True         # main track: clips butt up against each other (no gaps)
        self.hover_preview = False
        self._hover_x = None
        self._top_slot = False   # while a picture is dragged above the top track: room for a new one there
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(self.RULER_H + self.MAIN_H + self.MUSIC_H + 40)
        B.THUMBS.updated.connect(lambda _p: self.update())
        B.STRIPS.updated.connect(lambda _p: self.update())
        if B.WAVES is None:
            B.WAVES = WaveCache()
        B.WAVES.updated.connect(lambda _p: self.update())
        # while trimming, the rest of the app (properties, preview) catches up at most ~25×/s
        self._edit_timer = QTimer(self, singleShot=True, interval=40, timeout=self.edited.emit)
        self._wave_paths: dict = {}
        self.hbar = QScrollBar(Qt.Horizontal, self)
        self.hbar.valueChanged.connect(self._bar_moved)
        self.hbar.setVisible(False)
        self.vbar = QScrollBar(Qt.Vertical, self)
        self.vbar.valueChanged.connect(self._vbar_moved)
        self.vbar.setVisible(False)

    # ---------- selection
    @property
    def sel(self):
        r = self._sel
        return None if self.is_locked(r) else r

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
        self.sel_join = None
        changed = ref != self.sel or len(self.multi) > 1
        self.multi = [ref] if ref else []
        self._sel = ref
        if changed:
            self.selectionChanged.emit()

    def selection(self):
        """All selected clip refs (never a clip on a locked track)."""
        refs = [r for r in self.multi if self.clip_of(r) is not None and not self.is_locked(r)]
        if self.sel and self.clip_of(self.sel) is not None and self.sel not in refs and not self.is_locked(self.sel):
            refs.append(self.sel)
        return refs

    def is_locked(self, ref):
        if not ref:
            return False
        if ref[0] == -1:
            return bool(self.project.main_locked)
        return 0 <= ref[0] < len(self.project.tracks) and self.project.tracks[ref[0]].locked

    def group_of(self, ref):
        """Every clip ref in the same group as ref (just [ref] when it isn't grouped)."""
        c = self.clip_of(ref)
        if c is None or not c.group:
            return [ref] if c is not None else []
        out = [(-1, i) for i, x in enumerate(self.project.clips) if x.group == c.group]
        for ti, tr in enumerate(self.project.tracks):
            if not tr.locked:
                out += [(ti, i) for i, x in enumerate(tr.clips) if x.group == c.group]
        return out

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
        refs = [r for r in (self.ref_of(c) for c in clips) if r and not self.is_locked(r)]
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
        if self._top_slot:
            y += self.VTRACK_H + self.GAP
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

    def _paint_new_track_slot(self, p, y, W, h):
        r = QRectF(self.HEADER + 4, y, W - self.HEADER - 8, h)
        p.setPen(Qt.NoPen); p.setBrush(QColor(255, 216, 79, 22)); p.drawRoundedRect(r, 3, 3)
        p.setPen(QPen(QColor("#ffd84f"), 2, Qt.DashLine)); p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 3, 3)
        p.setPen(QColor("#ffd84f")); p.setFont(label_font(11))
        p.drawText(r.adjusted(0, 0, -14, 0), Qt.AlignVCenter | Qt.AlignRight, "＋ New track")

    def above_top(self, y) -> bool:
        """Is y above the top row (or on the ruler)? Dropping a picture there makes a new track on top."""
        rows = self.rows()
        return y < max(self.RULER_H, rows[0]["y"] - self.GAP / 2)

    def new_top_y(self):
        return max(self.RULER_H + 2, self.RULER_H + 4 - self.voffset)

    def _set_top_slot(self, on):
        if on != self._top_slot:
            self._top_slot = on
            self.update()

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

    def _draw_fades(self, p, r, top, fin, fout):
        """Fade in / out on a clip: the faded part darkened, a bold ramp line, a handle and the length."""
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        bot = r.bottom()
        f = QFont(B.UI_FONT); f.setPixelSize(10); f.setBold(True); p.setFont(f)
        for t, left in ((fin, True), (fout, False)):
            if t <= 0:
                continue
            fx = min(r.width(), t * self.pps)
            if fx < 1:
                continue
            if left:
                a, b = QPointF(r.left(), bot), QPointF(r.left() + fx, top)
                wedge = QPolygonF([QPointF(r.left(), top), b, a])
            else:
                a, b = QPointF(r.right() - fx, top), QPointF(r.right(), bot)
                wedge = QPolygonF([a, QPointF(r.right(), top), b])
            p.setPen(Qt.NoPen); p.setBrush(QColor(0, 0, 0, 120))
            p.drawPolygon(wedge)                                   # the quiet / dark part
            p.setPen(QPen(QColor(0, 0, 0, 200), 4.0)); p.drawLine(a, b)
            p.setPen(QPen(QColor(255, 214, 120), 2.0)); p.drawLine(a, b)
            hp = b if left else a                                  # handle at the top of the ramp
            p.setPen(QPen(QColor(0, 0, 0, 200), 1.2)); p.setBrush(QColor(255, 214, 120))
            p.drawEllipse(hp, 4.0, 4.0)
            if fx > 34 and bot - top > 16:
                txt = f"{t:.1f}s"
                tr = QRectF(r.left() + 3 if left else r.right() - fx, bot - 15, fx - 3, 13)
                p.setPen(QColor(0, 0, 0, 220)); p.drawText(tr.translated(1, 1), Qt.AlignLeft if left else Qt.AlignRight, txt)
                p.setPen(QColor(255, 232, 180)); p.drawText(tr, Qt.AlignLeft if left else Qt.AlignRight, txt)
        p.restore()

    @staticmethod
    def key_times(c):
        """Distinct keyframe times inside a clip (drawn as ◆ on it)."""
        if not c.keyframes:
            return []
        ts = sorted({round(k[0], 2) for keys in c.keyframes.values() for k in keys})
        return [t for t in ts if -0.001 <= t <= c.duration + 0.001]

    # ---------- waveforms: peak outline + loudness (RMS) core, on a dB scale, clipping in red
    WAVE_DB = 54.0          # the quietest level shown (dB below full scale)

    @staticmethod
    def _pixel_levels(pk, idx):
        """(peak, rms) per pixel from the level array pk (n, 2) and the bin index at each pixel edge."""
        import numpy as np
        n = len(pk)
        lo = np.clip(idx[:-1], 0, n - 1)
        nxt = np.clip(idx[1:], 0, n)
        starts = np.append(lo, min(n, int(nxt[-1]) if len(nxt) else n))
        peak = np.append(pk[:, 0], np.float32(0))
        sq = np.append(pk[:, 1] ** 2, np.float32(0))
        pv = np.maximum.reduceat(peak, starts)[:-1]
        cnt = np.where(starts[1:] > lo, starts[1:] - lo, 1).astype(np.float32)
        rv = np.sqrt(np.add.reduceat(sq, starts)[:-1] / cnt)
        return pv.astype(np.float32), rv.astype(np.float32)

    def _db(self, v):
        import numpy as np
        return np.clip((20 * np.log10(np.maximum(v, 1e-6)) + self.WAVE_DB) / self.WAVE_DB, 0.0, 1.0)

    def _wave_paths_for(self, ix, pv, rv, gain, base, amp, mirror):
        """QPainterPaths (peak, loudness) and the x of clipped pixels."""
        import numpy as np
        peak = self._db(pv * gain)
        loud = np.minimum(peak, self._db(rv * gain))
        clipped = ix[(pv * gain) >= 0.989]
        out = []
        for vals in (peak, loud):
            if mirror:
                pts = ([QPointF(ix[0], base)] + [QPointF(x, base - v * amp) for x, v in zip(ix, vals)] +
                       [QPointF(x, base + v * amp) for x, v in zip(ix[::-1], vals[::-1])])
            else:
                pts = ([QPointF(ix[0], base)] + [QPointF(x, base - v * amp) for x, v in zip(ix, vals)] +
                       [QPointF(ix[-1] + 1, base)])
            path = QPainterPath(); path.addPolygon(QPolygonF(pts)); path.closeSubpath()
            out.append(path)
        return out[0], out[1], clipped

    def _draw_wave(self, p, peak_path, loud_path, clipped, col, base, amp, mirror, dx=0.0, dy=0.0):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(col.red(), col.green(), col.blue(), 105))
        p.drawPath(peak_path.translated(dx, dy))
        p.setBrush(QColor(min(255, col.red() + 30), min(255, col.green() + 20), min(255, col.blue() + 30), 235))
        p.drawPath(loud_path.translated(dx, dy))
        p.setBrush(Qt.NoBrush)
        if mirror:
            p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 70), 1))
            p.drawLine(QPointF(peak_path.boundingRect().left() + dx, base + dy),
                       QPointF(peak_path.boundingRect().right() + dx, base + dy))
        if len(clipped):
            p.setPen(QPen(QColor(255, 70, 60, 230), 1))
            for x in clipped:
                x = float(x) + dx + 0.5
                if mirror:
                    p.drawLine(QPointF(x, base + dy - amp), QPointF(x, base + dy - amp + 3))
                    p.drawLine(QPointF(x, base + dy + amp), QPointF(x, base + dy + amp - 3))
                else:
                    p.drawLine(QPointF(x, base + dy - amp), QPointF(x, base + dy - amp + 3))

    def _paint_music_wave(self, p, mr, W):
        """The background music's waveform (it loops for as long as the video, like the export)."""
        import numpy as np
        pk = B.WAVES.get(self.project.music_path)
        x0 = int(max(mr.left() + 1, self.HEADER)); x1 = int(min(mr.right() - 1, W))
        if x1 <= x0:
            return
        top, bot = mr.top() + 3, mr.bottom() - 3
        mid, amp = (top + bot) / 2, (bot - top) / 2
        pj = self.project
        col = QColor(120, 120, 120) if pj.music_muted else QColor(150, 220, 170)
        if pk is None:
            p.setPen(QPen(QColor(196, 236, 204, 70), 1))
            p.drawLine(QPointF(x0, mid), QPointF(x1, mid))
            return
        n = len(pk)
        xs = np.arange(x0, x1 + 1, dtype=np.float64)
        off = max(0.0, pj.music_offset)
        ts = (xs - mr.left()) / self.pps
        idx = ((ts + off) * E.WAVE_RATE).astype(np.int64) % max(1, n)
        pv, rv = self._pixel_levels(pk, idx)
        ts = ts[:len(pv)]
        env = np.ones(len(pv))                       # fades shape the picture of the sound too
        if pj.music_fade_in > 1e-3:
            env *= np.clip(ts / pj.music_fade_in, 0, 1)
        if pj.music_fade_out > 1e-3 and pj.duration > 0:
            env *= np.clip((pj.duration - ts) / pj.music_fade_out, 0, 1)
        pv = pv * env; rv = rv * env
        ix = x0 + np.arange(len(pv), dtype=np.float64)
        pp, lp, cl = self._wave_paths_for(ix, pv, rv, min(2.0, self.project.music_volume * 2), mid, amp, True)
        self._draw_wave(p, pp, lp, cl, col, mid, amp, True)
        # fade ramps, drawn like a clip's fade handles
        if pj.duration > 0:
            fr = QRectF(mr.left(), mr.top(), pj.duration * self.pps, mr.height())
            self._draw_fades(p, fr.adjusted(0, 0, 0, -2), mr.top() + 2,
                             pj.music_fade_in if pj.music_fade_in > 1e-3 else 0.0,
                             pj.music_fade_out if pj.music_fade_out > 1e-3 else 0.0)
        loop = n / E.WAVE_RATE                       # where the song starts again
        if loop > 0.5:
            p.setPen(QPen(QColor(255, 255, 255, 90), 1, Qt.DashLine))
            first = loop - (off % loop)
            k = 0
            while mr.left() + (first + k * loop) * self.pps < x1:
                x = mr.left() + (first + k * loop) * self.pps
                if x > x0:
                    p.drawLine(QPointF(x, mr.top() + 2), QPointF(x, mr.bottom() - 2))
                k += 1

    def _paint_wave(self, p, c, r, W):
        """The clip's real waveform: the whole body for audio clips, a strip along the bottom for videos."""
        import numpy as np
        pk = B.WAVES.get(c.path)
        x0 = int(max(r.left() + 1, self.HEADER)); x1 = int(min(r.right() - 1, W))
        if x1 <= x0:
            return
        audio = c.kind == "audio"
        if audio:
            top, bot = r.top() + 19, r.bottom() - 3
            col = QColor(150, 220, 170)
        else:
            top, bot = r.bottom() - 18, r.bottom() - 2
            p.fillRect(QRectF(x0, top, x1 - x0, bot - top), QColor(18, 12, 8, 170))
            col = QColor(255, 200, 150)
        base = (top + bot) / 2 if audio else bot
        amp = (bot - top) / 2 if audio else (bot - top)
        if pk is None:          # still being read: a faint line
            p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 70), 1))
            p.drawLine(QPointF(x0, base), QPointF(x1, base))
            return
        # the shape only depends on the clip and the zoom: build it once, then just move it around
        ox, oy = r.left(), r.top()
        key = (c.path, c.kind, c.in_point, c.speed, c.ramp, c.volume, c.muted, round(self.pps, 5),
               int(round(x0 - ox)), int(round(x1 - ox)), round(top - oy, 1), round(bot - oy, 1), len(pk), id(pk))
        hit = self._wave_paths.get(key)
        if hit is None:
            xs = np.arange(x0, x1 + 1, dtype=np.float64)
            loc = (xs - ox) / self.pps
            if c.ramp != "None":
                src = np.array([c.src_at(float(t)) for t in loc])
            else:
                src = c.in_point + loc * max(0.01, c.speed)
            idx = (src * E.WAVE_RATE).astype(np.int64)
            if len(idx) > 1 and np.all(np.diff(idx) >= 0):
                pv, rv = self._pixel_levels(pk, idx)
            else:
                ii = np.clip(idx[:-1], 0, len(pk) - 1)
                pv, rv = pk[ii, 0], pk[ii, 1]
            gain = min(2.0, c.volume) if not c.muted else 0.0
            ix = (x0 - ox) + np.arange(len(pv), dtype=np.float64)
            hit = self._wave_paths_for(ix, pv, rv, gain, base - oy, amp, audio)
            if len(self._wave_paths) > 300:
                self._wave_paths.clear()
            self._wave_paths[key] = hit
        self._draw_wave(p, hit[0], hit[1], hit[2], col, base - oy, amp, audio, ox, oy)

    def key_hit(self, pos):
        """(ref, clip-start, key time) when pos is on a keyframe ◆, else None."""
        for ref, rect, c in reversed(self.items()):
            if not rect.adjusted(-6, 0, 6, 0).contains(pos) or abs(pos.y() - (rect.bottom() - 7)) > 7:
                continue
            if self.is_locked(ref):
                continue
            for kt in self.key_times(c):
                if abs(rect.left() + kt * self.pps - pos.x()) <= 6:
                    return ref, self.t_of(rect.left()), kt
        return None

    def item_at(self, pos):
        for ref, rect, _c in reversed(self.items()):
            if rect.contains(pos) and not self.is_locked(ref):
                return ref
        return None

    def locked_at(self, pos):
        """Track index when pos is on a clip of a locked track, else -1."""
        for ref, rect, _c in reversed(self.items()):
            if rect.contains(pos):
                return ref[0] if self.is_locked(ref) else -1
        return -1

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

    def join_length(self, key):
        ti, i = key
        return self.project.transition_length(i) if ti < 0 else self.project.track_transition_length(ti, i)

    def join_clip(self, key):
        """The clip whose `transition` the join after it uses."""
        ti, i = key
        return self.project.clips[i] if ti < 0 else self.project.tracks[ti].clips[i]

    def join_max(self, key):
        ti, i = key
        return self.project.max_transition(i) if ti < 0 else self.project.max_track_transition(ti, i)

    def _join_spans(self):
        """[(key, start_time, length)] of every join where a transition can go: (-1, i) on the main
        track, (ti, i) between clip i and i+1 of video track ti."""
        out = []
        st = self.project.starts()
        for i in range(len(self.project.clips) - 1):
            out.append(((-1, i), st[i + 1], self.project.transition_length(i)))
        for ti, tr in enumerate(self.project.tracks):
            for i in self.project.track_joins(ti):
                d = self.project.track_transition_length(ti, i)
                a, b = tr.clips[i], tr.clips[i + 1]
                t0 = b.start if d > 0 else (min(b.start, a.start + a.duration) + max(b.start, a.start + a.duration)) / 2
                out.append(((ti, i), t0, d))
        return out

    def cut_rects(self, all_joins=False):
        """[(key, rect)] for each join that has a transition (spans the transition). all_joins: also the
        plain cuts — the places a transition can be dropped (only shown while one is being dragged)."""
        out = []
        rows = {}
        for key, t0, d in self._join_spans():
            if d <= 0 and not all_joins:
                continue
            r = rows.get(key[0]) or rows.setdefault(key[0], self.row_for(key[0]))
            if d > 0:
                x0, x1 = self.x_of(t0), self.x_of(t0 + d)
            else:
                xc = self.x_of(t0); x0, x1 = xc - 13, xc + 13
            if x1 - x0 < 26:
                xc = (x0 + x1) / 2; x0, x1 = xc - 13, xc + 13
            hh = 24      # centred on the join, over the middle of the clips
            out.append((key, QRectF(x0, r["y"] + (r["h"] - hh) / 2 + 6, x1 - x0, hh)))
        return out

    def cut_at(self, x, y=None):
        """The join nearest x on the row under y (the main track when y is not over a video track)."""
        row = self.row_at(y) if y is not None else None
        ti = row["ti"] if row and row["kind"] == "video" else -1
        best, bd = None, 1e9
        for key, r in self.cut_rects(all_joins=True):
            if key[0] != ti:
                continue
            dd = abs(r.center().x() - x)
            if ti >= 0 and dd > 160:
                continue
            if dd < bd:
                best, bd = key, dd
        return best

    def join_edge_at(self, pos):
        """(key, side) when pos is on the left/right end of a transition tag (drag to change its length)."""
        for key, r in self.cut_rects():
            if self.join_length(key) <= 0:
                continue
            if r.top() - 3 <= pos.y() <= r.bottom() + 3:
                # a short tag (zoomed out) keeps its middle for the click that opens the menu
                grab = 5 if r.width() >= 26 else 4
                if r.left() - grab <= pos.x() <= r.left() + grab:
                    return key, -1
                if r.right() - grab <= pos.x() <= r.right() + grab:
                    return key, 1
        return None

    def emit_transition(self, key, kind):
        if key[0] < 0:
            self.transitionRequested.emit(key[1], kind)
        else:
            self.trackTransitionRequested.emit(key[0], key[1], kind)

    def music_slider_rect(self, row):
        """The background-music volume slider in the Music row header (0–150%)."""
        bh = 24
        y = row["y"] + row["h"] - bh - 5
        return QRectF(8 + bh + 8, y, self.HEADER - 8 - bh - 8 - 10, bh)

    def _sound(self, row):
        """(volume, muted) of the row whose header has a sound slider: the music or the main track."""
        p = self.project
        return (p.music_volume, p.music_muted) if row["kind"] == "music" else (p.main_volume, p.main_muted)

    def _set_sound(self, row, vol=None, muted=None):
        p = self.project
        pre = "music" if row["kind"] == "music" else "main"
        if vol is not None:
            setattr(p, pre + "_volume", vol)
        if muted is not None:
            setattr(p, pre + "_muted", muted)

    def has_sound_slider(self, row):
        return (row["kind"] == "main" and bool(self.project.clips)) or \
               (row["kind"] == "music" and bool(self.project.music_path))

    def header_toggle(self, row, action):
        """A button in the main / music header: sound on-off, show-hide, lock."""
        p = self.project
        self.aboutToEdit.emit()
        if action == "sound_mute":
            self._set_sound(row, muted=not self._sound(row)[1])
        elif action == "main_hide":
            p.main_hidden = not p.main_hidden
        elif action == "main_lock":
            p.main_locked = not p.main_locked
            if p.main_locked:             # nothing on a locked track stays selected
                self.multi = [r for r in self.multi if r[0] != -1]
                if self._sel and self._sel[0] == -1:
                    self._sel = None
                self.selectionChanged.emit()
        elif action == "music_lock":
            p.music_locked = not p.music_locked
        self.edited.emit(); self.update()
        self.headerToggled.emit(action)

    def music_vol_at(self, x, row):
        sr = self.music_slider_rect(row)
        f = (x - sr.left() - 5) / max(1.0, sr.width() - 10)
        v = round(max(0.0, min(1.5, f * 1.5)), 2)
        return 1.0 if abs(v - 1.0) < 0.04 else v

    def header_buttons(self, row):
        """Clickable buttons in a track header: [(action, rect, label, active)]."""
        if row["kind"] in ("music", "main"):
            p = self.project
            bw = bh = 24
            out = []
            if row["kind"] == "main":
                y, x = row["y"] + 3, self.HEADER - 2 * bw - 9   # eye / lock top right, sound along the bottom
                out.append(("main_hide", QRectF(x, y, bw, bh), "eye_off" if p.main_hidden else "hover",
                            not p.main_hidden))
                out.append(("main_lock", QRectF(x + bw + 3, y, bw, bh), "lock" if p.main_locked else "unlock",
                            p.main_locked))
            if not self.has_sound_slider(row):
                return out
            y = row["y"] + row["h"] - bh - 5
            m = self._sound(row)[1]
            out.append(("sound_mute", QRectF(8, y, bw, bh), "silence" if m else "volume", not m))
            if row["kind"] == "music":
                out.append(("music_lock", QRectF(self.HEADER - bw - 6, row["y"] + 3, bw, bh),
                            "lock" if p.music_locked else "unlock", p.music_locked))
            return out
        if row["kind"] not in ("video", "audio"):
            return []
        tr = self.project.tracks[row["ti"]]
        bw, bh = 26, 26
        y = row["y"] + row["h"] - bh - 4
        out, x = [], 8
        if tr.kind == "video":
            out.append(("hide", QRectF(x, y, bw, bh), "hover" if not tr.hidden else "eye_off", not tr.hidden)); x += bw + 3
        out.append(("mute", QRectF(x, y, bw, bh), "volume" if not tr.muted else "silence", not tr.muted)); x += bw + 3
        out.append(("lock", QRectF(x, y, bw, bh), "lock" if tr.locked else "unlock", tr.locked)); x += bw + 3
        if tr.kind == "audio" and x + bw <= self.HEADER - bw - 6:
            out.append(("duck", QRectF(x, y, bw, bh), "duck", tr.duck)); x += bw + 3
        out.append(("delete", QRectF(self.HEADER - bw - 4, y, bw, bh), "close", True))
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

    def zoom_to_range(self, a, b):
        """Show times a..b across the whole view."""
        if b - a < 1e-3:
            return
        vw = self.view_w() - self.HEADER - 16
        lo, hi = self.zoom_range()
        self.pps = min(hi, max(lo, vw / (b - a)))
        self.offset = a * self.pps
        self._clamp(); self._sync_bar(); self.update()
        self.zoomChanged.emit()

    def set_track_scale(self, f):
        """Taller or shorter tracks (Ctrl+Up / Ctrl+Down)."""
        f = max(0.6, min(2.0, round(f, 2)))
        self.track_scale = f
        cls = type(self)
        self.MAIN_H = int(cls.MAIN_H * f)
        self.VTRACK_H = int(cls.VTRACK_H * f)
        self.ATRACK_H = int(cls.ATRACK_H * f)
        self._clamp(); self._sync_bar(); self.update()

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
    def _paint_clip(self, p, c, r, selected, W, ghost=False, vis=None):
        """r is the clip's full time span (pictures and waveform line up with it); vis is the part to show,
        when a transition overlaps it with its neighbour (the clips then meet halfway through the overlap)."""
        if r.right() < self.HEADER or r.left() > W:
            return
        v = vis if vis is not None else r
        path = chamfer_path(v.adjusted(1, 0, -1, 0), 4)
        base = CLIP_COLORS.get(c.kind, CLIP_COLORS["video"])
        p.save()
        if vis is not None:
            p.setClipRect(v.adjusted(0, -1, 0, 1), Qt.IntersectClip)
        if ghost:
            p.setOpacity(0.6)
        p.fillPath(path, base.darker(160))
        p.save()
        p.setClipPath(path)
        th = int(r.height() - 20)
        strip = B.STRIPS.get(c.path, c.src_duration) if c.kind == "video" else None
        pm = None if strip or c.kind in ("audio", "text", "adjust") else B.THUMBS.get(c.path)
        if not self.show_thumbs:
            strip = pm = None
        if (strip or pm) and r.width() > 20 and th > 8:
            p.setOpacity(0.9 if not ghost else 0.5)
            if strip:
                tiles = B.STRIPS.scaled_frames(c.path, th)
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
        if self.show_waves and (c.kind == "audio" or (c.kind == "video" and c.has_audio and not c.muted)):
            self._paint_wave(p, c, r, W)
        if c.kind == "adjust":
            f = QFont(B.UI_FONT, 10); f.setItalic(True)
            p.setFont(f); p.setPen(QColor(214, 226, 240))
            body = QRectF(max(r.left(), self.HEADER) + 8, r.top() + 18, r.width() - 12, r.height() - 18)
            p.drawText(body, Qt.AlignVCenter | Qt.AlignLeft, QFontMetrics(f).elidedText(
                "changes everything below", Qt.ElideRight, int(max(0, body.width()))))
        if c.kind == "text":
            f = QFont(c.font, 11); f.setBold(c.bold)
            p.setFont(f); p.setPen(QColor(238, 235, 228))
            body = QRectF(max(r.left(), self.HEADER) + 8, r.top() + 18, r.width() - 12, r.height() - 18)
            p.drawText(body, Qt.AlignVCenter | Qt.AlignLeft,
                       QFontMetrics(f).elidedText(" ".join(c.text.split()) or "Text", Qt.ElideRight, int(max(0, body.width()))))
        band = QRectF(v.left(), v.top(), v.width(), 18)
        p.fillRect(band, base)
        p.setPen(Qt.white)
        p.setFont(QFont(B.UI_FONT, 10))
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
        if c.group:
            badges.append("⧉")
        if badges:
            label = "[" + " ".join(badges) + "] " + label
        fm = QFontMetrics(QFont(B.UI_FONT, 10))
        p.drawText(band.adjusted(6, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft,
                   fm.elidedText(label, Qt.ElideRight, int(max(0, v.width() - 10))))
        self._draw_fades(p, r, r.top() + 18, c.fade_in, c.fade_out)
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
        if selected and not ghost and r.width() > 18:  # trim handles: a grip on each end
            for x in (r.left() + 1, r.right() - 7):
                hr = QRectF(x, r.top() + 16, 6, r.height() - 18)
                p.setPen(Qt.NoPen); p.setBrush(QColor(ACCENT))
                p.drawRoundedRect(hr, 2, 2)
                p.setPen(QPen(QColor(255, 255, 255, 170), 1))
                cy = hr.center().y()
                for dy in (-4, 0, 4):
                    p.drawLine(QPointF(hr.left() + 2, cy + dy), QPointF(hr.right() - 2, cy + dy))
        if B.is_offline(c):         # the file is gone: red, striped, and says so
            p.save()
            p.setClipPath(path)
            p.fillPath(path, QColor(150, 20, 20, 170))
            p.setPen(QPen(QColor(255, 90, 90, 110), 3))
            step = 14
            x0 = int(v.left()) - int(v.height())
            while x0 < v.right():
                p.drawLine(QPointF(x0, v.bottom()), QPointF(x0 + v.height(), v.top()))
                x0 += step
            p.setPen(QColor("#ffffff"))
            f = p.font(); f.setBold(True); f.setPixelSize(12); p.setFont(f)
            p.drawText(v.adjusted(6, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft, "⚠ Media offline")
            p.restore()
        p.restore()

    def update(self, *args):
        """Anything but the playhead changed: the cached picture of the tracks is drawn again."""
        self._static_dirty = True
        super().update(*args)

    def playhead_changed(self):
        """Only the playhead moved (playback): reuse the cached tracks, just draw the playhead."""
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
        p.setPen(QPen(QColor(0, 0, 0, 120), 3))
        p.drawLine(QPointF(x + 1, self.RULER_H), QPointF(x + 1, HB))
        p.setPen(QPen(QColor(ACCENT_HOT), 1.5))
        p.drawLine(QPointF(x, self.RULER_H), QPointF(x, HB))
        p.restore()
        p.save()
        p.setClipRect(QRectF(self.HEADER, 0, W - self.HEADER, self.RULER_H))
        tri = QPainterPath()
        tri.moveTo(x - 6, 0); tri.lineTo(x + 6, 0); tri.lineTo(x + 6, 11); tri.lineTo(x, 17); tri.lineTo(x - 6, 11)
        tri.closeSubpath()
        p.fillPath(tri, QColor(ACCENT))
        p.setPen(QPen(QColor(ACCENT_HOT), 1.5))
        p.drawLine(QPointF(x, 10), QPointF(x, self.RULER_H))
        p.restore()

    def _paint_static(self, p):
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.view_w(), self.height()
        HB = self.rows_bottom()
        p.fillRect(self.rect(), QColor(27, 24, 22))
        rows = self.rows()

        # ---- track area (clipped below the ruler and right of the headers)
        p.save()
        p.setClipRect(QRectF(self.HEADER, self.RULER_H, W - self.HEADER, HB - self.RULER_H))
        for r in rows:
            shade = {"main": QColor(36, 33, 30), "video": QColor(34, 30, 27),
                     "audio": QColor(31, 28, 25), "music": QColor(30, 27, 24)}[r["kind"]]
            p.fillRect(QRectF(self.HEADER, r["y"], W, r["h"]), shade)
        st_ = self.project.starts()
        n_ = len(self.project.clips)
        for ref, rect, c in self.items():
            vis = None
            if ref[0] == -1:          # main track: clips with a transition overlap; they meet halfway through it
                i = ref[1]
                d0 = self.project.transition_length(i - 1) if i > 0 else 0.0
                d1 = self.project.transition_length(i) if i < n_ - 1 else 0.0
                if d0 > 0 or d1 > 0:
                    x0 = self.x_of(st_[i] + d0 / 2) if d0 > 0 else rect.left()
                    x1 = self.x_of(st_[i + 1] + d1 / 2) if d1 > 0 else rect.right()
                    vis = QRectF(x0, rect.top(), max(2.0, x1 - x0), rect.height())
            elif ref[0] >= 0 and self.project.tracks[ref[0]].kind == "video":
                ti, i = ref
                cl = self.project.tracks[ti].clips
                d0 = self.project.track_transition_length(ti, i - 1) if i > 0 else 0.0
                d1 = self.project.track_transition_length(ti, i) if i < len(cl) - 1 else 0.0
                if d0 > 0 or d1 > 0:
                    x0 = self.x_of(c.start + d0 / 2) if d0 > 0 else rect.left()
                    x1 = self.x_of(cl[i + 1].start + d1 / 2) if d1 > 0 else rect.right()
                    vis = QRectF(x0, rect.top(), max(2.0, x1 - x0), rect.height())
            dm = self._drag
            if dm and dm["mode"] == "move" and dm.get("target") is not None and ref == dm["ref"]:
                # the clip being dragged: an empty slot here (it's drawn under the mouse instead)
                slot = chamfer_path((vis or rect).adjusted(1, 1, -1, -1), 4)
                p.fillPath(slot, QColor(255, 255, 255, 14))
                p.setPen(QPen(QColor(255, 216, 79, 170) if ref[0] == -1 and dm["target"]["kind"] == "main"
                              else QColor(255, 255, 255, 60), 1.4, Qt.DashLine))
                p.setBrush(Qt.NoBrush); p.drawPath(slot)
                continue
            self._paint_clip(p, c, rect, (ref == self.sel or ref in self.multi) and not self.is_locked(ref), W, vis=vis)
            tr = self.project.tracks[ref[0]] if ref[0] >= 0 else None
            if tr is not None and (tr.hidden or tr.muted and tr.kind == "audio"):
                p.fillRect(rect, QColor(23, 20, 18, 150))
            elif tr is None and self.project.main_hidden:
                p.fillRect(rect, QColor(23, 20, 18, 150))
        for r in rows:                 # locked tracks: hatched over, clips can't be touched
            if (r["kind"] in ("video", "audio") and self.project.tracks[r["ti"]].locked) or \
                    (r["kind"] == "main" and self.project.main_locked) or \
                    (r["kind"] == "music" and self.project.music_locked and self.project.music_path):
                p.fillRect(QRectF(self.HEADER, r["y"], W, r["h"]), QBrush(QColor(255, 255, 255, 26), Qt.BDiagPattern))

        # transition markers on the main track
        fm = QFontMetrics(QFont(B.UI_FONT, 9, QFont.Bold))
        rows_ = {}
        for key, t0, d in self._join_spans():
            if d <= 0:
                continue
            mr_ = rows_.get(key[0]) or rows_.setdefault(key[0], self.row_for(key[0]))
            zx0, zx1 = self.x_of(t0), self.x_of(t0 + d)
            zone = QRectF(zx0, mr_["y"] + 2, max(2.0, zx1 - zx0), mr_["h"] - 4)
            p.fillRect(zone, QColor(255, 176, 32, 46))
            p.setPen(QPen(QColor(255, 176, 32, 150), 1.2))
            p.drawLine(zone.bottomLeft(), zone.topRight() + QPointF(0, 18))      # A hands over to B
            p.setPen(QPen(QColor("#ffb020"), 2))
            p.drawLine(QPointF(zone.left(), zone.top() + 1), QPointF(zone.right(), zone.top() + 1))
            p.drawLine(QPointF(zone.left(), zone.bottom() - 1), QPointF(zone.right(), zone.bottom() - 1))
            p.setPen(QPen(QColor(255, 176, 32, 170), 1))
            p.drawLine(QPointF(zone.left(), zone.top()), QPointF(zone.left(), zone.bottom()))
            p.drawLine(QPointF(zone.right(), zone.top()), QPointF(zone.right(), zone.bottom()))
        # plain cuts get no button: a transition is dragged onto them from the Transitions panel
        for key, r in self.cut_rects(all_joins=self._tr_drag):
            c = self.join_clip(key)
            dlen = self.join_length(key)
            has = dlen > 0
            path = QPainterPath(); path.addRoundedRect(r, 2, 2)
            hl = self._hover_cut == key
            p.fillPath(path, QColor("#ffb020") if has else QColor(24, 21, 19, 200 if hl else 140))
            chosen = has and self.sel_join == key
            p.setPen(QPen(QColor("#ffffff") if chosen else QColor("#ffd27a") if (has or hl) else QColor(125, 118, 106),
                          2.5 if chosen else 1.5))
            p.drawPath(path)
            p.setPen(QColor(21, 19, 17) if has else QColor(210, 207, 200))
            p.setFont(QFont(B.UI_FONT, 9, QFont.Bold))
            ic = make_icon("transition", "#1e1b19" if has else ("#ffffff" if hl else "#d2cfc8")).pixmap(18, 18)
            secs = f"{dlen:.1f}s" if dlen < 9.95 else f"{dlen:.0f}s"
            if has and r.width() > 44:
                name = E.TRANSITION_LABEL.get(c.transition, c.transition)
                full = f"{name} · {secs}"
                label = full if fm.horizontalAdvance(full) <= r.width() - 30 else (
                    secs if fm.horizontalAdvance(name) > r.width() - 30 else name)
                if fm.horizontalAdvance(label) > r.width() - 30:
                    label = secs
                tw = fm.horizontalAdvance(label); x = r.center().x() - (tw + 22) / 2
                if tw + 20 > r.width() - 4:         # only the length fits: drop the icon
                    p.drawText(r, Qt.AlignCenter, label)
                else:
                    p.drawPixmap(QPointF(x, r.center().y() - 9), ic)
                    p.drawText(QRectF(x + 22, r.y(), tw + 2, r.height()), Qt.AlignVCenter | Qt.AlignLeft, label)
                if hl or (self._drag and self._drag.get("mode") == "tlen" and self._drag["key"] == key):
                    p.setPen(QPen(QColor("#fff1dc"), 2))          # grab handles on both ends
                    for xx in (r.left() + 2, r.right() - 2):
                        p.drawLine(QPointF(xx, r.top() + 5), QPointF(xx, r.bottom() - 5))
            else:
                p.drawPixmap(QPointF(r.center().x() - 9, r.center().y() - 9), ic)
                if has and hl:
                    p.setPen(QPen(QColor("#fff1dc"), 2))
                    for xx in (r.left() + 1, r.right() - 1):
                        p.drawLine(QPointF(xx, r.top() + 6), QPointF(xx, r.bottom() - 6))
            if self._drag and self._drag.get("mode") == "tlen" and self._drag["key"] == key:
                # the length while it is dragged, in a bubble above the tag (readable at any zoom)
                bf = QFont(B.UI_FONT, 9, QFont.Bold)
                txt = f"{dlen:.2f} s"
                bw = QFontMetrics(bf).horizontalAdvance(txt) + 14
                bub = QRectF(r.center().x() - bw / 2, r.top() - 24, bw, 19)
                bp = QPainterPath(); bp.addRoundedRect(bub, 5, 5)
                p.fillPath(bp, QColor("#1e1b19"))
                p.setPen(QPen(QColor("#ffb020"), 1.2)); p.drawPath(bp)
                p.setFont(bf); p.setPen(QColor("#ffd27a"))
                p.drawText(bub, Qt.AlignCenter, txt)

        main = self.row_for(-1)
        if not self.project.clips:
            p.setPen(QColor(125, 118, 106))
            p.setFont(QFont(B.UI_FONT, 10))
            p.drawText(QRectF(self.HEADER, main["y"], W - self.HEADER, main["h"]), Qt.AlignCenter,
                       "Drag clips here from the Media panel or Windows Explorer")
        for r in rows:
            if r["kind"] in ("video", "audio") and not self.project.tracks[r["ti"]].clips:
                p.setPen(QColor(101, 95, 86))
                p.setFont(QFont(B.UI_FONT, 9))
                p.drawText(QRectF(self.x_of(0) + 6, r["y"], 600, r["h"]), Qt.AlignVCenter,
                           "Drop media or drag a clip here")

        # music bed
        mrow = rows[-1]
        if self.project.music_path:
            mdur = self.project.duration
            if mdur <= 0.01:            # nothing on the timeline yet: show the song itself
                pk_ = B.WAVES.get(self.project.music_path)
                mdur = len(pk_) / E.WAVE_RATE if pk_ is not None else 0.0
            mr = QRectF(self.x_of(0), mrow["y"] + 3, max(2.0, mdur * self.pps), mrow["h"] - 6)
            path = QPainterPath(); path.addRoundedRect(mr, 2, 2)
            p.fillPath(path, CLIP_COLORS["audio"].darker(130))
            self._paint_music_wave(p, mr, W)
            label = f"♪ {os.path.basename(self.project.music_path)}  (" + \
                ("muted" if self.project.music_muted else f"{int(round(self.project.music_volume * 100))}%") + ")"
            lf = QFont(B.UI_FONT, 9, QFont.Bold); p.setFont(lf)
            lx = max(mr.left() + 6, self.HEADER + 6)          # stays in view when scrolled along
            lw = QFontMetrics(lf).horizontalAdvance(label) + 12
            if lx + lw <= mr.right() or mr.width() > lw:
                p.fillRect(QRectF(lx - 4, mr.top() + 2, lw, 15), QColor(20, 30, 22, 170))
                p.setPen(Qt.white)
                p.drawText(QRectF(lx, mr.top() + 2, lw, 15), Qt.AlignVCenter | Qt.AlignLeft, label)
            if self.project.music_locked:
                p.fillRect(QRectF(self.HEADER, mrow["y"], W, mrow["h"]), QBrush(QColor(255, 255, 255, 26), Qt.BDiagPattern))
        else:
            p.setPen(QColor(96, 90, 81))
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
                gx = d["pos"].x() - d["grab_px"]        # follows the mouse; the dashed slot shows where it lands
            elif tgt["kind"] == "new":
                gx = self.x_of(tgt["time"])
                self._paint_new_track_slot(p, tgt["y"] - (2 if tgt.get("top") else 0), W,
                                           self.VTRACK_H - 4 if tgt.get("top") else 40)
            else:
                gx = self.x_of(tgt["time"])
            gy = tgt["row"]["y"] + 2 if tgt.get("row") else tgt["y"]
            gh = (tgt["row"]["h"] - 4) if tgt.get("row") else (self.VTRACK_H - 8 if tgt.get("top") else 36)
            gr = QRectF(gx, gy, max(2.0, c.duration * self.pps), gh)
            p.save()
            p.setPen(Qt.NoPen)
            for k, a in ((6, 30), (3, 45)):                      # a soft drop shadow: it's lifted off the track
                p.setBrush(QColor(0, 0, 0, a)); p.drawRoundedRect(gr.translated(0, k * 0.6).adjusted(-k, -k / 2, k, k), 6, 6)
            p.restore()
            self._paint_clip(p, c, gr, True, W)
        if d and d["mode"] == "group":
            dtp = d.get("dt", 0.0) * self.pps
            for r in d["refs"]:
                if r[0] == -1 and self.magnet:
                    continue
                rr = self.rect_of(r)
                if rr is not None:
                    self._paint_clip(p, self.clip_of(r), rr.translated(dtp, 0), True, W, ghost=True)
        if d and d["mode"] == "box":
            p.setPen(QPen(QColor(ACCENT), 1.5, Qt.DashLine)); p.setBrush(QColor(255, 120, 53, 40))
            p.drawRect(d["rect"])
        if self._snap_x is not None and d and d["mode"] in ("move", "trim", "group"):
            p.setPen(QPen(QColor("#7fe3ff"), 1.5, Qt.DashLine))
            p.drawLine(QPointF(self._snap_x, self.RULER_H), QPointF(self._snap_x, HB))
        if self._drop_cut is not None:
            for i, r in self.cut_rects(all_joins=True):
                if i == self._drop_cut:
                    p.setPen(QPen(QColor("#ffd84f"), 3)); p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(r.adjusted(-3, -3, 2, 2), 7, 7)
        if self._drop is not None:
            tr, val = self._drop
            if tr == -1:
                x = self.x_of(self.project.start_of(int(val)))
                ry = main
            elif tr == -3:
                x = self.x_of(val)
                top_ = getattr(self, "_drop_top", False)
                ry = {"y": self.new_top_y() + 2 if top_ else rows[-1]["y"] + rows[-1]["h"] + 4,
                      "h": self.VTRACK_H - 4 if top_ else 40}
                self._paint_new_track_slot(p, ry["y"], W, ry["h"])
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
                p.setPen(QPen(QColor(226, 223, 216, 140), 1.5))
            p.drawLine(QPointF(self._hover_x, self.RULER_H), QPointF(self._hover_x, HB))
        p.restore()

        # ---- ruler
        p.fillRect(QRectF(0, 0, self.width(), self.RULER_H), QColor(22, 20, 18))
        p.save()
        p.setClipRect(QRectF(self.HEADER, 0, W - self.HEADER, self.RULER_H))
        step = next(s for s in (0.1, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600) if s * self.pps >= 70)
        sub = step / 5
        k = int(self.t_of(self.HEADER) / sub)
        p.setFont(mono_font(10.5))
        while self.x_of(k * sub) < W:
            t = round(k * sub, 3)
            xx = self.x_of(t)
            major = k % 5 == 0
            p.setPen(QColor(160, 157, 150) if major else QColor(85, 80, 72))
            p.drawLine(QPointF(xx, self.RULER_H - (12 if major else 5)), QPointF(xx, self.RULER_H))
            if major:
                p.drawText(QPointF(xx + 3, 12), fmt_time(t + 1e-6, step < 1))
            k += 1
        for a, b, st in self.render_state:     # smooth playback: green = ready to play smoothly
            col = {"ready": QColor(70, 190, 110), "busy": QColor(230, 180, 60), "fail": QColor(200, 70, 70)}.get(
                st, QColor(76, 71, 64))
            xa, xb = self.x_of(a), self.x_of(b)
            if xb > self.HEADER and xa < W:
                p.fillRect(QRectF(xa, self.RULER_H - 3, max(1.0, xb - xa - 1), 3), col)
        a, b = self.mark_in, self.mark_out
        if a is not None or b is not None:      # the in/out range: a band along the ruler
            a = 0.0 if a is None else a
            b = self.project.duration if b is None else b
            xa, xb = self.x_of(a), self.x_of(b)
            p.fillRect(QRectF(xa, 0, max(1.0, xb - xa), self.RULER_H - 3), QColor(90, 150, 230, 55))
            p.setPen(QPen(QColor(110, 170, 255), 2))
            for t_, xx in ((self.mark_in, xa), (self.mark_out, xb)):
                if t_ is not None:
                    p.drawLine(QPointF(xx, 0), QPointF(xx, self.RULER_H))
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
        p.fillRect(QRectF(0, self.RULER_H, self.HEADER, H), QColor(34, 31, 28))
        for r in rows:
            hr = QRectF(2, r["y"], self.HEADER - 6, r["h"])
            sel_track = self.sel is not None and self.sel[0] == r["ti"]
            p.fillRect(hr, QColor(45, 41, 37) if sel_track else QColor(39, 36, 32))
            accent = {"main": QColor(ACCENT), "video": CLIP_COLORS["image"].lighter(130),
                      "audio": CLIP_COLORS["audio"].lighter(130), "music": CLIP_COLORS["audio"].lighter(130)}[r["kind"]]
            p.fillRect(QRectF(2, r["y"], 2, r["h"]), accent)
            if r["kind"] == "main":
                name, sub = "Video 1", "main track"
                if self.project.clips:
                    sub = "sound muted" if self.project.main_muted else \
                        f"sound {int(round(self.project.main_volume * 100))}%"
            elif r["kind"] == "music":
                name = "Music"
                sub = "" if self.project.music_path else "background"
                if self.project.music_path:
                    name = "Music  " + ("muted" if self.project.music_muted
                                        else f"{int(round(self.project.music_volume * 100))}%")
            else:
                tr = self.project.tracks[r["ti"]]
                name = tr.name or ("Video" if tr.kind == "video" else "Audio")
                sub = ("audio" if tr.kind == "audio" else
                       {"text": "text and titles", "caption": "captions", "sticker": "stickers"}.get(tr.role, "overlay video"))
                if tr.kind == "video" and tr.clips and all(c.kind == "adjust" for c in tr.clips):
                    sub = "adjustment layer"
                rc = ROLE_COLORS.get(tr.role) if tr.kind == "video" else None
                if rc is not None:
                    p.fillRect(QRectF(2, r["y"], 4, r["h"]), rc)
            p.setPen(QColor(232, 229, 222))
            p.setFont(label_font(12.5))
            p.drawText(QRectF(12, r["y"] + 3, self.HEADER - 18, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(p.font()).elidedText(name, Qt.ElideRight, self.HEADER - 20))
            if sub:
                p.setPen(QColor(126, 119, 108)); p.setFont(QFont(B.UI_FONT, 8))
                p.drawText(QRectF(12, r["y"] + 22, self.HEADER - 18, 16), Qt.AlignLeft | Qt.AlignVCenter, sub)
            if r["kind"] in ("music", "main") and self.has_sound_slider(r):
                self._paint_music_slider(p, r)
            for action, br, label, active in self.header_buttons(r):
                off = (not active and action in ("hide", "mute", "sound_mute", "main_hide")) \
                    or (active and action in ("main_lock", "music_lock")) or (active and action == "lock")  # shown in the accent
                p.setPen(QPen(QColor(ACCENT), 1) if off else Qt.NoPen)
                p.setBrush(QColor(58, 34, 22) if off else QColor(52, 48, 43))
                p.drawRoundedRect(br.adjusted(0.5, 0.5, -0.5, -0.5), 2, 2)
                col = ACCENT_HOT if off else ("#a39d93" if action == "duck" and not active else "#ece8e0")
                p.drawPixmap(QPointF(br.center().x() - 9, br.center().y() - 9), make_icon(label, col).pixmap(18, 18))
        p.restore()

        # corner "add track" button
        ar = self.add_track_rect()
        p.setPen(QPen(QColor(ACCENT), 1)); p.setBrush(QColor(42, 28, 20))
        p.drawRoundedRect(ar.adjusted(0.5, 0.5, -0.5, -0.5), 2, 2)
        p.setPen(QColor(ACCENT_HOT)); p.setFont(label_font(11.5))
        p.drawText(ar, Qt.AlignCenter, "＋ Add track")
        p.setPen(QColor(21, 18, 17))
        p.drawLine(QPointF(self.HEADER - 1, 0), QPointF(self.HEADER - 1, H))

    def _paint_music_slider(self, p, row):
        sr = self.music_slider_rect(row)
        cy = sr.center().y()
        x0, x1 = sr.left() + 5, sr.right() - 5
        v, muted = self._sound(row)
        hx = x0 + (x1 - x0) * min(1.5, v) / 1.5
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(24, 22, 20))
        p.drawRoundedRect(QRectF(x0, cy - 2.5, x1 - x0, 5), 2.5, 2.5)
        p.setBrush(QColor(110, 110, 110) if muted else CLIP_COLORS["audio"].lighter(140))
        p.drawRoundedRect(QRectF(x0, cy - 2.5, hx - x0, 5), 2.5, 2.5)
        ux = x0 + (x1 - x0) / 1.5                     # where 100% is
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        p.drawLine(QPointF(ux, cy - 6), QPointF(ux, cy + 6))
        p.setPen(QPen(QColor(20, 18, 16), 1))
        p.setBrush(QColor(236, 232, 224))
        p.drawEllipse(QPointF(hx, cy), 6.5, 6.5)

    # ---------- mouse
    def _hit_any_edge(self, pos):
        """(ref, "left" | "right") of a clip edge under pos — the selected clip's first, else any clip's
        (so a clip can be trimmed without selecting it first). None when no edge is there."""
        e = self._hit_edge(pos)
        if e:
            return self.sel, e
        if pos.x() <= self.HEADER or pos.y() <= self.RULER_H:
            return None
        for dx in (0, -self.EDGE, self.EDGE):
            ref = self.item_at(QPointF(pos.x() + dx, pos.y()))
            if ref is None or ref[0] >= 0 and self.project.tracks[ref[0]].locked or \
                    ref[0] == -1 and self.project.main_locked:
                continue
            r = self.rect_of(ref)
            if r is None or not (r.top() + 18 <= pos.y() <= r.bottom()) or r.width() < 3 * self.EDGE:
                continue
            if abs(pos.x() - r.left()) <= self.EDGE:
                return ref, "left"
            if abs(pos.x() - r.right()) <= self.EDGE:
                return ref, "right"
        return None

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
        if e.button() not in (Qt.LeftButton, Qt.RightButton, Qt.MiddleButton):
            return
        if e.button() == Qt.MiddleButton and pos.y() >= self.RULER_H and pos.x() >= self.HEADER:
            self._drag = {"mode": "pan", "p0": pos, "o0": self.offset, "v0": self.voffset}
            self.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() == Qt.MiddleButton:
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
            if row and row["kind"] in ("main", "music"):
                if e.button() == Qt.RightButton:
                    if row["kind"] == "music" and self.project.music_path:
                        self.musicMenuRequested.emit()
                    return
                for action, br, _l, _a in self.header_buttons(row):
                    if br.contains(pos):
                        self.header_toggle(row, action)
                        return
                if not self.has_sound_slider(row):
                    return
                if row["kind"] == "music" and self.project.music_locked:
                    self.lockedClicked.emit(-2)
                    return
                if self.music_slider_rect(row).adjusted(-4, -4, 4, 4).contains(pos):
                    self.aboutToEdit.emit()
                    self._set_sound(row, vol=self.music_vol_at(pos.x(), row), muted=False)
                    self._drag = {"mode": "mvol", "row": row}
                    self.musicVolumeChanged.emit(); self.update()
                return
            if row and row["kind"] in ("video", "audio"):
                for action, br, _l, _a in self.header_buttons(row):
                    if br.contains(pos):
                        self.trackAction.emit(row["ti"], action)
                        return
            return
        if self.tool == "hand" or e.button() == Qt.MiddleButton:
            self._drag = {"mode": "pan", "p0": pos, "o0": self.offset, "v0": self.voffset}
            self.setCursor(Qt.ClosedHandCursor)
            return
        if self.tool == "zoom":
            out = e.button() == Qt.RightButton or bool(e.modifiers() & Qt.AltModifier)
            self.zoom(1 / 1.5 if out else 1.5, pos.x())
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
            je = self.join_edge_at(pos)
            if je is not None:              # drag an end of the transition to change its length
                self.aboutToEdit.emit()
                key, side = je
                self._drag = {"mode": "tlen", "key": key, "side": side, "x0": pos.x(),
                              "d0": self.join_length(key), "moved": False}
                return
            for key, r in self.cut_rects():
                if r.contains(pos):            # a click only selects the transition (Delete removes it)
                    self._drag = None
                    self.sel_join = key
                    self.update()
                    return
            self.sel_join = None
            hit = self._hit_any_edge(pos) if not (e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier)) else None
            edge = hit[1] if hit else None
            if edge:
                if tuple(hit[0]) != tuple(self.sel or ()):
                    self.sel = hit[0]
                    self.selectionChanged.emit()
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
        if e.button() == Qt.RightButton and pos.x() > self.HEADER:
            hit = next((k for k, r in self.cut_rects() if r.contains(pos)), None)
            if hit is not None:
                self.sel_join = hit
                self.update()
                self.joinMenuRequested.emit(hit)
                return
        if e.button() == Qt.RightButton and self.key_hit(pos) is not None:
            kref, _st, kt = self.key_hit(pos)
            self._select(kref)
            self.keyMenuRequested.emit(kref, kt)
            return
        if e.button() == Qt.RightButton:
            mrow = self.row_at(pos.y())
            if ref is None and mrow and mrow["kind"] == "music" and self.project.music_path:
                self.musicMenuRequested.emit()
                return
            if ref is not None and ref not in self.selection():
                self._select(ref)
            self.update()
            self.contextRequested.emit(ref)
            return
        if ref is None and e.button() == Qt.LeftButton:
            lti = self.locked_at(pos)
            if lti >= 0:
                self.lockedClicked.emit(lti)
        if ref is not None and ref not in self.selection():
            members = self.group_of(ref)
            if len(members) > 1:          # a grouped clip: the whole group gets selected
                self.multi = members
                self._sel = ref
                self.selectionChanged.emit()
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
                          "group": self.selection() if group else None,
                          "dup": bool(mods & Qt.AltModifier) and not group}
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
        mrow = self.row_at(pos.y()) if pos.y() > self.RULER_H else None
        if mrow and mrow["kind"] == "music" and self.project.music_path and (
                pos.x() >= self.HEADER or not self.music_slider_rect(mrow).adjusted(-4, -4, 4, 4).contains(pos)):
            if not any(br.contains(pos) for _a, br, _l, _x in self.header_buttons(mrow)):
                self.musicMenuRequested.emit()
                return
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
        if self.above_top(pos.y()) and not is_audio:
            self._set_top_slot(True)
            t = self.snap_start(t0, c.duration, exclude=ref)
            return {"kind": "new", "time": t, "y": self.new_top_y() + 2, "row": None, "top": True}
        self._set_top_slot(False)
        row = self.row_at(pos.y())
        rows = self.rows()
        if row is None:
            below = rows[-1]["y"] + rows[-1]["h"]
            if pos.y() >= below - 2:
                t = self.snap_start(t0, c.duration, exclude=ref)
                return {"kind": "new", "time": t, "y": below + 4, "row": None}
            return None
        if row["kind"] == "main":
            if is_audio or c.kind in ("text", "adjust"):
                return None
            if not self.magnet:      # free placement: leaves gaps on the main track
                t = self.snap_start(t0, c.duration, exclude=ref)
                return {"kind": "main_free", "time": t, "row": row}
            self._snap_x = None
            if self.project.main_locked:
                return None
            return {"kind": "main", "index": self.insert_index_at(pos.x()), "row": row}
        if row["kind"] == "music":
            return None
        tr = self.project.tracks[row["ti"]]
        if (tr.kind == "audio") != is_audio or tr.locked:
            return None
        if row["ti"] != ref[0] and not E.track_takes(tr, c):
            return None          # text only on text tracks; videos / pictures never on them
        t = self.snap_start(t0, c.duration, exclude=ref)
        return {"kind": "track", "ti": row["ti"], "time": t, "row": row}

    def mouseMoveEvent(self, e):
        pos = e.position()
        d = self._drag
        if d and d["mode"] == "mvol":
            self._set_sound(d["row"], vol=self.music_vol_at(pos.x(), d["row"]))
            self.musicVolumeChanged.emit(); self.update()
            return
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
        if d and d["mode"] == "pan":
            self.offset = d["o0"] - (pos.x() - d["p0"].x())
            self.voffset = d["v0"] - (pos.y() - d["p0"].y())
            self._clamp(); self._sync_bar(); self.update()
            return
        if d and d["mode"] == "tlen":
            key = d["key"]
            mx = self.join_max(key)
            nd = d["d0"] + (pos.x() - d["x0"]) / self.pps * d["side"]
            nd = round(max(0.1, min(mx, nd)), 2)
            c = self.join_clip(key)
            if abs(nd - self.join_length(key)) > 1e-6:
                if key[0] < 0:
                    c.transition_duration = nd
                else:
                    self.project.set_track_transition(key[0], key[1], c.transition, nd)
                d["moved"] = True
                self.edited.emit()
            from PySide6.QtWidgets import QToolTip
            QToolTip.showText(e.globalPosition().toPoint(),
                              f"Transition {self.join_length(key):.2f} s  (max {mx:.2f} s)", self)
            self.update()
            return
        if not d:
            edge = self._hit_any_edge(pos)
            je = self.join_edge_at(pos) if pos.x() > self.HEADER else None
            hov = je[0] if je else (next((k for k, r in self.cut_rects() if r.contains(pos)), None)
                                    if pos.x() > self.HEADER else None)
            if hov != self._hover_cut:
                self._hover_cut = hov
                self.update()
            in_ruler = pos.y() < self.RULER_H and pos.x() > self.HEADER
            over_clip = self.item_at(pos) is not None
            self.setCursor(Qt.SizeHorCursor if (edge or in_ruler or je) else
                           Qt.PointingHandCursor if hov is not None else
                           Qt.OpenHandCursor if over_clip else Qt.ArrowCursor)
            if self.tool in ("hand", "zoom") and pos.x() > self.HEADER and pos.y() > self.RULER_H:
                self.setCursor(Qt.OpenHandCursor if self.tool == "hand" else Qt.CrossCursor)
                self.setToolTip("Drag to move around the timeline" if self.tool == "hand" else
                                "Click to zoom in · Alt-click or right-click to zoom out")
            elif self.tool == "blade" and pos.x() > self.HEADER and pos.y() > self.RULER_H:
                self.setCursor(Qt.SplitHCursor if over_clip else Qt.ArrowCursor)
                self.setToolTip("Click a clip to cut it here" if over_clip else "")
            else:
                self.setToolTip("Drag its ends to change the length · drop another transition on it to swap · "
                                "Delete or right-click to remove" if hov is not None else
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
            self.multi = [ref for ref, rect, _c in self.items() if rect.intersects(d["rect"]) and not self.is_locked(ref)]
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
            tgt = d["target"]
            if tgt is not None and tgt["kind"] == "main" and d["ref"][0] == -1:
                # the clip really moves: the others slide aside as you drag, so what you see is what you get
                i = d["ref"][1]
                others = [k for k in range(len(self.project.clips)) if k != i]
                dst = sum(1 for k in others if self.rect_of((-1, k)).center().x() < pos.x())
                if dst != i:
                    if not d.get("live"):
                        self.aboutToEdit.emit()
                        d["live"], d["orig"] = True, i
                    clip = self.project.clips.pop(i)
                    self.project.clips.insert(dst, clip)
                    d["ref"] = (-1, dst)
                    self._sel = d["ref"]
                    self.multi = [d["ref"]]
                tgt["index"] = d["ref"][1]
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
            if not self._edit_timer.isActive():
                self._edit_timer.start()
            self.update()

    def mouseReleaseEvent(self, e):
        d = self._drag
        self._drag = None
        self._set_top_slot(False)
        self._snap_x = None
        self.setCursor(Qt.ArrowCursor)
        if d and d["mode"] == "mvol":
            self.edited.emit()
            return
        if d and d["mode"] == "trim" and self._edit_timer.isActive():
            self._edit_timer.stop()
            self.edited.emit()
        if d and d["mode"] == "move" and d.get("dup") and d.get("target") is not None:
            self._dup_release(d)
            self.update()
            return
        if d and d["mode"] == "move" and d.get("live"):
            tgt = d.get("target")
            if tgt is not None and tgt["kind"] == "main":
                # it has been moving for real all along: nothing left to do but tell the app
                self.selectionChanged.emit()
                self.edited.emit()
                self.update()
                return
            # dropped somewhere else (or nowhere): put it back where it started, then move it from there
            clip = self.project.clips.pop(d["ref"][1])
            self.project.clips.insert(d["orig"], clip)
            d["ref"] = (-1, d["orig"])
            self.sel = d["ref"]
            if tgt is not None:
                self.move_clip_to(d["ref"], tgt, snapshot=False)
            else:
                self.selectionChanged.emit()
            self.update()
            return
        if d and d["mode"] == "maybe_move":
            self.seekRequested.emit(d["click_t"])
        if d and d["mode"] == "maybe_box":
            self.seekRequested.emit(self.t_of(d["p0"].x()))
        if d and d["mode"] == "group" and abs(d.get("dt", 0.0)) > 1e-6:
            self.move_group(d["refs"], d["dt"])
        if d and d["mode"] == "move" and d.get("target"):
            self.move_clip_to(d["ref"], d["target"])
        self.update()

    def _dup_release(self, d):
        """Alt+drag: the clip goes where it was dropped and a copy stays where it was."""
        proj = self.project
        tr = d["ref"][0]
        src_i = d.get("orig", d["ref"][1])
        moved = self.clip_of(d["ref"])
        if moved is None:
            return
        copy_ = moved.copy()
        copy_.group = ""
        if tr == -1:
            if d.get("live"):
                # it slid along the main track live: the copy fills the place it left
                cur = d["ref"][1]
                others = [c for c in proj.clips if c is not moved]
                start0 = None
            else:
                self.aboutToEdit.emit()
                start0 = proj.starts()[src_i]
        else:
            if not d.get("live"):
                self.aboutToEdit.emit()
        tgt = d["target"]
        if tr == -1 and d.get("live"):
            if tgt["kind"] == "main":
                others.insert(src_i, copy_)
                others.insert(cur + 1 if src_i <= cur else cur, moved)
                proj.clips[:] = others
            else:
                proj.clips.pop(cur)
                proj.clips.insert(src_i, moved)
                d["ref"] = (-1, src_i)
                start0 = proj.starts()[src_i]
                self.move_clip_to(d["ref"], tgt, snapshot=False)
                self._put_main_copy(copy_, src_i, start0)
        elif tr == -1:
            self.move_clip_to(d["ref"], tgt, snapshot=False)
            self._put_main_copy(copy_, src_i, start0)
        else:
            self.move_clip_to(d["ref"], tgt, snapshot=False)
            lst = proj.tracks[tr].clips
            lst.append(copy_)
            lst.sort(key=lambda c: c.start)
        self.sel = self._ref_of(moved)
        self.multi = [self.sel] if self.sel else []
        self.selectionChanged.emit()
        self.edited.emit()

    def _put_main_copy(self, copy_, i, start0):
        proj = self.project
        if self.magnet:
            proj.clips.insert(min(i, len(proj.clips)), copy_)
        else:
            proj.clips.append(copy_)
            place_main_clip(proj, copy_, start0)

    def _ref_of(self, clip):
        for k, c in enumerate(self.project.clips):
            if c is clip:
                return (-1, k)
        for ti, t in enumerate(self.project.tracks):
            for k, c in enumerate(t.clips):
                if c is clip:
                    return (ti, k)
        return None

    def move_clip_to(self, ref, target, snapshot=True):
        """Move a clip to: {"kind": "main", "index"} | {"kind": "track", "ti", "time"} | {"kind": "new", "time"}."""
        src_tr, src_i = ref
        proj = self.project
        if not snapshot:          # the undo point was taken already
            self._skip_snapshot = True
            try:
                return self.move_clip_to(ref, target)
            finally:
                self._skip_snapshot = False
        if target["kind"] == "main_free":
            self._before_move()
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
            self._before_move()
            clip = proj.clips.pop(src_i)
            proj.clips.insert(dst, clip)
            self.sel = (-1, dst)
        else:
            self._before_move()
            clip = proj.clips[src_i] if src_tr == -1 else proj.tracks[src_tr].clips[src_i]
            if target["kind"] == "new":
                kind = "audio" if clip.kind == "audio" else "video"
                proj.tracks.append(E.new_track(proj, kind, "text" if clip.kind == "text" else ""))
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

    def _before_move(self):
        if not getattr(self, "_skip_snapshot", False):
            self.aboutToEdit.emit()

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
        self._drop_top = False
        if self.above_top(pos.y()) and kinds != {"audio"}:
            self._drop_top = True            # a new video track on top
            self._set_top_slot(True)
            return (-3, t)
        self._set_top_slot(False)
        row = self.row_at(pos.y())
        if row is None:
            rows = self.rows()
            if pos.y() >= rows[-1]["y"] + rows[-1]["h"] - 2:
                return (-3, t)
            return None
        if row["kind"] == "main":
            if kinds == {"audio"}:
                return None if self.project.music_locked else (-2, 0.0)
            return None if self.project.main_locked else (-1, float(self.insert_index_at(pos.x())))
        if row["kind"] == "music":
            return None if self.project.music_locked else (-2, 0.0)
        tr = self.project.tracks[row["ti"]]
        if tr.locked:
            return None
        if tr.role in ("text", "caption") and kinds != {"audio"}:
            return (-3, t)        # text tracks only hold text: the media gets a video track of its own
        if tr.kind == "audio" and "audio" not in kinds and "video" not in kinds:
            return None
        if tr.kind == "video" and kinds == {"audio"}:
            return None
        return (row["ti"], t)

    def _sticker_target(self, pos):
        """(track, time) for a sticker dropped at pos: a free sticker / overlay track row, else -3 (its own track)."""
        t = self.t_of(max(pos.x(), self.HEADER))
        self._drop_top = False
        self._set_top_slot(False)
        row = self.row_at(pos.y())
        if row is not None and row["kind"] == "track":
            tr = self.project.tracks[row["ti"]]
            if tr.kind == "video" and not tr.locked and tr.role in ("", "sticker"):
                return (row["ti"], t)
        return (-3, t)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(STICKER_MIME):
            e.setDropAction(Qt.CopyAction); e.accept()
            return
        if e.mimeData().hasUrls() or e.mimeData().hasFormat(TRANSITION_MIME):
            e.setDropAction(Qt.CopyAction); e.accept()
            if e.mimeData().hasFormat(TRANSITION_MIME):
                self._tr_drag = True
                self.update()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(STICKER_MIME):
            self._drop = self._sticker_target(e.position())
            self.update()
            e.setDropAction(Qt.CopyAction); e.accept()
            return
        if e.mimeData().hasFormat(TRANSITION_MIME):
            self._drop_cut = self.cut_at(e.position().x(), e.position().y())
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
        self._set_top_slot(False)
        self._drop_cut = None
        self._tr_drag = False
        self.update()

    def dropEvent(self, e):
        if e.mimeData().hasFormat(STICKER_MIME):
            ti, t = self._sticker_target(e.position())
            self._drop = None
            e.setDropAction(Qt.CopyAction); e.accept()
            self.stickerDropped.emit(bytes(e.mimeData().data(STICKER_MIME)).decode(), ti, float(t))
            self.update()
            return
        if e.mimeData().hasFormat(TRANSITION_MIME):
            cut = self.cut_at(e.position().x(), e.position().y())
            self._drop_cut = None
            self._tr_drag = False
            if cut is not None:
                kind = bytes(e.mimeData().data(TRANSITION_MIME)).decode()
                self.emit_transition(cut, kind)
            e.acceptProposedAction()
            self.update()
            return
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        target = self._file_target(e.position(), paths)
        self._drop = None
        self._set_top_slot(False)
        if target is not None:
            e.setDropAction(Qt.CopyAction); e.accept()
            self.filesDropped.emit(paths, target[0], float(target[1]))
        self.update()


# =========================================================================== preview
# original file -> its ready proxy (a light 540p copy the preview plays instead of heavy 4K / HEVC)
