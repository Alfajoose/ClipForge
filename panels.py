"""The clip settings panel (right side): sections for timing, look, motion, audio, text."""
from __future__ import annotations

from ui_base import *  # noqa: F401,F403
import ui_base as B



PROPS_STYLE = """
QTabBar::tab { padding:8px 10px; min-width:0; color:#a39d93; background:transparent;
               font-family:"IBM Plex Sans Condensed"; font-size:12px; font-weight:600;
               border:none; border-bottom:2px solid transparent; }
QTabBar::tab:selected { color:{ACCENT}; border-bottom:2px solid {ACCENT}; }
QTabBar::tab:hover { color:#ffffff; }
QFormLayout QLabel, QLabel { color:#d3d0c9; }
QDoubleSpinBox, QSpinBox, QComboBox, QLineEdit { min-height:28px; background:#292622; border:1px solid #3b3732;
               border-radius:3px; padding:0 6px; color:#f4f1ea; }
QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus, QLineEdit:focus { border-color:{ACCENT}; }
QPlainTextEdit { background:#292622; border:1px solid #3b3732; border-radius:3px; color:#f4f1ea; }
QSlider::groove:horizontal { height:3px; background:#403c36; border-radius:1px; }
QSlider::sub-page:horizontal { background:{ACCENT}; border-radius:1px; }
QSlider::handle:horizontal { width:9px; height:16px; margin:-7px 0; border-radius:2px; background:#e9e5dd; border:1px solid #14110f; }
QSlider::handle:horizontal:hover { background:#ffb27a; }
QPushButton { min-height:28px; background:#322e29; border:1px solid #3e3a34; border-radius:3px; padding:0 12px; color:#f4f1ea; }
QPushButton:hover { background:#3d3833; }
QCheckBox { color:#e7e4dd; spacing:8px; }
""".replace("{ACCENT}", ACCENT)


# =========================================================================== properties
class Section(QFrame):
    """A settings section: header (optional on/off tick, title, ↺ reset, ◇ keyframe) above a form."""

    def __init__(self, title=""):
        super().__init__()
        self.setObjectName("section")
        self.setStyleSheet("QFrame#section { border:none; border-bottom:1px solid #322e29; }")
        v = QVBoxLayout(self); v.setContentsMargins(2, 6, 2, 12); v.setSpacing(8)
        hw = QWidget(); h = QHBoxLayout(hw); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(4)
        self._h = h
        self.fold_b = QToolButton(); self.fold_b.setAutoRaise(True); self.fold_b.setFixedSize(18, 24)
        self.fold_b.setCheckable(True); self.fold_b.setChecked(True)
        self.fold_b.setToolTip("Show or hide this section")
        self.fold_b.setStyleSheet("QToolButton { color:#938b7e; font-size:11px; border:none; padding:0; }"
                                  "QToolButton:hover { color:white; }")
        self.fold_b.toggled.connect(self._folded)
        h.addWidget(self.fold_b)
        self.lbl = QLabel(); self.lbl.setStyleSheet("color:#c9c2b6;"); self.lbl.setFont(label_font(12.5))
        self.lbl.setCursor(Qt.PointingHandCursor)
        self.lbl.mousePressEvent = lambda e: self.fold_b.toggle()
        h.addWidget(self.lbl); h.addStretch(1)

        def hbtn(text, tip):
            b = QToolButton(); b.setText(text); b.setToolTip(tip); b.setAutoRaise(True); b.setFixedSize(30, 30)
            b.setStyleSheet("QToolButton { color:#938b7e; font-size:18px; border-radius:3px; }"
                            "QToolButton:hover { background:#322e29; color:white; }"
                            "QToolButton:checked { color:#ffc24a; }")
            b.setVisible(False)
            h.addWidget(b)
            return b
        self.reset_b = hbtn("", "Reset this section to its defaults")
        self.reset_b.setIcon(make_icon("reset", "#938b7e")); self.reset_b.setIconSize(QSize(18, 18))
        self.key_b = hbtn("◇", "Keyframe everything in this section at the playhead")
        self.key_b.setCheckable(True)
        self.curve_b = hbtn("∿", "Animation curves: shape how this section's keyframes move (graph editor)")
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
        self.fold_b.setText("▾")

    # sections the user folded stay folded (for every clip) until they open them again
    FOLDED = {"Light", "Detail", "Remove background", "Mask", "Green screen", "Reframe", "Effects",
              "Rotate & crop"}

    def _folded(self, open_):
        self.fold_b.setText("▾" if open_ else "▸")
        self.body.setVisible(open_)
        (Section.FOLDED.discard if open_ else Section.FOLDED.add)(self._title)

    def apply_fold(self):
        """Fold or open this section as the user last left it."""
        self.fold_b.setChecked(self._title not in Section.FOLDED)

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
        cb.setStyleSheet("QCheckBox { color:#c9c2b6; }"); cb.setFont(label_font(12.5))
        self._h.insertWidget(1, cb)
        self.lbl.setVisible(False)
        cb.toggled.connect(self.body.setEnabled)


