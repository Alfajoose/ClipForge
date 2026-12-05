"""The preview: one Deck per layer (its own media player) drawn into a QGraphicsView."""
from __future__ import annotations

from ui_base import *  # noqa: F401,F403
import ui_base as B



class _TransitionFx(QGraphicsEffect):
    """Pixelize, dissolve-mask or tint one preview layer while a transition plays (no-op otherwise)."""

    BLEND = {"screen": QPainter.CompositionMode_Screen, "add": QPainter.CompositionMode_Plus,
             "lighten": QPainter.CompositionMode_Lighten, "multiply": QPainter.CompositionMode_Multiply,
             "darken": QPainter.CompositionMode_Darken, "overlay": QPainter.CompositionMode_Overlay,
             "difference": QPainter.CompositionMode_Difference}

    def __init__(self):
        super().__init__()
        self.mode, self.k, self.mask, self.tint = "", 1, None, None
        self.blend = None

    def _sync(self, changed):
        on = (bool(self.mode) and not (self.mode == "pixel" and self.k <= 1)
              and not (self.mode == "tint" and not self.tint)) or self.blend is not None
        if self.isEnabled() != on:
            self.setEnabled(on)        # off = the layer draws directly, no extra cost
        elif changed and on:
            self.update()

    def set(self, mode="", k=1, mask=None, tint=None):
        changed = (mode, k, tint) != (self.mode, self.k, self.tint) or mask is not self.mask
        self.mode, self.k, self.mask, self.tint = mode, k, mask, tint
        self._sync(changed)

    def set_blend(self, name):
        """Blend the layer with what is under it (screen, multiply, …), like the export."""
        b = self.BLEND.get(name or "")
        if b != self.blend:
            self.blend = b
            self._sync(True)

    def draw(self, p):
        plain = not self.mode or (self.mode == "pixel" and self.k <= 1) or (self.mode == "tint" and not self.tint)
        if plain and self.blend is None:
            self.drawSource(p)
            return
        if plain:
            p.save(); p.setCompositionMode(self.blend); self.drawSource(p); p.restore()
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
        elif self.mode == "tint":         # wash the layer (only where it has pixels) toward a colour
            pm = QPixmap(pm)
            q = QPainter(pm)
            q.setCompositionMode(QPainter.CompositionMode_SourceAtop)
            q.fillRect(pm.rect(), QColor(*self.tint))
            q.end()
        p.save(); p.setWorldTransform(QTransform())
        if self.blend is not None:
            p.setCompositionMode(self.blend)
        p.drawPixmap(off, pm); p.restore()


_DISSOLVE_NOISE = None


