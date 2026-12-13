"""Dialogs and tool windows: colour scopes, captions, edit by text, silences, export, crop,
text to speech, voice-over recording, welcome."""
from __future__ import annotations

from ui_base import *  # noqa: F401,F403
import ui_base as B
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView, QGroupBox, QGridLayout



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
        p.fillRect(self.rect(), QColor(13, 11, 10))
        W, H = self.width(), self.height()
        m = 34
        r = QRectF(m, 10, W - m - 10, H - 30)
        p.setFont(QFont(B.UI_FONT, 8))
        if self.mode == "Vectorscope":
            side = min(r.width(), r.height())
            r = QRectF(r.center().x() - side / 2, r.center().y() - side / 2, side, side)
            if self.img is not None:
                p.drawImage(r, self.img)
            p.setPen(QPen(QColor(96, 90, 81), 1))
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
                p.setPen(QPen(QColor(210, 207, 200), 1)); p.setBrush(Qt.NoBrush)
                p.drawRect(QRectF(x - 5, y - 5, 10, 10))
                p.drawText(QPointF(x + 7, y + 4), name)
            p.setPen(QColor(160, 157, 150))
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
            p.setPen(QColor(160, 157, 150))
            p.drawText(QPointF(r.left(), H - 6), "dark")
            p.drawText(QRectF(r.left(), H - 18, r.width(), 16), Qt.AlignRight, "bright")
            return
        if self.img is not None:
            p.drawImage(r, self.img)
        # 0..100 % scale (studio range)
        for pct in (0, 25, 50, 75, 100):
            y = r.bottom() - pct / 100 * r.height()
            p.setPen(QPen(QColor(86, 81, 73, 160), 1, Qt.DashLine if pct not in (0, 100) else Qt.SolidLine))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor(160, 157, 150))
            p.drawText(QRectF(0, y - 8, m - 4, 16), Qt.AlignRight | Qt.AlignVCenter, f"{pct}")
        if self.mode == "RGB parade":
            p.setPen(QPen(QColor(65, 61, 55), 1))
            for k in (1, 2):
                x = r.left() + r.width() * k / 3
                p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        p.setPen(QColor(160, 157, 150))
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