class PropertiesPanel(QWidget):
    """Settings of the selected clip, in tabs: Edit / Audio / Look / Motion / Text."""
    changed = Signal()
    aboutToChange = Signal()
    curvesRequested = Signal(str)        # graph editor for this property
    TABS = ("Edit", "Audio", "Look", "Motion", "Text")

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(290)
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
        self.hint.setStyleSheet("color:#99968f; padding:0 6px;")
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
            self.tabs.addTab(sa, name.upper())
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
            b.setStyleSheet("QToolButton{color:#99968f;font-size:15px;} QToolButton:checked{color:#ffc24a;}")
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
        self.exact_b.setStyleSheet("color:#99968f;")
        self.exact_b.toggled.connect(self._show_exact)
        f.addRow(self.exact_b)
        lay.addWidget(g)

        g = Section("Audio"); f = g.form
        self.apreset = QComboBox(); self.apreset.addItems(["Custom", *E.AUDIO_PRESETS.keys()])
        self.apreset.setToolTip("One click sound clean-up: sets noise reduction, voice enhance, bass, treble,\n"
                                "reverb and voice effect together (volume is left alone). Change any of them\n"
                                "afterwards and this shows Custom.")
        f.addRow("Preset", self.apreset)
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
        self.dehum = QComboBox(); self.dehum.addItems(["Off", "50 Hz (Europe, Africa, Asia, Australia)",
                                                        "60 Hz (Americas, parts of Asia)"])
        self.dehum.setToolTip("Removes the low buzz from mains power (cables, lights, cheap mics).\n"
                              "Pick the mains frequency where it was recorded.")
        f.addRow("Remove hum", self.dehum)
        self.level = QCheckBox("Even out loudness")
        self.level.setToolTip("Brings quiet words up and loud ones down, so the whole clip is easy to hear")
        f.addRow("", self.level)
        self.whole_track_b = QPushButton("Use on the whole track")
        self.whole_track_b.setToolTip("Copies noise reduction, voice enhance, hum removal, levelling, effects, "
                                      "bass and treble to every clip on this clip's track")
        self.whole_track_b.clicked.connect(lambda: self.window().sound_to_track())
        f.addRow(self.whole_track_b)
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
        self.pitch, w = pct(-12, 12, "Raise or lower the voice / music in semitones, keeping its speed "
                                     "(12 = one octave). Hear it with Listen; export and smooth playback use it")
        f.addRow("Pitch", w)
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
        self.trans_max = QLabel(); self.trans_max.setObjectName("hint"); self.trans_max.setWordWrap(True)
        f.addRow("", self.trans_max)
        self._join = None
        lay.addWidget(g)
        self.trans_box = g

        g = Section("Position && size"); f = g.form
        self.pip_form = f
        self.pip_x = dspin(-50, 150, 1, 0, " %"); f.addRow("Horizontal", keyed(slid(self.pip_x), "the position", self.pip_x))
        self.pip_y = dspin(-50, 150, 1, 0, " %"); f.addRow("Vertical", keyed(slid(self.pip_y), "the position", self.pip_y))
        self.pip_s = dspin(2, 300, 5, 0, " %"); self._pip_s_row = keyed(slid(self.pip_s), "the size", self.pip_s)
        f.addRow("Size", self._pip_s_row)
        self.opac = dspin(0, 100, 5, 0, " %"); f.addRow("Opacity", keyed(slid(self.opac), "the opacity", self.opac))
        self.pip_a = dspin(-720, 720, 5, 0, "°"); f.addRow("Angle", keyed(slid(self.pip_a), "the angle", self.pip_a))
        self.pip_a.setToolTip("Turn it by any angle (clockwise). Keyframe it to spin.")
        self.blend = QComboBox()
        for k_, (label, _m) in E.BLEND_MODES.items():
            self.blend.addItem(label, k_)
        self.blend.setToolTip("How it mixes with the picture under it.\nScreen / Add: only its light shows (light "
                              "leaks, fire, glows on black).\nMultiply: only its dark shows (paper, shadows on white)."
                              "\nOverlay: adds contrast and texture.")
        f.addRow("Blend", self.blend)
        self._blend_row = self.blend
        presets = QWidget(); pg = QHBoxLayout(presets); pg.setContentsMargins(0, 0, 0, 0); pg.setSpacing(4)
        for label, vals, tip in (("Full", (50, 50, 100), "Fill the frame"),
                                 ("↖", (19, 20, 33), "Top-left corner"), ("↗", (81, 20, 33), "Top-right corner"),
                                 ("↙", (19, 80, 33), "Bottom-left corner"), ("↘", (81, 80, 33), "Bottom-right corner")):
            b = QPushButton(label); b.setToolTip(tip); b.setMinimumWidth(36)
            b.clicked.connect(lambda _=False, v=vals: self._pip_preset(*v))
            pg.addWidget(b)
        self.pip_presets = presets
        f.addRow(presets)
        self.follow_b = QPushButton(make_icon("track"), "  Follow something in the video")
        self.follow_b.setToolTip("Put it over a face or object at the playhead, then click: it moves with that thing "
                                 "to the end (position keyframes you can fix by dragging)")
        self.follow_b.clicked.connect(lambda: self.window().follow_motion())
        f.addRow(self.follow_b)
        lay.addWidget(g)
        self.pip_box = g

        g = Section("Zoom && pan"); f = g.form
        self.zoom_box = g
        self.zoom_s = dspin(100, 400, 5, 0, " %"); f.addRow("Zoom", keyed(slid(self.zoom_s), "the zoom", self.zoom_s))
        self.panx = dspin(0, 100, 5, 0, " %"); f.addRow("Pan left/right", keyed(slid(self.panx), "the pan", self.panx))
        self.pany = dspin(0, 100, 5, 0, " %"); f.addRow("Pan up/down", keyed(slid(self.pany), "the pan", self.pany))
        self.zoom_a = dspin(-720, 720, 5, 0, "°"); f.addRow("Angle", keyed(slid(self.zoom_a), "the angle", self.zoom_a))
        self.zoom_a.setToolTip("Turn the picture by any angle (clockwise); zoom in to hide the corners.\n"
                               "Keyframe it with the zoom for a spin or tilt.")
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

        g = Section("Adjustment layer"); f = g.form
        self.adj_box = g
        self.adj_amt = dspin(0, 100, 5, 0, " %")
        f.addRow("Amount", keyed(slid(self.adj_amt), "how much it changes the picture", self.adj_amt))
        self.adj_amt.setToolTip("How strongly the look and colour below apply. Keyframe it to bring the grade in "
                                "or out; the clip's fades work too.")
        aj_hint = QLabel("Changes everything on the tracks below it, for as long as it lasts. "
                         "Pick a look and colour settings below.")
        aj_hint.setWordWrap(True); aj_hint.setStyleSheet("color:#a39d93;")
        f.addRow(aj_hint)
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
        self._fill_looks()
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
        self.lut_lbl = QLabel(""); self.lut_lbl.setStyleSheet("color:#99968f;"); self.lut_lbl.setWordWrap(True)
        f.addRow("", self.lut_lbl)
        lay.addWidget(g)
        self._look_previews = LookPreviews(84, 48, 168)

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
        self.cut_lbl.setWordWrap(True); self.cut_lbl.setStyleSheet("color:#99968f;")
        f.addRow(self.cut_lbl)
        lay.addWidget(g)

        g = Section("Auto colour"); f = g.form
        self.auto_box = g
        self.auto_on = QCheckBox(); g.set_check(self.auto_on)
        self.auto_on.setToolTip("Corrects exposure, black and white points, white balance and dull colour\n"
                                "from the frame under the playhead. Your own sliders below still apply on top.")
        self.auto_amt = dspin(0, 100, 5, 0, " %"); self.auto_amt.setValue(80)
        f.addRow("Strength", slid(self.auto_amt, 1))
        self.auto_lbl = QLabel(""); self.auto_lbl.setWordWrap(True); self.auto_lbl.setStyleSheet("color:#99968f;")
        f.addRow(self.auto_lbl)
        lay.addWidget(g)

        g = Section("Colour"); f = g.form
        self.color_box = g
        self.color_on = QCheckBox(); g.set_check(self.color_on)
        self.temp = dspin(-100, 100, 1, 0); f.addRow("Temperature", slid(self.temp, 1))
        self.temp.setToolTip("Cooler (blue) ← → warmer (orange)")
        self.tint = dspin(-100, 100, 1, 0); f.addRow("Tint", slid(self.tint, 1))
        self.tint.setToolTip("Greener ← → more magenta")
        self.vib = dspin(-100, 100, 1, 0); f.addRow("Vibrance", slid(self.vib, 1))
        self.vib.setToolTip("Boosts the dull colours more than the strong ones (skin stays natural)")
        self.sat = dspin(0, 3, 0.05); f.addRow("Saturation", slid(self.sat, 100))
        self.gray = QCheckBox("Black && white"); f.addRow("", self.gray)
        lay.addWidget(g)

        g = Section("Light"); f = g.form
        self.light_box = g
        self.light_on = QCheckBox(); g.set_check(self.light_on)
        self.expo = dspin(-2, 2, 0.05); f.addRow("Exposure", slid(self.expo, 100))
        self.expo.setToolTip("In stops: +1 is twice as bright")
        self.bright = dspin(-1, 1, 0.05); f.addRow("Brightness", slid(self.bright, 100))
        self.contrast = dspin(0, 3, 0.05); f.addRow("Contrast", slid(self.contrast, 100))
        self.hi = dspin(-100, 100, 1, 0); f.addRow("Highlights", slid(self.hi, 1))
        self.sh = dspin(-100, 100, 1, 0); f.addRow("Shadows", slid(self.sh, 1))
        self.wh = dspin(-100, 100, 1, 0); f.addRow("Whites", slid(self.wh, 1))
        self.bl = dspin(-100, 100, 1, 0); f.addRow("Blacks", slid(self.bl, 1))
        lay.addWidget(g)

        g = Section("Detail"); f = g.form
        self.detail_box = g
        self.detail_on = QCheckBox(); g.set_check(self.detail_on)
        self.sharp = dspin(0, 100, 1, 0); f.addRow("Sharpen", slid(self.sharp, 1))
        self.vig = dspin(0, 100, 1, 0); f.addRow("Vignette", slid(self.vig, 1))
        self.vig.setToolTip("Darkens the corners to pull the eye to the middle")
        hint = QLabel("Sharpen shows when paused and in the export.")
        hint.setWordWrap(True); hint.setStyleSheet("color:#99968f;")
        f.addRow(hint)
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
        self.tfont = QComboBox(); f.addRow("Font", self.tfont)
        self.tfont.setMaxVisibleItems(18)
        self._fill_fonts()
        self.tbold = QCheckBox("Bold"); f.addRow("", self.tbold)
        self.toutline = QSpinBox(); self.toutline.setRange(0, 20); self.toutline.setSuffix(" px")
        self.toutline.setKeyboardTracking(False); f.addRow("Outline", self.toutline)
        self.tshadow = QCheckBox("Drop shadow"); f.addRow("", self.tshadow)
        self.tanim = QComboBox(); self.tanim.addItems(E.TEXT_ANIMS.keys()); f.addRow("Animation", self.tanim)
        self.tout = QComboBox(); self.tout.addItems(E.TEXT_OUTS.keys()); f.addRow("Exit", self.tout)
        self.tloop = QComboBox(); self.tloop.addItems(E.TEXT_LOOPS.keys()); f.addRow("While on screen", self.tloop)
        self.tfx = QComboBox(); self.tfx.addItems(E.CAPTION_FX.keys())
        self.tfx.setToolTip("Word by word: the words light up, pop in or bounce as they're spoken "
                            "(auto captions know when each word is said; typed text is spread evenly)")
        f.addRow("Word effect", self.tfx)
        self.thl = QPushButton(); self.thl.clicked.connect(self._pick_hl)
        self.thl.setToolTip("Colour of the spoken word, the box behind it and emphasised words")
        f.addRow("Highlight", self.thl)
        self.text_only = [self.tfont, self.tbold, self.toutline, self.tshadow, self.tanim, self.tout, self.tloop,
                          self.tfx, self.thl]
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
            "Look": [self.adj_box, self.look_box, self.auto_box, self.color_box, self.light_box, self.detail_box, self.cut_box, self.mask_box, self.key_box],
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
              self.fx_box: (("voice_fx", "pitch", "reverb", "bass", "treble"), (), ()),
              self.mask_box: (("mask", "mask_mode", "mask_x", "mask_y", "mask_w", "mask_h",
                               "mask_amount", "mask_feather"), ("mask_x", "mask_y"), (self.mask_x, self.mask_y)),
              self.cut_box: (("bg_remove", "bg_color"), (), ()),
              self.reframe_box: (("reframe", "reframe_x", "reframe_y"), ("rx", "ry"), (self.rf_x, self.rf_y)),
              self.audio_box: (("volume", "muted", "denoise", "voice_enhance", "dehum", "level"), ("volume",), (self.vol,)),
              self.fade_box: (("fade_in", "fade_out"), (), ()),
              self.trans_box: (("transition", "transition_duration"), (), ()),
              self.pip_box: (("pip_x", "pip_y", "pip_scale", "opacity", "angle"), ("x", "y", "scale", "opacity", "angle"),
                             (self.pip_x, self.pip_y, self.pip_s, self.opac, self.pip_a)),
              self.zoom_box: (("zoom", "pan_x", "pan_y", "angle"), ("scale", "x", "y", "angle"),
                              (self.zoom_s, self.panx, self.pany, self.zoom_a)),
              self.look_box: (("filter", "filter_strength", "lut_path"), (), ()),
              self.adj_box: (("opacity",), ("opacity",), (self.adj_amt,)),
              self.key_box: (("chroma_key", "key_color", "key_similarity", "key_blend"), (), ()),
              self.auto_box: (("auto_color", "auto_vals"), (), ()),
              self.color_box: (("temperature", "tint", "vibrance", "saturation", "grayscale", "color_on"), (), ()),
              self.light_box: (("exposure", "brightness", "contrast", "highlights", "shadows", "whites", "blacks",
                                "light_on"), (), ()),
              self.detail_box: (("sharpen", "vignette", "detail_on"), (), ()),
              self.transform_box: (("rotation", "flip_h", "crop_l", "crop_r", "crop_t", "crop_b"), (), ()),
              self.title_box: (("font", "bold", "outline", "shadow", "text_anim", "text_size", "text_color", "text_box",
                                "text_out", "text_loop", "cap_fx", "hl_color", "emph"),
                               (), ())}
        for sec, (fields, props, widgets) in S_.items():
            sec.fields, sec.kf_props, sec.kf_widgets = fields, props, widgets
            sec.reset_b.setVisible(True)
            sec.reset_b.clicked.connect(lambda _=False, x=sec: self._reset_section(x))
            if widgets:
                sec.key_b.setVisible(True)
                sec.key_b.clicked.connect(lambda _=False, x=sec: self._section_key(x))
                sec.curve_b.clicked.connect(lambda _=False, x=sec: self._section_curves(x))
        self.sections = list(S_)

        for w_ in (self.temp, self.tint, self.vib, self.expo, self.hi, self.sh, self.wh, self.bl, self.sharp, self.vig):
            w_.valueChanged.connect(self._commit)
        for w_ in (self.color_on, self.light_on, self.detail_on):
            w_.toggled.connect(self._commit)
        self.auto_on.toggled.connect(self._auto_toggled)
        self.auto_amt.valueChanged.connect(self._commit)
        for s in (self.in_s, self.out_s, self.speed, self.fin, self.fout, self.bright, self.contrast, self.sat,
                  self.start_s, self.pip_x, self.pip_y, self.pip_s, self.opac):
            s.valueChanged.connect(self._commit)
        self.tsize.valueChanged.connect(self._commit)
        self.vol.valueChanged.connect(self._commit)
        for w in (self.zoom_s, self.panx, self.pany, self.zoom_a, self.pip_a, self.adj_amt):
            w.valueChanged.connect(self._commit)
        self.fstrength.valueChanged.connect(self._commit)
        for w in (self.pitch, self.reverb, self.bass, self.treble, self.mask_x, self.mask_y, self.mask_w, self.mask_h,
                  self.mask_amt, self.mask_feather):
            w.valueChanged.connect(self._commit)
        for w in (self.ramp, self.voice_fx, self.mask_shape, self.mask_mode, self.cut_fill, self.blend):
            w.currentIndexChanged.connect(self._commit)
        self.cut_on.toggled.connect(self._commit)
        self.rf_on.toggled.connect(self._commit)
        self.rf_x.valueChanged.connect(self._commit); self.rf_y.valueChanged.connect(self._commit)
        self.denoise.valueChanged.connect(self._commit)
        self.apreset.activated.connect(self._apply_audio_preset)
        self.enhance.toggled.connect(self._commit)
        self.dehum.currentIndexChanged.connect(self._commit)
        self.level.toggled.connect(self._commit)
        self.key_on.toggled.connect(self._commit)
        self.key_sim.valueChanged.connect(self._commit)
        self.key_blend.valueChanged.connect(self._commit)
        self.looks.currentItemChanged.connect(lambda *_: self._commit())
        for c in (self.mute, self.gray, self.flip, self.tbox, self.tbold, self.tshadow):
            c.toggled.connect(self._commit)
        self.tfont.currentIndexChanged.connect(self._commit)
        self.tanim.currentIndexChanged.connect(self._commit)
        for w_ in (self.tout, self.tloop, self.tfx):
            w_.currentIndexChanged.connect(self._commit)
        self.toutline.valueChanged.connect(self._commit)
        self.rot.currentIndexChanged.connect(self._commit)
        self.trans.currentIndexChanged.connect(self._commit)
        self.trans_d.valueChanged.connect(self._commit)
        self.tpos.currentIndexChanged.connect(self._commit)
        self._text_timer = QTimer(self, singleShot=True, interval=350, timeout=self._commit)
        self.text.textChanged.connect(self._text_timer.start)
        self._last_snap = 0.0
        # long combo entries ("Automatic (matches the entrance)") must not widen the panel past its edge
        for cb in self.findChildren(QComboBox):
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(8)
        for sec in self.findChildren(Section):
            sec.apply_fold()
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

    def _apply_audio_preset(self, _i=0):
        name = self.apreset.currentText()
        vals = E.AUDIO_PRESETS.get(name)
        if not vals or not self.clip:
            return
        self._loading = True              # set every control, then save them in one go (one undo step)
        self.denoise.setValue(int(round(vals["denoise"] * 100)))
        self.denoise_lbl.setText("Off" if vals["denoise"] <= 0 else f"{int(round(vals['denoise'] * 100))}%")
        self.enhance.setChecked(vals["voice_enhance"])
        self.bass.setValue(int(round(vals["bass"]))); self.treble.setValue(int(round(vals["treble"])))
        self.reverb.setValue(int(round(vals["reverb"] * 100)))
        self.voice_fx.setCurrentText(vals["voice_fx"])
        self._loading = False
        self._last_snap = 0.0
        self._commit()
        self._last_snap = 0.0             # the next change is its own undo step

    def _pick_color(self):
        if not self.clip:
            return
        c = QColorDialog.getColor(QColor(self.clip.text_color), self, "Text color")
        if c.isValid():
            self.aboutToChange.emit()
            self.clip.text_color = c.name()
            self._style_color()
            self.changed.emit()

    def _pick_hl(self):
        if not self.clip:
            return
        c = QColorDialog.getColor(QColor(self.clip.hl_color), self, "Highlight colour")
        if c.isValid():
            self.aboutToChange.emit()
            self.clip.hl_color = c.name()
            self._style_color()
            self.changed.emit()

    def _style_color(self):
        col = self.clip.text_color if self.clip else "#ffffff"
        self.tcolor.setText(col)
        self.tcolor.setStyleSheet(f"background:{col}; color:{'#000' if QColor(col).lightness() > 128 else '#fff'};")
        hc = self.clip.hl_color if self.clip else "#ffd84a"
        self.thl.setText(hc)
        self.thl.setStyleSheet(f"background:{hc}; color:{'#000' if QColor(hc).lightness() > 128 else '#fff'};")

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
        adj = where == "adjust"
        kind = clip.kind if clip is not None else ""
        visible = {
            "Edit": True,
            "Audio": where == "audio" or (where in ("main", "overlay") and kind not in ("image", "text", "adjust")
                                          and (clip is None or clip.has_audio)),     # nothing to set on a silent clip
            "Look": (where in ("main", "overlay") and kind in ("video", "image")) or adj,
            "Motion": where in ("main", "overlay", "text") and kind != "audio",
            "Text": where not in ("audio", "adjust"),
        }
        self._loading = True
        for i, name in enumerate(self.TABS):
            self.tabs.setTabVisible(i, visible[name])
        self.tabs.setTabText(self.TABS.index("Text"), "TEXT" if is_text else "CAPTION")
        want = ("Text" if is_text and prev_where != "text" else
                "Look" if adj and prev_where != "adjust" else self._want_tab)
        if not visible.get(want):
            want = "Text" if is_text else "Edit"
        self.tabs.setCurrentIndex(self.TABS.index(want))
        self._loading = False
        self.tabs.setVisible(clip is not None)
        self.hint.setVisible(clip is None)
        self.transform_box.setVisible(where in ("main", "overlay") and kind in ("video", "image"))
        self.fade_box.setVisible(True)
        self.pip_box.setVisible(where in ("overlay", "text"))
        self.pip_form.setRowVisible(self.blend, where == "overlay")
        self.pip_form.setRowVisible(self._pip_s_row, not is_text)
        self.pip_form.setRowVisible(self.pip_presets, not is_text)
        jf = getattr(self.window(), "current_join", None)
        self._join = jf() if jf else None
        self.trans_box.setVisible(self._join is not None)
        for b_ in (self.auto_box, self.color_box, self.light_box, self.detail_box):
            b_.setVisible(where not in ("audio", "text"))
        self.zoom_box.setVisible(where == "main")
        self.look_box.setVisible(where in ("main", "overlay", "adjust"))
        self.adj_box.setVisible(adj)
        self.key_box.setVisible(where == "overlay")
        self.title_box.setVisible(where not in ("audio", "adjust"))
        self.title_box.setTitle("Text" if is_text else "Title / caption")
        self.audio_box.setVisible(not is_text and not adj)
        self.fx_box.setVisible(not is_text and not adj)
        self.mask_box.setVisible(where in ("main", "overlay"))
        self.cut_box.setVisible(where in ("main", "overlay") and kind in ("video", "image"))
        self.reframe_box.setVisible(where == "main" and kind in ("video", "image"))
        self.cut_box.form.setRowVisible(self.cut_fill, where == "main")
        self.title_form.setRowVisible(self.tpos, not is_text)
        for w in self.text_only:
            self.title_form.setRowVisible(w, is_text)
        self.timing_form.setRowVisible(self.start_s, where != "main")
        self.timing_form.setRowVisible(self.speed, not is_text and kind not in ("image", "adjust"))
        self.timing_form.setRowVisible(self.ramp, not is_text and kind not in ("image", "adjust"))
        self.timing_form.setRowVisible(self.exact_b, not is_text and not adj)
        self._show_exact(self.exact_b.isChecked())
        lbl = self.timing_form.labelForField(self.out_s)
        if lbl is not None:
            lbl.setText("Length" if is_text or adj else "End (out)")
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
        self.pitch.setValue(int(round(getattr(clip, "pitch", 0.0))))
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
        for w_, f_ in ((self.temp, "temperature"), (self.tint, "tint"), (self.vib, "vibrance"), (self.expo, "exposure"),
                       (self.hi, "highlights"), (self.sh, "shadows"), (self.wh, "whites"), (self.bl, "blacks"),
                       (self.sharp, "sharpen"), (self.vig, "vignette")):
            w_.setValue(getattr(clip, f_))
        for w_, f_ in ((self.color_on, "color_on"), (self.light_on, "light_on"), (self.detail_on, "detail_on")):
            w_.setChecked(getattr(clip, f_))
        self.auto_on.setChecked(clip.auto_color > 0)
        self.auto_amt.setValue(int(round((clip.auto_color or 0.8) * 100)))
        self.auto_box.body.setEnabled(clip.auto_color > 0)
        self._auto_label(clip)
        self.rot.setCurrentIndex((clip.rotation // 90) % 4)
        self.flip.setChecked(clip.flip_h)
        self.trans.setCurrentText(E.TRANSITION_LABEL.get(clip.transition, "None (cut)"))
        if self._join is not None:
            # the length can't be more than half of the shorter clip: say so instead of quietly capping it
            mx = max(0.1, round(self._join[1] - 0.005, 2))
            self.trans_d.setMaximum(mx)
            self.trans_max.setText(f"Up to {mx:.2f} s here (half of the shorter clip). "
                                   "Drag the ends of the transition on the timeline to change it.")
        self.trans_d.setValue(min(clip.transition_duration, self.trans_d.maximum()))
        self.start_s.setValue(clip.start)
        self.pip_x.setValue(clip.pip_x * 100); self.pip_y.setValue(clip.pip_y * 100)
        self.pip_s.setValue(clip.pip_scale * 100); self.opac.setValue(clip.opacity * 100)
        self.pip_a.setValue(clip.angle); self.zoom_a.setValue(clip.angle)
        self.blend.setCurrentIndex(max(0, self.blend.findData(getattr(clip, "blend", "normal"))))
        self.adj_amt.setValue(clip.opacity * 100)
        if where == "audio":
            self.audio_box.setEnabled(True)
        if self.text.toPlainText() != clip.text:
            self.text.setPlainText(clip.text)
        self.tsize.setValue(clip.text_size); self.tpos.setCurrentText(clip.text_pos)
        self.tbox.setChecked(clip.text_box)
        self.tfont.setCurrentText(clip.font); self.tbold.setChecked(clip.bold)
        self.toutline.setValue(clip.outline); self.tshadow.setChecked(clip.shadow)
        self.tanim.setCurrentText(next((k for k, v in E.TEXT_ANIMS.items() if v == clip.text_anim), "None"))
        self.tout.setCurrentText(next((k for k, v in E.TEXT_OUTS.items() if v == clip.text_out), "None"))
        self.tloop.setCurrentText(next((k for k, v in E.TEXT_LOOPS.items() if v == clip.text_loop), "None"))
        self.tfx.setCurrentText(next((k for k, v in E.CAPTION_FX.items() if v == clip.cap_fx), "None"))
        self._style_color()
        self.len_lbl.setText(fmt_time(clip.duration) if self.clip else "-")
        self.denoise.setValue(int(round(clip.denoise * 100)))
        self.denoise_lbl.setText("Off" if clip.denoise <= 0 else f"{int(round(clip.denoise * 100))}%")
        self.enhance.setChecked(clip.voice_enhance)
        self.dehum.setCurrentIndex({50: 1, 60: 2}.get(int(getattr(clip, "dehum", 0) or 0), 0))
        self.level.setChecked(bool(getattr(clip, "level", False)))
        self.apreset.setCurrentText(E.audio_preset_of(clip))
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

    # ---- content that packs can add to
    def _fill_looks(self):
        self.looks.clear()
        for name in E.FILTERS:
            it = QListWidgetItem(name); it.setData(Qt.UserRole, name)
            it.setTextAlignment(Qt.AlignHCenter)
            self.looks.addItem(it)

    def _fill_fonts(self):
        self.tfont.clear()
        self.tfont.addItems(E.TEXT_FONTS.keys())
        for i, family in enumerate(E.TEXT_FONTS):     # each font shown in its own typeface
            self.tfont.setItemData(i, QFont(family, 11), Qt.FontRole)

    def fill_content(self):
        """Rebuild the transition, look and font choices after content packs change (nothing is edited)."""
        was = self._loading
        self._loading = True
        for w in (self.looks, self.tfont, self.trans):
            w.blockSignals(True)
        try:
            self._fill_looks()
            self._fill_fonts()
            self.trans.clear()
            self.trans.addItems(E.TRANSITIONS.keys())
        finally:
            for w in (self.looks, self.tfont, self.trans):
                w.blockSignals(False)
            self._loading = was

    # ---- keyframes
    def _kf_map(self):
        """widget -> (property, widget->value, value->widget) for the current kind of clip."""
        pct = (lambda v: v / 100.0, lambda v: v * 100.0)
        deg = (lambda v: float(v), lambda v: float(v))
        m = {self.vol: ("volume",) + pct}
        if self.where == "overlay":
            m.update({self.pip_x: ("x",) + pct, self.pip_y: ("y",) + pct,
                      self.pip_s: ("scale",) + pct, self.opac: ("opacity",) + pct, self.pip_a: ("angle",) + deg})
        elif self.where == "text":
            m = {self.pip_x: ("x",) + pct, self.pip_y: ("y",) + pct, self.opac: ("opacity",) + pct,
                 self.pip_a: ("angle",) + deg}
        elif self.where == "main":
            m.update({self.zoom_s: ("scale",) + pct, self.panx: ("x",) + pct, self.pany: ("y",) + pct,
                      self.zoom_a: ("angle",) + deg})
        elif self.where == "adjust":
            m = {self.adj_amt: ("opacity",) + pct}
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
        if prop == "angle":
            return c.angle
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

    def _auto_label(self, c):
        names = {"exposure": "exposure", "blacks": "blacks", "whites": "whites", "temperature": "temperature",
                 "tint": "tint", "vibrance": "vibrance"}
        if c.auto_color > 0 and c.auto_vals:
            parts = [f"{names[k]} {v:+g}" for k, v in c.auto_vals.items() if k in names]
            self.auto_lbl.setText("Corrected: " + (", ".join(parts) if parts else "this picture already looks right"))
        else:
            self.auto_lbl.setText("Tick to correct the colour of this clip automatically.")

    def _auto_toggled(self, on):
        if self._loading or self.clip is None:
            return
        c = self.clip
        if on and not c.auto_vals:
            fn = getattr(self.window(), "auto_color_values_for", None)
            vals = fn(c) if fn else {}
            self.aboutToChange.emit()
            c.auto_vals = vals or {"_none": 0.0}
            c.auto_color = self.auto_amt.value() / 100.0
            self.auto_box.body.setEnabled(True)
            self._auto_label(c)
            self.changed.emit()
            return
        self.auto_box.body.setEnabled(on)
        self._commit()
        self._auto_label(c)

    def _reset_section(self, sec):
        c = self.clip
        if c is None:
            return
        d = E.Clip.text_clip() if c.kind == "text" else E.Clip(path="", kind=c.kind)
        props = set(sec.kf_props) if c.kind != "text" or sec is not self.pip_box else {"x", "y", "opacity", "angle"}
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

    def _section_curves(self, sec):
        m = self._kf_map() if self.clip else {}
        props = [m[w][0] for w in sec.kf_widgets if w in m and E.has_kf(self.clip, m[w][0])]
        if props:
            self.curvesRequested.emit(props[0])

    def _sync_section_keys(self):
        m = self._kf_map() if self.clip else {}
        for sec in getattr(self, "sections", []):
            ws = [w for w in sec.kf_widgets if w in m]
            sec.key_b.setVisible(bool(ws))
            on = bool(ws) and all(E.has_kf(self.clip, m[w][0]) and self._key_at(m[w][0]) >= 0 for w in ws)
            any_k = bool(ws) and any(E.has_kf(self.clip, m[w][0]) for w in ws)
            sec.key_b.setChecked(on)
            sec.key_b.setText("◆" if any_k else "◇")
            sec.curve_b.setVisible(any_k)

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
        """Small previews of every look on the frame under the playhead, made in the background."""
        if clip is None or self.where not in ("main", "overlay") or clip.kind not in ("video", "image"):
            return
        items = {self.looks.item(i).data(Qt.UserRole): self.looks.item(i) for i in range(self.looks.count())}

        def show(name, icon):
            it = items.get(name)
            if it is not None:
                try:
                    it.setIcon(icon if icon is not None else QIcon())
                except RuntimeError:
                    pass
        self._look_previews.request(clip, LookPreviews.frame_time(clip, self.local_t), list(items), show)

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
        c.pitch = float(self.pitch.value())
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
        c.dehum = (0, 50, 60)[self.dehum.currentIndex()]
        c.level = self.level.isChecked()
        self.denoise_lbl.setText("Off" if c.denoise <= 0 else f"{self.denoise.value()}%")
        c.fade_in, c.fade_out = self.fin.value(), self.fout.value()
        c.brightness, c.contrast, c.saturation = self.bright.value(), self.contrast.value(), self.sat.value()
        c.grayscale = self.gray.isChecked()
        c.temperature, c.tint, c.vibrance = self.temp.value(), self.tint.value(), self.vib.value()
        c.exposure, c.highlights, c.shadows = self.expo.value(), self.hi.value(), self.sh.value()
        c.whites, c.blacks, c.sharpen, c.vignette = self.wh.value(), self.bl.value(), self.sharp.value(), self.vig.value()
        c.color_on, c.light_on, c.detail_on = (self.color_on.isChecked(), self.light_on.isChecked(),
                                               self.detail_on.isChecked())
        c.auto_color = self.auto_amt.value() / 100.0 if self.auto_on.isChecked() and c.auto_vals else 0.0
        c.rotation = self.rot.currentIndex() * 90
        c.flip_h = self.flip.isChecked()
        kind = E.TRANSITIONS.get(self.trans.currentText(), "none")
        if self.where == "main":
            c.transition = kind
            c.transition_duration = self.trans_d.value()
        else:
            c.start = self.start_s.value()
            j = self._join
            if j is not None and j[0][0] >= 0 and (kind != "none" or c.transition not in ("", "none")):
                pr = self.window().project
                ti, i = j[0]
                if i + 1 < len(pr.tracks[ti].clips) and pr.tracks[ti].clips[i] is c:
                    pr.set_track_transition(ti, i, kind, self.trans_d.value())
        if self.where in ("overlay", "text"):
            if self.pip_x not in keyed: c.pip_x = self.pip_x.value() / 100
            if self.pip_y not in keyed: c.pip_y = self.pip_y.value() / 100
            if self.opac not in keyed: c.opacity = self.opac.value() / 100
            if self.pip_a not in keyed: c.angle = self.pip_a.value()
        if self.where == "overlay":
            if self.pip_s not in keyed: c.pip_scale = self.pip_s.value() / 100
            c.blend = self.blend.currentData() or "normal"
        if self.where == "adjust" and self.adj_amt not in keyed:
            c.opacity = self.adj_amt.value() / 100
        if self.where in ("main", "overlay", "adjust"):
            it = self.looks.currentItem()
            c.filter = it.data(Qt.UserRole) if it else "None"
            c.filter_strength = self.fstrength.value() / 100.0
            self.fstrength_lbl.setText(f"{self.fstrength.value()}%")
        if self.where == "main":
            if self.zoom_s not in keyed: c.zoom = self.zoom_s.value() / 100
            if self.panx not in keyed: c.pan_x = self.panx.value() / 100
            if self.pany not in keyed: c.pan_y = self.pany.value() / 100
            if self.zoom_a not in keyed: c.angle = self.zoom_a.value()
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
            c.text_out = E.TEXT_OUTS.get(self.tout.currentText(), "auto")
            c.text_loop = E.TEXT_LOOPS.get(self.tloop.currentText(), "none")
            c.cap_fx = E.CAPTION_FX.get(self.tfx.currentText(), "")
        c.text = self.text.toPlainText()
        c.text_size = self.tsize.value()
        c.text_pos = self.tpos.currentText()
        c.text_box = self.tbox.isChecked()
        self.len_lbl.setText(fmt_time(c.duration))
        self.apreset.setCurrentText(E.audio_preset_of(c))
        self.changed.emit()


# =========================================================================== export dialog
