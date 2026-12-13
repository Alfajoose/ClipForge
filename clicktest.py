"""Click test: opens every menu, clicks every button and moves every control in the real window, and fails if
anything crashes. Pop-up windows are opened and closed straight away (so their set-up code runs too), file
pickers return nothing and questions are answered "Cancel", so it runs unattended.

Run on its own with `ClipForge.exe --clicktest`; the self-test runs it at the end as well."""
import os
import sys
import time
import traceback

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices, QColor
from PySide6.QtWidgets import (QMenu, QDialog, QMessageBox, QFileDialog, QInputDialog, QColorDialog, QFontDialog,
                               QAbstractButton, QAbstractSlider, QAbstractSpinBox, QSpinBox, QDoubleSpinBox,
                               QComboBox, QWidgetAction)

import engine as E

# never clicked: they would close the app, start an update or need the internet
SKIP = ("quit", "exit", "restart", "update now", "check for update", "install update", "close clipforge",
        "download", "report a bug on", "open github",
        # long processing jobs (AI cut-out, stabilizing, tracking…): their windows are tested, not a full run
        "remove background", "remove the background", "stabiliz", "reframe", "follow something", "track motion",
        "export now", "start export", "start the queue")
TIME_LIMIT = 900.0


def _label(a) -> str:
    t = a.text() if hasattr(a, "text") else ""
    t = t.replace("&&", "\0").replace("&", "").replace("\0", "&").split("\t")[0].strip()
    return t or (a.toolTip() if hasattr(a, "toolTip") else "") or a.objectName() or type(a).__name__