class SpeechModelPicker(QWidget):
    """Which speech model to use, and whether it is on this PC: downloaded models work offline; the others
    can be downloaded here first (with progress), and you're told when there's no internet to get them."""
    _progress = Signal(float, str)
    _finished = Signal(str, str)          # model, error ("" = ok)
    _online = Signal(bool)
    changed = Signal()

    def __init__(self, settings=None, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QProgressBar
        self.settings = settings
        self.online = None                # None = still checking
        self._cancel = False
        self._busy = ""
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(4)
        row = QHBoxLayout(); row.setContentsMargins(0, 0, 0, 0)
        self.combo = QComboBox()
        for label, name in S.MODELS.items():
            self.combo.addItem(label, name)
        row.addWidget(self.combo, 1)
        self.dl = QPushButton(make_icon("export"), "  Download now")
        self.dl.clicked.connect(self.download)
        row.addWidget(self.dl)
        v.addLayout(row)
        self.status = QLabel(); self.status.setWordWrap(True); self.status.setTextFormat(Qt.RichText)
        v.addWidget(self.status)
        self.bar = QProgressBar(); self.bar.setRange(0, 1000); self.bar.setTextVisible(True); self.bar.hide()
        v.addWidget(self.bar)
        self._progress.connect(self._on_progress)
        self._finished.connect(self._on_finished)
        self._online.connect(self._on_online)
        want = settings.value("caption_model", "") if settings is not None else ""
        names = [self.combo.itemData(i) for i in range(self.combo.count())]
        ready = [n for n in names if S.model_ready(n)]
        pick = want if want in names and (S.model_ready(want) or not ready) else (ready[0] if ready else "base")
        self.combo.setCurrentIndex(names.index(pick) if pick in names else 0)
        self.combo.currentIndexChanged.connect(lambda *_: (self.refresh(), self.changed.emit()))
        self.refresh()
        import threading
        threading.Thread(target=lambda: self._emit(self._online, S.can_reach_models()), daemon=True).start()

    @staticmethod
    def _emit(sig, *a):
        try:
            sig.emit(*a)
        except RuntimeError:              # the window was closed meanwhile
            pass

    def name(self) -> str:
        return self.combo.currentData() or "base"

    def ready(self) -> bool:
        return S.model_ready(self.name())

    def usable(self) -> bool:
        """Can captions be made with this choice now? (downloaded, or the internet is there to get it)"""
        return not self._busy and (self.ready() or self.online is not False)

    def refresh(self):
        for i in range(self.combo.count()):
            n = self.combo.itemData(i)
            label = list(S.MODELS)[i]
            self.combo.setItemText(i, label + ("   ✓ on this PC" if S.model_ready(n) else ""))
        n = self.name()
        if self._busy:
            self.dl.setText("  Cancel"); self.dl.setVisible(True); self.dl.setEnabled(True)
        else:
            self.dl.setText("  Download now")
            self.dl.setVisible(not S.model_ready(n)); self.dl.setEnabled(self.online is not False)
        if self._busy:
            txt = f"<span style='color:#e8b04a'>⬇ Downloading the speech model…</span>"
        elif S.model_ready(n):
            txt = ("<span style='color:#6fcf6f'>✓ Downloaded — works offline.</span> "
                   "<span style='color:#99968f'>Nothing is uploaded; music on the background-music bed is "
                   "ignored.</span>")
        elif self.online is False:
            others = [list(S.MODELS)[i].split(" (")[0] for i in range(self.combo.count())
                      if S.model_ready(self.combo.itemData(i))]
            txt = ("<span style='color:#ff6b5e'>⚠ You're offline</span> — this model isn't downloaded yet "
                   f"({S.model_size_mb(n)} MB, needs the internet once). "
                   + (f"Pick one marked ✓ ({', '.join(others)}) to work offline."
                      if others else "Connect to the internet and try again."))
        elif self.online is None:
            txt = (f"<span style='color:#e8b04a'>⬇ Not downloaded yet</span> — a one-time download of "
                   f"{S.model_size_mb(n)} MB. <span style='color:#99968f'>Checking the connection…</span>")
        else:
            txt = (f"<span style='color:#e8b04a'>⬇ Not downloaded yet</span> — a one-time download of "
                   f"{S.model_size_mb(n)} MB (happens when you start, or now with <i>Download now</i>). "
                   "After that it works offline.")
        self.status.setText(txt)

    def _on_online(self, ok: bool):
        self.online = ok
        self.refresh(); self.changed.emit()

    def download(self):
        if self._busy:
            self._cancel = True
            return
        import threading
        name = self.name()
        self._busy, self._cancel = name, False
        self.bar.setValue(0); self.bar.setFormat("Starting…"); self.bar.show()
        self.refresh(); self.changed.emit()

        def run():
            try:
                S.ensure_model(name, lambda f, msg: self._emit(self._progress, f, msg), lambda: self._cancel)
                self._emit(self._finished, name, "")
            except S.Cancelled:
                self._emit(self._finished, name, "cancelled")
            except Exception as e:
                self._emit(self._finished, name, str(e))
        threading.Thread(target=run, daemon=True).start()

    def _on_progress(self, f, msg):
        self.bar.setValue(int(f * 1000))
        self.bar.setFormat(msg.replace("Downloading the speech model (only the first time)… ", "") or "%p%")

    def _on_finished(self, name, err):
        self._busy = ""
        self.bar.hide()
        if err and err != "cancelled":
            self.online = S.can_reach_models(3.0)
            QMessageBox.warning(self, "Speech model", err)
        elif not err and self.settings is not None:
            self.settings.setValue("caption_model", name)
        self.refresh(); self.changed.emit()

    def stop(self):
        self._cancel = True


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
        self.setMinimumWidth(720)
        self.looks = CaptionLookPicker(win.settings.value("caption_style", ""))
        f.addRow(QLabel("<b>Look</b>  (you can change it later: Text → Restyle all captions)"))
        f.addRow(self.looks)
        self.emoji = QCheckBox("Add an emoji next to captions with keywords (money 💰, fire 🔥, idea 💡…)")
        self.emoji.setChecked(win.settings.value("caption_emoji", "false") == "true")
        f.addRow("", self.emoji)
        self.lang = QComboBox(); self.lang.addItems(S.LANGUAGES.keys()); f.addRow("Language", self.lang)
        self.model = SpeechModelPicker(win.settings); f.addRow("Speech model", self.model)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = bb.button(QDialogButtonBox.Ok)
        self.ok.setText("Create captions")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        f.addRow(bb)
        self.model.changed.connect(self._can_go)
        self._can_go()

    def _can_go(self):
        self.ok.setEnabled(self.model.usable())

    def done(self, r):
        self.model.stop()
        if r == QDialog.Accepted:
            self.settings_save()
        super().done(r)

    def settings_save(self):
        self.parent().settings.setValue("caption_model", self.model.name())

    def values(self):
        return self.looks.look(), S.LANGUAGES[self.lang.currentText()], self.model.name()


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
        self.model = SpeechModelPicker(win.settings)
        self.go = QPushButton("Transcribe"); self.go.clicked.connect(self.transcribe)
        top.addWidget(QLabel("Language")); top.addWidget(self.lang, 1)
        top.addWidget(QLabel("Accuracy")); top.addWidget(self.model, 2); top.addWidget(self.go, 0, Qt.AlignTop)
        lay.addLayout(top)
        self.model.changed.connect(lambda: self.go.setEnabled(self.model.usable()))
        self.hint = QLabel("Select words and press Delete — they are crossed out. Click <b>Cut the video</b> and the "
                           "video, captions and other tracks are cut to match. Click a word to jump there.")
        self.hint.setWordWrap(True); self.hint.setStyleSheet("color:#99968f;")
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
        self.info = QLabel(""); self.info.setWordWrap(True); self.info.setStyleSheet("color:#99968f;")
        self.apply_b = QPushButton("  Cut the video"); self.apply_b.setIcon(make_icon("split", "#ffffff"))
        self.apply_b.setStyleSheet(f"QPushButton {{ background:{ACCENT}; color:white; padding:6px 16px; border-radius:3px; }}"
                                   "QPushButton:disabled { background:#403c36; color:#99968f; }")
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
        model = self.model.name()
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


PACK_PRESETS: list = []      # names of export presets added by content packs


class ExportDialog(QDialog):
    """Pick where the video is going (one click), then fine-tune. Shows the expected file size."""

    def __init__(self, project: E.Project, parent=None, gpus=None, name="", folder=""):
        super().__init__(parent)
        self.setWindowTitle("Export video")
        self.setMinimumWidth(600)
        file_name = name
        self.project = project
        self._applying = False
        outer = QVBoxLayout(self); outer.setSpacing(12)
        hd = QLabel("Where is the video going?"); hd.setStyleSheet("font-size:15px; font-weight:700; color:#f4f1ea;")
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
            b.setStyleSheet("QToolButton { background:#292622; border:1px solid #3b3732; border-radius:3px;"
                            " color:#e7e4dd; font-size:12px; padding:4px; }"
                            "QToolButton:hover { background:#322e2a; border-color:#524d45; }"
                            f"QToolButton:checked {{ background:#4f2d1b; border:2px solid {ACCENT}; color:white; }}")
            b.clicked.connect(lambda _=False, n=name: self.preset.setCurrentText(n))
            self._card_group.addButton(b)
            grid.addWidget(b, i // 5, i % 5)
            self.cards[name] = b
        outer.addWidget(grid_w)

        box = QFrame(); box.setStyleSheet("QFrame#exbox { background:#211e1b; border-radius:3px; }")
        box.setObjectName("exbox")
        f = QFormLayout(box); f.setContentsMargins(14, 12, 14, 12); f.setVerticalSpacing(8)
        self.preset = QComboBox(); self.preset.addItems(EXPORT_PRESETS.keys()); self.preset.setVisible(False)
        self.pack_preset = None
        if PACK_PRESETS:           # presets from content packs
            self.pack_preset = QComboBox(); self.pack_preset.addItem("—")
            self.pack_preset.addItems(PACK_PRESETS)
            self.pack_preset.currentTextChanged.connect(
                lambda n: self.preset.setCurrentText(n) if n in EXPORT_PRESETS else None)
            f.addRow("Pack preset", self.pack_preset)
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
        self.gpu_note.setStyleSheet("color:#99968f;")
        f.addRow("", self.gpu_note)
        self.blur = QCheckBox("Fill the empty bars with a blurred copy of the video")
        f.addRow("", self.blur)
        outer.addWidget(box)
        # where the file goes: its name and folder, right here (no second window)
        sv = QFrame(); sv.setObjectName("savebox")
        sv.setStyleSheet("QFrame#savebox { background:#211e1b; border-radius:3px; }")
        sg = QGridLayout(sv); sg.setContentsMargins(12, 10, 12, 10); sg.setHorizontalSpacing(10); sg.setVerticalSpacing(8)
        self.name_e = QLineEdit(file_name or "My video")
        self.name_e.setPlaceholderText("Name of the video")
        self.name_e.textChanged.connect(self._where)
        self.ext_lbl = QLabel(); self.ext_lbl.setStyleSheet("color:#99968f;")
        nl = QHBoxLayout(); nl.setSpacing(4); nl.addWidget(self.name_e, 1); nl.addWidget(self.ext_lbl)
        sg.addWidget(QLabel("Name"), 0, 0); sg.addLayout(nl, 0, 1, 1, 2)
        self.folder = folder or os.path.expanduser("~/Videos")
        self.folder_lbl = QLabel(); self.folder_lbl.setStyleSheet("color:#e7e4dd;")
        self.folder_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.folder_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        ch = QPushButton(make_icon("open"), "  Change…"); ch.clicked.connect(self._pick_folder)
        ch.setToolTip("Pick the folder the video is saved in")
        sg.addWidget(QLabel("Save in"), 1, 0); sg.addWidget(self.folder_lbl, 1, 1); sg.addWidget(ch, 1, 2)
        self.exists_lbl = QLabel(); self.exists_lbl.setStyleSheet("color:#e0b050;")
        sg.addWidget(self.exists_lbl, 2, 1, 1, 2)
        sg.setColumnStretch(1, 1)
        outer.addWidget(sv)
        self.info = QLabel(); self.info.setWordWrap(True); self.info.setStyleSheet("color:#b6b3ac;")
        outer.addWidget(self.info)
        self.bg = QCheckBox("Keep editing while it exports")
        self.bg.setChecked(True)
        self.bg.setToolTip("The export runs in the background with its progress in the status bar")
        outer.addWidget(self.bg)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok = bb.button(QDialogButtonBox.Ok); ok.setText("Export"); ok.setIcon(make_icon("export", "#ffffff"))
        ok.setStyleSheet(f"QPushButton {{ background:{ACCENT}; color:white; border:none; font-weight:600; padding:7px 22px; }}"
                         "QPushButton:hover { background:#ff8547; }")
        self.queued = False
        qb = bb.addButton("Add to queue", QDialogButtonBox.ActionRole)
        qb.setToolTip("Render it later with other exports (File → Export queue) — e.g. one file per platform")
        qb.clicked.connect(lambda: (setattr(self, "queued", True), self.accept()))
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        outer.addWidget(bb)
        self.gpus = gpus
        self.preset.currentTextChanged.connect(self._preset)
        for w in (self.fmt, self.res, self.fps, self.q, self.codec, self.limit):
            w.currentTextChanged.connect(self._info)
        for w in (self.fmt, self.res, self.fps, self.q, self.codec):
            w.activated.connect(lambda *_: self.preset.setCurrentText("Custom") if not self._applying else None)
        self.limit_mb.valueChanged.connect(self._info)
        self.fmt.currentTextChanged.connect(self._where)
        self.cards["Custom"].setChecked(True)
        self._info()
        self._where()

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
            st = getattr(self.parent(), "settings", None)
            if st is not None and st.value("auto_cpu", False, type=bool):
                return ""          # the PC check found the processor faster than the graphics card here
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

    # ---- file name and folder
    def ext(self) -> str:
        return E.FORMATS.get(self.fmt.currentText(), {}).get("ext", ".mp4")

    def file_name(self) -> str:
        bad = '<>:"/\\|?*'
        n = "".join("_" if ch in bad or ord(ch) < 32 else ch for ch in self.name_e.text()).strip().rstrip(".")
        if n.lower().endswith(self.ext()):
            n = n[: -len(self.ext())]
        return n or "My video"

    def out_path(self) -> str:
        return os.path.join(self.folder, self.file_name() + self.ext())

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Save the video in", self.folder)
        if d:
            self.folder = d
            self._where()

    def _where(self, *_):
        self.ext_lbl.setText(self.ext())
        fm = self.folder_lbl.fontMetrics()
        self.folder_lbl.setText(fm.elidedText(self.folder, Qt.ElideMiddle, max(200, self.folder_lbl.width() or 360)))
        self.folder_lbl.setToolTip(self.folder)
        self.exists_lbl.setText("A file with this name is already there — exporting replaces it."
                                if os.path.exists(self.out_path()) else "")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "folder_lbl"):
            self._where()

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
        self.lbl = QLabel("Exporting…"); self.lbl.setStyleSheet("color:#d3d0c9;")
        self.bar = QProgressBar(); self.bar.setRange(0, 1000); self.bar.setFixedWidth(180); self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.bar.setStyleSheet(f"QProgressBar {{ background:#322e29; border:none; border-radius:3px; }}"
                               f"QProgressBar::chunk {{ background:{ACCENT}; border-radius:3px; }}")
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
        p.fillRect(self.rect(), QColor(19, 16, 15))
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
        self.info = QLabel(); self.info.setStyleSheet("color:#a9a69f;")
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
        self.status = QLabel(""); self.status.setStyleSheet("color:#99968f;")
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
                               " border-radius:3px; } QPushButton:disabled { background:#5a3a3c; }")
        self.btn.clicked.connect(self.toggle)
        lay.addWidget(self.btn)
        self.note = QLabel("The recording is saved in Documents\\ClipForge\\Recordings and placed on an "
                           "audio track at the playhead.")
        self.note.setWordWrap(True); self.note.setStyleSheet("color:#99968f;")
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
         "Drag clips down to the timeline. Press <b>S</b> to split at the orange playhead, <b>Delete</b> to remove a piece, "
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
        sub = QLabel("Making a video takes four steps:"); sub.setStyleSheet("color:#b5b2ab;")
        lay.addWidget(h); lay.addWidget(sub)
        for num, title, body in self.STEPS:
            row = QHBoxLayout(); row.setSpacing(14)
            n = QLabel(num); n.setFixedSize(38, 38); n.setAlignment(Qt.AlignCenter)
            n.setStyleSheet(f"background:{ACCENT}; color:white; border-radius:19px; font-size:18px; font-weight:700;")
            row.addWidget(n, 0, Qt.AlignTop)
            col = QVBoxLayout(); col.setSpacing(2)
            t = QLabel(title); t.setStyleSheet("font-size:16px; font-weight:600;")
            b = QLabel(body); b.setWordWrap(True); b.setTextFormat(Qt.RichText); b.setStyleSheet("color:#d3d0c9;")
            b.setFixedWidth(660 - 52 - 38 - 14)
            col.addWidget(t); col.addWidget(b)
            row.addLayout(col, 1)
            lay.addLayout(row)
        foot = QLabel("You can open this guide again from <b>Help → Quick start guide</b>. "
                      "Press <b>F1</b> for keyboard shortcuts.")
        foot.setStyleSheet("color:#938b7e;"); foot.setWordWrap(True); foot.setFixedWidth(660 - 52)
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