def pack_shape_path(kind, p, W, H):
    """Where a content-pack transition shows the new clip at progress p, as a path over a W×H frame."""
    from PySide6.QtGui import QBitmap, QImage, QRegion, QTransform
    import numpy as np
    w = 240
    h = max(9, int(round(w * H / max(1, W))))
    on = E.PACK_TRANSITIONS[kind].amount(p, w, h) >= 0.5
    a = np.where(on, 0, 255).astype(np.uint8)           # QBitmap: black (0) = set
    img = QImage(np.ascontiguousarray(a).data, w, h, w, QImage.Format_Grayscale8).copy()
    path = QPainterPath()
    path.addRegion(QRegion(QBitmap.fromImage(img.convertToFormat(QImage.Format_Mono))))
    return QTransform.fromScale(W / w, H / h).map(path)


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
        self.tpill = QGraphicsPathItem(self.tgroup); self.tpill.setPen(Qt.NoPen)     # word captions: box
        self.tfill = QGraphicsPathItem(self.tgroup); self.tfill.setPen(Qt.NoPen)
        self.thl = QGraphicsPathItem(self.tgroup); self.thl.setPen(Qt.NoPen)         # ... highlighted words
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
            self._anim_size = (pm.width(), pm.height())
            self._anim_shown = -1
            if E.is_animated(ip):
                self._load_gif(ip)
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

    text_lut = None     # adjustment layers above a title: its colours go through their lookup table

    def _graded(self, col: QColor) -> QColor:
        lut = self.text_lut
        if lut is None or lut is True:
            return col
        r, g_, b = col.red(), col.green(), col.blue()
        o = lut[((b >> 2) << 12) | ((g_ >> 2) << 6) | (r >> 2)]
        return QColor(int(o[0]), int(o[1]), int(o[2]), col.alpha())

    def text_frame(self, c: E.Clip, local: float):
        """Draw a text clip at `local` seconds into it, with the export's own animation expressions."""
        from PySide6.QtGui import QFontMetricsF
        W, H = self.preview.W, self.preview.H
        dur = max(0.01, c.duration)
        G = E.text_group_exprs(c, dur)
        ev = lambda e: E.expr_fn(e)(local)
        alpha = ev(G["alpha"])
        dx, dy, gsc = W * ev(G["dx"]), H * ev(G["dy"]), ev(G["sc"])
        size = float(c.text_size) * E.kf_value(c, "scale", local, 1.0) * gsc
        text = c.text if c.text.strip() else " "
        if c.text_anim == "type":
            A2 = min(1.2, dur / 2)
            n = len(text)
            text = text[:max(1, min(n, int(max(0.0, local) / A2 * n) + 1))] if A2 > 0 else text
            alpha = 1.0
        cx, cy = W * E.kf_value(c, "x", local, c.pip_x) + dx, H * E.kf_value(c, "y", local, c.pip_y) + dy
        g = self._graded
        path, hl, pill, deco = QPainterPath(), QPainterPath(), QPainterPath(), QPainterPath()
        if E.is_word_caption(c):
            ff = E.find_font_file(c.font, c.bold)
            lay = E.word_layout(c, E.font_metrics(ff) if ff else None)
            S = E.kf_value(c, "scale", local, 1.0) * gsc
            base = float(c.text_size)
            for d in lay:
                st = E.word_state_exprs(c, d)
                if ev(st["alpha"]) < 0.5:
                    continue
                wsz = max(2.0, base * d["k"] * S * ev(st["sc"]))
                font = QFont(c.font); font.setBold(c.bold); font.setPixelSize(max(2, int(round(wsz))))
                fm = QFontMetricsF(font)
                wx = cx + d["cx"] * S - fm.horizontalAdvance(d["w"]) / 2
                by = cy + (d["by"] + ev(st["lift"]) * base) * S
                wp = QPainterPath(); wp.addText(wx, by, font, d["w"])
                on = ev(st["hl"]) > 0.5
                if on and c.cap_fx == "pill":
                    bw = max(4, int(base * 0.16))
                    pill.addRect(wp.boundingRect().adjusted(-bw, -bw, bw, bw))
                    (hl if d["emph"] else path).addPath(wp)
                    continue
                deco.addPath(wp)
                (hl if (on or d["emph"]) else path).addPath(wp)
            maxw = total = 0.0
            box = deco.boundingRect().united(pill.boundingRect())
        else:
            font = QFont(c.font); font.setBold(c.bold); font.setPixelSize(max(4, int(size)))
            fm = QFontMetricsF(font)
            lines = text.split("\n")
            lh = fm.height()
            maxw = max(fm.horizontalAdvance(ln) for ln in lines)
            total = lh * len(lines)
            for i, ln in enumerate(lines):
                path.addText(cx - maxw / 2, cy - total / 2 + i * lh + fm.ascent(), font, ln)
            deco = path
            box = QRectF(cx - maxw / 2, cy - total / 2, maxw, total)
        word_hl = c.hl_color if E.is_word_caption(c) else c.text_color
        self.tfill.setPath(path); self.tfill.setBrush(g(QColor(c.text_color)))
        self.thl.setPath(hl); self.thl.setBrush(g(QColor(word_hl)))
        self.tpill.setPath(pill); self.tpill.setBrush(g(QColor(c.hl_color)))
        self.toutline.setPath(deco)
        self.toutline.setPen(QPen(g(QColor(0, 0, 0, 217)), max(0, c.outline) * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        self.tshadow.setBrush(g(QColor(0, 0, 0, 140)))
        self.tbox.setBrush(g(QColor(0, 0, 0, 128)))
        self.toutline.setVisible(c.outline > 0)
        self.tshadow.setPath(deco.translated(4, 4)); self.tshadow.setVisible(c.shadow)
        self.tbox.setRect(box.adjusted(-18, -18, 18, 18))
        self.tbox.setVisible(c.text_box)
        px, py = W * E.kf_value(c, "x", local, c.pip_x), H * E.kf_value(c, "y", local, c.pip_y)
        self.tgroup.setTransform(QTransform().translate(px, py)
                                 .rotate(E.kf_value(c, "angle", local, c.angle) if E.has_angle(c) else 0.0)
                                 .translate(-px, -py) if E.has_angle(c) else QTransform())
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

    # ---- animated pictures (GIF): the frame for the clip's time is swapped in as it plays
    def _load_gif(self, path):
        if getattr(self, "_anim_path", None) == path:
            return
        from PySide6.QtGui import QImageReader
        self._anim_path, self._anim_frames = path, []
        r = QImageReader(path)
        delays = E.gif_delays(path)
        total = 0
        while len(self._anim_frames) < len(delays):
            img = r.read()
            if img.isNull():
                break
            total += img.width() * img.height() * 4
            if total > 400 * 1024 * 1024:      # a huge GIF: show what fits
                break
            self._anim_frames.append(img)
        ends, t = [], 0.0
        for d in delays[:len(self._anim_frames)]:
            t += d
            ends.append(t)
        self._anim_ends = ends

    def animate(self, clip: E.Clip, local: float):
        """Show the right frame of an animated GIF (same timing as the export: it loops)."""
        if clip.kind != "image" or not getattr(self, "_anim_frames", None) or self._anim_path != E.media_path(clip):
            return
        import bisect
        ends = self._anim_ends
        t = E.gif_time(clip.path, clip.src_at(local))
        i = min(len(ends) - 1, bisect.bisect_right(ends, t))
        if i == self._anim_shown:
            return
        self._anim_shown = i
        w, h = self._anim_size
        if w > 0 and h > 0:
            self.image.setPixmap(QPixmap.fromImage(self._anim_frames[i]).scaled(
                w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))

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
            vg = E.color_values(c)["vignette"] if c.kind in ("video", "image") else 0.0
            if vg > 0.5:                     # vignette: same falloff as the export's
                mk = (w, h, round(vg, 1))
                if getattr(self, "_vig_key", None) != mk:
                    self._vig_key, self._vig = mk, E.vignette_mask(w, h, vg)[..., None]
                out = out.copy() if not out.flags.writeable else out
                out[..., :3] = (out[..., :3] * self._vig).astype(np.uint8)
            if c.kind == "video" and not E.has_cutout(c) and E.video_alpha(c.path):
                m = self._live_matte(c, frame, w, h, alpha=True)     # a transparent video's own see-through parts
                if m is not None:
                    out = np.ascontiguousarray(cutout_rgba(out, m, "" if self.overlay else "#000000", None))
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

    def _live_matte(self, c, frame, w, h, alpha=False):
        """The background-removal matte for this video frame, scaled to (w, h).
        alpha: the see-through parts of a transparent video instead."""
        import numpy as np
        from PySide6.QtGui import QImage
        mk = ("alpha", c.path) if alpha else c.matte
        if getattr(self, "_matte_key", None) != mk or (alpha and self._matte_pv is None):
            self._matte_key = mk
            self._matte_pv = X.alpha_preview(c.path) if alpha else X.preview_matte(c.matte)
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
        """Zoom & pan (and free angle) of a main-track clip, same maths as the export."""
        self.animate(clip, local)
        frame, zoom = self._motion_tf(clip, local)
        # same order as the export: reframe, turn, then zoom & pan (so zooming in hides the corners)
        self.motion.setTransform(frame * self._turn(clip, local) * zoom)

    def _turn(self, clip: E.Clip, local: float) -> QTransform:
        """The main-track picture turned about the middle of the frame (export: rotate before zoompan)."""
        if self.overlay or clip.kind not in ("video", "image") or not E.has_angle(clip):
            return QTransform()
        W, H = self.preview.W, self.preview.H
        a = E.kf_value(clip, "angle", local, clip.angle)
        return QTransform().translate(W / 2, H / 2).rotate(a).translate(-W / 2, -H / 2)

    def _motion_tf(self, clip: E.Clip, local: float):
        """(reframe, zoom & pan) transforms of a main-track clip."""
        W, H = self.preview.W, self.preview.H
        if self.overlay or clip.kind not in ("video", "image"):
            return QTransform(), QTransform()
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
            return tr, QTransform()
        px = min(1.0, max(0.0, E.kf_value(clip, "x", local, clip.pan_x)))
        py = min(1.0, max(0.0, E.kf_value(clip, "y", local, clip.pan_y)))
        ox, oy = (W - W / z) * px, (H - H / z) * py
        return tr, QTransform().scale(z, z).translate(-ox, -oy)

    def update_blur(self, clip: E.Clip, src_t: float, enabled: bool):
        """Fill the letterbox bars with a blurred, zoomed copy of the picture."""
        if not enabled or self.overlay or clip.kind not in ("video", "image"):
            self.blur_bg.setVisible(False)
            return
        W, H = self.preview.W, self.preview.H
        if clip.kind == "image":
            key, pm = (clip.path, -1), self._src_pm
        else:
            frames = B.STRIPS.frames.get(clip.path) or []
            if frames:
                j = min(range(len(frames)), key=lambda k: abs(frames[k][0] - src_t))
                key, pm = (clip.path, j), frames[j][1]
            else:
                key, pm = (clip.path, -2), B.THUMBS.pix.get(clip.path)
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
        self.fx.set_blend(getattr(clip, "blend", "normal"))
        self.animate(clip, local)
        if clip.kind == "text":           # text positions itself (opacity keyframes in text_frame)
            self.container.setOpacity(1.0 if E.has_kf(clip, "opacity") else max(0.0, min(1.0, clip.opacity)))
            return
        c = self.container
        c.setScale(max(0.02, E.kf_value(clip, "scale", local, clip.pip_scale)))
        c.setPos((E.kf_value(clip, "x", local, clip.pip_x) - 0.5) * W,
                 (E.kf_value(clip, "y", local, clip.pip_y) - 0.5) * H)
        c.setOpacity(max(0.0, min(1.0, E.kf_value(clip, "opacity", local, clip.opacity))))
        c.setRotation(E.kf_value(clip, "angle", local, clip.angle) if E.has_angle(clip) else 0.0)

    def reset_effect(self):
        W, H = self.preview.W, self.preview.H
        c = self.container
        path = QPainterPath(); path.addRect(0, 0, W, H)
        c.setPath(path)
        c.setPos(0, 0)
        c.setOpacity(1.0)
        c.setTransformOriginPoint(W / 2, H / 2)
        c.setScale(1.0)
        c.setRotation(0.0)
        c.setVisible(True)
        self.fx.set_blend(None)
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
        # "media offline": shown over the picture when a clip's file can't be found
        self.offline_bg = QGraphicsRectItem(); self.offline_bg.setPen(Qt.NoPen)
        self.offline_bg.setBrush(QColor(120, 16, 16, 220)); self.offline_bg.setZValue(900)
        self.offline_bg.setVisible(False); self.scene_.addItem(self.offline_bg)
        # before / after: the untouched source frame, on the left half (split) or over the whole picture
        self.orig_item = QGraphicsPixmapItem(); self.orig_item.setZValue(800); self.orig_item.setVisible(False)
        self.scene_.addItem(self.orig_item)
        pen_d = QPen(QColor("#ffffff"), 2); pen_d.setCosmetic(True)
        self.orig_line = QGraphicsRectItem(); self.orig_line.setPen(Qt.NoPen)
        self.orig_line.setBrush(QColor("#ffffff")); self.orig_line.setZValue(801); self.orig_line.setVisible(False)
        self.scene_.addItem(self.orig_line)
        self.orig_tags = []
        for _ in range(2):
            t_ = QGraphicsTextItem(""); t_.setDefaultTextColor(QColor("#ffffff")); t_.setZValue(802)
            t_.setVisible(False); self.scene_.addItem(t_); self.orig_tags.append(t_)
        self.offline = QGraphicsTextItem(""); self.offline.setDefaultTextColor(QColor("#ffffff"))
        self.offline.setZValue(901); self.offline.setVisible(False); self.scene_.addItem(self.offline)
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
        # motion path of the selected overlay: its route, a bead every 0.1 s (close beads = slow), ◆ per keyframe
        ppen = QPen(QColor(255, 255, 255, 200), 2, Qt.DashLine); ppen.setCosmetic(True)
        upen = QPen(QColor(0, 0, 0, 120), 4); upen.setCosmetic(True)
        self.path_under = QGraphicsPathItem(); self.path_under.setPen(upen); self.path_under.setZValue(997)
        self.path_under.setVisible(False); self.scene_.addItem(self.path_under)
        self.path_item = QGraphicsPathItem(); self.path_item.setPen(ppen); self.path_item.setZValue(998)
        self.path_item.setVisible(False); self.scene_.addItem(self.path_item)
        bpen = QPen(QColor(255, 255, 255, 150), 3, Qt.SolidLine, Qt.RoundCap); bpen.setCosmetic(True)
        self.bead_item = QGraphicsPathItem(); self.bead_item.setPen(bpen); self.bead_item.setZValue(998)
        self.bead_item.setVisible(False); self.scene_.addItem(self.bead_item)
        self.path_keys = []                      # [(clip time, scene point)]
        self.path_dots = []
        self.setMouseTracking(True)
        self.setAcceptDrops(True)               # stickers dragged from the Stickers panel land where dropped;
        self.viewport().setAcceptDrops(True)    # files are ignored here and go on to the window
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

    def show_path(self, clip):
        """Draw the motion path of an overlay whose position is keyframed (None hides it)."""
        times = sorted({round(k[0], 4) for p in ("x", "y") for k in ((clip.keyframes or {}).get(p) or [])}) \
            if clip is not None else []
        on = len(times) >= 2
        self.path_item.setVisible(on); self.bead_item.setVisible(on); self.path_under.setVisible(on)
        for d in self.path_dots:
            d.setVisible(False)
        self.path_keys = []
        if not on:
            return
        W, H = self.W, self.H
        pos = lambda t: QPointF(E.kf_value(clip, "x", t, clip.pip_x) * W, E.kf_value(clip, "y", t, clip.pip_y) * H)
        t0, t1 = times[0], times[-1]
        n = max(24, int((t1 - t0) * 60))
        path = QPainterPath(pos(t0))
        for i in range(1, n + 1):
            path.lineTo(pos(t0 + (t1 - t0) * i / n))
        self.path_item.setPath(path); self.path_under.setPath(path)
        beads = QPainterPath()
        t = t0
        while t <= t1 + 1e-6:
            p = pos(t); beads.moveTo(p); beads.lineTo(p)
            t += 0.1
        self.bead_item.setPath(beads)
        r = 6 * self.px()
        pen = QPen(QColor(20, 18, 16), 1.5); pen.setCosmetic(True)
        while len(self.path_dots) < len(times):
            d = QGraphicsPathItem(); d.setPen(pen); d.setBrush(QColor(ACCENT_HOT)); d.setZValue(1002)
            self.scene_.addItem(d); self.path_dots.append(d)
        for t, d in zip(times, self.path_dots):
            p = pos(t)
            dia = QPainterPath()
            dia.moveTo(p.x(), p.y() - r); dia.lineTo(p.x() + r, p.y()); dia.lineTo(p.x(), p.y() + r)
            dia.lineTo(p.x() - r, p.y()); dia.closeSubpath()
            d.setPath(dia); d.setVisible(True)
            self.path_keys.append((t, p))

    def path_key_at(self, pt):
        tol = 10 * self.px()
        for t, p in self.path_keys:
            if abs(p.x() - pt.x()) <= tol and abs(p.y() - pt.y()) <= tol:
                return t
        return None

    def show_guides(self, vx: bool, hy: bool):
        W, H = self.W, self.H
        self.guides[0].setRect(W / 2, 0, 0, H); self.guides[0].setVisible(vx)
        self.guides[1].setRect(0, H / 2, W, 0); self.guides[1].setVisible(hy)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(STICKER_MIME) and self.host is not None:
            e.setDropAction(Qt.CopyAction); e.accept()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(STICKER_MIME) and self.host is not None:
            e.setDropAction(Qt.CopyAction); e.accept()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        e.accept()

    def dropEvent(self, e):
        if not (e.mimeData().hasFormat(STICKER_MIME) and self.host is not None):
            e.ignore(); return
        e.setDropAction(Qt.CopyAction); e.accept()
        pt = self.mapToScene(e.position().toPoint())
        name = bytes(e.mimeData().data(STICKER_MIME)).decode()
        x = min(1.0, max(0.0, pt.x() / max(1, self.W)))
        y = min(1.0, max(0.0, pt.y() / max(1, self.H)))
        QTimer.singleShot(0, lambda: self.host.add_sticker(name, x=x, y=y))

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
        self._offline_names = None
        for d in self.decks + list(self.extra.values()) + self.spare:
            d.clip_sig = None          # force re-layout at the new size
        self.refit()

    def show_original(self, pm, split: float = 0.5):
        """pm: the source frame without any edits (None hides it). split < 1: only its left part shows, so the
        picture is half original, half edited, with a line between them."""
        on = pm is not None and not pm.isNull()
        for it in [self.orig_item, self.orig_line] + self.orig_tags:
            it.setVisible(on)
        if not on:
            return
        W, H = self.W, self.H
        canvas = QPixmap(W, H); canvas.fill(QColor("black"))
        p = QPainter(canvas)
        fit = pm.scaled(W, H, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        p.drawPixmap((W - fit.width()) // 2, (H - fit.height()) // 2, fit)
        p.end()
        cut = int(W * split) if split < 1 else W
        self.orig_item.setPixmap(canvas.copy(0, 0, cut, H))
        self.orig_item.setPos(0, 0)
        lw = max(2, W // 400)
        self.orig_line.setRect(cut - lw / 2, 0, lw, H)
        self.orig_line.setVisible(split < 1)
        f = QFont("Segoe UI"); f.setPixelSize(max(12, int(H * 0.032))); f.setBold(True)
        for t_, txt, x in ((self.orig_tags[0], "ORIGINAL", 0.02), (self.orig_tags[1], "EDITED", None)):
            t_.setFont(f)
            t_.setHtml(f"<span style='background-color:rgba(0,0,0,150)'>&nbsp;{txt}&nbsp;</span>")
            br = t_.boundingRect()
            t_.setPos(W * 0.02 if x is not None else W * 0.98 - br.width(), H * 0.02)
        self.orig_tags[1].setVisible(split < 1)

    def show_offline(self, names: list):
        """Say which files are missing over the picture ([] hides it)."""
        key = tuple(names)
        if key == getattr(self, "_offline_names", None):
            return
        self._offline_names = key
        on = bool(names)
        self.offline.setVisible(on); self.offline_bg.setVisible(on)
        if not on:
            return
        f = QFont("Segoe UI"); f.setPixelSize(max(12, int(self.H * 0.035))); self.offline.setFont(f)
        shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        self.offline.setTextWidth(self.W * 0.8)
        self.offline.setHtml(f"<div align='center'><b>⚠ Media offline</b><br>{shown}<br>"
                             "<span style='font-size:small'>Right-click the clip → Relink media… to find the file"
                             "</span></div>")
        br = self.offline.boundingRect()
        self.offline.setPos((self.W - br.width()) / 2, (self.H - br.height()) / 2)
        self.offline_bg.setRect(0, (self.H - br.height()) / 2 - self.H * 0.03, self.W, br.height() + self.H * 0.06)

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
        if kind in E.PACK_TRANSITIONS:          # a content-pack shape: soft mask, same maths as the export
            mh = max(9, int(round(320 * H / max(1, W))))
            in_deck.fx.set("mask", mask=B.pack_mask(kind, p, 320, mh))
        elif kind in ("wipeleft", "wiperight", "wipeup", "wipedown"):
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

    def apply_layer_transition(self, kind: str, p: float, out_deck: Deck, in_deck: Deck):
        """Transition between two clips on an overlay track, mirroring the export: each clip is a
        transparent full-frame layer, so wipes and shapes are measured on the whole frame, not the clip.
        Call after both decks were positioned (apply_pip); this only adds to that."""
        W, H = self.W, self.H
        p = max(0.0, min(1.0, p))
        oc, ic = out_deck.container, in_deck.container
        ic.setZValue(max(ic.zValue(), oc.zValue() + 0.0001))

        def clip_to(deck, shape, keep_inside):
            ct = deck.container
            local = QPainterPath(); local.addRect(0, 0, W, H)
            m = ct.mapFromScene(shape)
            ct.setPath(local.intersected(m) if keep_inside else local.subtracted(m))

        R = (W ** 2 + H ** 2) ** 0.5 / 2
        ctr = QPointF(W / 2, H / 2)
        shape = None
        if kind in E.PACK_TRANSITIONS:          # the pack shape over the whole frame, as a region
            shape = pack_shape_path(kind, p, W, H)
        elif kind in ("wipeleft", "wiperight", "wipeup", "wipedown"):
            r = {"wipeleft": QRectF(W * (1 - p), 0, W * p, H), "wiperight": QRectF(0, 0, W * p, H),
                 "wipeup": QRectF(0, H * (1 - p), W, H * p), "wipedown": QRectF(0, 0, W, H * p)}[kind]
            shape = QPainterPath(); shape.addRect(r)
        elif kind == "circleopen":
            shape = QPainterPath(); shape.addEllipse(ctr, R * p, R * p)
        elif kind == "circleclose":
            full = QPainterPath(); full.addRect(-W, -H, 3 * W, 3 * H)
            hole = QPainterPath(); hole.addEllipse(ctr, R * (1 - p), R * (1 - p))
            shape = full.subtracted(hole)
        elif kind == "radial":
            RR = W + H
            shape = QPainterPath(); shape.moveTo(ctr)
            shape.arcTo(QRectF(ctr.x() - RR, ctr.y() - RR, 2 * RR, 2 * RR), 90, -360 * p)
            shape.closeSubpath()
        if shape is not None:               # the new clip shows inside the shape, the old one outside
            clip_to(in_deck, shape, True)
            clip_to(out_deck, shape, False)
            return
        fade_out = min(1.0, 2 * (1 - p))    # the old clip lets go during the second half
        if kind in ("slideleft", "slideright", "slideup", "slidedown"):
            dx, dy = {"slideleft": (-W, 0), "slideright": (W, 0), "slideup": (0, -H), "slidedown": (0, H)}[kind]
            oc.setPos(oc.pos() + QPointF(dx * p, dy * p))
            ic.setPos(ic.pos() + QPointF(-dx * (1 - p), -dy * (1 - p)))
        elif kind in ("fadeblack", "fadewhite"):
            col = (0, 0, 0) if kind == "fadeblack" else (255, 255, 255)
            a = int(255 * (p * 2 if p < 0.5 else (1 - p) * 2))
            if p < 0.5:
                out_deck.fx.set("tint", tint=col + (a,)); in_deck.container.setVisible(False)
            else:
                in_deck.fx.set("tint", tint=col + (a,)); out_deck.container.setVisible(False)
        elif kind == "zoomin":
            oc.setScale(oc.scale() * (1 + p))
            ic.setOpacity(ic.opacity() * p); oc.setOpacity(oc.opacity() * fade_out)
        elif kind == "pixelize":
            k = 1 + int(round(48 * (1 - abs(2 * p - 1))))
            out_deck.fx.set("pixel", k); in_deck.fx.set("pixel", k)
            ic.setOpacity(ic.opacity() * min(1.0, max(0.0, (p - 0.35) / 0.3)))
            oc.setOpacity(oc.opacity() * fade_out)
        elif kind == "dissolve":
            in_deck.fx.set("mask", mask=dissolve_mask(p))
            oc.setOpacity(oc.opacity() * fade_out)
        else:  # fade
            ic.setOpacity(ic.opacity() * p)
            oc.setOpacity(oc.opacity() * fade_out)