class ClickTest:
    def __init__(self, app, win, work, log):
        self.app, self.win, self.work, self.log = app, win, work, log
        self.failures = []
        self.menus = []           # menus that were "shown" (QMenu.exec) and are waiting to be explored
        self.where = ""
        self.count = {"menu items": 0, "buttons": 0, "controls": 0, "windows": 0}
        self.t0 = time.monotonic()
        self._seen_err = set()

    # ------------------------------------------------------------ patches
    def patch(self):
        ct = self
        self._saved = []

        def put(obj, name, value):
            self._saved.append((obj, name, obj.__dict__.get(name, None) if isinstance(obj, type) else None,
                                name in obj.__dict__ if isinstance(obj, type) else False))
            setattr(obj, name, value)

        def dialog_exec(dlg, *a, **k):
            ct.count["windows"] += 1
            try:
                dlg.show()
                ct.pump(0.03)
                ct.poke_window(dlg)
            finally:
                try:
                    dlg.reject() if isinstance(dlg, QDialog) else dlg.close()
                except RuntimeError:
                    pass
            return 0

        def question(*a, **k):
            btns = a[3] if len(a) > 3 else k.get("buttons", QMessageBox.Yes | QMessageBox.No)
            try:
                if btns & QMessageBox.Cancel:
                    return QMessageBox.Cancel
            except TypeError:
                pass
            return QMessageBox.No

        # QMenu.exec can't be replaced in PySide, so catch each menu the moment it appears and close it
        from PySide6.QtCore import QObject, QEvent, QTimer

        class MenuCatcher(QObject):
            def eventFilter(self, obj, ev):
                if ev.type() == QEvent.Show and isinstance(obj, QMenu) and obj.isWindow():
                    if obj not in ct.menus:
                        ct.menus.append(obj)
                    QTimer.singleShot(0, obj.hide)
                return False
        self._catcher = MenuCatcher()
        self.app.installEventFilter(self._catcher)
        for cls in (QDialog, QMessageBox, QFileDialog, QInputDialog, QColorDialog, QFontDialog):
            put(cls, "exec", dialog_exec)
            put(cls, "exec_", dialog_exec)
        put(QMessageBox, "question", staticmethod(question))
        for n in ("information", "warning", "critical", "about"):
            put(QMessageBox, n, staticmethod(lambda *a, **k: QMessageBox.Ok))
        put(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: ("", "")))
        put(QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: ([], "")))
        put(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: ("", "")))
        put(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))
        put(QInputDialog, "getText", staticmethod(lambda *a, **k: ("", False)))
        put(QInputDialog, "getMultiLineText", staticmethod(lambda *a, **k: ("", False)))
        put(QInputDialog, "getInt", staticmethod(lambda *a, **k: (0, False)))
        put(QInputDialog, "getDouble", staticmethod(lambda *a, **k: (0.0, False)))
        put(QInputDialog, "getItem", staticmethod(lambda *a, **k: ("", False)))
        put(QColorDialog, "getColor", staticmethod(lambda *a, **k: QColor()))
        put(QDesktopServices, "openUrl", staticmethod(lambda *a, **k: True))
        if hasattr(os, "startfile"):
            put(os, "startfile", lambda *a, **k: None)
        self._hook = sys.excepthook
        sys.excepthook = self.on_error

    def unpatch(self):
        for obj, name, old, had in reversed(self._saved):
            if isinstance(obj, type):
                if had:
                    setattr(obj, name, old)
                else:
                    try:
                        delattr(obj, name)
                    except AttributeError:
                        pass
            else:
                setattr(obj, name, old)
        sys.excepthook = self._hook
        self.app.removeEventFilter(self._catcher)

    def on_error(self, et, ev, tb):
        text = "".join(traceback.format_exception(et, ev, tb))
        self.fail(text)

    def fail(self, text):
        last = text.strip().splitlines()[-1] if text.strip() else "?"
        key = (self.where, last)
        if key in self._seen_err:
            return
        self._seen_err.add(key)
        self.failures.append(f"{self.where}: {last}")
        self.log(f"CLICKTEST FAIL  {self.where}\n{text}")

    # ------------------------------------------------------------ helpers
    def pump(self, secs=0.0):
        end = time.monotonic() + secs
        while True:
            self.app.processEvents()
            if time.monotonic() >= end:
                break
            time.sleep(0.005)

    def out_of_time(self):
        return time.monotonic() - self.t0 > TIME_LIMIT

    def tidy(self):
        """After a click: stop playback, close any windows it opened, forget unexplored menus."""
        w = self.win
        try:
            if getattr(w, "playing", False):
                w.pause()
        except Exception:
            self.fail(traceback.format_exc())
        for top in self.app.topLevelWidgets():
            if top is w or isinstance(top, QMenu) or not top.isVisible():
                continue
            try:
                top.close()
            except RuntimeError:
                pass
        st = getattr(w, "_bg_state", None)
        if st and not st.get("done"):
            st["cancel"] = True
            end = time.monotonic() + 20
            while not st.get("done") and time.monotonic() < end:
                self.pump(0.02)
        self.pump(0.01)

    def run(self, where, fn):
        self.where = where
        try:
            fn()
        except Exception:
            self.fail(traceback.format_exc())
        self.pump(0.01)

    def reset(self, sel=None):
        w = self.win
        try:
            w._restore(self.base)
            w.timeline.multi = []
            w.timeline.sel = sel
            w.timeline.selectionChanged.emit()
            w.dirty = False
        except Exception:
            self.fail("reset: " + traceback.format_exc())
        self.pump(0.01)

    # ------------------------------------------------------------ the project everything is tried on
    def build(self):
        w = self.win
        ff = E.find_ffmpeg()
        vid, img, mus = (os.path.join(self.work, n) for n in ("ct_clip.mp4", "ct_photo.png", "ct_music.wav"))
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25", "-f", "lavfi",
                     "-i", "sine=f=440", "-t", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", vid])
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "mandelbrot=size=400x300", "-frames:v", "1", img])
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i",
                     "aevalsrc='0.8*sin(2*PI*80*t)*exp(-30*mod(t\\,0.5))':s=44100:d=8", mus])
        w.dirty = False
        w.new_project()
        w.add_to_timeline([vid, img, vid])
        p = w.project
        if len(p.clips) >= 2:
            w.timeline.select_clips([p.clips[0]])
        p.music_path = mus
        w.add_text()
        if w.sticker_list.count():
            w.add_sticker(w.sticker_list.item(0).data(Qt.UserRole))
        ti = w.add_track("audio", snapshot=False)
        w.add_to_track([mus], ti, 0.0)
        w.place_captions([(0.2, 0.6, "hello"), (0.7, 1.2, "click"), (1.3, 1.9, "test")], "Karaoke yellow", "en",
                         emoji=False)
        c0 = p.clips[0]
        c0.keyframes = {"scale": [[0.0, 1.0], [1.0, 1.2]]}
        p.markers = [1.0, 2.0]
        w._refresh_all()
        self.pump(0.2)
        self.base = p.to_dict()
        self.refs = self.all_refs()
        self.log(f"CLICKTEST project: {len(p.clips)} main clips, {len(p.tracks)} tracks, refs {self.refs}")

    def all_refs(self):
        p = self.win.project
        refs = [(-1, i) for i in range(len(p.clips))]
        for ti, t in enumerate(p.tracks):
            refs += [(ti, i) for i in range(len(t.clips))]
        return refs

    def ref_kinds(self):
        """One clip of each kind (video, photo, text, audio…), plus 'nothing selected'."""
        out, seen = [None], set()
        for r in self.refs:
            c = self.win.timeline.clip_of(r)
            k = (c.kind, r[0] == -1) if c is not None else None
            if c is not None and k not in seen:
                seen.add(k)
                out.append(r)
        return out

    # ------------------------------------------------------------ menus
    @staticmethod
    def leaves(menu, path=()):
        menu.aboutToShow.emit()
        out = []
        for i, a in enumerate(menu.actions()):
            if a.isSeparator() or isinstance(a, QWidgetAction):
                continue
            if a.menu() is not None:
                out += ClickTest.leaves(a.menu(), path + (i,))
            else:
                out.append(path + (i,))
        return out

    @staticmethod
    def resolve(menu, path):
        m, names = menu, []
        for k, i in enumerate(path):
            if k:
                m.aboutToShow.emit()
            acts = m.actions()
            if i >= len(acts):
                return None, ""
            a = acts[i]
            names.append(_label(a))
            if k < len(path) - 1:
                m = a.menu()
                if m is None:
                    return None, ""
        return a, " › ".join(names)

    def trigger(self, a, name, depth):
        if a is None or not a.isEnabled() or any(s in name.lower() for s in SKIP):
            return
        self.count["menu items"] += 1
        self.menus.clear()
        a.trigger()
        self.pump(0.01)
        if depth > 0:
            spawned, self.menus = self.menus[:], []
            for m in spawned:                       # a menu item that opens another menu
                for path in self.leaves(m)[:40]:
                    sub, sname = self.resolve(m, path)
                    self.run(f"{self.where} › {sname}", lambda s=sub, n=sname: self.trigger(s, n, 0))
        self.menus.clear()

    def explore(self, where, open_menu, sel=None, depth=1):
        """open_menu() shows a menu (or returns one). Every item in it is tried, each on a fresh project."""
        if self.out_of_time():
            return
        self.reset(sel)
        self.menus.clear()
        self.where = where
        m = None
        try:
            m = open_menu()
        except Exception:
            self.fail(traceback.format_exc())
        m = m if isinstance(m, QMenu) else (self.menus[0] if self.menus else None)
        self.menus.clear()
        if m is None:
            return
        paths = self.leaves(m)
        for path in paths:
            if self.out_of_time():
                return
            self.reset(sel)
            self.where = where
            try:
                m2 = open_menu()
            except Exception:
                self.fail(traceback.format_exc())
                return
            m2 = m2 if isinstance(m2, QMenu) else (self.menus[0] if self.menus else None)
            self.menus.clear()
            if m2 is None:
                return
            a, name = self.resolve(m2, path)
            self.run(f"{where} › {name}", lambda a=a, name=name: self.trigger(a, name, depth))
            self.tidy()

    def menubar(self):
        mb = self.win.menuBar()
        for top in mb.actions():
            if top.menu() is None:
                continue
            m = top.menu()
            self.explore("Menu " + _label(top), lambda m=m: m, sel=self.refs[0] if self.refs else None)

    def context_menus(self):
        w, tl = self.win, self.win.timeline
        for r in self.ref_kinds():
            if r is None:
                continue
            c = tl.clip_of(r)
            self.explore(f"Right-click {c.kind} clip {r}", lambda r=r: w.clip_menu(r), sel=r)
        self.explore("Right-click empty timeline", lambda: w.clip_menu(None))
        self.explore("Music menu", w.music_edit_menu)
        self.explore("Add track menu", w.add_track_menu)
        self.explore("Beat sync menu", w.beat_sync_menu)
        if self.refs:
            self.explore("Keyframe menu", lambda: w.key_menu((-1, 0), 1.0), sel=(-1, 0))
        self.reset()
        joins = [k for k, _r in tl.cut_rects()]
        if joins:
            self.explore("Transition menu", lambda: w._transition_menu(joins[0]))
        self.reset()
        if self.win.project.markers:
            self.explore("Marker menu", lambda: tl._marker_menu(0))
        # track headers: every header button on every row
        self.reset()
        for row in list(tl.rows()):
            for action, br, _l, _a in tl.header_buttons(row):
                def click(row=row, action=action):
                    if row["kind"] in ("main", "music"):
                        tl.header_toggle(row, action)
                    else:
                        tl.trackAction.emit(row["ti"], action)
                self.count["buttons"] += 1
                self.run(f"Track header {row['kind']} {row['ti']} › {action}", click)
                self.tidy()
                self.reset()

    # ------------------------------------------------------------ buttons and controls
    def widgets(self, cls):
        w = self.win
        mb = w.menuBar()
        out = []
        for b in w.findChildren(cls):
            if b.window() is not w or mb.isAncestorOf(b):
                continue
            out.append(b)
        return out

    def in_props(self, b):
        return self.win.props.isAncestorOf(b)

    def buttons(self):
        done = set()
        for sel in self.ref_kinds():
            if self.out_of_time():
                return
            self.reset(sel)
            self.win._show_props()
            import shiboken6
            for b in self.widgets(QAbstractButton):
                if self.out_of_time():
                    return
                if not shiboken6.isValid(b):
                    continue
                key = (id(b), sel if self.in_props(b) else None)
                if key in done or not b.isEnabled():
                    continue
                done.add(key)
                name = _label(b)
                if any(s in name.lower() for s in SKIP):
                    continue
                where = f"Button '{name}' ({type(b).__name__}" + (f", {sel} selected)" if sel else ")")
                menu = b.menu() if hasattr(b, "menu") else None
                if menu is not None:
                    self.explore(where, lambda m=menu: m, sel=sel, depth=0)
                    self.reset(sel)
                    continue
                undo0 = len(self.win.undo_stack)
                self.count["buttons"] += 1
                self.menus.clear()
                self.run(where, b.click)
                spawned, self.menus = self.menus[:], []
                for m in spawned[:1]:                     # a button that pops up a menu
                    for path in self.leaves(m)[:40]:
                        a, nm = self.resolve(m, path)
                        self.run(f"{where} › {nm}", lambda a=a, nm=nm: self.trigger(a, nm, 0))
                self.tidy()
                if self.win.dirty or len(self.win.undo_stack) != undo0 or spawned:
                    self.reset(sel)
                    self.win._show_props()

    def controls(self):
        """Every slider, number box and drop-down in the right panel, for each kind of clip: low, high, middle."""
        for sel in self.ref_kinds():
            if sel is None or self.out_of_time():
                continue
            self.reset(sel)
            self.win._show_props()
            props = self.win.props
            for ctl in props.findChildren(QAbstractSlider) + props.findChildren(QAbstractSpinBox) + \
                    props.findChildren(QComboBox):
                if self.out_of_time():
                    return
                if not ctl.isEnabled() or isinstance(ctl, QAbstractSlider) and ctl.parent() is None:
                    continue
                name = ctl.toolTip() or ctl.objectName() or ctl.accessibleName() or type(ctl).__name__
                where = f"Control '{name[:50]}' ({type(ctl).__name__}, {sel} selected)"
                self.count["controls"] += 1

                def move(ctl=ctl):
                    if isinstance(ctl, QComboBox):
                        n = ctl.count()
                        for k in list(range(min(n, 12))) + [0]:
                            if ctl.isEnabled():
                                ctl.setCurrentIndex(k); self.pump()
                    elif isinstance(ctl, (QSpinBox, QDoubleSpinBox, QAbstractSlider)):
                        lo, hi, v0 = ctl.minimum(), ctl.maximum(), ctl.value()
                        for v in (lo, hi, (lo + hi) / 2 if isinstance(ctl, QDoubleSpinBox) else (lo + hi) // 2, v0):
                            if ctl.isEnabled():
                                ctl.setValue(v); self.pump()
                        if isinstance(ctl, QAbstractSpinBox):
                            ctl.editingFinished.emit()
                self.run(where, move)
                self.tidy()
            self.reset(sel)

    def side_lists(self):
        """Click the first card of every card list on the left (text styles, stickers, filters, transitions…)."""
        from PySide6.QtWidgets import QListWidget
        lists = [l for l in self.widgets(QListWidget) if not self.in_props(l)]
        for l in lists:
            if self.out_of_time() or l.count() == 0:
                continue
            for k in sorted({0, l.count() - 1}):
                it = l.item(k)
                self.reset(self.refs[0] if self.refs else None)
                self.count["buttons"] += 1
                self.run(f"Card '{it.text() or it.toolTip()}' in {l.objectName() or type(l).__name__}",
                         lambda l=l, it=it: (l.setCurrentItem(it), l.itemClicked.emit(it),
                                             l.itemDoubleClicked.emit(it)))
                self.tidy()

    def poke_window(self, dlg):
        """Inside a pop-up window: change its drop-downs and tick boxes (not its OK/Start buttons)."""
        from PySide6.QtWidgets import QCheckBox, QRadioButton
        for ctl in dlg.findChildren(QComboBox)[:20]:
            if ctl.isEnabled() and ctl.isVisible():
                for k in range(min(ctl.count(), 6)):
                    ctl.setCurrentIndex(k)
                self.pump()
        for ctl in dlg.findChildren(QCheckBox)[:30] + dlg.findChildren(QRadioButton)[:30]:
            if ctl.isEnabled() and ctl.isVisible() and not any(s in _label(ctl).lower() for s in SKIP):
                ctl.click(); self.pump()

    # ------------------------------------------------------------ the whole run
    def go(self):
        dbg = os.environ.get("CLICKTEST_STACKS")
        if dbg:
            import faulthandler
            self._dbg_f = open(dbg, "w")
            faulthandler.dump_traceback_later(60, repeat=True, file=self._dbg_f)
        self.patch()
        try:
            self.run("building the test project", self.build)
            if not getattr(self, "base", None):
                return self.failures
            steps = (("menus", self.menubar), ("right-click menus", self.context_menus),
                     ("buttons", self.buttons), ("panel controls", self.controls), ("cards", self.side_lists))
            for name, fn in steps:
                if os.environ.get("CLICKTEST_STACKS"):
                    self.log(f"CLICKTEST debug before {name}")
                t = time.monotonic()
                self.run(name, fn)
                self.tidy()
                self.log(f"CLICKTEST {name}: done in {time.monotonic() - t:.0f}s  {self.count}")
            if self.out_of_time():
                self.log("CLICKTEST stopped at the time limit (the rest was not clicked)")
            self.reset()
        finally:
            self.unpatch()
        self.log(f"CLICKTEST {'FAILED' if self.failures else 'PASSED'}: {self.count['menu items']} menu items, "
                 f"{self.count['buttons']} buttons, {self.count['controls']} controls, "
                 f"{self.count['windows']} windows opened, {len(self.failures)} problem(s)"
                 + "".join("\n  - " + f for f in self.failures))
        return self.failures


def run_click_test(app, win, work, log) -> list:
    """Click everything — then put back every setting the clicks changed, so the user's (or the next test's)
    preferences are exactly as they were."""
    from PySide6.QtCore import QSettings
    st = QSettings("ClipForge", "ClipForge")
    saved = {k: st.value(k) for k in st.allKeys()}
    try:
        return ClickTest(app, win, work, log).go()
    finally:
        for k in st.allKeys():
            if k not in saved:
                st.remove(k)
        for k, v in saved.items():
            st.setValue(k, v)
        st.sync()
        if getattr(win, "settings", None) is not None:
            win.settings.sync()