# =========================================================================== sound effects
class _SfxList(QListWidget):
    """The effects list; dragging an effect onto the timeline drops its sound there."""
    def mimeTypes(self):
        return ["text/uri-list"]

    def mimeData(self, items):
        import sfx
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(sfx.path_of(it.data(Qt.UserRole))) for it in items if it.data(Qt.UserRole)])
        return md


class SoundFxDialog(QDialog):
    """Built-in sound effects: listen, add at the playhead (or drag onto the timeline), whoosh every cut."""
    addRequested = Signal(str)            # effect name
    transitionsRequested = Signal(str)    # effect name to put on every cut / transition

    def __init__(self, parent=None, compact=False):
        super().__init__(parent)
        import sfx
        self.compact = compact
        self.setWindowTitle("Sound effects")
        lay = QVBoxLayout(self)
        if compact:               # lives in the Audio side panel: click to listen, double-click to add
            self.setWindowFlags(Qt.Widget)
            lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(6)
        else:
            self.resize(520, 640)
            hint = QLabel("Double-click to listen. Drag a sound onto the timeline, or pick one and Add at playhead.")
            hint.setWordWrap(True); hint.setStyleSheet("color:#a8a49b;")
            lay.addWidget(hint)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search sounds…" if compact else "Search sounds (whoosh, pop, riser, ding…)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.cat = QComboBox()
        self.cat.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cat.setMinimumContentsLength(8)
        self.cat.currentIndexChanged.connect(lambda _i: self._filter(self.search.text()))
        if compact:
            self.packs_b = QPushButton(make_icon("import", "#ffffff"), "  Add your sound packs ▾")
            self.packs_b.setMinimumHeight(40)
            self.packs_b.setToolTip("Your own sounds — like a TikTok / meme sound pack .zip — go in here, "
                                    "each pack as its own group")
            self.packs_b.setStyleSheet(f"QPushButton {{ text-align:left; padding:6px 14px; border-radius:3px;"
                                       f" font-size:14px; background:{ACCENT}; color:white; }}"
                                       "QPushButton:hover { background:#ff8547; } QPushButton::menu-indicator { width:0; }")
            lay.addWidget(self.packs_b)
            self.packs_hint = QLabel("Got a TikTok or meme sound pack? Add the .zip (or its folder) here.")
            self.packs_hint.setWordWrap(True); self.packs_hint.setStyleSheet("color:#938b7e; font-size:12px;")
            lay.addWidget(self.packs_hint)
            lay.addWidget(self.search); lay.addWidget(self.cat)
        else:
            top.addWidget(self.search, 1); top.addWidget(self.cat)
            lay.addLayout(top)
        self.list = _SfxList()
        self.list.setDragEnabled(True)
        self.list.setDragDropMode(QAbstractItemView.DragOnly)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context)
        if compact:
            self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.list.setTextElideMode(Qt.ElideRight)
            self.list.setToolTip("Click to listen · double-click (or drag onto the timeline) to add")
            self.list.itemClicked.connect(lambda it: self.play(it.data(Qt.UserRole)))
            self.list.itemDoubleClicked.connect(
                lambda it: it.data(Qt.UserRole) and self.addRequested.emit(it.data(Qt.UserRole)))
        else:
            self.list.itemDoubleClicked.connect(lambda it: self.play(it.data(Qt.UserRole)))
        lay.addWidget(self.list, 1)
        self.note = QLabel(); self.note.setWordWrap(True); self.note.setVisible(False)
        self.note.setStyleSheet("color:#ffb27a; font-size:12px;")
        lay.addWidget(self.note)
        self.play_b = QPushButton(make_icon("play"), "Listen")
        self.play_b.clicked.connect(lambda: self.play(self.current()))
        self.add_b = QPushButton(make_icon("add"), "Add" if compact else "Add at playhead")
        self.add_b.setToolTip("Add the picked sound at the playhead")
        self.add_b.clicked.connect(lambda: self.current() and self.addRequested.emit(self.current()))
        self.mine_b = QPushButton(make_icon("import"), "My own sounds ▾" if compact else "Add my own sounds ▾")
        self.mine_b.setToolTip("Copy sounds from your PC into ClipForge so they're always here.\n"
                               "A folder or a .zip becomes its own group. You can also drop them here.")
        mm = QMenu(self.mine_b)
        mm.addAction("Sound files…", self.add_mine)
        mm.addAction("A folder of sounds (its own group)…", self.add_mine_folder)
        mm.addAction("A .zip of sounds (its own group)…", self.add_mine_zip)
        mm.addSeparator()
        mm.addAction("Remove duplicates in my sounds…", self.remove_duplicates)
        self.mine_b.setMenu(mm)
        if compact:
            pm = QMenu(self.packs_b)
            pm.addAction("A .zip sound pack (its own group)…", self.add_mine_zip)
            pm.addAction("A folder of sounds (its own group)…", self.add_mine_folder)
            pm.addAction("Sound files…", self.add_mine)
            pm.addSeparator()
            pm.addAction("Remove duplicates in my sounds…", self.remove_duplicates)
            self.packs_b.setMenu(pm)
        self.setAcceptDrops(True)
        self.cuts_b = QPushButton("On every cut" if compact else "Put this on every cut and transition")
        self.cuts_b.setToolTip("Adds the picked sound (a whoosh works best) where each main-track clip meets the next")
        self.cuts_b.clicked.connect(lambda: self.transitionsRequested.emit(self.current() or "Whoosh"))
        row = QHBoxLayout()
        if compact:
            row.addWidget(self.play_b, 1); row.addWidget(self.add_b, 1)
            lay.addLayout(row)
            lay.addWidget(self.cuts_b)
            self.mine_b.setVisible(False)          # the big button at the top does this here
        else:
            row.addWidget(self.play_b); row.addWidget(self.add_b); row.addStretch(1); row.addWidget(self.mine_b)
            lay.addLayout(row)
            lay.addWidget(self.cuts_b)
        self._player = None
        try:
            sfx.purge_removed()
        except Exception:      # noqa: BLE001 — tidying up must never stop the window opening
            pass
        self._fill()

    def _say(self, msg):
        if self.compact:
            self.note.setText(msg); self.note.setVisible(bool(msg))
        else:
            self.setWindowTitle(f"Sound effects — {msg}" if msg else "Sound effects")

    def _fill(self, select=None):
        import sfx
        if self.compact:
            self.packs_hint.setVisible(not sfx.my_sounds())
        self.list.clear()
        keep = self.cat.currentText()
        self.cat.blockSignals(True); self.cat.clear(); self.cat.addItem("All sounds")
        cur_cat = None
        for key, name, cat, desc, search in sfx.entries():
            if cat != cur_cat:
                cur_cat = cat
                self.cat.addItem(cat)
                h = QListWidgetItem(cat.upper())
                h.setFlags(Qt.NoItemFlags)
                f = h.font(); f.setBold(True); h.setFont(f)
                h.setForeground(QColor("#d9a441"))
                h.setData(Qt.UserRole + 1, cat)
                self.list.addItem(h)
            it = QListWidgetItem(make_icon("music"), f"{name}  —  {desc}" if desc else name)
            it.setData(Qt.UserRole, key)
            it.setData(Qt.UserRole + 1, cat)
            it.setData(Qt.UserRole + 2, search)
            it.setToolTip(desc or "Your own sound — right-click to remove it")
            self.list.addItem(it)
        k = self.cat.findText(keep)
        self.cat.setCurrentIndex(max(0, k))
        self.cat.blockSignals(False)
        self._filter(self.search.text())
        pick = next((self.list.item(i) for i in range(self.list.count())
                     if self.list.item(i).data(Qt.UserRole) and not self.list.item(i).isHidden()
                     and (select is None or self.list.item(i).data(Qt.UserRole) == select)), None)
        if pick is not None:
            self.list.setCurrentItem(pick)
            self.list.scrollToItem(pick)

    def _busy(self, title, job):
        """Run job(progress) with a progress window (fingerprinting many sounds takes a few seconds)."""
        pd = QProgressDialog(title, None, 0, 0, self)
        pd.setWindowTitle("Sound effects"); pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(300); pd.setAutoClose(False)

        def progress(done, total):
            pd.setMaximum(total); pd.setValue(done)
            pd.setLabelText(f"{title}  {done} / {total}")
            QApplication.processEvents()
        import sfx
        self._count_before = len(sfx.my_sounds())
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            return job(progress)
        finally:
            QApplication.restoreOverrideCursor()
            pd.close()

    def add_mine(self):
        import sfx
        files, _ = QFileDialog.getOpenFileNames(self, "Add my own sounds", "",
                                                "Sounds (" + " ".join("*" + e for e in sfx.AUDIO_EXT) + ")")
        if files:
            self._added(self._busy("Adding sounds…", lambda pr: sfx.add_my(files, progress=pr)))

    def add_mine_folder(self):
        import sfx
        folder = QFileDialog.getExistingDirectory(self, "Add a folder of sounds")
        if folder:
            self._added(self._busy("Adding sounds…", lambda pr: sfx.add_folder(folder, progress=pr)))

    def add_mine_zip(self):
        import sfx
        path, _ = QFileDialog.getOpenFileName(self, "Add a .zip of sounds", "", "Zip files (*.zip)")
        if path:
            self._added(self._busy("Adding sounds…", lambda pr: sfx.add_zip(path, progress=pr)))

    def remove_duplicates(self):
        import sfx
        if not sfx.my_sounds():
            QMessageBox.information(self, "Sound effects", "You haven't added any sounds of your own yet.")
            return
        dups = self._busy("Listening for duplicates…", lambda pr: sfx.find_duplicates(pr))
        if not dups:
            QMessageBox.information(self, "Sound effects", "No duplicates — every sound in your groups is different.")
            return
        lines = "\n".join(f"• {sfx._pretty(n.rpartition('/')[2])}  (same as {sfx._pretty(k.rpartition('/')[2])})"
                          for n, k in dups[:25])
        more = f"\n…and {len(dups) - 25} more" if len(dups) > 25 else ""
        if QMessageBox.question(self, "Remove duplicates",
                                f"{len(dups)} sound(s) are copies of another one:\n\n{lines}{more}\n\n"
                                "Remove the copies? One of each is kept.") != QMessageBox.Yes:
            return
        self._release()
        for n, _k in dups:
            sfx.remove_my(n)
        self._fill()
        self._say(f"Removed {len(dups)} duplicate(s)")

    def _added(self, names):
        import sfx
        if not names:
            QMessageBox.information(self, "Sound effects", "No sound files were found there "
                                    "(WAV, MP3, M4A, AAC, OGG, FLAC, Opus or WMA).")
            return
        self.search.clear(); self.cat.setCurrentIndex(0)
        self._fill(sfx.key_mine(names[0]))
        new = len(sfx.my_sounds()) - getattr(self, "_count_before", 0)
        groups = sorted({n.rpartition("/")[0] for n in names if "/" in n})
        where = (f"the “{groups[0]}” group" if len(groups) == 1 else
                 f"{len(groups)} groups" if groups else "My sounds")
        msg = f"{new} sound(s) added to {where}"
        if sfx.LAST_SKIPPED:
            msg += f" — {len(sfx.LAST_SKIPPED)} skipped (you already had them)"
        self._say(msg[:1].upper() + msg[1:])

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and e.source() is None:
            e.acceptProposedAction()

    def dropEvent(self, e):
        import sfx
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self._added(self._busy("Adding sounds…", lambda pr: sfx.add_any(paths, progress=pr)))

    def _context(self, pos):
        import sfx
        it = self.list.itemAt(pos)
        key = it.data(Qt.UserRole) if it is not None else None
        grp = it.data(Qt.UserRole + 1) if it is not None else None
        m = QMenu(self)
        if key:
            m.addAction(make_icon("play"), "Listen", lambda: self.play(key))
            m.addAction(make_icon("add"), "Add at playhead", lambda: self.addRequested.emit(key))
        if key and key.startswith("my:"):
            def remove():
                self._release(); sfx.remove_my(key[3:]); self._fill()
            m.addSeparator()
            m.addAction(make_icon("delete"), "Remove this sound", remove)
        if grp in sfx.my_groups():
            def remove_group():
                if QMessageBox.question(self, "Sound effects", f"Remove the whole “{grp}” group from ClipForge?\n"
                                        "(The files on your PC aren't touched.)") == QMessageBox.Yes:
                    self._release(); sfx.remove_group(grp); self._fill()
            m.addAction(make_icon("delete"), f"Remove the “{grp}” group", remove_group)
        m.addSeparator()
        m.addAction(make_icon("import"), "Add my own sounds…", self.add_mine)
        m.addAction(make_icon("import"), "Add a folder of sounds…", self.add_mine_folder)
        m.addAction(make_icon("import"), "Add a .zip of sounds…", self.add_mine_zip)
        if sfx.my_sounds():
            m.addAction(make_icon("delete"), "Remove duplicates in my sounds…", self.remove_duplicates)
        m.exec(self.list.viewport().mapToGlobal(pos))

    def current(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it is not None else None

    def _filter(self, text):
        q = text.strip().lower().split()
        cat = self.cat.currentText() if self.cat.currentIndex() > 0 else None
        head, any_ = None, False
        for i in range(self.list.count() + 1):
            it = self.list.item(i) if i < self.list.count() else None
            if it is None or not it.data(Qt.UserRole):         # a category header (or the end)
                if head is not None:
                    head.setHidden(not any_)
                head, any_ = it, False
                continue
            hay = it.data(Qt.UserRole + 2) or it.text().lower()
            it.setHidden((cat is not None and it.data(Qt.UserRole + 1) != cat) or not all(w in hay for w in q))
            any_ |= not it.isHidden()

    def play(self, name):
        if not name:
            return
        import sfx
        if self._player is None:
            self._player = QMediaPlayer(self); self._audio = QAudioOutput(self)
            self._player.setAudioOutput(self._audio)
        self._player.stop(); self._player.setSource(QUrl())
        self._player.setSource(QUrl.fromLocalFile(sfx.path_of(name)))
        self._player.play()

    def _release(self):
        """Let go of the sound being previewed, so Windows lets it be deleted."""
        if self._player is not None:
            self._player.stop()
            self._player.setSource(QUrl())

    def closeEvent(self, e):
        if self._player is not None:
            self._player.stop()
        super().closeEvent(e)


# =========================================================================== export queue
class ExportQueueDialog(QDialog):
    """A list of exports rendered one after another — several formats and sizes in one go."""
    startRequested = Signal()
    stopRequested = Signal()
    removeRequested = Signal(list)          # row numbers
    clearDoneRequested = Signal()
    addPresetsRequested = Signal(list, str)  # preset names, folder

    def __init__(self, parent=None, folder=""):
        super().__init__(parent)
        self.setWindowTitle("Export queue")
        self.resize(720, 520)
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["File", "Settings", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        lay.addWidget(self.table, 1)
        self.empty = QLabel("The queue is empty. Use <b>Add to queue</b> in the Export window, or add a file "
                            "for each platform below.")
        self.empty.setWordWrap(True); self.empty.setStyleSheet("color:#a8a49b;")
        lay.addWidget(self.empty)
        box = QGroupBox("Add one file for each of")
        g = QGridLayout(box)
        self.checks = {}
        names = [n for n, _l, _i in PRESET_CARDS if n != "Custom"]
        for i, n in enumerate(names):
            cb = QCheckBox(n)
            self.checks[n] = cb
            g.addWidget(cb, i // 3, i % 3)
        frow = QHBoxLayout()
        self.folder = QLineEdit(folder); self.folder.setPlaceholderText("Folder for the files")
        br = QPushButton("Browse…")
        br.clicked.connect(self._browse)
        self.add_b = QPushButton(make_icon("add"), "Add to the queue")
        self.add_b.clicked.connect(self._add_presets)
        frow.addWidget(QLabel("Save in")); frow.addWidget(self.folder, 1); frow.addWidget(br); frow.addWidget(self.add_b)
        g.addLayout(frow, (len(names) + 2) // 3, 0, 1, 3)
        lay.addWidget(box)
        row = QHBoxLayout()
        self.rm_b = QPushButton(make_icon("delete"), "Remove")
        self.rm_b.clicked.connect(
            lambda: self.removeRequested.emit(sorted({i.row() for i in self.table.selectedIndexes()})))
        self.clear_b = QPushButton("Clear finished")
        self.clear_b.clicked.connect(self.clearDoneRequested.emit)
        self.start_b = QPushButton(make_icon("export", "#ffffff"), "Start the queue")
        self.start_b.setStyleSheet(f"QPushButton {{ background:{ACCENT}; color:white; border:none; font-weight:600;"
                                   " padding:7px 18px; } QPushButton:disabled { background:#4a3a30; color:#bbb; }")
        self.start_b.setMinimumWidth(170)
        self.start_b.clicked.connect(self.startRequested.emit)
        self.stop_b = QPushButton("Stop after this one")
        self.stop_b.clicked.connect(self.stopRequested.emit)
        row.addWidget(self.rm_b); row.addWidget(self.clear_b); row.addStretch(1)
        row.addWidget(self.stop_b); row.addWidget(self.start_b)
        lay.addLayout(row)
        self.set_jobs([], False)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Save the files in", self.folder.text())
        if d:
            self.folder.setText(d)

    def _add_presets(self):
        names = [n for n, cb in self.checks.items() if cb.isChecked()]
        if names:
            self.addPresetsRequested.emit(names, self.folder.text().strip())
            for cb in self.checks.values():
                cb.setChecked(False)

    def set_jobs(self, jobs, running):
        self.table.setRowCount(len(jobs))
        colors = {"Done": "#7ccf7c", "Failed": "#ff6b6b", "Cancelled": "#d9a441", "Rendering…": ACCENT}
        for r, j in enumerate(jobs):
            st = j["status"]
            for col, text in enumerate((os.path.basename(j["out"]), j["label"], st)):
                it = QTableWidgetItem(text)
                if col == 0:
                    it.setToolTip(j["out"])
                if col == 2 and st in colors:
                    it.setForeground(QColor(colors[st]))
                self.table.setItem(r, col, it)
        self.empty.setVisible(not jobs)
        waiting = any(j["status"] == "Waiting" for j in jobs)
        self.start_b.setEnabled(waiting and not running)
        self.start_b.setText("Rendering…" if running else "Start the queue")
        self.stop_b.setVisible(running)
        self.clear_b.setEnabled(any(j["status"] in ("Done", "Failed", "Cancelled") for j in jobs))


# =========================================================================== photo slideshow
class SlideshowDialog(QDialog):
    """Photos (and music) in, a finished slideshow out: motion, transitions, timing, optional beat sync."""
    MOTIONS = ["Ken Burns (zoom in and out, alternating)", "Slow zoom in", "No motion"]

    def __init__(self, parent=None, photos=None, music=""):
        super().__init__(parent)
        self.setWindowTitle("Photo slideshow")
        self.resize(620, 640)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Photos</b>  (drag to change the order)"))
        top.addStretch(1)
        addp = QPushButton(make_icon("add"), "Add photos…"); addp.clicked.connect(self._add_photos)
        rm = QPushButton(make_icon("delete"), "Remove"); rm.clicked.connect(self._remove)
        sh = QPushButton("Shuffle"); sh.clicked.connect(self._shuffle)
        nm = QPushButton("Sort by name"); nm.clicked.connect(self._sort)
        for b in (addp, rm, sh, nm):
            top.addWidget(b)
        lay.addLayout(top)
        self.list = QListWidget()
        self.list.setViewMode(QListView.IconMode); self.list.setIconSize(QSize(96, 64))
        self.list.setGridSize(QSize(112, 92)); self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Snap); self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        lay.addWidget(self.list, 1)
        f = QFormLayout()
        mrow = QHBoxLayout()
        self.music = QLineEdit(music); self.music.setPlaceholderText("No music (optional)")
        mb = QPushButton("Browse…"); mb.clicked.connect(self._browse_music)
        mrow.addWidget(self.music, 1); mrow.addWidget(mb)
        f.addRow("Music", mrow)
        self.timing = QComboBox()
        self.timing.addItems(["Seconds per photo", "Fit the photos to the music", "Change photo on the beat"])
        f.addRow("Timing", self.timing)
        self.secs = QDoubleSpinBox(); self.secs.setRange(0.5, 30); self.secs.setValue(3.0); self.secs.setSuffix(" s")
        self.beats = QComboBox(); self.beats.addItems(["Every beat", "Every 2 beats", "Every 4 beats (a bar)",
                                                       "Every 8 beats"]); self.beats.setCurrentIndex(2)
        trow = QHBoxLayout(); trow.addWidget(self.secs); trow.addWidget(self.beats); trow.addStretch(1)
        f.addRow("", trow)
        self.motion = QComboBox(); self.motion.addItems(self.MOTIONS)
        f.addRow("Motion", self.motion)
        self.trans = QComboBox()
        self.trans.addItem("Mix (a different one each time)", "mix")
        for label, kind in E.TRANSITIONS.items():
            self.trans.addItem(label, kind)
        self.trans.setCurrentIndex(self.trans.findData("fade"))
        self.tlen = QDoubleSpinBox(); self.tlen.setRange(0.1, 3); self.tlen.setValue(0.8); self.tlen.setSuffix(" s")
        rr = QHBoxLayout(); rr.addWidget(self.trans, 1); rr.addWidget(QLabel("length")); rr.addWidget(self.tlen)
        f.addRow("Transition", rr)
        self.title = QLineEdit(); self.title.setPlaceholderText("Optional title over the first photo")
        f.addRow("Title", self.title)
        self.replace = QCheckBox("Replace what's on the main track (otherwise add after it)")
        f.addRow("", self.replace)
        lay.addLayout(f)
        self.note = QLabel(); self.note.setStyleSheet("color:#a8a49b;"); self.note.setWordWrap(True)
        lay.addWidget(self.note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Make the slideshow")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.timing.currentIndexChanged.connect(self._update)
        self.music.textChanged.connect(self._update)
        self.secs.valueChanged.connect(self._update)
        for p in photos or []:
            self._add(p)
        self._update()

    def _add(self, path):
        it = QListWidgetItem(os.path.basename(path))
        it.setData(Qt.UserRole, path); it.setToolTip(path)
        pm = QPixmap(path)
        if not pm.isNull():
            it.setIcon(QIcon(pm.scaled(96, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
        self.list.addItem(it)

    def _add_photos(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add photos", "",
                                                "Pictures (*.jpg *.jpeg *.png *.webp *.bmp *.gif *.tif *.tiff)")
        for p in paths:
            self._add(p)
        self._update()

    def _remove(self):
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))
        self._update()

    def _items(self):
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]

    def _reorder(self, paths):
        self.list.clear()
        for p in paths:
            self._add(p)

    def _shuffle(self):
        import random
        ps = self._items(); random.shuffle(ps); self._reorder(ps)

    def _sort(self):
        self._reorder(sorted(self._items(), key=lambda p: os.path.basename(p).lower()))

    def _browse_music(self):
        p, _ = QFileDialog.getOpenFileName(self, "Music", "", "Audio (*.mp3 *.wav *.m4a *.aac *.ogg *.flac)")
        if p:
            self.music.setText(p)

    def _update(self, *_):
        has_music = bool(self.music.text().strip())
        mode = self.timing.currentIndex()
        if not has_music and mode:
            self.timing.setCurrentIndex(0); mode = 0
        for i in (1, 2):
            self.timing.model().item(i).setEnabled(has_music)
        self.secs.setVisible(mode == 0)
        self.beats.setVisible(mode == 2)
        n = self.list.count()
        if mode == 0:
            self.note.setText(f"{n} photo(s) · about {fmt_time(n * self.secs.value(), False)}")
        elif mode == 1:
            self.note.setText(f"{n} photo(s), spread over the whole song")
        else:
            self.note.setText(f"{n} photo(s), changing on the beat of the music")
        ok = self.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok) if self.findChild(QDialogButtonBox) else None
        if ok is not None:
            ok.setEnabled(n > 0)

    def values(self) -> dict:
        return {"photos": self._items(), "music": self.music.text().strip(),
                "timing": ("secs", "fit", "beat")[self.timing.currentIndex()], "secs": self.secs.value(),
                "every": (1, 2, 4, 8)[self.beats.currentIndex()], "motion": self.motion.currentIndex(),
                "transition": self.trans.currentData(), "tlen": self.tlen.value(),
                "title": self.title.text().strip(), "replace": self.replace.isChecked()}


# =========================================================================== caption looks
def caption_card(style: str, w: int = 210, h: int = 118) -> QPixmap:
    """A small picture of a caption look: sample words in its colours, with its word effect frozen mid-way."""
    col, _size, ypos, outline, box, _anim, _per, upper = S.CAPTION_STYLES[style]
    fx, hl, _loop, _out, emph = S.CAPTION_EXTRAS.get(style, ("", "#ffd84a", "none", "auto", False))
    pm = QPixmap(w, h)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    grad = QLinearGradient(0, 0, w, h)
    grad.setColorAt(0, QColor("#3a3f4b")); grad.setColorAt(1, QColor("#1d2027"))
    p.fillRect(0, 0, w, h, grad)
    words = ["this", "is", "so", "good"]
    if upper:
        words = [x.upper() for x in words]
    px = 22
    font = QFont("Arial"); font.setBold(True); font.setPixelSize(px)
    fm = QFontMetricsF(font)
    big = QFont(font); big.setPixelSize(int(px * 1.2))
    fmb = QFontMetricsF(big)
    k_emph = 3 if emph else -1
    widths = [(fmb if i == k_emph else fm).horizontalAdvance(t) for i, t in enumerate(words)]
    gap = fm.horizontalAdvance(" ")
    x = (w - sum(widths) - gap * 3) / 2
    base = h * min(0.82, max(0.45, ypos)) + px * 0.3
    act = 1                                  # the word being "spoken" on the card
    paths = []
    for i, (t, wd) in enumerate(zip(words, widths)):
        f = big if i == k_emph else font
        if fx == "pop" and i > act + 1:
            x += wd + gap
            continue
        path = QPainterPath()
        dy = -px * 0.15 if (fx == "bounce" and i == act) else 0
        path.addText(x, base + dy, f, t)
        on = (i == act and fx in ("karaoke", "pill", "bounce", "pop")) or (fx == "fill" and i <= act) or i == k_emph
        paths.append((path, on))
        x += wd + gap
    if box:
        r = QRectF(0, 0, 0, 0)
        for pth, _on in paths:
            r = r.united(pth.boundingRect()) if r.width() else pth.boundingRect()
        p.fillRect(r.adjusted(-8, -6, 8, 6), QColor(0, 0, 0, 128))
    for pth, on in paths:
        if fx == "pill" and on:
            p.fillRect(pth.boundingRect().adjusted(-4, -3, 4, 3), QColor(hl))
            p.fillPath(pth, QColor(col))
            continue
        if outline:
            p.strokePath(pth, QPen(QColor(0, 0, 0, 220), max(2, outline * 0.8), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.fillPath(pth, QColor(hl if (on and fx != "pill") else col))
    p.setPen(QColor("#d8d4cc")); sf = QFont("Arial"); sf.setPixelSize(11); p.setFont(sf)
    p.drawText(QRectF(6, 4, w - 12, 16), Qt.AlignLeft | Qt.AlignVCenter, style)
    p.end()
    return pm


class CaptionLookPicker(QListWidget):
    """Every caption look as a card; pick one."""
    def __init__(self, current="", parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.IconMode); self.setIconSize(QSize(210, 118))
        self.setGridSize(QSize(222, 128)); self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static); self.setSpacing(2)
        self.setMinimumHeight(280)
        for name in S.CAPTION_STYLES:
            it = QListWidgetItem(QIcon(caption_card(name)), "")
            it.setData(Qt.UserRole, name); it.setToolTip(name)
            self.addItem(it)
            if name == current:
                self.setCurrentItem(it)
        if self.currentItem() is None and self.count():
            self.setCurrentRow(0)

    def look(self) -> str:
        it = self.currentItem()
        return it.data(Qt.UserRole) if it is not None else next(iter(S.CAPTION_STYLES))


class CaptionRestyleDialog(QDialog):
    """Change every caption at once: look, colours, font, size, position, animation, word effect, emoji."""
    KEEP = "(keep as it is)"

    def __init__(self, win, sample):
        super().__init__(win)
        self.setWindowTitle("Restyle all captions")
        self.resize(760, 720)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Look</b> — pick one to start from (or keep each caption's look and change "
                             "only the settings below)"))
        self.use_look = QCheckBox("Apply the picked look"); self.use_look.setChecked(False)
        self.looks = CaptionLookPicker(win.settings.value("caption_style", ""))
        lay.addWidget(self.use_look); lay.addWidget(self.looks, 1)
        f = QFormLayout()
        def combo(items):
            cb = QComboBox(); cb.addItem(self.KEEP); cb.addItems(items); return cb
        self.font = combo(list(E.TEXT_FONTS.keys()) if hasattr(E, "TEXT_FONTS") else [])
        f.addRow("Font", self.font)
        self.size = QSpinBox(); self.size.setRange(50, 200); self.size.setValue(100); self.size.setSuffix(" %")
        f.addRow("Size", self.size)
        self.ypos = QComboBox(); self.ypos.addItems([self.KEEP, "Top", "Middle", "Lower third", "Bottom"])
        f.addRow("Position", self.ypos)
        crow = QHBoxLayout()
        self.col_b = QPushButton("Text colour…"); self.hl_b = QPushButton("Highlight colour…")
        self._col, self._hl = None, None
        self.col_b.clicked.connect(lambda: self._pick("col")); self.hl_b.clicked.connect(lambda: self._pick("hl"))
        crow.addWidget(self.col_b); crow.addWidget(self.hl_b); crow.addStretch(1)
        f.addRow("Colours", crow)
        self.anim = combo(list(E.TEXT_ANIMS.keys())); f.addRow("Entrance", self.anim)
        self.out = combo(list(E.TEXT_OUTS.keys())); f.addRow("Exit", self.out)
        self.loop = combo(list(E.TEXT_LOOPS.keys())); f.addRow("While on screen", self.loop)
        self.fx = combo(list(E.CAPTION_FX.keys())); f.addRow("Word effect", self.fx)
        self.emph = QComboBox(); self.emph.addItems([self.KEEP, "Emphasise one keyword per caption", "No emphasis"])
        f.addRow("Keywords", self.emph)
        self.emoji = QComboBox(); self.emoji.addItems([self.KEEP, "Add emoji after keywords", "No emoji"])
        f.addRow("Emoji", self.emoji)
        lay.addLayout(f)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(f"Restyle {sample} caption(s)")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.looks.itemClicked.connect(lambda *_: self.use_look.setChecked(True))

    def _pick(self, which):
        cur = QColor((self._col if which == "col" else self._hl) or "#ffffff")
        c = QColorDialog.getColor(cur, self, "Text colour" if which == "col" else "Highlight colour")
        if not c.isValid():
            return
        b = self.col_b if which == "col" else self.hl_b
        b.setStyleSheet(f"background:{c.name()}; color:{'#000' if c.lightness() > 128 else '#fff'};")
        if which == "col":
            self._col = c.name()
        else:
            self._hl = c.name()

    def values(self) -> dict:
        k = self.KEEP
        pick = lambda cb, table: table.get(cb.currentText()) if cb.currentText() != k else None
        return {"look": self.looks.look() if self.use_look.isChecked() else None,
                "font": self.font.currentText() if self.font.currentText() != k else None,
                "size": self.size.value() / 100.0,
                "y": {"Top": 0.14, "Middle": 0.5, "Lower third": 0.72, "Bottom": 0.86}.get(self.ypos.currentText()),
                "color": self._col, "hl": self._hl,
                "anim": pick(self.anim, E.TEXT_ANIMS), "out": pick(self.out, E.TEXT_OUTS),
                "loop": pick(self.loop, E.TEXT_LOOPS), "fx": pick(self.fx, E.CAPTION_FX),
                "emph": {1: True, 2: False}.get(self.emph.currentIndex()),
                "emoji": {1: True, 2: False}.get(self.emoji.currentIndex())}


# =========================================================================== caption editor
class CaptionEditorDialog(QDialog):
    """Every caption in one list: edit the words, find & replace, change case, shift the timing, merge, split,
    delete — and jump the playhead to any caption. The main window does the edits (so Ctrl+Z works)."""
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Edit all captions")
        self.resize(760, 640)
        self._loading = False
        lay = QVBoxLayout(self)
        fr = QHBoxLayout()
        self.find = QLineEdit(); self.find.setPlaceholderText("Find…")
        self.repl = QLineEdit(); self.repl.setPlaceholderText("Replace with…")
        self.case = QCheckBox("Match case"); self.whole = QCheckBox("Whole words")
        rb = QPushButton("Replace all"); rb.clicked.connect(self._replace)
        for w_ in (self.find, self.repl):
            fr.addWidget(w_, 1)
        fr.addWidget(self.case); fr.addWidget(self.whole); fr.addWidget(rb)
        lay.addLayout(fr)
        self.find.textChanged.connect(self._mark)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Start", "End", "Caption (double-click to edit)"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        self.table.itemChanged.connect(self._edited)
        self.table.currentCellChanged.connect(lambda r, *_: self._jump(r))
        lay.addWidget(self.table, 1)
        # live editing: the selected caption, changed on the video as you type
        live = QFrame(); live.setStyleSheet("QFrame#live { border:1px solid #4a3f36; border-radius:4px; }")
        live.setObjectName("live")
        ll = QVBoxLayout(live); ll.setContentsMargins(8, 6, 8, 6); ll.setSpacing(4)
        top = QHBoxLayout()
        lt = QLabel("<b>Live edit</b> — type here and the caption changes on the video as you type")
        top.addWidget(lt, 1)
        self.follow = QCheckBox("Follow the playhead"); self.follow.setChecked(True)
        self.follow.setToolTip("While the video plays, the caption on screen is picked in the list")
        top.addWidget(self.follow)
        ll.addLayout(top)
        self.live = QPlainTextEdit(); self.live.setFixedHeight(64)
        self.live.setPlaceholderText("Pick a caption above, then type…")
        self.live.textChanged.connect(self._live_typed)
        ll.addWidget(self.live)
        tr_ = QHBoxLayout()
        self.l_start = QDoubleSpinBox(); self.l_end = QDoubleSpinBox()
        for lbl, sp in (("Starts at", self.l_start), ("Ends at", self.l_end)):
            sp.setRange(0, 24 * 3600); sp.setDecimals(2); sp.setSingleStep(0.05); sp.setSuffix(" s")
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(self._live_timed)
            tr_.addWidget(QLabel(lbl)); tr_.addWidget(sp)
        tr_.addStretch(1)
        ll.addLayout(tr_)
        lay.addWidget(live)
        self._live_loading = False
        self._no_jump = False
        self._live_row = -1
        self._follow_timer = QTimer(self); self._follow_timer.setInterval(150)
        self._follow_timer.timeout.connect(self._follow_tick)
        row = QHBoxLayout()
        for text, fn, tip in (("Merge with next", self._merge, "Join the selected caption and the one after it"),
                              ("Split", self._split, "Split the selected caption in two, between its words"),
                              ("Delete", self._delete, "Remove the selected captions")):
            b = QPushButton(text); b.setToolTip(tip); b.clicked.connect(fn); row.addWidget(b)
        row.addStretch(1)
        row.addWidget(QLabel("Case"))
        self.casecb = QComboBox(); self.casecb.addItems(["Change…", "UPPER CASE", "lower case", "Sentence case"])
        self.casecb.activated.connect(self._case)
        row.addWidget(self.casecb)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Move all captions"))
        self.shift = QDoubleSpinBox(); self.shift.setRange(-10, 10); self.shift.setSingleStep(0.1)
        self.shift.setDecimals(2); self.shift.setSuffix(" s"); self.shift.setValue(0.0)
        sb = QPushButton("Move"); sb.setToolTip("Earlier (−) or later (+), e.g. when the captions are out of sync")
        sb.clicked.connect(lambda: self.shift.value() and self.win.captions_shift(self.shift.value()))
        row2.addWidget(self.shift); row2.addWidget(sb); row2.addStretch(1)
        rs = QPushButton("Restyle all…"); rs.clicked.connect(self.win.restyle_captions)
        srt = QPushButton("Export .srt…"); srt.clicked.connect(self.win.export_srt)
        row2.addWidget(rs); row2.addWidget(srt)
        lay.addLayout(row2)
        self.info = QLabel(); self.info.setStyleSheet("color:#a8a49b;")
        lay.addWidget(self.info)
        self.refresh()

    def refresh(self):
        caps = self.win._caption_clips()
        cur = self.table.currentRow()
        self._loading = True
        self.table.setRowCount(len(caps))
        for r, c in enumerate(caps):
            for col, txt in enumerate((fmt_time(c.start), fmt_time(c.start + c.duration), c.text)):
                it = QTableWidgetItem(txt)
                if col < 2:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                    it.setForeground(QColor("#a8a49b"))
                self.table.setItem(r, col, it)
        self._loading = False
        if 0 <= cur < len(caps):
            self._no_jump = True
            self.table.setCurrentCell(cur, 2)
            self._no_jump = False
        if not self.live.hasFocus():
            self._load_live(self.table.currentRow())
        words = sum(len(c.text.split()) for c in caps)
        self.info.setText(f"{len(caps)} captions · {words} words" if caps else
                          "No captions yet — use Auto captions (Ctrl+Shift+C) first.")
        self._mark()

    def _rows(self):
        return sorted({i.row() for i in self.table.selectedIndexes()}) or (
            [self.table.currentRow()] if self.table.currentRow() >= 0 else [])

    def _edited(self, it):
        if self._loading or it.column() != 2:
            return
        # after the cell's editor has finished (rebuilding the list inside its own signal loses the edit)
        r, text = it.row(), it.text()
        caps = self.win._caption_clips()
        if not (0 <= r < len(caps)) or caps[r].text == text.strip():
            return
        QTimer.singleShot(0, lambda: self.win.caption_set_text(r, text))

    def _jump(self, r):
        if r != self._live_row:
            self.win.caption_live_done()
        self._load_live(r)
        if self._no_jump:
            return
        caps = self.win._caption_clips()
        if 0 <= r < len(caps):
            self.win.seek(caps[r].start + 0.01)

    # ---- live edit box
    def _load_live(self, r):
        caps = self.win._caption_clips()
        self._live_row = r
        self._live_loading = True
        ok = 0 <= r < len(caps)
        self.live.setPlainText(caps[r].text if ok else "")
        self.l_start.setValue(caps[r].start if ok else 0.0)
        self.l_end.setValue(caps[r].start + caps[r].duration if ok else 0.0)
        for w_ in (self.live, self.l_start, self.l_end):
            w_.setEnabled(ok)
        self._live_loading = False

    def _set_cell(self, r, col, text):
        it = self.table.item(r, col)
        if it is not None and it.text() != text:
            self._loading = True
            it.setText(text)
            self._loading = False

    def _live_typed(self):
        if self._live_loading:
            return
        r = self._live_row
        if self.win.caption_live_text(r, self.live.toPlainText()):
            caps = self.win._caption_clips()
            if 0 <= r < len(caps):
                self._set_cell(r, 2, caps[r].text)

    def _live_timed(self, *_):
        if self._live_loading:
            return
        r = self._live_row
        if self.win.caption_live_times(r, self.l_start.value(), self.l_end.value()):
            caps = self.win._caption_clips()
            if 0 <= r < len(caps):
                self._set_cell(r, 0, fmt_time(caps[r].start))
                self._set_cell(r, 1, fmt_time(caps[r].start + caps[r].duration))

    def _follow_tick(self):
        if not (self.follow.isChecked() and self.win.playing) or self.live.hasFocus():
            return
        if self.table.state() == QAbstractItemView.EditingState:
            return
        t = self.win.t
        caps = self.win._caption_clips()
        r = next((i for i, c in enumerate(caps) if c.start <= t < c.start + c.duration), -1)
        if r >= 0 and r != self.table.currentRow():
            self._no_jump = True
            self.table.setCurrentCell(r, 2)
            self.table.scrollToItem(self.table.item(r, 2))
            self._no_jump = False

    def showEvent(self, e):
        super().showEvent(e)
        self._follow_timer.start()

    def hideEvent(self, e):
        self._follow_timer.stop()
        self.win.caption_live_done()
        super().hideEvent(e)

    def _replace(self):
        n = self.win.captions_replace(self.find.text(), self.repl.text(), self.case.isChecked(), self.whole.isChecked())
        self.info.setText(f"Replaced {n} time(s)")

    def _mark(self, *_):
        q = self.find.text()
        was, self._loading = self._loading, True      # colouring a cell is not an edit
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 2)
            if it is None:
                continue
            hit = bool(q) and (q in it.text() if self.case.isChecked() else q.lower() in it.text().lower())
            it.setBackground(QColor("#5a4a1f") if hit else QColor(0, 0, 0, 0))
        self._loading = was

    def _merge(self):
        rows = self._rows()
        if rows:
            self.win.captions_merge(rows[0])

    def _split(self):
        rows = self._rows()
        if rows:
            self.win.captions_split(rows[0])

    def _delete(self):
        rows = self._rows()
        if rows:
            self.win.captions_delete(rows)

    def _case(self, i):
        if i > 0:
            self.win.captions_case(("", "upper", "lower", "sentence")[i])
        self.casecb.setCurrentIndex(0)
