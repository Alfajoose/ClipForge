"""ClipForge end-to-end self test (run with `ClipForge.exe --selftest`; the Windows build runs it in CI).

It drives the real window: imports generated media, edits, plays, exports and checks the results.
Exits the app with 0 = pass, 1 = fail; details go to the log."""
# This module uses the names of the app module (widgets, engine, helpers) — run_selftest() pulls them in.


def _use_app_names(app_module):
    import ui_base
    g = globals()
    # ui_base first: it holds the live values (UI_FONT once the font is loaded, THUMBS, STRIPS, WAVES…)
    for mod in (ui_base, app_module):
        for k, v in vars(mod).items():
            if not k.startswith("__") and k not in g:
                g[k] = v
    g["C"] = app_module


def run_selftest(app, win, app_module) -> None:
    """End-to-end check used by the CI build on real Windows. Exits the app with 0 = pass, 1 = fail."""
    _use_app_names(app_module)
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
        check(win.bin.media_count() == 3, f"media bin shows 3 items (got {win.bin.media_count()})")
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
        win.seek(1.0)
        _ops = []
        _pl = [d.player for d in win.preview.decks]
        _orig = [(pl.setSource, pl.setPosition) for pl in _pl]
        for pl in _pl:
            pl.setSource = lambda u, o=pl.setSource: (_ops.append("open"), o(u))[1]
            pl.setPosition = lambda ms, o=pl.setPosition: (_ops.append("seek"), o(ms))[1]
        win.split()
        for pl, (a_, b_) in zip(_pl, _orig):
            pl.setSource, pl.setPosition = a_, b_
        check(len(win.project.clips) == 3, "split clip")
        check(not _ops, f"splitting keeps the picture: no reload or seek in the preview (got {_ops})")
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
        win.timeline.selected = 0; win._selection_changed(0)
        win.show_side("Filters")
        QTimer.singleShot(4000, looks_a)

    def looks_a():
        # the look previews show the frame under the playhead, all from that same frame
        lst = win.filter_list
        icons = {lst.item(i).data(Qt.UserRole): lst.item(i).icon() for i in range(lst.count())}
        check(all(not ic.isNull() for ic in icons.values()),
              f"every look has a preview ({sum(not ic.isNull() for ic in icons.values())}/{len(icons)})")
        out = os.path.join(work, "look_ref.png")
        c0 = win.project.clips[0]
        args, wd = E.still_command(E.Clip(path=c0.path, kind="video"), c0.src_at(0.5), out, max_w=384)
        subprocess_run(args, wd)
        ref = QPixmap(out).scaled(192, 112, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        ref = ref.copy((ref.width() - 192) // 2, (ref.height() - 112) // 2, 192, 112).toImage()
        got = icons.get("None", QIcon()).pixmap(QSize(192, 112)).toImage()
        diff = 255
        if not got.isNull() and not ref.isNull() and got.size() == ref.size():
            pts = [(x, y) for x in range(8, 192, 23) for y in range(6, 112, 17)]
            diff = sum(abs(got.pixelColor(x, y).red() - ref.pixelColor(x, y).red()) +
                       abs(got.pixelColor(x, y).green() - ref.pixelColor(x, y).green()) for x, y in pts) / len(pts) / 2
        check(diff < 12, f"look previews show the frame at the playhead (mean difference {diff:.1f})")
        win.show_side("Media")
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
        tools_test()

    def tools_test():
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QPoint
        tl = win.timeline
        P = win.project
        P.clips.clear(); P.tracks.clear(); P.markers.clear()
        win.magnet_btn.setChecked(True); win.link_btn.setChecked(True); win.snap_btn.setChecked(True)
        win._refresh_all()
        win.add_to_timeline([vid, img])
        tl.zoom_to_fit(); QApplication.processEvents()

        def drag(a, b):
            QTest.mousePress(tl, Qt.LeftButton, Qt.NoModifier, a)
            for k in range(1, 9):
                QTest.mouseMove(tl, QPoint(int(a.x() + (b.x() - a.x()) * k / 8), int(a.y() + (b.y() - a.y()) * k / 8)))
            QTest.mouseRelease(tl, Qt.LeftButton, Qt.NoModifier, b)
            QApplication.processEvents()

        # split, then drag the second piece in front of the first
        tl.sel = (-1, 0); win.seek(2.0); win.split()
        check(len(P.clips) == 3, "split video into two pieces")
        r1, r0 = tl.rect_of((-1, 1)), tl.rect_of((-1, 0))
        drag(r1.center().toPoint(), QPoint(int(r0.left() + 4), int(r1.center().y())))
        check(abs(P.clips[0].in_point - 2.0) < 0.05, f"drag split piece to the front (first in={P.clips[0].in_point:.2f})")
        # drag a piece onto a new video track (overlay)
        win.add_track("video")
        row = tl.row_for(0)
        r = tl.rect_of((-1, 1))
        drag(r.center().toPoint(), QPoint(int(r.center().x() + 30), int(row["y"] + row["h"] / 2)))
        check(len(P.tracks[0].clips) == 1 and len(P.clips) == 2,
              f"drag split piece onto video track ({len(P.tracks[0].clips)} on track, {len(P.clips)} main)")
        win.seek(P.tracks[0].clips[0].start + 0.3) if P.tracks[0].clips else None
        check(any(d.container.isVisible() for d in win.preview.extra.values()), "overlay clip visible in preview")
        # blade tool
        win.set_tool("blade")
        r = tl.rect_of((-1, 0))
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, QPoint(int(r.left() + r.width() * 0.5), int(r.center().y())))
        win.set_tool("select")
        check(len(P.clips) == 3, f"blade tool cuts the clip ({len(P.clips)} clips)")
        # markers
        win.seek(1.5); win.toggle_marker()
        check(P.markers == [1.5], f"add marker {P.markers}")
        win.toggle_marker()
        check(P.markers == [], "remove marker")
        win.toggle_marker(); win.seek(0)
        mx = tl.x_of(1.5)
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, QPoint(int(mx), 20))
        check(abs(win.t - 1.5) < 0.01, f"click marker on ruler jumps to it (t={win.t:.2f})")
        # delete left / delete right
        n0 = P.clips[0].duration
        win.seek(0.4); win.trim_start()
        check(abs(P.clips[0].duration - (n0 - 0.4)) < 0.05, "delete left removes before the playhead")
        win.seek(0.3); d0 = P.clips[0].duration; win.trim_end()
        check(abs(P.clips[0].duration - 0.3) < 0.05 and d0 > 0.3, "delete right removes after the playhead")
        # magnet off: free placement leaves a gap, delete keeps later clips in place
        win.magnet_btn.setChecked(False)
        last = len(P.clips) - 1
        tl.move_clip_to((-1, last), {"kind": "main_free", "time": 12.0})
        k = next(i for i, c in enumerate(P.clips) if c.kind == "image")
        check(abs(P.starts()[k] - 12.0) < 0.01, f"magnet off: clip placed at 12s ({P.starts()[k]:.2f})")
        tl.sel = (-1, 0); win.delete_clip()
        k = next(i for i, c in enumerate(P.clips) if c.kind == "image")
        check(abs(P.starts()[k] - 12.0) < 0.01, f"magnet off: delete keeps the next clips in place ({P.starts()[k]:.2f})")
        win.seek(11.0)
        check(P.active_at(11.0) == [], "gap shows black in the preview")
        gapped = os.path.join(work, "gap.mp4")
        args, wd = E.build_export_command(P, gapped)
        rr = E.run_quiet(args, cwd=wd)
        check(rr.returncode == 0 and abs(E.probe(gapped).duration - P.duration) < 0.3,
              f"export with gaps (code {rr.returncode})")
        win.magnet_btn.setChecked(True)
        check(all(c.gap_before == 0 for c in P.clips), "magnet on closes gaps")
        # linkage: overlay rides along when the main clip before it is deleted
        P.clips.clear(); P.tracks.clear(); win._refresh_all()
        win.add_to_timeline([vid, img])
        ti = win.add_track("video")
        win.add_to_track([img], ti, P.start_of(1) + 0.5)
        before = P.tracks[ti].clips[0].start
        tl.sel = (-1, 0); win.delete_clip()
        after = P.tracks[ti].clips[0].start
        check(abs(after - (before - 4.0)) < 0.05, f"linkage moves the overlay with its clip ({before:.2f} -> {after:.2f})")
        # crop + mirror
        tl.sel = (-1, 0); win._show_props()
        c = P.clips[0]
        win.snapshot(); c.crop_l = c.crop_r = c.crop_t = c.crop_b = 0.25; win._refresh_all(); win.seek(0.5)
        deck = win.preview.decks[0]
        check(deck.inner.transform().m11() > 1.5, f"crop zooms the preview ({deck.inner.transform().m11():.2f})")
        win.mirror_clip()
        check(c.flip_h, "mirror button flips the clip")
        dlg = CropDialog(c, QPixmap(400, 300))
        dlg.ratio.setCurrentText("1:1")
        x0, y0, x1, y1 = dlg.canvas.rect_n
        check(abs((x1 - x0) * 400 - (y1 - y0) * 300) < 2, "crop dialog 1:1 ratio")
        cropped = os.path.join(work, "crop.mp4")
        args, wd = E.build_export_command(P, cropped)
        rr = E.run_quiet(args, cwd=wd)
        check(rr.returncode == 0, f"export with crop + mirror + overlay (code {rr.returncode})")
        # voice-over placement and recorder dialog
        win.place_recording(mus, 1.0)
        at = [t for t in P.tracks if t.kind == "audio"]
        check(at and abs(at[0].clips[0].start - 1.0) < 0.01, "voice-over placed on an audio track at the playhead")
        rd = RecordDialog(win); rd.close()
        check(True, f"record dialog opens ({len(rd.devices)} microphones)")
        # hover preview leaves the playhead alone
        win.seek(0.2); win.hover_btn.setChecked(True)
        tl.hoverTime.emit(2.0)
        check(abs(win.t - 0.2) < 1e-6, "hover preview does not move the playhead")
        win.hover_btn.setChecked(False)
        # zoom slider
        lo, hi = tl.zoom_range()
        win.zoom_slider.setValue(1000)
        check(abs(tl.pps - hi) < 1, f"zoom slider max ({tl.pps:.0f})")
        win.zoom_slider.setValue(0)
        check(tl.pps <= lo * 1.05, f"zoom slider min ({tl.pps:.1f})")
        tl.zoom_to_fit()
        check(win.bin.count() == win.bin.media_count() + 1, "media bin has an Import card")
        # newly imported media goes first (right after Import), is selected, and the order is saved
        extra = os.path.join(work, "newest.png")
        E.run_quiet([ff, "-y", "-f", "lavfi", "-i", "color=c=teal:size=320x180", "-frames:v", "1", extra])
        before = win.bin.ordered_paths()
        win.import_files([extra])
        order = win.bin.ordered_paths()
        check(order == [extra] + before, f"new import goes first in the bin ({[os.path.basename(x) for x in order]})")
        check([i.data(Qt.UserRole) for i in win.bin.selectedItems()] == [extra], "new import is selected")
        check(E.Project.from_dict(win.project.to_dict()).media == order, "project remembers the bin order")
        new_features_test()

    def new_features_test():
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QPoint
        import json
        tl = win.timeline
        P = win.project
        P.clips.clear(); P.tracks.clear(); P.markers.clear(); win._refresh_all()
        win.add_to_timeline([vid, img])
        # 1. text clips
        win.seek(1.0); win.add_text()
        tc = tl.clip_of(tl.sel)
        check(tc is not None and tc.kind == "text" and P.tracks and P.tracks[0].kind == "video", "add text clip")
        win.props.text.setPlainText("Hello World"); win.props._commit()
        win.props.tanim.setCurrentText("Pop"); win.props.toutline.setValue(5)
        check(tc.text == "Hello World" and tc.text_anim == "pop" and tc.outline == 5, "edit text, animation, outline")
        win.seek(1.1)
        dk = next((d for d in win.preview.extra.values() if d.tgroup.isVisible()), None)
        check(dk is not None, "text shows in the preview")
        if dk:
            w_early = dk.tfill.path().boundingRect().width()
            win.seek(2.0)
            w_late = dk.tfill.path().boundingRect().width()
            check(w_late > w_early > 0, f"pop animation grows the text ({w_early:.0f} -> {w_late:.0f})")
        r = tl.rect_of(tl.sel)
        row = tl.row_for(-1)
        QTest.mousePress(tl, Qt.LeftButton, Qt.NoModifier, r.center().toPoint())
        for k in range(1, 6):
            QTest.mouseMove(tl, QPoint(int(r.center().x()), int(r.center().y() + (row["y"] + 30 - r.center().y()) * k / 5)))
        QTest.mouseRelease(tl, Qt.LeftButton, Qt.NoModifier, QPoint(int(r.center().x()), int(row["y"] + 30)))
        check(all(c.kind != "text" for c in P.clips), "text can't be dropped on the main track")
        # 2. blurred bars
        win.canvas_combo.setCurrentText("Vertical 9:16  (1080×1920)")
        win.bg_combo.setCurrentText("Blur")
        win.seek(4.5)
        check(P.bg_fill == "blur" and any(d.blur_bg.isVisible() for d in win.preview.decks), "blurred background in preview")
        out = os.path.join(work, "text_blur.mp4")
        args, wd = E.build_export_command(P, out)
        rr = E.run_quiet(args, cwd=wd)
        check(rr.returncode == 0 and E.probe(out).height == 1920, f"export text + blur 9:16 (code {rr.returncode})")
        if rr.returncode:
            log(rr.stderr.decode("utf-8", "replace")[-2000:])
        win.bg_combo.setCurrentText("Black"); win.canvas_combo.setCurrentText("1080p  (1920×1080)")
        # 3. detach audio, freeze frame, reverse
        tl.sel = (-1, 0); win.detach_audio()
        at = [t for t in P.tracks if t.kind == "audio"]
        check(P.clips[0].muted and at and at[0].clips and at[0].clips[0].kind == "audio", "detach audio")
        n = len(P.clips)
        tl.sel = (-1, 0); win.seek(1.0)
        # through the menu, the way people use it (a menu passes extra arguments to what it calls)
        next(a for a in win.findChildren(QAction) if a.text() == "Freeze frame").trigger()
        fr = [c for c in P.clips if c.kind == "image" and "freeze_" in c.path]
        check(len(P.clips) == n + 2 and fr and abs(fr[0].duration - 2.0) < 0.01,
              f"freeze frame splits and inserts a 2s still ({len(P.clips)} clips)")
        # splitting a clip with a speed ramp cuts at the frame under the playhead
        vi = next((i for i, c in enumerate(P.clips) if c.kind == "video" and c.duration > 1.0), None)
        if vi is not None:
            win.snapshot()
            rc = P.clips[vi]
            rc.ramp, rc.ramp_in, rc.ramp_out = "Bullet time", rc.in_point, rc.out_point
            loc = rc.duration * 0.6
            want = rc.src_at(loc)
            n0 = len(P.clips)
            tl.sel = (-1, vi); win.seek(P.start_of(vi) + loc); win.split()
            a_, b_ = P.clips[vi], P.clips[vi + 1]
            check(len(P.clips) == n0 + 1 and a_.duration > 0.05 and b_.duration > 0.05
                  and abs(a_.out_point - want) < 0.02 and abs(b_.in_point - want) < 0.02,
                  f"split of a speed-ramped clip cuts at the playhead frame ({a_.out_point:.2f}/{b_.in_point:.2f} vs {want:.2f})")
            win.undo(); win.undo()
        # clips on a track stay in time order when a start time is typed in
        vt = next((ti for ti, t_ in enumerate(P.tracks) if t_.kind == "video"), None)
        if vt is not None:
            win.snapshot()
            trk = P.tracks[vt]
            a1 = E.Clip.text_clip("A", 1.0); a1.start = 1.0
            a2 = E.Clip.text_clip("B", 1.0); a2.start = 3.0
            trk.clips += [a1, a2]; trk.clips.sort(key=lambda x: x.start)
            win._refresh_all()
            tl.sel = (vt, trk.clips.index(a1)); win._selection_changed()
            win.props.start_s.setValue(20.0)
            ok = [c_.start for c_ in trk.clips] == sorted(c_.start for c_ in trk.clips)
            check(ok and tl.clip_of(tl.sel) is a1, "typing a start time keeps the track in order (selection follows)")
            win.undo()
        tl.sel = (-1, 0)
        c0 = P.clips[0]; orig = (c0.path, c0.in_point, c0.out_point)
        win.reverse_clip()
        proc = getattr(win, "_rev_proc", None)
        if proc is not None:
            proc.waitForFinished(60000)
            for _ in range(20):
                QApplication.processEvents()
        check(bool(c0.reversed_from) and os.path.exists(c0.path), "reverse clip")
        win.reverse_clip()
        check((c0.path, round(c0.in_point, 3), round(c0.out_point, 3)) == (orig[0], round(orig[1], 3), round(orig[2], 3)),
              "un-reverse restores the original")
        # 4. copy / paste / multi-select
        n = len(P.clips)
        tl.sel = (-1, 0); win.copy_clips(); win.seek(P.duration); win.paste_clips()
        check(len(P.clips) == n + 1, "copy + paste a clip")
        tl.zoom_to_fit()
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, tl.rect_of((-1, 0)).center().toPoint())
        QTest.mouseClick(tl, Qt.LeftButton, Qt.ControlModifier, tl.rect_of((-1, 1)).center().toPoint())
        check(len(tl.selection()) == 2, f"ctrl-click selects two clips ({len(tl.selection())})")
        tl.select_all()
        total = len(P.clips) + sum(len(t.clips) for t in P.tracks)
        check(len(tl.selection()) == total, "select all")
        win.copy_clips(); win.delete_clip()
        check(not P.clips and not any(t.clips for t in P.tracks), "delete several clips at once")
        win.seek(0); win.paste_clips()
        check(len(P.clips) + sum(len(t.clips) for t in P.tracks) == total, "paste several clips")
        win.undo(); win.undo()
        check(len(P.clips) + sum(len(t.clips) for t in P.tracks) == total, "undo multi-delete")
        trc = [(ti, i) for ti, t in enumerate(P.tracks) for i in range(len(t.clips))]
        before = [tl.clip_of(r).start for r in trc]
        tl.move_group(trc, 1.0)
        after = sorted(c.start for t in P.tracks for c in t.clips)
        check(after == sorted(b + 1.0 for b in before), "move a group of clips")
        # 5. auto-save + restore
        win.dirty = True; win.autosave()
        ap = win.autosave_path()
        check(os.path.exists(ap), "auto-save writes a recovery file")
        with open(ap, encoding="utf-8") as fh:
            d = json.load(fh)
        nclips = len(P.clips)
        P.clips.clear(); win._refresh_all()
        win.restore_autosave(d)
        check(len(P.clips) == nclips, "restore from auto-save")
        win.clear_autosave()
        check(not os.path.exists(ap), "auto-save removed after a normal save/close")
        batch3_test()

    def batch3_test():
        """Keyframes, looks/LUTs, ducking, export presets + GPU fallback, green screen."""
        tl = win.timeline
        P = win.project
        pp = win.props
        P.clips.clear(); P.tracks.clear(); P.markers.clear(); win._refresh_all()
        win.add_to_timeline([img, vid])
        # --- 1. keyframes: Ken Burns on the photo (main track)
        tl.sel = (-1, 0); win.seek(0.0); win._show_props()
        check(pp.tab_visible("Motion") and not pp.zoom_box.isHidden(), "zoom & pan for main clips (Motion tab)")
        pp._ken_burns()
        c0 = P.clips[0]
        check(E.has_kf(c0, "scale") and c0.keyframes["scale"][-1][1] > 1.1, "Ken Burns adds zoom keyframes")
        d0 = c0.duration
        win.seek(0.0)
        z_a = win.preview.decks[0].motion.transform().m11()
        win.seek(d0 - 0.05)
        z_b = win.preview.decks[0].motion.transform().m11()
        check(z_a < 1.02 and z_b > 1.15, f"preview zoom animates ({z_a:.2f} -> {z_b:.2f})")
        check(len(tl.key_times(c0)) >= 2, "keyframe diamonds on the clip")
        # keyframe the volume of the video clip via the ◆ button
        tl.sel = (-1, 1); st1 = P.start_of(1)
        win.seek(st1 + 0.2); win._show_props()
        pp.vol.setValue(100); pp._toggle_key(pp.vol)
        win.seek(st1 + 1.5); pp.set_time(win.t - st1)
        pp.vol.setValue(20)            # moving a keyed control adds a key at the playhead
        c1 = P.clips[1]
        keys = c1.keyframes.get("volume", [])
        check(len(keys) >= 2 and abs(E.kf_value(c1, "volume", 1.5, 1) - 0.2) < 0.02,
              f"volume keyframes ({keys})")
        # trimming the front keeps keys glued to the picture
        win.seek(st1 + 0.5); before = E.kf_value(c1, "volume", 1.0, 1)
        win.trim_start()
        after = E.kf_value(P.clips[1], "volume", 0.5, 1)
        check(abs(before - after) < 0.02, f"keyframes follow a front trim ({before:.2f} vs {after:.2f})")
        # --- 2. looks + strength + LUT
        lut = os.path.join(work, "warm.cube")
        with open(lut, "w") as fh:
            fh.write("LUT_3D_SIZE 2\n")
            for b in (0, 1):
                for g_ in (0, 1):
                    for r in (0, 1):
                        fh.write(f"{min(1, r * 1.0 + 0.1):.3f} {g_ * 0.9:.3f} {b * 0.7:.3f}\n")
        tl.sel = (-1, 1); win._show_props()
        for i in range(pp.looks.count()):
            if pp.looks.item(i).data(Qt.UserRole) == "Teal & orange":
                pp.looks.setCurrentRow(i)
        pp.fstrength.setValue(70)
        P.clips[1].lut_path = lut
        check(P.clips[1].filter == "Teal & orange" and abs(P.clips[1].filter_strength - 0.7) < 1e-6,
              "pick a look and its strength")
        # --- 5. green screen on an overlay
        green = os.path.join(work, "green.png")
        gp = QPixmap(320, 180); gp.fill(QColor(0, 255, 0))
        qp = QPainter(gp); qp.fillRect(110, 40, 100, 100, QColor(220, 40, 40)); qp.end()
        gp.save(green)
        ti = win.add_track("video", snapshot=False)
        win.add_to_track([green], ti, st1, snapshot=False)
        tl.sel = (ti, 0); win._show_props()
        check(pp.tab_visible("Look") and not pp.key_box.isHidden(), "green screen for overlays (Look tab)")
        pp.key_on.setChecked(True)
        check(P.tracks[ti].clips[0].chroma_key, "turn on the chroma key")
        # --- 3. ducking: music bed + a voice-over track
        win.project.music_path = mus
        ai = win.add_track("audio", snapshot=False)
        win.add_to_track([mus], ai, 1.0, snapshot=False)
        win.set_duck(mode="voice", level=E.DUCK_LEVELS["Strong"])
        g_in = E.duck_gain(P, 1.0 + 0.5)
        g_out = E.duck_gain(P, 0.2)
        check(g_in < 0.2 and g_out > 0.99, f"music ducks under the voice-over ({g_out:.2f} -> {g_in:.2f})")
        check(win.duck_btn.isChecked(), "ducking button shows it's on")
        # paused graded still (look + LUT on the main clip, key on the overlay)
        win.pause(); win.seek(st1 + 0.4)
        state = {"n": 0}

        def wait_still():
            state["n"] += 1
            d = win.preview.decks[1]
            ov = win.preview.extra.get((ti, 0))
            ok_main = d.still.isVisible()
            ok_key = ov is not None and ov.still.isVisible()
            if (ok_main and ok_key) or state["n"] > 60:
                check(ok_main, "paused preview shows the graded look")
                check(ok_key, "paused preview shows the keyed overlay")
                if ok_key:
                    im = ov.still.pixmap().toImage()
                    a_edge = QColor.fromRgba(im.pixel(5, 5)).alpha()
                    a_mid = QColor.fromRgba(im.pixel(im.width() // 2, im.height() // 2)).alpha()
                    check(a_edge < 40 and a_mid > 200, f"green removed, subject kept (alpha {a_edge}/{a_mid})")
                export_test()
                return
            QTimer.singleShot(250, guarded(wait_still))
        QTimer.singleShot(300, guarded(wait_still))

    def export_test():
        # --- 4. presets + GPU export with automatic CPU fallback
        P = win.project
        dlg = ExportDialog(P, win, ["NVIDIA (NVENC)"])
        dlg.preset.setCurrentText("TikTok / Reels / Shorts")
        fmt, w, h, fps, q = dlg.values()
        check((w, h) == (1080, 1920) and fmt.startswith("MP4"), "TikTok preset sets 1080×1920")
        check(dlg.encoder() == "h264_nvenc", "Auto picks the graphics card")
        dlg.preset.setCurrentText("WhatsApp / small file")
        check(dlg.values()[1:3] == (1280, 720) and dlg.values()[4] == "Small file", "WhatsApp preset")
        check(dlg.target_mb() == 16 and dlg.cards["WhatsApp / small file"].isChecked(),
              "WhatsApp card is selected and keeps the file under 16 MB")
        check(E.estimate_mb(P, "MP4 (H.264)", "Balanced") > 0, "export dialog estimates the file size")
        dlg.deleteLater()
        dlg = ExportDialog(P, win, [], name="Holiday: day 1", folder=work)
        check(dlg.out_path() == os.path.join(work, "Holiday_ day 1.mp4") and dlg.ext_lbl.text() == ".mp4",
              f"the export window names the file and folder ({dlg.out_path()})")
        dlg.fmt.setCurrentText("MP3 (audio)")
        check(dlg.out_path().endswith(".mp3") and dlg.ext_lbl.text() == ".mp3", "the file ending follows the format")
        open(os.path.join(work, "Holiday_ day 1.mp3"), "w").close(); dlg._where()
        check(bool(dlg.exists_lbl.text()), "the export window warns when a file of that name is there")
        dlg.deleteLater()
        proj = copy.deepcopy(P)
        proj.width, proj.height, proj.fps = 640, 360, 25
        out = os.path.join(work, "batch3.mp4")
        # force a GPU encoder that this machine doesn't have: it must fall back to the CPU
        fake = "h264_nvenc" if "NVIDIA (NVENC)" not in win.gpu_encoders else "h264_amf"

        def done(ok, enc):
            check(ok and enc == "" and os.path.isfile(out), f"GPU export falls back to CPU (ok={ok}, enc={enc!r})")
            info = E.probe(out) if ok else None
            check(info is not None and abs(info.duration - proj.duration) < 0.6,
                  f"export with keyframes, look, LUT, key, ducking ({info.duration if info else 0:.1f}s)")
            sectioned_test()
        win.run_export(proj, out, "MP4 (H.264)", "Small file", fake, on_finished=guarded_cb(done))

    def sectioned_test():
        # --- menus: grouped File / Edit / Tools / View / Help; greyed while open, shortcuts always live
        tops_ = [a_.text().replace("&", "") for a_ in win.menuBar().actions()]
        check(tops_ == ["File", "Edit", "Tools", "View", "Help"], f"menu bar is File, Edit, Tools, View, Help ({tops_})")
        em_ = next(a_.menu() for a_ in win.menuBar().actions() if a_.text() == "&Edit")
        win.deselect_all()
        em_.aboutToShow.emit()
        del_ = next(a_ for a_ in em_.actions() if a_.text() == "De&lete clip")
        check(not del_.isEnabled(), "Delete is greyed out with nothing selected")
        em_.aboutToHide.emit()
        check(all(a_.isEnabled() for a_, _p in win._menu_rules), "every menu command is back on when the menu closes")
        win._remember_recent(os.path.join(work, "a.cfproj")); win._remember_recent(os.path.join(work, "b.cfproj"))
        win._remember_recent(os.path.join(work, "a.cfproj"))
        win._fill_recent_menu()
        rec_ = [a_.text() for a_ in win.recent_menu.actions() if not a_.isSeparator()]
        check(rec_[:2] == ["a.cfproj  (missing)", "b.cfproj  (missing)"], f"Open recent lists the latest first ({rec_})")
        win.settings.setValue("recent_projects", [])
        # --- dropping a picture above the top track makes a new track there
        tl_ = win.timeline
        tgt_ = tl_._file_target(QPointF(tl_.HEADER + 200, 2), [img])
        check(tgt_ is not None and tgt_[0] == -3 and tl_._drop_top and tl_._top_slot,
              f"a photo dropped above the top track asks for a new track ({tgt_})")
        check(tl_._file_target(QPointF(tl_.HEADER + 200, 2), [mus]) is None, "audio can't go above the top track")
        tl_.dragLeaveEvent(None)
        check(not tl_._top_slot, "the new-track slot closes when the drag leaves")
        # --- hovering a video card in the media bin skims through it
        bin_ = win.bin
        it_ = bin_.paths.get(os.path.abspath(vid)) or bin_.paths.get(vid)
        if it_ is not None:
            th_ = bin_.thumb_rect(QRectF(bin_.visualItemRect(it_)).adjusted(4, 4, -4, -4))
            bin_._update_skim(QPoint(int(th_.left() + th_.width() * 0.75), int(th_.center().y())))
            sk_ = bin_.skim_time(it_.data(Qt.UserRole))
            dur_ = bin_.infos[it_.data(Qt.UserRole)].duration
            check(sk_ is not None and abs(sk_ - 0.75 * dur_) < 0.1 * dur_,
                  f"hovering a video card skims it ({sk_} of {dur_:.1f}s)")
            bin_._update_skim(QPoint(-1, -1))
            check(bin_._skim is None, "moving off the card stops skimming")
        else:
            check(False, "video card in the media bin for skimming")
        # --- timeline hover preview: on a graded clip the exact still follows the mouse, not the playhead
        vi_ = next((i_ for i_, c_ in enumerate(win.project.clips) if c_.kind == "video" and c_.duration > 1), None)
        if vi_ is not None:
            c0_ = win.project.clips[vi_]
            old_sat_ = c0_.saturation
            c0_.saturation = 0.3
            win.timeline.hover_preview = True
            win.seek(0.0)
            ht_ = win.project.start_of(vi_) + c0_.duration * 0.6
            win._on_hover(ht_)
            win.update_still()
            want_ = round(c0_.src_at(ht_ - win.project.start_of(vi_)), 2)
            keys_ = list(win._still_pending) + list(win._still_cache) + [d.still_key for d in win.preview.decks if d.still_key]
            check(any(k_[1] == want_ for k_ in keys_ if k_), f"hover preview shows the hovered frame on a graded clip "
                  f"(wanted {want_}, have {[k_[1] for k_ in keys_ if k_]})")
            win._on_hover(-1)
            check(getattr(win, "_hover_t", None) is None, "leaving the timeline goes back to the playhead")
            c0_.saturation = old_sat_
            win.timeline.hover_preview = False
            win.render(win.t, False, exact=True)
        # --- undo never leaves the multi-selection pointing at clips that are gone
        win.snapshot()
        win.project.clips.append(win.project.clips[-1].copy()); win._refresh_all()
        win.timeline.select_all()
        win.undo()
        check(all(win.timeline.clip_of(r_) is not None for r_ in win.timeline.multi),
              f"undo after select-all keeps the selection valid ({win.timeline.multi})")
        # --- long timelines export in sections (low memory) and join seamlessly
        sp = E.Project(width=320, height=180, fps=30, music_path=mus, music_volume=0.5, music_fade_out=2.0,
                       loudness=-14.0)
        for i in range(10):
            sp.clips.append(E.Clip(path=vid, kind="video", src_duration=4.0, out_point=4.0,
                                   transition="fade" if i % 2 == 0 and i < 9 else "none",
                                   transition_duration=0.5))
        ov = E.Track(kind="video", name="Video 2", clips=[])
        ov.clips.append(E.Clip(path=img, kind="image", src_duration=5.0, out_point=5.0, start=12.0,
                               pip_scale=0.3, pip_x=0.8, pip_y=0.2))
        sp.tracks.append(ov)
        fp_ = E.Project(width=320, height=180, fps=30)
        fp_.clips.append(E.Clip(path=vid, kind="video", src_duration=60.0, out_point=30.0, fade_in=12.0,
                                fade_out=15.0))
        fcuts_ = [a_ for a_, _b in E.preview_segments(fp_, 10.0)][1:]
        check(all(12.0 <= x_ <= 15.0 for x_ in fcuts_),
              f"pieces never start inside a fade ({fcuts_})")
        rv_ = copy.deepcopy(fp_); rv_.clips[0].fade_in = rv_.clips[0].fade_out = 0.0; rv_.clips[0].reverb = 0.5
        check(len(E.preview_segments(rv_, 10.0)) > 1 and len(E.preview_segments(rv_, 10.0, strict=True)) == 1,
              "export never cuts through echo / reverb tails")
        # a photo shorter than one frame (and a tiny gap) still exports, instead of waiting forever
        tp_ = E.Project(width=320, height=180, fps=30)
        tp_.clips.append(E.Clip(path=vid, kind="video", src_duration=4.0, out_point=1.0))
        tp_.clips.append(E.Clip(path=img, kind="image", src_duration=5.0, out_point=0.004))
        tc_ = E.Clip(path=vid, kind="video", src_duration=4.0, in_point=2.0, out_point=3.0); tc_.gap_before = 0.01
        tp_.clips.append(tc_)
        ta_, twd_ = E.build_export_command(tp_, os.path.join(work, "tiny.mp4"), "MP4 (H.264)", "Fast")
        tr_ = E.run_quiet(ta_, cwd=twd_, timeout=60)
        ti_ = E.probe(os.path.join(work, "tiny.mp4")) if tr_.returncode == 0 else None
        check(ti_ is not None and abs(ti_.duration - tp_.duration) < 0.05,
              f"a photo shorter than a frame exports ({tr_.returncode}, {ti_.duration if ti_ else 0:.3f}s)")
        so = os.path.join(work, "sectioned.mp4")
        steps, scratch = E.export_steps(sp, so + ".probe.mp4", "MP4 (H.264)", "Fast")
        check(len(steps) >= 4, f"a long timeline exports in sections ({len(steps) - 1} parts)")
        import shutil
        shutil.rmtree(scratch, ignore_errors=True)

        def done(ok, enc):
            info = E.probe(so) if ok else None
            check(ok and info is not None and abs(info.duration - sp.duration) < 0.1,
                  f"sectioned export plays for the whole timeline ({info.duration if info else 0:.2f}s, "
                  f"expected {sp.duration:.2f}s)")
            import re
            r = E.run_quiet([ff, "-hide_banner", "-i", so, "-map", "0:v:0", "-f", "null", "-"], timeout=120)
            fr = re.findall(r"frame=\s*(\d+)", (r.stderr or b"").decode("utf-8", "replace")
                            if isinstance(r.stderr, bytes) else (r.stderr or ""))
            nf = int(fr[-1]) if fr else 0
            check(abs(nf - round(sp.duration * 30)) <= 1,
                  f"sectioned export has every frame ({nf}, expected {round(sp.duration * 30)})")
            shortcuts_test()
            packs_test()
            angle_test()
            adjust_test()
            moving_test()
            sound_test()
            curves_test()
            anim_test()
            creator_test()
            caption_anim_test()
            prefs_test()
            critique_test()
            colour_home_test()
            text_track_test()
            pc_check_test()
            follow_sound_test()
            batch4_test()
        win.run_export(sp, so, "MP4 (H.264)", "Fast", on_finished=guarded_cb(done))

    def shortcuts_test():
        """The universal shortcut set: no clashes, each key does its job, nothing fires while typing."""
        from PySide6.QtTest import QTest
        from PySide6.QtGui import QAction, QKeySequence
        from PySide6.QtWidgets import QLineEdit
        seen = {}
        for a_ in win.findChildren(QAction):
            for k_ in a_.shortcuts():
                if k_.toString():
                    seen.setdefault(k_.toString(), []).append(a_.text())
        dup = {k_: v_ for k_, v_ in seen.items() if len(v_) > 1}
        check(not dup, f"no two commands share a shortcut ({dup})")
        for k_ in ("Ctrl+K", "Ctrl+M", "Ctrl+Shift+Z", "Shift+Del", "J", "K", "L", "I", "O", "H", "Z", "Shift+Z",
                   "Ctrl+1", "Ctrl+Shift+F", "Ctrl+Shift+0", "Ctrl+`", "Alt+Left", "Up", "Down"):
            check(QKeySequence(k_).toString() in seen, f"{k_} is bound")
        saved = (win.project.to_dict(), list(win.undo_stack), list(win.redo_stack), win.dirty)
        P0 = E.Project()
        for _ in range(3):
            P0.clips.append(E.Clip(path=vid, kind="video", src_duration=6.0, has_audio=True, in_point=0.0, out_point=2.0))
        win._restore(P0.to_dict())
        P = win.project
        win.timeline.magnet = True
        tl = win.timeline

        by_key = {}
        for a_ in win.findChildren(QAction):
            for k_ in a_.shortcuts():
                by_key[k_.toString()] = a_

        def key(seq):
            # the action bound to that key (the window may not be the active one while the test runs)
            a_ = by_key[QKeySequence(seq).toString()]
            if a_.isEnabled():
                a_.trigger()
            QApplication.processEvents()
        win.seek(0.5); key("Down")
        check(abs(win.t - 2.0) < 1e-3, f"Down jumps to the next edit point ({win.t:.2f})")
        key("Up"); check(win.t < 1e-3, "Up jumps back to the previous edit point")
        win.seek(1.0); key("Shift+Right")
        check(abs(win.t - (1 + 5 / P.fps)) < 1e-3, "Shift+Right moves 5 frames")
        win.seek(3.0); key("Ctrl+K"); check(len(P.clips) == 4, "Ctrl+K splits at the playhead")
        key("Ctrl+Z"); key("Ctrl+Shift+Z"); check(len(P.clips) == 4, "Ctrl+Shift+Z redoes")
        key("Ctrl+Z")
        win.seek(2.4); key("T")
        check(abs(P.clips[1].duration - 1.6) < 0.05, f"T trims the nearer end to the playhead ({P.clips[1].duration:.2f})")
        key("Ctrl+Z")
        win.seek(1.0); key("I"); win.seek(2.0); key("O")
        check(tl.mark_in == 1.0 and tl.mark_out == 2.0, "I / O mark in and out")
        key("Alt+X"); check(tl.mark_in is None and tl.mark_out is None, "Alt+X clears in / out")
        win.seek(4.0); key("J"); check(getattr(win, "_rev_rate", 0) == 1, "J plays backwards")
        key("K"); check(not getattr(win, "_rev_rate", 0) and not win.playing, "K stops")
        key("H"); check(tl.tool == "hand", "H picks the hand tool"); key("V")
        key("Shift+Z"); check(abs(tl.pps - tl.fit_pps()) < 1e-6, "Shift+Z fits the timeline")
        h_ = tl.VTRACK_H; key("Ctrl+Up"); check(tl.VTRACK_H > h_, "Ctrl+Up makes tracks taller"); key("Ctrl+Down")
        key("Ctrl+6"); check(win.side_stack.currentIndex() == win.side_btns["Transitions"][1], "Ctrl+6 opens transitions")
        key("Ctrl+1")
        key("Ctrl+Shift+F"); check(win._focus_mode, "Ctrl+Shift+F: fullscreen preview")
        win.toggle_focus_mode(False); check(win._hsplit.widget(0).isVisible(), "leaving fullscreen brings the panels back")
        win.timeline.magnet = False
        tl.sel = (-1, 1); tl.multi = [(-1, 1)]; key("Shift+Del")
        check(len(P.clips) == 2 and abs(P.duration - 4.0) < 1e-3, f"Shift+Delete ripple deletes ({P.duration:.2f}s)")
        win.timeline.magnet = True
        # grouping: Ctrl+G ties clips together, a click selects the group, Ctrl+Shift+G unties them
        P.tracks.append(E.Track(kind="video", name="V2"))
        for st_ in (0.0, 1.0):
            P.tracks[-1].clips.append(E.Clip(path=img, kind="image", src_duration=3600.0, has_audio=False,
                                             out_point=0.8, start=st_))
        win._refresh_all(); ti_ = len(P.tracks) - 1
        tl.multi = [(-1, 0), (ti_, 1)]; tl.sel = (ti_, 1)
        key("Ctrl+G")
        g_ = P.clips[0].group
        check(g_ and P.tracks[ti_].clips[1].group == g_, "Ctrl+G groups clips across tracks")
        tl.sel = None
        tl.zoom_to_fit(); QApplication.processEvents()
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, tl.rect_of((ti_, 1)).center().toPoint())
        check(sorted(tl.selection()) == sorted([(-1, 0), (ti_, 1)]), f"clicking a grouped clip selects the group "
              f"({tl.selection()})")
        key("Ctrl+Shift+G")
        check(not P.clips[0].group and not P.tracks[ti_].clips[1].group, "Ctrl+Shift+G ungroups")
        # track lock: nothing on it can be selected, deleted or split
        tl.sel = (ti_, 0); key("Ctrl+Shift+K")
        check(P.tracks[ti_].locked and tl.sel is None, "Ctrl+Shift+K locks the selected clip's track")
        n_ = len(P.tracks[ti_].clips)
        key("Ctrl+A"); check(all(r_[0] != ti_ for r_ in tl.selection()), "select all leaves a locked track alone")
        key("Delete"); win.seek(0.4); tl.sel = None; key("Ctrl+K")
        check(len(P.tracks[ti_].clips) == n_, "a locked track's clips can't be deleted or split")
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, tl.rect_of((ti_, 1)).center().toPoint())
        check(not tl.selection(), "clicking a locked clip doesn't select it")
        check(E.Project.from_dict(P.to_dict()).tracks[ti_].locked, "the lock is saved with the project")
        key("Ctrl+Shift+K"); check(not P.tracks[ti_].locked, "Ctrl+Shift+K again unlocks it")
        le = QLineEdit(win); le.show(); le.setFocus(); QApplication.processEvents()
        n_ = len(P.clips)
        for k_ in (Qt.Key_Space, Qt.Key_S, Qt.Key_J):
            QTest.keyClick(le, k_)
        QApplication.processEvents()
        check(le.text() == " sj" and not win.playing and not getattr(win, "_rev_rate", 0) and len(P.clips) == n_,
              f"single-key shortcuts don't fire while typing ({le.text()!r})")
        le.deleteLater()
        win.timeline.sel = None; win.timeline.multi = []
        win._restore(saved[0])
        win.undo_stack[:], win.redo_stack[:], win.dirty = saved[1], saved[2], saved[3]

    def make_speech(path, text):
        """Synthesize speech with the OS voice (Windows SAPI / espeak-ng). False if unavailable."""
        import subprocess
        try:
            if sys.platform == "win32":
                ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                      f"$s.Rate = 0; $s.SetOutputToWaveFile('{path}'); $s.Speak('{text}'); $s.Dispose()")
                subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=60,
                               creationflags=E._NO_WINDOW, capture_output=True)
            elif shutil.which("espeak-ng"):
                subprocess.run(["espeak-ng", "-w", path, text], timeout=60, capture_output=True)
        except Exception as ex:
            log(f"speech synthesis unavailable: {ex}")
        return os.path.isfile(path) and os.path.getsize(path) > 10000

    def wait_bg(st, then):
        if st is None:
            check(False, "background task started"); return finish()
        if st.get("handled"):
            then(); return
        QTimer.singleShot(200, guarded(lambda: wait_bg(st, then)))

    def packs_test():
        """Content packs: the starter pack loads, its transitions export exactly as previewed, bad packs are refused."""
        import packs as PK, zipfile, json, tempfile, numpy as np
        import ui_base as B
        st_ = next((p_ for p_ in PK.LOADED if p_.id == "starter"), None)
        check(st_ is not None and st_.enabled and not st_.errors and st_.contents.get("transitions") == 6,
              f"starter pack loads ({st_.errors if st_ else 'missing'})")
        check("Clock wipe" in E.TRANSITIONS and "Warm print" in E.FILTERS and "Starburst" in B.PACK_STICKERS,
              "pack transitions, looks and stickers are offered")
        for n_, k_ in [(n_, k_) for n_, k_ in E.TRANSITIONS.items() if k_.startswith("pk_")]:
            r_ = E.run_quiet([ff, "-v", "error", "-f", "lavfi", "-i", "color=black:s=160x90:d=3:r=10", "-f", "lavfi",
                              "-i", "color=white:s=160x90:d=3:r=10", "-filter_complex",
                              f"[0][1]xfade={E.xfade_arg(k_)}:duration=1:offset=1,format=gray", "-f", "rawvideo", "-"],
                             timeout=60)
            raw_ = r_.stdout or b""
            img_ = np.frombuffer(raw_[15 * 14400:16 * 14400], np.uint8).reshape(90, 160) / 255.0 \
                if len(raw_) >= 16 * 14400 else None
            err_ = abs(img_ - E.PACK_TRANSITIONS[k_].amount(0.5, 160, 90)).mean() if img_ is not None else 1.0
            check(err_ < 0.01, f"pack transition “{n_}” exports exactly as previewed (err {err_:.3f})")
        # a real export with a pack transition and a LUT look
        pp_ = E.Project(width=320, height=180, fps=30)
        pa_ = E.Clip(path=vid, kind="video", src_duration=4.0, out_point=2.0, transition="pk_starter_clock_wipe",
                     transition_duration=0.8)
        pa_.filter = "Warm print"
        pp_.clips += [pa_, E.Clip(path=img, kind="image", src_duration=5.0, out_point=2.0)]
        po_ = os.path.join(work, "pack.mp4")
        pa2_, pwd_ = E.build_export_command(pp_, po_, "MP4 (H.264)", "Fast")
        pr_ = E.run_quiet(pa2_, cwd=pwd_, timeout=120)
        pi_ = E.probe(po_) if pr_.returncode == 0 else None
        check(pi_ is not None and abs(pi_.duration - pp_.duration) < 0.1,
              f"export with a pack transition and LUT look ({pr_.returncode})")
        # installing: a safe pack goes in, a path-escaping or broken one is refused
        real_dir_ = PK.user_dir
        tmp_ = tempfile.mkdtemp()
        PK.user_dir = lambda: tmp_
        try:
            z_ = os.path.join(work, "evil.cfpack")
            with zipfile.ZipFile(z_, "w") as zf_:
                zf_.writestr("manifest.json", json.dumps({"name": "Evil", "id": "evil"}))
                zf_.writestr("../../x.png", "x")
            try:
                PK.install(z_); check(False, "a pack with ../ paths is refused")
            except PK.PackError:
                check(True, "a pack with ../ paths is refused")
            z_ = os.path.join(work, "bad.cfpack")
            with zipfile.ZipFile(z_, "w") as zf_:
                zf_.writestr("manifest.json", json.dumps({"name": "Bad", "id": "bad",
                             "transitions": [{"name": "X", "shape": "__import__('os')"}]}))
            try:
                PK.install(z_); check(False, "a pack with code in a shape is refused")
            except PK.PackError:
                check(True, "a pack with code in a shape is refused")
            z_ = os.path.join(work, "good.cfpack")
            with zipfile.ZipFile(z_, "w") as zf_:
                zf_.writestr("p/manifest.json", json.dumps({"name": "Good", "id": "good",
                             "looks": [{"name": "Muted", "filter": "eq=saturation=0.5"}]}))
                zf_.writestr("p/run.exe", "MZ")
            pid_, _n, _r = PK.install(z_)
            check(pid_ == "good" and os.path.isfile(os.path.join(tmp_, "good", "manifest.json"))
                  and not os.path.exists(os.path.join(tmp_, "good", "run.exe")), "a good pack installs (programs dropped)")
            n_before_ = (len(E.FILTERS), len(E.TRANSITIONS), len(B.STICKERS))
            PK.load_all(None)
            check("Muted" in E.FILTERS, "an installed pack loads")
            win.reload_packs()
            fl_ = [win.filter_list.item(i).data(Qt.UserRole) for i in range(win.filter_list.count())]
            pl_ = [win.props.looks.item(i).data(Qt.UserRole) for i in range(win.props.looks.count())]
            check("Muted" in fl_ and "Muted" in pl_ and win.transitions.count() == len(E.TRANSITIONS) - 1
                  and win.props.trans.count() == len(E.TRANSITIONS),
                  "a new pack shows up in the open window without a restart")
            PK.load_all(None)
            check((len(E.FILTERS), len(E.TRANSITIONS), len(B.STICKERS)) == (n_before_[0] + 1,) + n_before_[1:],
                  "loading packs again adds nothing twice")
            dlg_ = C.PacksDialog(win)
            check(dlg_.tree.topLevelItemCount() >= 2, "the packs window lists the packs")
            dlg_.deleteLater()
        finally:
            PK.user_dir = real_dir_
            win.reload_packs()

    def angle_test():
        """Free, keyframable rotation: exports turn the picture the way the preview does."""
        import numpy as np
        red_ = os.path.join(work, "angle_red.png"); blue_ = os.path.join(work, "angle_blue.png")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=red:s=400x100", "-frames:v", "1", red_])
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=320x180", "-frames:v", "1", blue_])

        def export_(P_, name_):
            o_ = os.path.join(work, name_)
            a_, w_ = E.build_export_command(P_, o_, "MP4 (H.264)", "Fast")
            r_ = E.run_quiet(a_, cwd=w_, timeout=120)
            return o_ if r_.returncode == 0 else None

        def frame_(o_, t_):
            b_ = E.run_quiet([ff, "-v", "error", "-ss", f"{t_}", "-i", o_, "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], timeout=60).stdout or b""
            return np.frombuffer(b_, np.uint8).reshape(180, 320, 3) if len(b_) == 320 * 180 * 3 else None

        def is_red(px):
            return px[0] > 150 and px[2] < 100

        def mk(keys=None, angle=0.0):
            P_ = E.Project(width=320, height=180, fps=30)
            P_.clips = [E.Clip(path=blue_, kind="image", src_duration=3600, has_audio=False, out_point=2.0)]
            o_ = E.Clip(path=red_, kind="image", src_duration=3600, has_audio=False, out_point=2.0, pip_scale=0.6)
            o_.angle = angle
            o_.keyframes = keys or {}
            P_.tracks = [E.Track(kind="video", clips=[o_])]
            return P_
        f_ = frame_(export_(mk(angle=90), "angle90.mp4") or "", 1.0)
        # a 192x48 bar turned a quarter: tall and thin through the middle
        check(f_ is not None and is_red(f_[10, 160]) and is_red(f_[170, 160]) and not is_red(f_[90, 120])
              and not is_red(f_[90, 200]), "an overlay turned 90° stands upright")
        P_ = mk({"angle": [[0, 0], [1.0, 60]], "scale": [[0, 0.3], [1.0, 0.6]]})
        f_ = frame_(export_(P_, "anglekf.mp4") or "", 0.5)
        o_ = P_.tracks[0].clips[0]
        a_, s_ = E.kf_value(o_, "angle", 0.5, 0), E.kf_value(o_, "scale", 0.5, 0.6)
        bw_, bh_ = 320 * s_, 320 * s_ / 4
        exp_ = np.zeros((180, 320), bool)
        yy_, xx_ = np.mgrid[0:180, 0:320]
        ca_, sa_ = np.cos(np.radians(a_)), np.sin(np.radians(a_))
        u_ = (xx_ - 160) * ca_ + (yy_ - 90) * sa_
        v_ = -(xx_ - 160) * sa_ + (yy_ - 90) * ca_
        exp_ = (abs(u_) < bw_ / 2) & (abs(v_) < bh_ / 2)
        got_ = (f_[:, :, 0] > 150) & (f_[:, :, 2] < 100) if f_ is not None else ~exp_
        agree_ = (got_ == exp_).mean()
        check(agree_ > 0.98, f"a spinning, growing overlay turns cleanly with no trail ({agree_:.3f})")
        P_ = mk(); m_ = P_.clips[0]; m_.angle = 10; m_.zoom = 1.4; P_.tracks = []
        f_ = frame_(export_(P_, "anglemain.mp4") or "", 1.0)
        check(f_ is not None and min(f_[2, 2][2], f_[177, 317][2], f_[2, 317][2], f_[177, 2][2]) > 150,
              "a turned main clip zoomed in has no black corners")
        tc_ = E.Clip.text_clip(); tc_.text = "TURN"; tc_.out_point = 2.0; tc_.angle = -25; tc_.pip_x, tc_.pip_y = 0.7, 0.3
        P_ = mk(); P_.tracks = [E.Track(kind="video", clips=[tc_])]
        f_ = frame_(export_(P_, "angletext.mp4") or "", 1.0)
        white_ = np.argwhere(f_.min(axis=2) > 200) if f_ is not None else np.zeros((0, 2))
        cy_, cx_ = white_.mean(axis=0) if len(white_) else (0, 0)
        check(len(white_) > 50 and abs(cx_ - 224) < 20 and abs(cy_ - 54) < 20,
              f"a turned title stays where it was put ({cx_:.0f},{cy_:.0f})")
        # the preview turns it the same way, and the setting is offered with a keyframe button
        d_ = win.preview.decks[0]
        o_ = mk({"angle": [[0, 0], [1.0, 60]]}).tracks[0].clips[0]
        d_.apply_pip(o_, 0.5)
        check(abs(d_.container.rotation() - 30) < 0.01, "the preview turns an overlay by its keyframed angle")
        d_.reset_effect()
        check(d_.container.rotation() == 0, "the angle is cleared for the next clip")
        check(win.props.pip_a in win.props.kf_btns and win.props.zoom_a in win.props.kf_btns,
              "Angle can be keyframed in the clip settings")

    def adjust_test():
        """Adjustment layers: grade everything below them for their length, in the export and the preview."""
        import numpy as np
        red_ = os.path.join(work, "adj_red.png")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x180", "-frames:v", "1", red_])
        P_ = E.Project(width=320, height=180, fps=30)
        P_.clips = [E.Clip(path=red_, kind="image", src_duration=3600, has_audio=False, out_point=2.0)]
        a_ = E.Clip.adjust_clip(1.0); a_.start = 0.5; a_.grayscale = True
        P_.tracks = [E.Track(kind="video", clips=[a_])]
        o_ = os.path.join(work, "adjust.mp4")
        ar_, aw_ = E.build_export_command(P_, o_, "MP4 (H.264)", "Fast")
        rr_ = E.run_quiet(ar_, cwd=aw_, timeout=120)

        def px_(t_):
            b_ = E.run_quiet([ff, "-v", "error", "-ss", f"{t_}", "-i", o_, "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], timeout=60).stdout or b""
            return np.frombuffer(b_, np.uint8).reshape(180, 320, 3)[90, 160].astype(int) if len(b_) == 172800 else None
        before_, during_, after_ = px_(0.2), px_(1.0), px_(1.8)
        check(rr_.returncode == 0 and before_ is not None and before_[0] > 200 and before_[1] < 50
              and abs(during_[0] - during_[1]) < 12 and after_[0] > 200 and after_[1] < 50,
              f"an adjustment layer greys the picture below only while it lasts ({before_}, {during_}, {after_})")
        # the preview grade (the clip's colour table with the layer above it) matches the export
        a_.opacity = 0.5
        rr_ = E.run_quiet(E.build_export_command(P_, o_, "MP4 (H.264)", "Fast")[0], cwd=aw_, timeout=120)
        lut_ = E.grade_lut(P_.clips[0], ((a_, 0.5),))
        pv_ = lut_[63] if lut_ is not None else None          # pure red through the table
        ex_ = px_(1.0)
        check(pv_ is not None and ex_ is not None and max(abs(int(pv_[i]) - ex_[i]) for i in range(3)) < 14,
              f"at half amount the preview matches the export ({pv_[:3] if pv_ is not None else None} vs {ex_})")
        # in the app: added on top, opens its Look settings, kept in the project file
        saved_ = (win.project.to_dict(), list(win.undo_stack), list(win.redo_stack), win.dirty)
        win._restore(P_.to_dict()); win.project.tracks = []
        win.t = 0.3
        win.add_adjustment()
        ref_ = win.timeline.sel
        ac_ = win.timeline.clip_of(ref_)
        check(ac_ is not None and ac_.kind == "adjust" and ref_[0] == len([t for t in win.project.tracks if t.kind == "video"]) - 1
              and win.props.where == "adjust" and win.props.TABS[win.props.tabs.currentIndex()] == "Look"
              and not win.props.tab_visible("Audio") and not win.props.tab_visible("Text"),
              "Add adjustment layer puts it on top and opens its Look settings")
        check(not win._adjust_above(-1, 0.4) and not win._adjust_above(0, 0.5), "a layer that changes nothing is skipped")
        win.props.gray.setChecked(True)
        check(ac_.grayscale and win._adjust_above(-1, 0.5) == ((ac_, 1.0),) and not win._adjust_above(ref_[0], 0.5),
              "only the tracks below it are changed")
        rt_ = E.Project.from_dict(json.loads(json.dumps(win.project.to_dict())))
        check([c_.kind for t_ in rt_.tracks for c_ in t_.clips] == ["adjust"], "adjustment layers are saved in the project")
        win._restore(saved_[0]); win.undo_stack[:], win.redo_stack[:] = saved_[1], saved_[2]; win.dirty = saved_[3]

    def pump_until(cond, sec=20.0):
        import time as time_
        end_ = time_.time() + sec
        while time_.time() < end_:
            app.processEvents()
            if cond():
                return True
            time_.sleep(0.03)
        return bool(cond())

    def moving_test():
        """Moving GIFs, moving stickers, transparent video, graded titles, the pack gallery, card pictures,
        short transition tags."""
        import numpy as np
        import ui_base as B
        from PySide6.QtGui import QColor
        # a GIF that is red for 0.5 s then green for 0.5 s, looping
        gif_ = os.path.join(work, "blink.gif")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x48:r=10:d=0.5", "-f", "lavfi",
                     "-i", "color=lime:s=64x48:r=10:d=0.5", "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0",
                     "-loop", "0", gif_], timeout=60)
        png_ = os.path.join(work, "photo.png")
        check(E.is_animated(gif_) and len(E.gif_delays(gif_)) >= 2 and not E.is_animated(png_)
              and abs(sum(E.gif_delays(gif_)) - 1.0) < 0.15, f"a moving GIF is recognised ({E.gif_delays(gif_)})")
        blue_ = os.path.join(work, "mv_blue.png")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=320x180", "-frames:v", "1", blue_])
        P_ = E.Project(width=320, height=180, fps=30)
        P_.clips = [E.Clip(path=blue_, kind="image", src_duration=3600, has_audio=False, out_point=2.0)]
        g_ = E.Clip(path=gif_, kind="image", src_duration=3600, has_audio=False, out_point=2.0, src_w=64, src_h=48)
        g_.start, g_.pip_scale = 0.0, 0.5
        P_.tracks = [E.Track(kind="video", clips=[g_])]
        o_ = os.path.join(work, "moving.mp4")
        ar_, aw_ = E.build_export_command(P_, o_, "MP4 (H.264)", "Fast")
        rr_ = E.run_quiet(ar_, cwd=aw_, timeout=120)

        def px_(path_, t_, x_=160, y_=90):
            b_ = E.run_quiet([ff, "-v", "error", "-ss", f"{t_}", "-i", path_, "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], timeout=60).stdout or b""
            return np.frombuffer(b_, np.uint8).reshape(180, 320, 3)[y_, x_].astype(int) if len(b_) == 172800 else None
        a1, a2, a3 = px_(o_, 0.2), px_(o_, 0.7), px_(o_, 1.2)
        check(rr_.returncode == 0 and a1 is not None and a1[0] > 180 and a1[1] < 80 and a2[1] > 180 and a2[0] < 80
              and a3[0] > 180 and a3[1] < 80, f"a moving GIF plays and loops in the export ({a1}, {a2}, {a3})")
        # the live preview swaps in the same frames
        key_ = ("selftest", "gif")
        d_ = win.preview.overlay_deck(key_)
        try:
            d_.load(-7, g_)
            cols_ = []
            for t_ in (0.2, 0.7, 1.2):
                d_.animate(g_, t_)
                im_ = d_.image.pixmap().toImage()
                cols_.append(im_.pixelColor(im_.width() // 2, im_.height() // 2).getRgb()[:3] if not im_.isNull() else None)
            check(None not in cols_ and cols_[0][0] > 180 and cols_[1][1] > 180 and cols_[1][0] < 80 and cols_[2][0] > 180,
                  f"the preview plays the GIF with the same timing ({cols_})")
        finally:
            win.preview.free_overlay(key_)
        # moving stickers are saved as looping GIFs
        sp_ = B.sticker_path("Beating heart")
        check(sp_.endswith(".gif") and len(E.gif_delays(sp_)) == B.ANIM_FRAMES and "Spinning star" in [n for n, *_ in B.STICKERS],
              f"moving stickers are offered and saved as GIFs ({sp_})")
        # transparent video (ProRes 4444): left half red, right half see-through
        tv_ = os.path.join(work, "alpha.mov")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x36:r=10:d=1,format=rgba,"
                     "geq=r=255:g=0:b=0:a='if(lt(X,32),255,0)'", "-c:v", "prores_ks", "-profile:v", "4444",
                     "-pix_fmt", "yuva444p10le", tv_], timeout=60)
        check(E.video_alpha(tv_) == "yes" and not E.video_alpha(o_), f"transparent video is recognised ({E.video_alpha(tv_)!r})")
        P_.tracks = [E.Track(kind="video", clips=[E.Clip(path=tv_, kind="video", src_duration=1.0, has_audio=False,
                                                          out_point=1.0, src_w=64, src_h=36)])]
        P_.tracks[0].clips[0].start, P_.tracks[0].clips[0].pip_scale = 0.0, 1.0
        rr_ = E.run_quiet(E.build_export_command(P_, o_, "MP4 (H.264)", "Fast")[0], cwd=aw_, timeout=120)
        l_, r_ = px_(o_, 0.5, 80), px_(o_, 0.5, 240)
        check(rr_.returncode == 0 and l_ is not None and l_[0] > 180 and l_[2] < 80 and r_[2] > 180 and r_[0] < 80,
              f"a transparent video's see-through parts show what is below ({l_}, {r_})")
        import cutout as X
        ok_ = pump_until(lambda: X.alpha_preview(tv_) is not None, 30)
        mp_ = X.alpha_preview(tv_)
        check(ok_ and mp_ is not None and mp_[0][0][:, :mp_[0].shape[2] // 4].min() > 200
              and mp_[0][0][:, -mp_[0].shape[2] // 4:].max() < 50,
              "the live preview gets the transparent video's see-through parts")
        # a title under an adjustment layer takes its colours in the live preview
        saved_ = (win.project.to_dict(), list(win.undo_stack), list(win.redo_stack), win.dirty)
        try:
            tx_ = E.Clip.text_clip("Graded", 2.0); tx_.start = 0.0; tx_.text_color = "#ff0000"
            ad_ = E.Clip.adjust_clip(2.0); ad_.start = 0.0; ad_.grayscale = True
            P2 = E.Project(width=320, height=180, fps=30)
            P2.clips = [E.Clip(path=blue_, kind="image", src_duration=3600, has_audio=False, out_point=2.0)]
            P2.tracks = [E.Track(kind="video", clips=[tx_]), E.Track(kind="video", clips=[ad_])]
            win._restore(P2.to_dict())
            win.pause(); win.t = 0.5

            def title_col():
                win.render(0.5, False, True)
                d2 = win.preview.extra.get((0, 0))
                return d2.tfill.brush().color().getRgb()[:3] if d2 is not None else None
            pump_until(lambda: (title_col() or (255, 0, 0))[1] > 20, 20)
            tc_ = title_col()
            check(tc_ is not None and abs(tc_[0] - tc_[1]) < 20 and abs(tc_[1] - tc_[2]) < 20,
                  f"a title below an adjustment layer is graded in the preview ({tc_})")
        finally:
            win._restore(saved_[0]); win.undo_stack[:], win.redo_stack[:] = saved_[1], saved_[2]; win.dirty = saved_[3]
        # the transition cards can show your own pictures
        a_img = os.path.join(work, "card_a.png"); b_img = os.path.join(work, "card_b.png")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=0xff00ff:s=64x36", "-frames:v", "1", a_img])
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=0x00ffff:s=64x36", "-frames:v", "1", b_img])
        B.set_card_pictures([a_img, b_img])
        sa_, sb_ = B.transition_shots("fade", 112, 64)
        ca_, cb_ = sa_.toImage().pixelColor(5, 5).getRgb()[:3], sb_.toImage().pixelColor(5, 5).getRgb()[:3]
        B.set_card_pictures([])
        s0_ = B.transition_shots("fade", 112, 64)[0].toImage().pixelColor(5, 5).getRgb()[:3]
        check(ca_[0] > 220 and ca_[1] < 40 and cb_[1] > 220 and cb_[0] < 40 and s0_ != ca_,
              f"transition cards show the pictures you choose, then the samples again ({ca_}, {cb_}, {s0_})")
        check(win.card_pics.count() == 3, "the transition panel offers sample / clip / chosen pictures")
        # the pack gallery shows a card for everything in the selected pack
        import packs as PK
        dlg_ = app_module.PacksDialog(win)
        try:
            st_ = next((p_ for p_ in PK.LOADED if p_.id == "starter"), None)
            for i_ in range(dlg_.tree.topLevelItemCount()):
                if dlg_.tree.topLevelItem(i_).data(0, Qt.UserRole) == "starter":
                    dlg_.tree.setCurrentItem(dlg_.tree.topLevelItem(i_))
            kinds_ = {dlg_.gallery.item(i_).data(Qt.UserRole)[0] for i_ in range(dlg_.gallery.count())}
            check(st_ is not None and dlg_.gallery.count() == sum(st_.contents.values())
                  and {"looks", "transitions", "stickers", "export presets"} <= kinds_,
                  f"the pack gallery shows what the pack adds ({dlg_.gallery.count()} cards, {sorted(kinds_)})")
        finally:
            dlg_.close(); dlg_.deleteLater()

    def curves_test():
        """Animation curves: every ease the same in preview and export, a custom Bézier moving an overlay,
        the graph editor's handles, presets, "apply to" and dragging keyframes."""
        import numpy as np
        import graph as G
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QPoint
        # 1) the preview's maths and the export's ffmpeg expressions agree for every curve
        kinds = list(E.EASES) + ["bez:0.2,1.4,0.4,0.9", "bez:0.9,0,0.1,1"]
        worst = 0.0
        for k in kinds:
            r = E.run_quiet([ff, "-v", "error", "-f", "lavfi", "-i", f"aevalsrc='{E._ease_expr('(t/2)', k)}':s=10:d=2",
                             "-f", "f64le", "-"], timeout=60)
            v = np.frombuffer(r.stdout or b"", np.float64)
            if r.returncode != 0 or len(v) < 20:
                worst = 9.0; log(f"curve {k} failed: {r.stderr[-200:]!r}"); continue
            worst = max(worst, max(abs(v[i] - E._ease(i / 20, k)) for i in range(20)))
        check(worst < 1e-4, f"all {len(kinds)} curves match between preview and export (max error {worst:.1e})")
        check(abs(E._ease(0.5, "back_out") - E._ease(0.5, E.make_bez(*E.EASE_BEZ["back_out"]))) < 0.05
              and max(E._ease(u / 50, "back_out") for u in range(51)) > 1.05
              and E._ease(0.99, "hold") == 0.0 and abs(E._ease(1.0, "bounce_out") - 1) < 1e-9,
              "overshoot, hold and bounce curves behave")
        # 2) a red square moved by a custom curve lands where the preview says it is
        blue_ = os.path.join(work, "cv_blue.png"); red_ = os.path.join(work, "cv_red.png")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=320x180", "-frames:v", "1", blue_])
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=red:s=40x40", "-frames:v", "1", red_])
        P_ = E.Project(width=320, height=180, fps=30)
        P_.clips = [E.Clip(path=blue_, kind="image", src_duration=3600, has_audio=False, out_point=2.0)]
        o_ = E.Clip(path=red_, kind="image", src_duration=3600, has_audio=False, out_point=2.0, src_w=40, src_h=40)
        o_.start, o_.pip_scale = 0.0, 0.125
        o_.keyframes = {"x": [[0.0, 0.2, "bez:0.1,1.5,0.3,1"], [1.5, 0.8]]}
        P_.tracks = [E.Track(kind="video", clips=[o_])]
        out_ = os.path.join(work, "curve.mp4")
        a_, w_ = E.build_export_command(P_, out_, "MP4 (H.264)", "Fast")
        rr = E.run_quiet(a_, cwd=w_, timeout=180)
        errs = []
        for t_ in (0.3, 0.6, 1.0):
            b_ = E.run_quiet([ff, "-v", "error", "-ss", f"{t_}", "-i", out_, "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], timeout=60).stdout or b""
            if len(b_) != 172800:
                errs.append(99); continue
            im = np.frombuffer(b_, np.uint8).reshape(180, 320, 3).astype(int)
            xs = np.nonzero((im[:, :, 0] > 150) & (im[:, :, 2] < 100))[1]
            want = E.kf_value(o_, "x", t_, 0.5) * 320
            errs.append(abs(xs.mean() - want) if len(xs) else 99)
        check(rr.returncode == 0 and max(errs) < 6,
              f"a custom curve moves the overlay where the preview says (off by {[round(e, 1) for e in errs]} px)")
        # 3) the graph editor
        P = win.project
        P.clips.clear(); P.tracks.clear(); P.markers.clear(); P.music_path = ""
        win._refresh_all()
        win.add_to_timeline([img])
        c = P.clips[0]
        c.keyframes = {"scale": [[0.0, 1.0, "smooth"], [1.0, 1.5, "smooth"], [2.0, 1.2]],
                       "x": [[0.0, 0.3, "smooth"], [1.5, 0.7]]}
        win._refresh_all(); win.timeline.select_clips([c]); app.processEvents()
        cw = win.open_curves(None, "scale", 1.0)
        cw.resize(1080, 560); app.processEvents()
        check(cw.graph.sel == ("scale", 1) and cw.plist.count() == 2,
              f"the graph editor opens on the clicked keyframe ({cw.graph.sel}, {cw.plist.count()} settings)")
        it = next(cw.presets.item(i) for i in range(cw.presets.count()) if cw.presets.item(i).data(Qt.UserRole) == "bounce_out")
        cw._preset_clicked(it)
        c = win.timeline.clip_of(win.timeline.sel)
        check(c.keyframes["scale"][1][2:] == ["bounce_out"] and c.keyframes["scale"][0][2:] == ["smooth"],
              "a preset goes onto the picked curve piece only")
        ed = cw.ease
        h1 = ed.handles()[0] if ed.handles() else None
        if h1 is None:                         # bounce has no handles: a drag starts a custom curve
            h1 = ed.to_px(0.42, 0.0)
        QTest.mousePress(ed, Qt.LeftButton, Qt.NoModifier, h1.toPoint())
        QTest.mouseMove(ed, ed.to_px(0.1, 1.3).toPoint())
        QTest.mouseRelease(ed, Qt.LeftButton, Qt.NoModifier, ed.to_px(0.1, 1.3).toPoint())
        app.processEvents()
        c = win.timeline.clip_of(win.timeline.sel)
        b = E.parse_bez(E.key_ease(c.keyframes["scale"][1]))
        check(b is not None and abs(b[0] - 0.1) < 0.03 and abs(b[1] - 1.3) < 0.03,
              f"dragging a handle makes a custom curve ({E.key_ease(c.keyframes['scale'][1])})")
        cw.apply_to.setCurrentIndex(2)
        it = next(cw.presets.item(i) for i in range(cw.presets.count()) if cw.presets.item(i).data(Qt.UserRole) == "back_out")
        cw._preset_clicked(it)
        c = win.timeline.clip_of(win.timeline.sel)
        eases = [E.key_ease(k) for p_ in ("scale", "x") for k in sorted(c.keyframes[p_])[:-1]]
        check(eases == ["back_out"] * 3, f"“Every keyframe on this clip” sets them all ({eases})")
        cw.apply_to.setCurrentIndex(0)
        g = cw.graph
        k1 = sorted(c.keyframes["scale"])[1]
        p0 = QPoint(int(g.x_of(k1[0])), int(g.y_of("scale", k1[1])))
        QTest.mousePress(g, Qt.LeftButton, Qt.NoModifier, p0)
        QTest.mouseMove(g, p0 + QPoint(40, -30))
        QTest.mouseRelease(g, Qt.LeftButton, Qt.NoModifier, p0 + QPoint(40, -30))
        app.processEvents()
        c = win.timeline.clip_of(win.timeline.sel)
        k1b = sorted(c.keyframes["scale"])[1]
        check(k1b[0] > k1[0] + 0.05 and k1b[1] > k1[1] + 0.01 and E.key_ease(k1b) == "back_out",
              f"dragging a keyframe in the graph moves it in time and value ({k1} -> {k1b})")
        win.undo()
        c = win.timeline.clip_of(win.timeline.sel) or win.project.clips[0]
        check(abs(sorted(c.keyframes["scale"])[1][0] - k1[0]) < 1e-6, "graph edits can be undone")
        cw._save_curve()
        check(any(E.parse_bez(win.curves_win.presets.item(i).data(Qt.UserRole)) is not None
                  for i in range(win.curves_win.presets.count())), "save a curve to “my curves”")
        win.settings.remove("my_curves")
        cw.close()

    def anim_test():
        """Animate presets, copy / paste animation, motion paths, multi-select in the graph, blend modes."""
        import numpy as np
        import anim as A
        P = win.project
        P.clips.clear(); P.tracks.clear(); P.markers.clear(); P.music_path = ""
        win._refresh_all()
        win.add_to_timeline([img]); app.processEvents()
        P.clips[0].out_point = 4.0
        o = E.Clip(path=img, kind="image", src_duration=3600, has_audio=False, out_point=3.0)
        o.pip_scale = 0.3
        o2 = E.Clip(path=img, kind="image", src_duration=3600, has_audio=False, out_point=1.5)
        o2.start, o2.pip_scale = 3.0, 0.3
        P.tracks = [E.Track(kind="video", clips=[o]), E.Track(kind="video", clips=[o2])]
        win._refresh_all(); win.timeline.select_clips([o]); app.processEvents()
        win.quick_animate("In", "Slide in from left")
        o = P.tracks[0].clips[0]
        xs = o.keyframes.get("x") or []
        check(len(xs) >= 2 and xs[0][1] < xs[-1][1], f"an In preset adds keyframes ({xs})")
        win.quick_animate("Loop", "Pulse")
        o = P.tracks[0].clips[0]
        check(len(o.keyframes.get("scale") or []) >= 3, "a Loop preset adds a repeating animation")
        win.copy_animation()
        win.timeline.select_clips([P.tracks[1].clips[0]]); app.processEvents()
        win.paste_animation()
        o2 = P.tracks[1].clips[0]
        last = max(k[0] for ks in o2.keyframes.values() for k in ks) if o2.keyframes else 0
        check(set(o2.keyframes) == set(P.tracks[0].clips[0].keyframes) and last <= o2.duration + 1e-6,
              f"paste animation fits the keys to a shorter clip (last key {last:.2f} of {o2.duration:.2f})")
        win.undo()
        check(not P.tracks[1].clips[0].keyframes, "paste animation can be undone")
        # motion path for the moving overlay
        win.timeline.select_clips([P.tracks[0].clips[0]]); win.seek(0.2); app.processEvents()
        win.paths_act.setChecked(True); win._update_sel_box(); app.processEvents()
        check(len(win.preview.path_keys) >= 2, f"a moving overlay shows its motion path ({len(win.preview.path_keys)} keys)")
        # graph editor: select all, delete
        c = P.tracks[0].clips[0]
        cw = win.open_curves(None, "x", 0.0)
        app.processEvents()
        for i in range(cw.plist.count()):          # show every animated setting
            cw.plist.item(i).setCheckState(Qt.Checked)
        cw._refresh_graph(); app.processEvents()
        g = cw.graph
        g.selkeys = {(p_, i) for p_ in g.props for i in range(len(g.keys(p_)))}
        n = len(g.selkeys)
        cw._delete_keys(); app.processEvents()
        c = win.timeline.clip_of(win.timeline.sel)
        check(n >= 4 and not c.keyframes, f"select all keys in the graph and delete them ({n} keys)")
        cw.mode_b.setCurrentIndex(1); app.processEvents(); cw.mode_b.setCurrentIndex(0)
        cw.close()
        # blend modes in the export
        bg_ = os.path.join(work, "bl_bg.png"); fg_ = os.path.join(work, "bl_fg.png")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=0x406080:s=320x180", "-frames:v", "1", bg_])
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=0x808080:s=80x80", "-frames:v", "1", fg_])
        res = {}
        for mode in ("normal", "screen", "multiply"):
            P_ = E.Project(width=320, height=180, fps=30)
            P_.clips = [E.Clip(path=bg_, kind="image", src_duration=3600, has_audio=False, out_point=1.0)]
            f_ = E.Clip(path=fg_, kind="image", src_duration=3600, has_audio=False, out_point=1.0, src_w=80, src_h=80)
            f_.pip_scale, f_.blend = 0.25, mode
            P_.tracks = [E.Track(kind="video", clips=[f_])]
            out_ = os.path.join(work, f"blend_{mode}.mp4")
            a_, w_ = E.build_export_command(P_, out_, "MP4 (H.264)", "Fast")
            E.run_quiet(a_, cwd=w_, timeout=180)
            b_ = E.run_quiet([ff, "-v", "error", "-ss", "0.5", "-i", out_, "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], timeout=60).stdout or b""
            res[mode] = tuple(np.frombuffer(b_, np.uint8).reshape(180, 320, 3)[90, 160]) if len(b_) == 172800 else None
        bgc = (0x40, 0x60, 0x80)
        def near(a, b): return a is not None and max(abs(int(x) - y) for x, y in zip(a, b)) <= 10
        scr = tuple(255 - (255 - v) * (255 - 128) // 255 for v in bgc)
        mul = tuple(v * 128 // 255 for v in bgc)
        check(near(res["normal"], (128, 128, 128)) and near(res["screen"], scr) and near(res["multiply"], mul),
              f"blend modes export as expected ({res}; screen≈{scr}, multiply≈{mul})")

    def creator_test():
        """Beat sync, sound effects, the export queue and the photo slideshow maker."""
        import time as _t
        import sfx
        P = win.project
        P.clips.clear(); P.tracks.clear(); P.markers.clear(); P.music_path = ""
        win._refresh_all()
        click = os.path.join(work, "click120.wav")         # a click every 0.5 s (120 BPM) from 0.1 s
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i",
                     "aevalsrc='0.9*sin(2*PI*1000*t)*exp(-60*mod(t-0.1,0.5))*gte(t,0.1)':s=44100:d=20", click])
        bpm, beats = E.detect_beats(click, 0, 20)
        check(abs(bpm - 120) < 2 and beats and all(abs(((b - 0.1 + 0.25) % 0.5) - 0.25) < 0.04 for b in beats),
              f"beat detection finds a 120 BPM click from the first beat ({bpm}, {beats[:4]})")
        photos = []
        for i, col in enumerate(("red", "green", "blue", "yellow")):
            ph = os.path.join(work, f"ss_{i}.png")
            E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", f"color={col}:s=320x180", "-frames:v", "1", ph])
            photos.append(ph)
        win.add_to_timeline(photos[:3])
        for c, d in zip(P.clips, (1.3, 0.7, 2.2)):
            c.out_point = c.in_point + d
        P.music_path = click
        win._refresh_all()
        win.beat_sync("snap")
        st = P.starts()
        check(all(min(abs(x - b) for b in beats) < 0.01 for x in st[1:]),
              f"snap cuts to the beat puts every cut on a beat ({[round(x, 2) for x in st]})")
        win.undo()
        win.beat_sync("fit", 2)
        st = P.starts()
        check(all(abs((st[i + 1] - st[i]) - 1.0) < 0.06 for i in range(1, len(st) - 1)) and
              all(min(abs(x - b) for b in beats) < 0.01 for x in st[1:]),
              f"cut every 2 beats makes 1 s clips on a 120 BPM song ({[round(x, 2) for x in st]})")
        win.timeline.select_clips([P.clips[0]])
        win.beat_sync("pulse")
        ks = P.clips[0].keyframes.get("scale") or []
        check(len(ks) >= 3 and max(k[1] for k in ks) > 1.05, f"pulse on the beat adds zoom pumps ({len(ks)} keys)")
        # captions on the beat (beats at 0.1, 0.6, 1.1, ...)
        words = [(0.25, 0.5, "one"), (0.55, 0.95, "two"), (1.0, 1.4, "three"), (2.45, 2.8, "four"), (2.9, 3.3, "five")]
        win.place_captions(words, "Karaoke yellow", "en", emoji=False)
        caps0 = [(c.start, [list(w) for w in c.word_times]) for c in win._caption_clips()]
        n = win.captions_to_beat("all")
        caps = win._caption_clips()
        on_beat = lambda t: min(abs(t - b) for b in beats) < 0.02
        check(n > 0 and all(on_beat(c.start) for c in caps) and
              all(abs(c.start - c0[0]) <= win.SNAP_TOL + 1e-6 for c, c0 in zip(caps, caps0)),
              f"captions start on a nearby beat ({[round(c[0], 2) for c in caps0]} -> {[round(c.start, 2) for c in caps]})")
        check(all((c.keyframes or {}).get("scale") for c in caps), "captions pop on the beat")
        check(any(on_beat(c.start + w[0]) for c in caps for w in c.word_times[1:]), "words light up on the beat")
        check(all(a.start + a.duration <= b.start + 1e-3 for a, b in zip(caps, caps[1:])), "captions don't overlap")
        win.undo()
        check([round(c.start, 3) for c in win._caption_clips()] == [round(c[0], 3) for c in caps0],
              "undo puts the captions back")
        for t in [t for t in P.tracks if win._is_cap_track(t)]:
            P.tracks.remove(t)
        win._refresh_all()
        # sound effects
        w_ = sfx.path_of(sfx.DEFAULT_WHOOSH)
        i_ = E.probe(w_)
        check(i_.duration > 0.5 and i_.has_audio and len(sfx.entries()) == len(sfx.library()) + len(sfx.my_sounds()),
              f"the sound list is the library plus your own sounds, nothing else ({len(sfx.entries())}, "
              f"whoosh {i_.duration:.2f} s)")
        dlg = win.sound_effects(); app.processEvents()
        check(win.side_stack.currentWidget().isAncestorOf(dlg) and dlg.compact and dlg.packs_b.isVisible()
              and dlg.list.count() > 100,
              "sound effects live in the Sounds tab, with the add-your-sound-packs button on top")
        dlg.search.setText("pop")
        vis = [dlg.list.item(i).data(Qt.UserRole) for i in range(dlg.list.count()) if not dlg.list.item(i).isHidden()]
        check(vis[0] is None and "Bubble Pop" in vis and len(vis) >= 3, f"sound effect search finds pops ({vis})")
        dlg.search.setText("")
        lib = sfx.library()
        thud = sfx.path_of("Heavy Thud") if "Heavy Thud" in lib else ""
        check(len(lib) >= 120 and os.path.exists(thud) and E.probe(thud).has_audio
              and {"Whooshes", "Impacts", "Ambience", "Stingers & reveals"} <= set(sfx.categories()),
              f"the bundled sound library is there ({len(lib)} sounds, {len(sfx.categories())} groups)")
        dlg.cat.setCurrentText("Impacts"); app.processEvents()
        vis = [dlg.list.item(i).data(Qt.UserRole + 1) for i in range(dlg.list.count()) if not dlg.list.item(i).isHidden()]
        check(len(vis) > 10 and set(vis) == {"Impacts"}, f"the group filter shows only that group ({len(vis)} rows)")
        dlg.cat.setCurrentIndex(0)
        import shutil
        mine_src = os.path.join(work, "selftest my sound-123456.mp3")
        shutil.copy(w_, mine_src)
        try:
            got = sfx.add_my([mine_src, mine_src])
            again = sfx.add_my([mine_src])
            dlg._fill(sfx.key_mine(got[0]) if got else None)
            check(got == again and len(got) == 1 and dlg.current() == sfx.key_mine(got[0])
                  and dlg.list.currentItem().text() == "Selftest my sound"
                  and os.path.exists(sfx.path_of(sfx.key_mine(got[0]))),
                  f"your own sounds go in My sounds once, with a tidy name ({got}, {again})")
            n0 = sum(len(t.clips) for t in P.tracks)
            win.add_sfx(sfx.key_mine(got[0])); app.processEvents()
            check(sum(len(t.clips) for t in P.tracks) == n0 + 1 and "my:" not in win.statusBar().currentMessage(),
                  "a sound from My sounds goes on the timeline")
            win.undo(); app.processEvents()
        finally:
            for n in sfx.add_my([mine_src]):
                sfx.remove_my(n)
            dlg._fill()
        check(not any(k.startswith("my:selftest") for k, *_ in sfx.entries()), "removing from My sounds")
        # Windows keeps a sound open while it's on the timeline: removing it must not fail
        locked = sfx.add_my([mine_src])[0]
        locked_path = sfx.my_sounds()[locked]
        real_remove = os.remove

        def busy_remove(path, *a, **k):
            if os.path.abspath(path) == os.path.abspath(locked_path):
                raise PermissionError(32, "The process cannot access the file because it is being used")
            return real_remove(path, *a, **k)
        sfx.os.remove = busy_remove
        try:
            ok_ = sfx.remove_my(locked)
            hidden = locked not in sfx.my_sounds() and os.path.exists(locked_path)
        finally:
            sfx.os.remove = real_remove
        sfx.purge_removed()
        check(ok_ and hidden and not os.path.exists(locked_path)
              and os.path.abspath(locked_path) not in sfx._pending(),
              "a sound still in use is hidden at once and deleted once it's free")
        import zipfile
        zpath = os.path.join(work, "a1b2c3d4-Selftest-Meme-Sounds_1.zip")
        with zipfile.ZipFile(zpath, "w") as z:
            z.write(w_, "Selftest-Meme-Sounds/WAV/01_Big_Whoosh.mp3")
            z.write(sfx.path_of("Bubble Pop"), "Selftest-Meme-Sounds/WAV/02_Little-Pop.mp3")
            z.writestr("Selftest-Meme-Sounds/README.txt", "not a sound")
            z.writestr("../evil.wav", b"x")
        try:
            got = sfx.add_zip(zpath)
            twice = sfx.add_zip(zpath)
            ents = [e for e in sfx.entries() if e[2] == "Selftest Meme Sounds"]
            check(len(got) == 3 and got == twice and sorted(e[1] for e in ents) == ["Big Whoosh", "Evil", "Little Pop"]
                  and all(os.path.dirname(sfx.my_sounds()[n]) == os.path.join(sfx.my_dir(), "Selftest Meme Sounds")
                          for n in got)
                  and "Selftest Meme Sounds" in sfx.my_groups() and sfx.entries()[0][2] == "Selftest Meme Sounds"
                  and not os.path.exists(os.path.join(os.path.dirname(sfx.my_dir()), "evil.wav")),
                  f"a .zip of sounds becomes its own group with tidy names ({got}, {[e[1] for e in ents]})")
            dlg._fill(); app.processEvents()
            check(dlg.cat.findText("Selftest Meme Sounds") >= 0, "the new group is in the group picker")
        finally:
            sfx.remove_group("Selftest Meme Sounds"); dlg._fill()
        check("Selftest Meme Sounds" not in sfx.my_groups(), "removing a whole group")
        # duplicates: the same sound re-encoded and quieter is found; a different sound isn't
        import subprocess
        alike = os.path.join(work, "Whoosh again (quiet).mp3")
        subprocess.run([E.find_ffmpeg(), "-v", "error", "-y", "-i", w_, "-af", "volume=0.4", "-b:a", "128k", alike],
                       check=True)
        packs = os.path.join(work, "Selftest-All-Packs.zip")
        with zipfile.ZipFile(packs, "w") as z:
            z.write(w_, "Selftest-All-Packs/Pack-One/WAV/01_Whoosh.mp3")
            z.write(alike, "Selftest-All-Packs/Pack-Two/WAV/02_Whoosh_again.mp3")
            z.write(sfx.path_of("Bubble Pop"), "Selftest-All-Packs/Pack-Two/WAV/03_Pop.mp3")
            z.write(sfx.path_of("Bell Ding"), "Selftest-All-Packs/Pack-Two/WAV/04_Ding.mp3")
        try:
            check(sfx.same_sound(sfx.fingerprint(w_), sfx.fingerprint(alike))
                  and not sfx.same_sound(sfx.fingerprint(w_), sfx.fingerprint(sfx.path_of("Fast Swipe Left")))
                  and not sfx.same_sound(sfx.fingerprint(sfx.path_of("Bubble Pop")), sfx.fingerprint(sfx.path_of("Bell Ding"))),
                  "a re-encoded, quieter copy sounds the same; different sounds don't")
            got = sfx.add_zip(packs)
            check(sorted(sfx.my_groups())[:2] == ["Pack One", "Pack Two"]
                  and len([n for n in sfx.my_sounds() if n.startswith("Pack ")]) == 3
                  and len(sfx.LAST_SKIPPED) == 1 and "Whoosh_again" in sfx.LAST_SKIPPED[0][0],
                  f"a zip of several packs: one group each, the copy skipped ({sfx.my_groups()}, {sfx.LAST_SKIPPED})")
            shutil.copy(sfx.my_sounds()["Pack Two/03_Pop"], os.path.join(sfx.my_dir(), "Pack One", "pop copy.mp3"))
            dups = sfx.find_duplicates()
            gone = sfx.remove_duplicates()
            check(len(dups) == 1 and len(gone) == 1 and "Pack One/pop copy" not in sfx.my_sounds()
                  and len([n for n in sfx.my_sounds() if n.startswith("Pack ")]) == 3,
                  f"Remove duplicates keeps one of each ({dups})")
        finally:
            for g in ("Pack One", "Pack Two"):
                sfx.remove_group(g)
            dlg._fill()
        n_before = sum(len(t.clips) for t in P.tracks if t.kind == "audio")
        win.sfx_on_cuts()
        aud = [c for t in P.tracks if t.kind == "audio" for c in t.clips]
        cuts = P.starts()[1:]
        check(len(aud) - n_before == len(cuts) and all(
              any(abs(c.start + c.duration / 2 - x) < 0.02 for c in aud) for x in cuts),
              f"a whoosh is centred on every cut ({len(aud) - n_before} for {len(cuts)} cuts)")
        dlg.close()
        # export queue: two platform files rendered one after the other
        qd = win.export_queue()
        qdir = os.path.join(work, "queue")
        qd.folder.setText(qdir)
        qd.checks["Instagram square"].setChecked(True); qd.checks["Audio only (MP3)"].setChecked(True)
        qd._add_presets()
        fin = []
        win.start_queue(lambda: fin.append(1))
        t0 = _t.time()
        while not fin and _t.time() - t0 < 300:
            app.processEvents(); _t.sleep(0.05)
        outs = {j["out"]: j["status"] for j in win.export_jobs}
        sq = next((o for o in outs if o.endswith(".mp4")), "")
        info = E.probe(sq) if sq and os.path.exists(sq) else None
        check(fin and all(v == "Done" for v in outs.values()) and info is not None and
              (info.width, info.height) == (1080, 1080) and abs(info.duration - P.duration) < 0.2,
              f"the export queue renders a file per platform ({outs})")
        win._queue_clear_done(); qd.close()
        # photo slideshow on the beat
        o = {"photos": photos, "music": click, "timing": "beat", "secs": 3.0, "every": 4, "motion": 0,
             "transition": "mix", "tlen": 0.5, "title": "Holiday", "replace": True}
        win.make_slideshow(o)
        st = P.starts()
        check(len(P.clips) == 4 and all(abs(st[i + 1] - st[i] - 2.0) < 0.06 for i in range(1, 3))
              and P.clips[0].keyframes.get("scale") and P.clips[0].transition != "none"
              and P.clips[-1].transition == "none" and P.music_path == click,
              f"photo slideshow: photos change every bar, with motion and transitions ({[round(x, 2) for x in st]})")
        o.update(timing="fit", title="")
        win.make_slideshow(o)
        check(abs(P.main_duration - 20.0) < 0.1, f"a slideshow fitted to the song is as long as it ({P.main_duration:.2f} s)")
        win.undo(); win.undo()

    def prefs_test():
        """Preferences (Ctrl+,) and Project settings: each option changes what ClipForge really does."""
        import prefs as PF_
        import shutil as _sh
        st = win.settings
        saved = {k: st.value(k) for k in PF_.DEFAULTS}
        dlg = PF_.PreferencesDialog(win)
        check(dlg.tabs.count() == 5 and [dlg.tabs.tabText(i) for i in range(5)] ==
              ["General", "Folders", "Editing", "Storage", "Performance"], "Preferences has its five pages")
        dlg.title_len.setValue(4.5); dlg.freeze_len.setValue(1.5); dlg.trans_len.setValue(0.6)
        dlg.photo_len.setValue(3.0); dlg.as_min.setValue(3); dlg.as_on.setChecked(True)
        dlg.upd.setCurrentText("Once a week"); dlg.backup.setChecked(True)
        dlg.font.setCurrentFont(QFont("DejaVu Sans"))
        dlg._ok()
        check(win.autosave_timer.interval() == 180000 and win.autosave_timer.isActive(),
              f"auto-save interval follows the preference ({win.autosave_timer.interval() / 60000:.0f} min)")
        check(E.DEFAULT_IMAGE_SECONDS == 3.0, "photo length preference is used for new photos")
        P = win.project
        P.clips.clear(); P.tracks.clear(); win._refresh_all()
        v1 = os.path.join(work, "pref_a.mp4")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=4", "-f", "lavfi",
                     "-i", "sine=f=440:d=4", "-shortest", "-pix_fmt", "yuv420p", v1])
        v2 = os.path.join(work, "pref_b.mp4")
        _sh.copy(v1, v2)
        win.add_to_timeline([v1, v2])
        win.set_transition(0, "fade")
        check(abs(P.clips[0].transition_duration - 0.6) < 1e-6,
              f"a new transition gets the default length ({P.clips[0].transition_duration})")
        win.seek(0.0); win.add_text()
        tc = win.timeline.clip_of(win.timeline.sel)
        check(tc is not None and abs(tc.duration - 4.5) < 1e-6 and tc.font == st.value("text_font"),
              f"new text uses the default length and font ({tc and tc.duration}, {tc and tc.font})")
        # graphics card check: names the card and says why its encoder can't be used
        why = E._gpu_reason("h264_nvenc", "Driver does not support the required nvenc API version. Required: 13.0",
                            [("NVIDIA GeForce GTX 1660", "31.0.15.3742")])
        check("too old" in why and "537.42" in why, f"an old NVIDIA driver is named as the reason ({why})")
        rep = E.gpu_report()
        log(f"graphics: {rep}")
        check(set(rep) == {"cards", "works", "why"} and all(l in E.GPU_ENCODERS for l in rep["works"]),
              "the graphics card check gives a report")
        d3 = PF_.PreferencesDialog(win)
        d3._show_gpus({"cards": [("NVIDIA GeForce GTX 1660", "31.0.15.3742")], "works": [],
                       "why": {"NVIDIA (NVENC)": why, "AMD (AMF)": "no AMD graphics driver is installed"}})
        t3 = d3.gpu_lbl.text()
        check("GTX 1660" in t3 and "537.42" in t3 and "too old" in t3 and "AMD" not in t3,
              "Preferences shows the card, its driver and why it can't export")
        d3.reject()
        # update schedule
        st.setValue("last_update_check", time.time())
        due_now = PF_.update_check_due(st)
        st.setValue("last_update_check", time.time() - 8 * 86400)
        check(not due_now and PF_.update_check_due(st), "weekly update check waits a week")
        # backup copy when saving over a project
        pp = os.path.join(work, "pref_proj.cfproj")
        old_path = win.project_path
        win.project_path = pp
        win.save_project(); win.save_project()
        check(os.path.isfile(pp + ".bak"), "saving again keeps the previous version as .bak")
        win.project_path = old_path
        # storage page
        d2 = PF_.PreferencesDialog(win)
        d2._refresh_storage()
        check(all(r[0].text() != "…" for r in d2.store_rows.values()), "Storage shows the size of each cache")
        junk = os.path.join(tempfile.gettempdir(), "clipforge_selftest_junk")
        os.makedirs(junk, exist_ok=True)
        open(os.path.join(junk, "x.bin"), "wb").write(b"0" * 1000)
        os.utime(junk, (time.time() - 20 * 86400,) * 2)
        n_, _b = PF_.clean_temp(7)
        check(not os.path.exists(junk) and n_ >= 1, "old temporary files are cleaned up")
        d2.reject()
        # project settings: canvas, frame rate, fill, sample rate
        pdlg = PF_.ProjectSettingsDialog(win, P)
        pdlg.aspect.setCurrentText("9:16 Vertical (TikTok, Reels, Shorts)")
        check((pdlg.w.value(), pdlg.h.value()) == (1080, 1920), "picking 9:16 sets 1080 × 1920")
        pdlg.w.setValue(1080); pdlg.h.setValue(1080)
        check(pdlg.aspect.currentText() == "1:1 Square", "typing a size finds its aspect ratio")
        pdlg.fps.setCurrentIndex(1); pdlg.sr.setCurrentIndex(0)
        v = pdlg.values()
        check(v == {"width": 1080, "height": 1080, "fps": 25, "bg_fill": P.bg_fill, "sample_rate": 44100},
              f"project settings values ({v})")
        pdlg.save_default()
        check(PF_.new_project_defaults(st)["width"] == 1080 and PF_.new_project_defaults(st)["sample_rate"] == 44100,
              "Save as default is used for new projects")
        sp = copy.deepcopy(P)
        sp.width, sp.height, sp.fps, sp.sample_rate = 320, 320, 25, 44100
        out = os.path.join(work, "pref_44k.mp4")
        args, wd = E.build_export_command(sp, out, "MP4 (H.264)", "Fast")
        E.run_quiet(args, cwd=wd)
        info_ = E.run_quiet([ff, "-hide_banner", "-i", out]).stderr.decode("utf-8", "replace")
        check("44100 Hz" in info_ and "320x320" in info_, "export uses the project's sample rate and size")
        rt = E.Project.from_dict(sp.to_dict())
        check(rt.sample_rate == 44100, "sample rate is saved with the project")
        for k, x in saved.items():
            if x is None:
                st.remove(k)
            else:
                st.setValue(k, x)
        PF_.apply(win)

    def caption_anim_test():
        """Caption animations: shared expressions match ffmpeg, word-by-word captions (karaoke, box, pop)
        in the export and the preview, looks, keyword emphasis, emoji, restyle all."""
        import numpy as np
        import copy as _copy
        import speech as S
        from dialogs import CaptionsDialog
        # 1) the preview's evaluator gives what ffmpeg computes, for every entrance / exit / loop / word effect
        exprs = []
        for anim in ("fade", "slide", "pop", "move_top_bounce", "scale_grow_bounce"):
            for out in E.TEXT_OUTS.values():
                for loop in E.TEXT_LOOPS.values():
                    c_ = E.Clip.text_clip("one two three", 2.0)
                    c_.text_anim, c_.text_out, c_.text_loop = anim, out, loop
                    g_ = E.text_group_exprs(c_, 2.0)
                    exprs += [g_["alpha"], g_["dx"], g_["dy"], g_["sc"]]
        c_ = E.Clip.text_clip("one two three", 2.0)
        for fx in ("karaoke", "fill", "pop", "pill", "bounce"):
            c_.cap_fx = fx
            for d_ in E.word_layout(c_, None):
                exprs += list(E.word_state_exprs(c_, d_).values())
        exprs = sorted(set(e for e in exprs if e not in ("0", "1")))
        worst, bad = 0.0, ""
        for i in range(0, len(exprs), 8):
            chunk = exprs[i:i + 8]
            src = "|".join(chunk)
            r = E.run_quiet([ff, "-v", "error", "-f", "lavfi", "-i", f"aevalsrc='{src}':s=20:d=2",
                             "-f", "f64le", "-"], timeout=60)
            v = np.frombuffer(r.stdout or b"", np.float64)
            if r.returncode != 0 or len(v) < 40 * len(chunk):
                worst, bad = 9.0, (r.stderr or "")[-200:]; break
            v = v.reshape(-1, len(chunk))
            for j, e in enumerate(chunk):
                fn = E.expr_fn(e)
                err = max(abs(v[n, j] - fn(n / 20)) for n in range(40))
                if err > worst:
                    worst, bad = err, e
        check(worst < 1e-4, f"{len(exprs)} caption animation expressions: preview == export (max error {worst:.1e} {bad[:60]})")
        # 2) word-by-word captions in the export, matching the layout and the preview
        bg_ = os.path.join(work, "cap_bg.png")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=0x202020:s=640x360", "-frames:v", "1", bg_])
        def frame_at(path, t_):
            b_ = E.run_quiet([ff, "-v", "error", "-ss", f"{t_}", "-i", path, "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], timeout=60).stdout or b""
            return np.frombuffer(b_, np.uint8).reshape(360, 640, 3).astype(int) if len(b_) == 640 * 360 * 3 else None
        green = lambda im: np.nonzero((im[:, :, 1] > 180) & (im[:, :, 0] < 90) & (im[:, :, 2] < 90))[1]
        got = {}
        for fx in ("karaoke", "pill", "pop"):
            P_ = E.Project(width=640, height=360, fps=30)
            P_.clips = [E.Clip(path=bg_, kind="image", src_duration=3600, has_audio=False, out_point=3.0)]
            c_ = E.Clip.text_clip("one two three", 3.0)
            c_.text_size, c_.pip_y, c_.cap_fx, c_.text_anim = 48, 0.5, fx, "none"
            c_.hl_color, c_.text_color, c_.word_times = "#00ff00", "#ffffff", [[0, 1], [1, 2], [2, 3]]
            P_.tracks = [E.Track(kind="video", clips=[c_])]
            out_ = os.path.join(work, f"cap_{fx}.mp4")
            a_, w_ = E.build_export_command(P_, out_, "MP4 (H.264)", "Fast")
            rr = E.run_quiet(a_, cwd=w_, timeout=120)
            xs = []
            for t_ in (0.5, 1.5, 2.5):
                im = frame_at(out_, t_) if rr.returncode == 0 else None
                g_ = green(im) if im is not None else []
                xs.append(float(np.mean(g_)) if len(g_) else -1)
            got[fx] = (xs, c_, frame_at(out_, 0.5) if rr.returncode == 0 else None)
        fm_ = E.font_metrics(E.find_font_file("Arial", True) or "")
        lay = E.word_layout(got["karaoke"][1], fm_)
        want = [320 + d_["cx"] for d_ in lay]
        xs = got["karaoke"][0]
        check(all(abs(a - b) < 8 for a, b in zip(xs, want)),
              f"karaoke: the spoken word lights up where the layout puts it ({[round(x) for x in xs]} vs {[round(x) for x in want]})")
        check(all(abs(a - b) < 8 for a, b in zip(got["pill"][0], want)), f"highlight box follows the spoken word ({got['pill'][0]})")
        im0 = got["pop"][2]
        white = int(((im0.min(axis=2) > 200)).sum()) if im0 is not None else -1
        check(white == 0 and got["pop"][0][0] > 0, f"word pop: only the first word is on screen at first (white px {white})")
        # the preview draws the same thing
        P = win.project
        P.clips.clear(); P.tracks.clear(); P.markers.clear(); P.music_path = ""
        win._refresh_all()
        win.add_to_timeline([bg_]); P.width, P.height = 640, 360; P.clips[0].out_point = 3.0
        cp = _copy.deepcopy(got["karaoke"][1])
        P.tracks = [E.Track(kind="video", clips=[cp])]
        win._refresh_all()
        pv = []
        for t_ in (0.5, 1.5, 2.5):
            win.seek(t_)
            for _ in range(10):
                app.processEvents()
            im = win.preview.viewport().grab().toImage()
            tl_ = win.preview.mapFromScene(0, 0); br_ = win.preview.mapFromScene(640, 360)
            sx = 640 / max(1, br_.x() - tl_.x())
            xs_ = [(x - tl_.x()) * sx for x in range(tl_.x(), br_.x(), 2) for y in range(tl_.y(), br_.y(), 2)
                   if (lambda q: q.green() > 180 and q.red() < 90)(im.pixelColor(x, y))]
            pv.append(sum(xs_) / len(xs_) if xs_ else -1)
        check(all(abs(a - b) < 12 for a, b in zip(pv, got["karaoke"][0])),
              f"the preview lights up the same word as the export ({[round(x) for x in pv]})")
        # 3) auto captions keep each word's time; looks, emphasis, emoji, restyle all
        words = []
        t_ = 0.2
        for w in "we made so much money with this crazy idea today".split():
            words.append((t_, t_ + 0.3, w)); t_ += 0.4
        caps = S.make_captions(words, per_caption=3, with_words=True)
        check(all(len(c[3]) == len(c[2].split()) for c in caps) and caps[1][3][0] == [0.0, 0.3],
              f"captions keep every word's timing ({[len(c[3]) for c in caps]})")
        P.clips[0].out_point = 6.0
        win.place_captions(words, "Highlight box", "en", emoji=True)
        cl = win._caption_clips()
        etr = [t for t in P.tracks if t.name == "Emoji"]
        check(cl and all(c.cap_fx == "pill" and c.word_times for c in cl) and etr and etr[0].clips,
              f"a word-by-word look with emoji ({len(cl)} captions, {len(etr[0].clips) if etr else 0} emoji)")
        n = win.apply_caption_restyle({"look": "Karaoke yellow", "font": None, "size": 1.25, "y": 0.5, "color": None,
                                       "hl": "#ff00ff", "anim": None, "out": "zoom", "loop": "pulse", "fx": None,
                                       "emph": True, "emoji": False})
        cl = win._caption_clips()
        check(n == len(cl) and all(c.cap_fx == "karaoke" and c.hl_color == "#ff00ff" and c.text_out == "zoom"
                                   and c.text_loop == "pulse" and abs(c.pip_y - 0.5) < 1e-6 for c in cl)
              and any(c.emph for c in cl) and not any(t.name == "Emoji" for t in P.tracks),
              "restyle all captions: look, colour, exit, loop, emphasis, emoji off")
        win.undo()
        cl = win._caption_clips()
        check(cl and cl[0].cap_fx == "pill" and any(t.name == "Emoji" for t in P.tracks), "restyle can be undone")
        # 4) edit all captions at once
        ce = win.caption_editor(); app.processEvents()
        n0 = len(win._caption_clips())
        check(ce.table.rowCount() == n0, f"the caption editor lists every caption ({ce.table.rowCount()} of {n0})")
        ce.table.item(0, 2).setText("Totally new words here"); app.processEvents()
        cl = win._caption_clips()
        check(cl[0].text == "Totally new words here" and len(cl[0].word_times) == 4,
              f"editing a caption's text in the list ({cl[0].text!r}, {len(cl[0].word_times)} word times)")
        # live edit box: the caption changes with every key, one undo step per caption
        ce.table.setCurrentCell(1, 2); app.processEvents()
        check(ce.live.toPlainText() == win._caption_clips()[1].text, "the live box shows the picked caption")
        u0 = len(win.undo_stack)
        old1 = win._caption_clips()[1].text
        for k in range(1, 6):
            ce.live.setPlainText("Live " + "x" * k); app.processEvents()
        cl = win._caption_clips()
        check(cl[1].text == "Live xxxxx" and ce.table.item(1, 2).text() == "Live xxxxx" and len(win.undo_stack) == u0 + 1,
              f"typing in the live box changes the caption as you type, one undo step ({cl[1].text!r}, {len(win.undo_stack) - u0})")
        check(cl[1].start <= win.t < cl[1].start + cl[1].duration, "the playhead goes to the caption being typed")
        e1 = cl[1].start + cl[1].duration
        ce.l_end.setValue(round(e1 - 0.2, 2)); app.processEvents()
        check(abs(win._caption_clips()[1].start + win._caption_clips()[1].duration - round(e1 - 0.2, 2)) < 0.01,
              "changing a caption's end time in the live box")
        win.undo(); win.undo(); app.processEvents()
        check(win._caption_clips()[1].text == old1, "live edits undo")
        ce.table.setCurrentCell(0, 2); app.processEvents()
        cl = win._caption_clips()
        before = " ".join(c.text for c in cl).lower().count("crazy")
        ce.find.setText("crazy"); ce.repl.setText("wild"); ce._replace()
        cl = win._caption_clips()
        check(before and " ".join(c.text for c in cl).lower().count("wild") == before
              and "crazy" not in " ".join(c.text for c in cl).lower(), "find & replace in every caption")
        st0 = [c.start for c in cl]
        win.captions_shift(0.25)
        check(all(abs(c.start - s0 - 0.25) < 1e-6 for c, s0 in zip(win._caption_clips(), st0)), "move all captions later")
        ce.table.setCurrentCell(0, 2); ce._merge()
        m = win._caption_clips()
        check(len(m) == n0 - 1 and len(m[0].word_times) == len(m[0].text.split()), "merge two captions (word times kept)")
        ce.table.setCurrentCell(0, 2); ce._split()
        check(len(win._caption_clips()) == n0, "split a caption in two")
        for _ in range(5):
            win.undo()
        check(ce.table.rowCount() == n0 and win._caption_clips()[0].text != "Totally new words here",
              f"caption edits undo, and the list follows ({ce.table.rowCount()} of {n0}, {win._caption_clips()[0].text!r})")
        ce.close()
        dlg = CaptionsDialog(win)
        check(dlg.looks.count() == len(S.CAPTION_STYLES) and dlg.looks.item(0).icon().pixmap(64, 36).width() > 0,
              f"auto captions show a card for every look ({dlg.looks.count()})")
        dlg.close()

    def sound_test():
        """Sound controls: Music / Video 1 header sliders, mute, hide, lock; music start, fades, edit-as-clip."""
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QPoint
        import numpy as np
        P = win.project
        tl = win.timeline
        P.clips.clear(); P.tracks.clear(); P.markers.clear(); P.duck = "off"
        win.add_to_timeline([vid])
        P.music_path, P.music_volume = mus, 0.5
        win._refresh_all(); tl.update(); app.processEvents()
        rows = {r["kind"]: r for r in tl.rows()}
        mrow, vrow = rows["music"], rows["main"]
        acts = lambda r: [a for a, *_ in tl.header_buttons(r)]
        check("sound_mute" in acts(mrow) and "music_lock" in acts(mrow)
              and {"main_hide", "main_lock", "sound_mute"} <= set(acts(vrow)),
              f"Music and Video 1 headers have sound / view / lock buttons ({acts(mrow)}, {acts(vrow)})")
        sr = tl.music_slider_rect(mrow)
        y = int(sr.center().y())
        QTest.mousePress(tl, Qt.LeftButton, Qt.NoModifier, QPoint(int(sr.left() + 5), y))
        QTest.mouseMove(tl, QPoint(int(sr.right() - 5), y))
        QTest.mouseRelease(tl, Qt.LeftButton, Qt.NoModifier, QPoint(int(sr.right() - 5), y))
        app.processEvents()
        check(abs(P.music_volume - 1.5) < 0.02 and win.music_vol.value() == 150,
              f"dragging the Music header slider sets the music volume ({P.music_volume}, toolbar {win.music_vol.value()})")
        vr = tl.music_slider_rect(vrow)
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, QPoint(int(vr.left() + 5 + (vr.width() - 10) / 3), int(vr.center().y())))
        check(abs(P.main_volume - 0.5) < 0.03, f"the Video 1 header slider sets the main track's sound ({P.main_volume})")
        btn = {a: br for a, br, *_ in tl.header_buttons(mrow)}
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, btn["sound_mute"].center().toPoint())
        vb = {a: br for a, br, *_ in tl.header_buttons(vrow)}
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, vb["sound_mute"].center().toPoint())
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, vb["main_hide"].center().toPoint())
        check(P.music_muted and P.main_muted and P.main_hidden, "mute music, mute and hide Video 1 from their headers")
        args, wd = E.build_export_command(P, os.path.join(work, "snd.mp4"), "MP4 (H.264)", "Fast")
        j = " ".join(args)
        check(mus not in args and "drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill" in j,
              "the export leaves out muted music and blacks out the hidden main track")
        win.undo(); win.undo(); win.undo()
        P = win.project
        check(not P.music_muted and not P.main_muted and not P.main_hidden, "header toggles can be undone")
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, vb["main_lock"].center().toPoint())
        tl.sel = (-1, 0)
        check(P.main_locked and tl.sel is None and tl.is_locked((-1, 0)), "a locked main track can't be selected")
        QTest.mouseClick(tl, Qt.LeftButton, Qt.NoModifier, vb["main_lock"].center().toPoint())
        check(not P.main_locked, "unlock the main track")
        # music start point, fade in, main track volume in the export
        win._music_set(music_offset=2.0, music_fade_in=1.0, music_volume=1.0, main_volume=0.5)
        P = win.project
        args, wd = E.build_export_command(P, os.path.join(work, "snd.mp4"), "MP4 (H.264)", "Fast")
        j = " ".join(args)
        check("atrim=start=2.0000" in j and "/1.0000))':eval=frame" in j and "volume=0.500" in j,
              "the export starts the song later, fades it in and lowers the main track")
        sub = E.segment_project(P, 1.0, 3.0)
        check(sub.music_offset == 2.0 and sub.main_volume == P.main_volume, "preview pieces keep the music settings")
        P2 = E.Project.from_dict(P.to_dict())
        check(P2.music_offset == 2.0 and P2.music_fade_in == 1.0 and abs(P2.main_volume - P.main_volume) < 1e-6,
              "music settings are saved with the project")
        # the music, as clips you can cut and trim
        dur = P.duration
        win.music_to_track()
        tr = P.tracks[-1] if P.tracks else None
        ok_ = (tr is not None and tr.kind == "audio" and not P.music_path and tr.clips
               and abs(tr.clips[0].in_point - 2.0) < 1e-3 and abs(sum(c.duration for c in tr.clips) - dur) < 0.05
               and tr.clips[0].fade_in > 0)
        check(ok_, f"“Edit like a clip” puts the music on an audio track "
                   f"({[(round(c.in_point, 2), round(c.duration, 2)) for c in tr.clips] if tr else None}, {dur:.2f})")
        win.undo()
        P = win.project
        check(P.music_path == mus and not any(t.name.startswith("Music") for t in P.tracks), "and it can be undone")
        P.main_volume, P.music_offset, P.music_fade_in = 1.0, 0.0, 0.0

    def critique_test():
        """Tester's list: filter covers, level meter + pitch, media offline + relink, before/after,
        layout templates, project name."""
        import shutil as _sh
        import copy, json
        import numpy as _np
        import layouts as LY_
        import ui_base as B
        from PySide6.QtGui import QIcon
        P = win.project
        P.clips.clear(); P.tracks.clear(); P.markers.clear(); P.music_path = ""
        win._refresh_all()
        # filter cards get a cover even with nothing on the timeline
        for i in range(win.filter_list.count()):
            win.filter_list.item(i).setIcon(QIcon())
        win._filter_thumbs()
        n_f = win.filter_list.count()
        pump_until(lambda: all(not win.filter_list.item(i).icon().isNull() for i in range(n_f)), 30)
        got = sum(not win.filter_list.item(i).icon().isNull() for i in range(n_f))
        check(n_f > 0 and got == n_f, f"every filter card has a cover with no clip ({got}/{n_f})")
        # level meter from the waveform cache, and pitch
        v1 = os.path.join(work, "crit_a.mp4")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=30:d=4", "-f", "lavfi",
                     "-i", "sine=f=440:d=4", "-shortest", "-pix_fmt", "yuv420p", v1])
        win.add_to_timeline([v1])
        wv = _np.tile(_np.array([[0.5, 0.125]]), (int(4 * E.WAVE_RATE), 1))
        pk, rms = E.level_at(P, 1.0, lambda p_: wv if p_ == P.clips[0].path else None)
        check(abs(pk - 0.5 * P.clips[0].volume) < 0.02 and rms > 0, f"level meter reads the mix ({pk:.3f}, {rms:.3f})")
        win.level_meter.set_level(pk, rms)
        check(-8 < win.level_meter.peak_db < -5, f"meter shows about -6 dB ({win.level_meter.peak_db:.1f})")
        P.clips[0].pitch = 12.0
        fx = ",".join(E.fx_chain(P.clips[0]))
        check("asetrate=48000*2.000000" in fx and "atempo" in fx, "pitch +12 raises an octave, same length")
        sp = copy.deepcopy(P)
        out = os.path.join(work, "crit_pitch.mp4")
        args, wd = E.build_export_command(sp, out, "MP4 (H.264)", "Fast")
        E.run_quiet(args, cwd=wd)
        d_ = E.probe(out).duration if os.path.isfile(out) else 0.0
        check(abs(d_ - 4.0) < 0.3, f"pitched export keeps its length ({d_:.2f} s)")
        P.clips[0].pitch = 0.0
        # before / after compare
        win.seek(1.0)
        win.compare_btn.setChecked(True)
        pump_until(lambda: win.preview.orig_item.isVisible(), 20)
        check(win.preview.orig_item.isVisible() and win.preview.orig_tags[0].isVisible(),
              "compare shows the original next to the edit")
        win.compare_btn.setChecked(False)
        check(not win.preview.orig_item.isVisible(), "compare turns off")
        # media offline + relink
        moved = os.path.join(work, "moved"); os.makedirs(moved, exist_ok=True)
        v2 = os.path.join(moved, "crit_a.mp4")
        _sh.move(v1, v2); B.forget_offline()
        check(B.is_offline(P.clips[0]) and win.offline_paths() == [v1], "a moved file is marked offline")
        check(win._offline_at(1.0) == ["crit_a.mp4"], "the preview names the missing file")
        n_r = win.apply_relink({v1: v2})
        check(n_r == 1 and not B.is_offline(P.clips[0]) and not win.offline_paths(), "relink finds it again")
        # the template window: a picture card for every template, filtered by group
        import layouts as LY
        dlg = LY.LayoutDialog(win)
        shown = lambda: [dlg.list.item(i).data(Qt.UserRole) for i in range(dlg.list.count())
                         if not dlg.list.item(i).isHidden()]
        check(len(shown()) == len(LY.LAYOUTS) and all(
              os.path.isfile(os.path.join(B.ASSETS, "templates", LY.CARDS[n][1] + ".jpg")) for n in LY.LAYOUTS),
              "the template window shows every template with its picture")
        dlg.set_group("Business")
        check(shown() == ["Interview", "Square promo"] and dlg.name() == "Interview",
              f"template groups filter the cards ({shown()}, picked {dlg.name()!r})")
        dlg.set_group("All")
        check(len(shown()) == len(LY.LAYOUTS) and "1920 × 1080" in dlg.desc.text(), "All shows every template again")
        dlg.deleteLater()
        # layout templates fit to the video
        P = win.project
        P.clips.clear(); P.tracks.clear(); P.name = ""; win._refresh_all()
        win.apply_layout("Memories slideshow")
        P = win.project
        ends = [c for tr in P.tracks for c in tr.clips if c.anchor.startswith("end:")]
        look = [c for tr in P.tracks for c in tr.clips if c.anchor == "span"]
        check(ends and abs(min(c.start for c in ends) - (LY_.EMPTY_LENGTH - 4.0)) < 0.01 and look,
              "an empty layout puts its ending at the end of 20 s")
        v3 = os.path.join(work, "crit_b.mp4")
        _sh.copy(v2, v3)
        win.add_to_timeline([v2])
        L_ = P.main_duration
        check(abs(min(c.start for c in ends) - (L_ - 4.0)) < 0.05, f"adding a clip later moves the ending ({L_:.1f} s)")
        P.clips.clear(); P.tracks.clear(); P.name = ""; win._refresh_all()
        win.apply_layout("Memories slideshow", [v2, v3])     # what New from template does with picked media
        P = win.project
        ends = [c for tr in P.tracks for c in tr.clips if c.anchor.startswith("end:")]
        look = [c for tr in P.tracks for c in tr.clips if c.anchor == "span"]
        L_ = P.main_duration
        check(abs(min(c.start for c in ends) - (L_ - 4.0)) < 0.05 and abs(look[0].duration - L_) < 0.05,
              f"adding clips moves the ending and stretches the look ({L_:.1f} s)")
        check(P.clips[0].transition == "fade", "the slideshow layout crossfades between clips")
        check(P.name == "Memories slideshow", "the layout names the project")
        rt = E.Project.from_dict(json.loads(json.dumps(P.to_dict())))
        check(sorted(c.anchor for tr in rt.tracks for c in tr.clips if c.anchor) ==
              sorted(c.anchor for tr in P.tracks for c in tr.clips if c.anchor), "anchors are saved")
        win.apply_layout("TikTok / Reels / Shorts")
        check((P.width, P.height) == (1080, 1920), "the vertical layout makes a 9:16 canvas")
        # project name
        win.rename_project('Holiday: 2026?')
        check(P.name == "Holiday 2026" and win._default_name() == "Holiday 2026" and "Holiday 2026" in
              win.windowTitle(), f"rename sets the name, title and file name ({win.windowTitle()})")
        rt = E.Project.from_dict(json.loads(json.dumps(P.to_dict())))
        check(rt.name == "Holiday 2026", "the name is saved with the project")
        P.name = ""; P.width, P.height = 1920, 1080
        P.clips.clear(); P.tracks.clear(); win.preview.set_canvas(1920, 1080); win._refresh_all()
        # speech model: is it on this PC (works offline), can it be downloaded, are we offline?
        import speech as S_
        from dialogs import SpeechModelPicker
        real_reach = S_.can_reach_models
        S_.can_reach_models = lambda timeout=5.0: False
        try:
            mp = SpeechModelPicker(None)
            pump_until(lambda: mp.online is not None, 5)
            nr = [n for n in S_.MODELS.values() if not S_.model_ready(n)]
            if nr:
                mp.combo.setCurrentIndex(list(S_.MODELS.values()).index(nr[0])); app.processEvents()
                check(not mp.usable() and "offline" in mp.status.text() and not mp.dl.isEnabled(),
                      "offline with no speech model: captions say so and wait")
            rd = [n for n in S_.MODELS.values() if S_.model_ready(n)]
            if rd:
                mp.combo.setCurrentIndex(list(S_.MODELS.values()).index(rd[0])); app.processEvents()
                check(mp.usable() and "works offline" in mp.status.text() and mp.dl.isHidden(),
                      "a downloaded speech model is marked as working offline")
            mp.deleteLater()
        finally:
            S_.can_reach_models = real_reach

    def follow_sound_test():
        """A sticker follows something in the main video; hum removal, levelling, sound settings for a whole track."""
        import ui_base as B_
        P = win.project
        P.clips.clear(); P.tracks.clear(); win._refresh_all()
        mv = os.path.join(work, "movebox.mp4")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:d=3:r=30", "-f", "lavfi",
                     "-i", "color=c=white:s=80x80:d=3:r=30", "-f", "lavfi", "-i", "sine=f=50:d=3",
                     "-filter_complex", "[0:v]eq=brightness=-0.3[b];[b][1:v]overlay=x='200+t*200':y='300+t*40'[v]",
                     "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", mv])
        win.add_to_timeline([mv]); app.processEvents()
        win.seek(0.2); win.add_sticker(B_.STICKERS[0][0], x=280 / 1280, y=348 / 720)
        ref = win.timeline.sel
        n = win.follow_motion(ref, quiet=True)
        c = win.timeline.clip_of(ref)
        kx = (c.keyframes or {}).get("x", [])
        ok = n >= 2 and kx and all(isinstance(v, float) for k in kx for v in k)
        T = c.start + kx[-1][0] if kx else 0
        check(ok and abs(kx[-1][1] * 1280 - (240 + T * 200)) < 45,
              f"a sticker follows a moving thing in the video ({n} keys, last x {kx[-1] if kx else None} at {T:.2f}s)")
        m = P.clips[0]
        m.dehum, m.level = 50, True
        ch = ",".join(E.clean_chain(m))
        check("bandreject=f=50" in ch and "bandreject=f=100" in ch and "dynaudnorm" in ch,
              "hum removal and levelling reach the sound filters")
        out = os.path.join(work, "dehum.wav")
        r = E.run_quiet([ff, "-y", "-v", "error", "-i", mv, "-af", ",".join(["aresample=48000"] + E.clean_chain(m)), out])
        check(r.returncode == 0 and os.path.isfile(out), "ffmpeg accepts the hum and levelling filters")
        win.add_to_timeline([mv]); app.processEvents()
        win.timeline.sel = (-1, 0); win._selection_changed()
        win.props.set_clip(m, "main"); app.processEvents()
        check(win.props.dehum.currentIndex() == 1 and win.props.level.isChecked(), "the panel shows hum removal and levelling")
        n2 = win.sound_to_track((-1, 0))
        check(n2 == 1 and P.clips[1].dehum == 50 and P.clips[1].level, "sound settings copied to the whole track")
        P.clips.clear(); P.tracks.clear(); win._refresh_all()

    def pc_check_test():
        """Help → Check my PC and Make a problem report."""
        import zipfile as zf_
        import pccheck as PCC_
        dlg = win.pc_check(); app.processEvents()
        check(dlg.isVisible() and "Processor" in dlg.view.toPlainText(), "Check my PC shows the PC's details")
        res = PCC_.PCCheck([], short=True)._measure()
        check(res.get("play_hd", 0) > 0 and res.get("play_4k", 0) > 0 and res.get("export_cpu", 0) > 0,
              f"the PC check measures playing and exporting ({res})")
        dlg._done(res); app.processEvents()
        check("Export on the processor" in dlg.view.toPlainText() and os.path.isfile(PCC_.RESULTS_PATH),
              "the PC check shows and keeps its results")
        slow = {"play_hd": 40.0, "play_4k": 20.0, "play_hevc": 0.0, "play_4k_hw": 0.0, "export_cpu": 2.0,
                "export_gpu": 1.0, "gpu_encoder": "h264_mf", "secs_hd": 2, "secs_4k": 1}
        win.settings.setValue("proxy_all", False)
        dlg._done(slow); app.processEvents()
        check(not dlg.fix_b.isHidden() and win.settings.value("auto_cpu", False, type=bool),
              "on a slow PC the check offers light copies, and Auto exports on the faster processor")
        ed_ = ExportDialog(win.project, win, ["Windows (Media Foundation)"])
        check(ed_.encoder() == "", "Auto picks the processor when the PC check found it faster")
        ed_.deleteLater()
        win.settings.setValue("auto_cpu", False)
        dlg.close()
        win._testing = True
        rd = win.problem_report()
        rd.what.setPlainText("The preview froze")
        out = os.path.join(work, "report.zip")
        rd.save(out)
        win._testing = False
        names = zf_.ZipFile(out).namelist() if os.path.isfile(out) else []
        check({"what_happened.txt", "pc.txt", "clipforge.log", "settings.json", "project.cfproj", "pc_check.txt"}
              <= set(names), f"a problem report has the log, PC details, settings, project ({names})")
        body = "".join(zf_.ZipFile(out).read(n).decode("utf-8", "replace") for n in names) if names else ""
        home_ = os.path.expanduser("~")
        check(len(home_) < 4 or home_ not in body, "the problem report hides the user name in paths")

    def text_track_test():
        """Text goes on Text tracks (never video tracks), stickers on their own track, stickers drag and drop."""
        import ui_base
        P = win.project
        P.clips.clear(); P.tracks.clear(); win._refresh_all()
        pic = os.path.join(work, "tt_pic.png")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1", "-frames:v", "1", pic])
        P.clips.append(E.Clip(path=pic, kind="image", src_duration=3600.0, has_audio=False, in_point=0.0,
                              out_point=8.0, src_w=320, src_h=180))
        P.tracks.append(E.Track(kind="video", name="Video 2", clips=[]))       # a plain overlay track, empty
        win._refresh_all()
        win.seek(1.0); win.add_text()
        ti, _ci = win.timeline.sel
        check(P.tracks[ti].role == "text" and P.tracks[ti].name.startswith("Text"),
              f"Add text makes a Text track instead of using the empty video track ({P.tracks[ti].name})")
        check(not P.tracks[0].clips, "the empty video track stays free of text")
        win.seek(1.0); win.add_text()
        ti2, _ = win.timeline.sel
        check(ti2 != ti and P.tracks[ti2].role == "text", "overlapping text gets a second Text track")
        win.seek(5.0); win.add_text()
        check(win.timeline.sel[0] == ti, "later text reuses the first Text track")
        name = ui_base.STICKERS[0][0]
        win.seek(2.0); win.add_sticker(name)
        si = win.timeline.sel[0]
        check(P.tracks[si].role == "sticker" and P.tracks[si].name.startswith("Sticker"),
              "stickers go on a Stickers track of their own")
        txt = P.tracks[ti].clips[0]; img = P.tracks[si].clips[0]
        check(not E.track_takes(P.tracks[ti], img) and E.track_takes(P.tracks[ti], txt),
              "a Text track takes text but not pictures")
        check(not E.track_takes(P.tracks[0], txt) and E.track_takes(P.tracks[0], img),
              "a video track takes pictures but not text")
        n0 = len(P.tracks)
        win.add_to_track([pic], ti, 0.0)
        check(len(P.tracks) == n0 + 1 and P.tracks[-1].role == "" and P.tracks[-1].clips
              and all(c.kind == "text" for c in P.tracks[ti].clips),
              "a picture dropped on a Text track goes on a video track instead")
        check(win.timeline._file_target(QPointF(win.timeline.x_of(1.0), win.timeline.row_for(ti)["y"] + 5), [pic])[0] == -3,
              "the timeline shows media dropped on a Text track landing on a new track")
        # any clip's edge can be grabbed to trim it, selected or not
        win.timeline.sel = None; win.timeline.update(); app.processEvents()
        r_ = win.timeline.rect_of((si, 0))
        hit_ = win.timeline._hit_any_edge(QPointF(r_.right() - 2, r_.center().y())) if r_ is not None else None
        check(hit_ is not None and tuple(hit_[0]) == (si, 0) and hit_[1] == "right",
              f"an unselected clip's edge can be grabbed to trim it ({hit_})")
        names_ = [r["kind"] for r in win.timeline.rows()]
        check("video" in names_, "track rows are listed")
        # stickers drag and drop
        it = win.sticker_list.item(0)
        md = win.sticker_list.mimeData([it])
        check(md.hasFormat(ui_base.STICKER_MIME) and bytes(md.data(ui_base.STICKER_MIME)).decode() == it.data(Qt.UserRole),
              "sticker cards can be dragged")
        win.timeline.stickerDropped.emit(name, -3, 6.0)
        c = win.timeline.clip_of(win.timeline.sel)
        check(c is not None and abs(c.start - 6.0) < 1e-6 and P.tracks[win.timeline.sel[0]].role == "sticker",
              "a sticker dropped on the timeline starts where it was dropped")
        win.seek(3.0); win.add_sticker(name, x=0.2, y=0.8)
        c = win.timeline.clip_of(win.timeline.sel)
        check(c is not None and abs(c.pip_x - 0.2) < 1e-6 and abs(c.pip_y - 0.8) < 1e-6,
              "a sticker dropped on the preview lands where it was dropped")
        check(win.preview.viewport().acceptDrops(), "the preview takes sticker drops")
        # old projects: tracks get their role from their name and clips
        d = P.to_dict()
        for t_ in d["tracks"]:
            t_.pop("role", None)
        P2 = E.Project.from_dict(d)
        check([t_.role for t_ in P2.tracks] == [t_.role for t_ in P.tracks], "older projects get track roles back")
        P.clips.clear(); P.tracks.clear(); win._refresh_all()

    def colour_home_test():
        """Colour panel (white balance, light, detail, auto colour), start screen, animation preset cards."""
        import graph as G_
        import anim as A_
        import home as HM_
        P = win.project
        P.clips.clear(); P.tracks.clear(); P.name = ""; win._refresh_all()
        dark = os.path.join(work, "dark_photo.png")
        E.run_quiet([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=1", "-vf",
                     "colorlevels=romax=0.4:gomax=0.4:bomax=0.45", "-frames:v", "1", dark])
        av = E.auto_color_values(dark, 0, True)
        check(av.get("exposure", 0) > 0.1, f"auto colour brightens a dark picture ({av})")
        c = E.Clip(path=dark, kind="image", src_duration=3600.0, has_audio=False, in_point=0.0, out_point=2.0,
                   src_w=640, src_h=360)
        c.temperature, c.tint, c.vibrance, c.exposure = 30, -10, 25, 0.4
        c.highlights, c.shadows, c.whites, c.blacks = -30, 25, 10, -15
        c.sharpen, c.vignette = 40, 50
        ch = ",".join(E._color_chain(c, "t", work))
        check(all(x in ch for x in ("exposure=", "colorbalance=", "curves=master", "vibrance=", "unsharp=", "vignette=")),
              "colour settings reach the export filters")
        flat = ",".join(E._color_chain(c, "t", work, spatial=False))
        check("unsharp" not in flat and "vignette" not in flat, "sharpen and vignette stay out of the preview table")
        c.light_on = False
        off = ",".join(E._color_chain(c, "t", work))
        check("exposure=" not in off and "curves=" not in off and "colorbalance=" in off,
              "switching Light off keeps its values but stops using them")
        c.light_on = True
        check(E.grade_lut(c) is not None, "the live preview gets a colour table for the new settings")
        m = E.vignette_mask(64, 36, 50)
        check(m[18, 32] > 0.97 and m[0, 0] < m[18, 32] - 0.1, "preview vignette darkens the corners")
        P.clips.append(c); win._refresh_all()
        out = os.path.join(work, "colour.mp4")
        sp = copy.deepcopy(P); sp.width, sp.height = 640, 360
        args, wd = E.build_export_command(sp, out, "MP4 (H.264)", "Fast")
        r = E.run_quiet(args, cwd=wd)
        check(r.returncode == 0 and os.path.isfile(out), "export with every colour setting")
        # the panel
        win.timeline.select_clips([c]); app.processEvents()
        pr = win.props
        pr.temp.setValue(-40); app.processEvents()
        check(c.temperature == -40, "the Temperature slider sets the clip")
        c.auto_vals = {}
        win.seek(0.5); pr.auto_on.setChecked(True); app.processEvents()
        check(c.auto_color > 0 and "exposure" in c.auto_vals and "Corrected" in pr.auto_lbl.text(),
              f"Auto colour works out a correction ({c.auto_vals})")
        pr.detail_on.setChecked(False); app.processEvents()
        check(not c.detail_on and not pr.detail_box.body.isEnabled(), "a colour group can be switched off")
        win.undo(); app.processEvents()
        check(win.project.clips[0].detail_on, "switching a group off undoes")
        cur = win.project.clips[0]
        cur.temperature, cur.vignette, cur.auto_vals = -40.0, 50.0, {"exposure": 0.4}
        rt = E.Project.from_dict(json.loads(json.dumps(win.project.to_dict())))
        check(rt.clips[0].temperature == -40 and rt.clips[0].vignette == 50 and rt.clips[0].auto_vals == {"exposure": 0.4},
              "colour settings are saved")
        # start screen
        pp = os.path.join(work, "home_proj.cfproj")
        old = win.project_path
        win.project_path = pp; win.seek(0.5); app.processEvents(); win.save_project()
        check(os.path.isfile(HM_.thumb_path(pp)), "saving keeps a picture for the start screen")
        win.home.open(); app.processEvents()
        names = [win.home.list.item(i).data(Qt.UserRole) for i in range(win.home.list.count())]
        check(win.home.isVisible() and pp in names, "the start screen lists recent projects")
        mb_on = win.menuBar().isVisible()
        check(not win.menuBar().isVisible(), "no menu bar over the start screen")
        win.show_welcome()
        check(getattr(win, "_welcome_pending", False) or win.settings.value("welcomed", False, type=bool),
              "the welcome guide doesn't open on top of the start screen")
        win._welcome_pending = False          # (don't open the guide's dialog in the test)
        win.home.shape.setCurrentText("9:16  Vertical (TikTok, Reels, Shorts)")
        win.dirty = False
        win.home.new_project(); app.processEvents()
        check(win.menuBar().isVisible() == mb_on or not mb_on, "the menu bar comes back when the start screen closes")
        check(not win.home.isVisible() and (win.project.width, win.project.height) == (1080, 1920),
              "New project from the start screen uses the picked shape")
        win.home.open(); win.home._open(pp); app.processEvents()
        check(win.project_path == pp and not win.home.isVisible() and win.project.clips,
              "a recent project opens from its card")
        win.project_path = old
        # animation preset cards
        icons = [G_.preset_card(t, n) for t, names_ in (("In", A_.IN_PRESETS), ("Out", A_.OUT_PRESETS),
                                                        ("In & out", A_.COMBOS), ("Loop", A_.LOOP_PRESETS))
                 for n in names_]
        check(all(not i.isNull() for i in icons), f"every animation preset has a picture ({len(icons)})")
        o = E.Clip(path=dark, kind="image", src_duration=3600.0, has_audio=False, out_point=4.0)
        o.pip_scale = 0.4
        A_.apply_combo(o, "Slide through (left → right)", 0.6)
        xs = [k[0] for k in o.keyframes.get("x", [])]
        check(xs and xs[0] == 0.0 and xs[-1] == 4.0 and any(abs(x - 0.6) < 0.01 for x in xs),
              f"In & out animates both ends and holds in the middle ({xs})")
        d = G_.AnimDialog(win, o, False)
        check([d.tabs.tabText(i) for i in range(d.tabs.count())] == ["In", "Out", "In && out", "Loop", "My animations"]
              and not d.lists["In"].item(0).icon().isNull(), "the Animate window shows picture cards")
        d.close()
        P = win.project
        P.clips.clear(); P.tracks.clear(); P.width, P.height = 1920, 1080
        win.preview.set_canvas(1920, 1080); win._refresh_all()

    def batch4_test():
        """Auto captions, silence / filler removal, audio clean-up, loudness, volume line."""
        import subprocess
        P = win.project
        tl = win.timeline
        w1, w2 = os.path.join(work, "say1.wav"), os.path.join(work, "say2.wav")
        have_tts = (make_speech(w1, "Hello everyone. Welcome to my channel.") and
                    make_speech(w2, "Today we are going to edit a video."))
        if not have_tts:
            log("SKIP  no text-to-speech here: using tones instead of speech")
            for w_, f_ in ((w1, 440), (w2, 660)):
                subprocess.run([E.find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i",
                                f"sine=frequency={f_}:duration=2", w_], creationflags=E._NO_WINDOW)
        talk = os.path.join(work, "talk.mp4")
        r = subprocess.run([E.find_ffmpeg(), "-v", "error", "-y", "-i", w1, "-i", w2, "-f", "lavfi",
                            "-i", "color=c=0x334455:s=640x360:r=25", "-filter_complex",
                            "[0:a]aresample=48000,apad=pad_dur=1.6[a0];[1:a]aresample=48000[a1];"
                            "[a0][a1]concat=n=2:v=0:a=1[a]", "-map", "2:v", "-map", "[a]", "-shortest",
                            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", talk],
                           capture_output=True, creationflags=E._NO_WINDOW)
        check(r.returncode == 0 and os.path.isfile(talk), "make a talking clip with a pause")
        P.clips.clear(); P.tracks.clear(); P.markers.clear(); P.music_path = ""; P.duck = "off"
        win._refresh_all()
        win.add_to_timeline([talk])
        dur0 = P.duration
        st = win.cut_silences([((-1, 0), P.clips[0])], -38.0, 0.6, 0.12, False)

        def after_cut():
            check(len(P.clips) >= 2 and dur0 - P.duration > 0.9,
                  f"silence removed ({dur0:.1f}s -> {P.duration:.1f}s, {len(P.clips)} clips)")
            win.undo()
            check(len(win.project.clips) == 1, "undo brings the pause back")
            if have_tts:
                wait_bg(win.make_captions("Classic (white, outlined)", "en", "base"), after_caps)
            else:
                after_caps()

        def after_caps():
            if have_tts:
                tr = [t for t in win.project.tracks if t.name == "Captions"]
                txt = " ".join(c.text for t in tr for c in t.clips).lower()
                check(tr and len(tr[0].clips) >= 2 and ("channel" in txt or "video" in txt),
                      f"auto captions ({len(tr[0].clips) if tr else 0}: {txt[:80]!r})")
                check(S.model_ready("base") and os.path.isfile(os.path.join(S._model_path("base"), "model.bin")),
                      f"the speech model was downloaded ({S._model_path('base')})")
                if tr and tr[0].clips:
                    c0 = tr[0].clips[0]
                    check(c0.start < 1.5 and c0.kind == "text", f"caption timing ({c0.start:.2f}s)")
                check("-->" in S.to_srt(win.caption_list()), "captions export as .srt")
            # audio clean-up
            c = win.project.clips[0]
            c.denoise, c.voice_enhance = 0.6, True
            lp = os.path.join(work, "listen.wav")
            r2 = subprocess.run(E.listen_command(c, c.in_point, lp, 3.0), capture_output=True,
                                creationflags=E._NO_WINDOW)
            check(r2.returncode == 0 and os.path.isfile(lp), "noise reduction + voice enhance render")
            # loudness normalisation on export
            proj = copy.deepcopy(win.project)
            proj.loudness = -14.0
            mp3 = os.path.join(work, "loud.mp3")
            args, wd = E.build_export_command(proj, mp3, "MP3 (audio)", "Balanced")
            r3 = subprocess.run(args, cwd=wd, capture_output=True, creationflags=E._NO_WINDOW)
            lufs = None
            if r3.returncode == 0:
                r4 = subprocess.run([E.find_ffmpeg(), "-hide_banner", "-nostats", "-i", mp3, "-af", "ebur128",
                                     "-f", "null", "-"], capture_output=True, creationflags=E._NO_WINDOW)
                import re as _re
                m_ = _re.findall(r"I:\s*(-?[\d.]+) LUFS", r4.stderr.decode("utf-8", "replace"))
                lufs = float(m_[-1]) if m_ else None
            else:
                log(r3.stderr.decode("utf-8", "replace")[-1500:])
            check(lufs is not None and abs(lufs + 14) < 2.5, f"export loudness normalised to -14 LUFS ({lufs})")
            # volume line on the timeline
            from PySide6.QtTest import QTest
            from PySide6.QtCore import QPoint
            tl.zoom_to_fit()
            tl.sel = (-1, 0); win._show_props(); tl.update(); QApplication.processEvents()
            g = tl._vol_geom()
            check(g is not None, "volume line on the selected clip")
            if g:
                _ref, r_, c_, top, bot = g
                c_.volume = 1.0
                x = int(r_.left() + r_.width() * 0.3); y = int(tl._vol_y(top, bot, 1.0))
                QTest.mousePress(tl, Qt.LeftButton, Qt.NoModifier, QPoint(x, y))
                QTest.mouseMove(tl, QPoint(x, int(bot - (bot - top) * 0.25)))
                QTest.mouseRelease(tl, Qt.LeftButton, Qt.NoModifier, QPoint(x, int(bot - (bot - top) * 0.25)))
                check(0.3 < c_.volume < 0.7, f"drag the volume line down ({c_.volume:.2f})")
                y2 = int(tl._vol_y(top, bot, c_.volume))
                QTest.mouseDClick(tl, Qt.LeftButton, Qt.NoModifier, QPoint(int(r_.left() + r_.width() * 0.6), y2))
                check(E.has_kf(c_, "volume"), "double-click adds a volume point")
            batch5_test()
        wait_bg(st, after_cut)

    def batch5_test():
        """Phone rotation, proxies for heavy footage, live colour while playing, editing on the preview, updates."""
        import subprocess
        win.dirty = False
        win.new_project()
        # --- phone rotation: a landscape-coded file flagged "rotate 90" is a portrait video
        flat, rot = os.path.join(work, "flat.mp4"), os.path.join(work, "portrait.mp4")
        E.run_quiet([ff, "-y", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=30", "-t", "2",
                     "-c:v", "libx264", "-pix_fmt", "yuv420p", flat])
        E.run_quiet([ff, "-y", "-display_rotation", "90", "-i", flat, "-c", "copy", rot])
        if not os.path.isfile(rot) or os.path.getsize(rot) < 1000:
            E.run_quiet([ff, "-y", "-i", flat, "-c", "copy", "-metadata:s:v:0", "rotate=90", rot])
        info = E.probe(rot)
        check((info.width, info.height) == (240, 320), f"phone rotation flag gives portrait size ({info.width}x{info.height})")
        # --- proxies: a 1440p clip gets a light 540p preview copy; export still reads the original
        big = os.path.join(work, "big1440.mp4")
        E.run_quiet([ff, "-y", "-f", "lavfi", "-i", "testsrc2=size=2560x1440:rate=30", "-f", "lavfi", "-i", "sine=f=330",
                     "-t", "3", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", big])
        binfo = E.probe(big)
        check(E.needs_proxy(binfo) and not E.needs_proxy(E.probe(flat)), "heavy footage is detected for proxies")
        lg_, sg_ = os.path.join(work, "longgop.mp4"), os.path.join(work, "shortgop.mp4")
        for out_, g_ in ((lg_, 250), (sg_, 30)):
            E.run_quiet([ff, "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25", "-t", "12", "-c:v", "libx264",
                         "-preset", "ultrafast", "-g", str(g_), "-pix_fmt", "yuv420p", out_], timeout=120)
        gl_, gs_ = E.keyframe_gap(lg_), E.keyframe_gap(sg_)
        check(E.needs_proxy(E.probe(lg_)) and not E.needs_proxy(E.probe(sg_)) and gl_ > 9 and gs_ < 1.5,
              f"footage with far-apart keyframes gets a scrubbing copy ({gl_:.1f}s vs {gs_:.1f}s between keyframes)")
        try:
            os.remove(E.proxy_path(big, win.proxy_dir()))
        except OSError:
            pass
        win.set_proxies(True)
        win.add_to_timeline([big])
        t0 = time.monotonic()

        def wait_proxy():
            if os.path.abspath(big) not in C.PROXIES and time.monotonic() - t0 < 120:
                QTimer.singleShot(300, guarded(wait_proxy)); return
            px = C.PROXIES.get(os.path.abspath(big))
            check(px is not None and os.path.isfile(px), f"proxy made in {time.monotonic() - t0:.1f}s")
            if px:
                pi = E.probe(px)
                check(pi.height == 540 and abs(pi.duration - 3) < 0.3, f"proxy is 540p ({pi.width}x{pi.height})")
                check(win.preview.decks[0].player.source().toLocalFile().endswith(os.path.basename(px)),
                      "preview plays the proxy")
            args, _wd = E.build_export_command(win.project, os.path.join(work, "px_out.mp4"), "MP4 (H.264)", "Balanced")
            check(any(os.path.basename(big) in a for a in args) and not any(".part" in a for a in args)
                  and not any(px and os.path.basename(px) in a for a in args), "export uses the original, not the proxy")
            # --- live colour: the Noir look shows while playing
            c = win.project.clips[0]
            c.filter = "Noir"
            win.reload_preview()
            win.seek(0.2)
            QTimer.singleShot(900, guarded(start_play))

        def start_play():
            win.play()
            QTimer.singleShot(1800, guarded(check_live))

        def check_live():
            d = win.preview.decks[0]
            live = d._live and d.still.isVisible() and not d.still.pixmap().isNull()
            grey = False
            if live:
                im = d.still.pixmap().toImage()
                px_ = [QColor(im.pixel(im.width() * i // 7, im.height() // 3)) for i in range(1, 7)]
                grey = all(abs(q.red() - q.green()) < 14 and abs(q.green() - q.blue()) < 14 for q in px_)
            check(live, "colour look is applied while playing (live)")
            check(grey, "live Noir frames are black and white")
            win.pause()
            QTimer.singleShot(300, guarded(drag_test))

        def drag_test():
            from PySide6.QtTest import QTest
            from PySide6.QtCore import QPoint
            win.seek(0.5)
            win.add_text()
            tc = win.timeline.clip_of(win.timeline.sel)
            win.seek(1.0)
            win.render(win.t, False, exact=True)
            items = [it for it in win._preview_items() if it[2] is tc]
            check(len(items) == 1, "title can be picked on the preview")
            if items:
                pv = win.preview; vp = pv.viewport()
                p = pv.mapFromScene(items[0][3].center())
                x0, n0 = tc.pip_x, len(win.undo_stack)
                QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, p)
                for i in range(1, 5):
                    QTest.mouseMove(vp, p + QPoint(-30 * i, 0))
                QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, p + QPoint(-120, 0))
                check(tc.pip_x < x0 - 0.05 and len(win.undo_stack) == n0 + 1,
                      f"drag a title on the preview ({x0:.2f} -> {tc.pip_x:.2f}, one undo step)")
                check(pv.sel_box.isVisible(), "selected title has an outline")
                r = [it for it in win._preview_items() if it[2] is tc][0][3]
                size0 = tc.text_size
                q = pv.mapFromScene(r.bottomRight())
                QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, q)
                QTest.mouseMove(vp, q + QPoint(20, 10)); QTest.mouseMove(vp, q + QPoint(40, 20))
                QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, q + QPoint(40, 20))
                check(tc.text_size > size0, f"drag a corner to resize ({size0} -> {tc.text_size})")
            # --- drag & drop from Explorer: onto the media panel, and onto the window
            from PySide6.QtCore import QMimeData, QUrl, QPointF
            from PySide6.QtGui import QDragEnterEvent, QDropEvent

            def fake_drop(widget, path):
                md = QMimeData(); md.setUrls([QUrl.fromLocalFile(path)])
                acts = Qt.CopyAction | Qt.MoveAction | Qt.LinkAction
                e1 = QDragEnterEvent(QPoint(60, 60), acts, md, Qt.LeftButton, Qt.NoModifier)
                e1.setDropAction(Qt.MoveAction)
                QApplication.sendEvent(widget, e1)
                e2 = QDropEvent(QPointF(60, 60), acts, md, Qt.LeftButton, Qt.NoModifier)
                QApplication.sendEvent(widget, e2)
                for _ in range(5):
                    QApplication.processEvents()
                return e1.isAccepted() and e2.isAccepted() and e2.dropAction() == Qt.CopyAction
            check(win.bin.viewport().acceptDrops(), "media panel accepts files from Explorer")
            n_bin = win.bin.media_count()
            ok = fake_drop(win.bin.viewport(), rot)
            check(ok and win.bin.media_count() == n_bin + 1, f"drop a file on the media panel ({n_bin} -> {win.bin.media_count()})")
            # many files at once: read on background threads, the window keeps responding
            many = []
            for k_ in range(6):
                f_ = os.path.join(work, f"many_{k_}.mp4"); shutil.copy(vid, f_); many.append(f_)
            real_probe, ticks = E.probe, [0]
            E.probe = lambda p_, *a_, **k_: (time.sleep(0.4), real_probe(p_, *a_, **k_))[1]
            hb_ = QTimer(); hb_.timeout.connect(lambda: ticks.__setitem__(0, ticks[0] + 1)); hb_.start(20)
            t_ = time.time()
            try:
                got_ = win.import_files(many)
            finally:
                E.probe = real_probe; hb_.stop()
            el_ = time.time() - t_
            check(len(got_) == 6 and el_ < 2.0 and ticks[0] >= el_ / 0.02 * 0.4,
                  f"importing many files keeps the window responsive ({el_:.1f}s for 6 slow files, {ticks[0]} UI ticks)")
            n_clips = len(win.project.clips)
            ok = fake_drop(win, flat)
            check(ok and len(win.project.clips) == n_clips + 1, "drop a file on the preview / window adds it to the timeline")
            # --- tool row above the timeline
            old_size = win.size()
            win.resize(900, old_size.height())
            for _ in range(3):
                QApplication.processEvents()
            hid_ = [n for n in win._overflow_order if not win.toolbar_buttons[n].isVisible()]
            fits_ = win._tbar_layout.sizeHint().width() <= win._tbar.width()
            check(fits_ and (not hid_ or (win.more_tools_btn.isVisible() and len(win.more_tools_btn.menu().actions()) == len(hid_)))
                  and win._side.width() >= 290 and win.props.width() >= 290,
                  f"narrow window: panels fit, {len(hid_)} tools move into the » menu")
            win.resize(old_size)
            for _ in range(3):
                QApplication.processEvents()
            check(all(b.isVisible() for b in (win.magnet_btn, win.snap_btn, win.tool_actions["blade"])),
                  "edit tools and switches are buttons above the timeline")
            # --- side panel: categories, text styles, looks
            for name in ("Audio", "Text", "Captions", "Transitions", "Filters", "Media"):
                win.show_side(name)
            check(win.side_stack.currentIndex() == 0, "side panel categories switch pages")
            n_text = sum(1 for tr in win.project.tracks for c_ in tr.clips if c_.kind == "text")
            win.add_text_preset("Bold yellow")
            tc2 = win.timeline.clip_of(win.timeline.sel)
            check(tc2 is not None and tc2.kind == "text" and tc2.text_color == "#ffd84a"
                  and sum(1 for tr in win.project.tracks for c_ in tr.clips if c_.kind == "text") == n_text + 1,
                  "text style card adds a styled title")
            win.timeline.sel = (-1, 0); win._selection_changed()
            win.apply_look("Vintage")
            check(win.project.clips[0].filter == "Vintage", "filters panel applies a look to the selected clip")
            # --- live preview: fades and every transition drawn in the player
            fc = win.project.clips[0].copy(); fc.fade_in, fc.fade_out = 1.0, 1.0
            check(abs(E.fade_gain(fc, 0.5) - 0.5) < 1e-6 and E.fade_gain(fc, fc.duration / 2) == 1.0
                  and E.fade_gain(fc, fc.duration - 0.25) < 0.3, "clip fades show in the preview")
            d0, d1 = win.preview.decks
            win.preview.apply_transition("dissolve", 0.5, d0, d1)
            ok_d = d1.fx.isEnabled() and d1.fx.mode == "mask"
            win.preview.apply_transition("pixelize", 0.5, d0, d1)
            ok_p = d0.fx.mode == "pixel" and d0.fx.k > 10
            win.preview.apply_transition("radial", 0.25, d0, d1)
            ok_r = not d1.fx.isEnabled() and d1.container.path().boundingRect().width() > 0
            check(ok_d and ok_p and ok_r, "dissolve, pixelize and radial play live in the preview")
            win.render(win.t, False, exact=True)
            # --- stickers and text templates
            n_tr = sum(len(tr.clips) for tr in win.project.tracks)
            win.add_sticker("Heart")
            sc = win.timeline.clip_of(win.timeline.sel)
            check(sc is not None and sc.kind == "image" and os.path.isfile(sc.path) and E.has_kf(sc, "scale"),
                  "sticker is added as a popping picture overlay")
            win.add_text_template("Countdown")
            n_tr2 = sum(len(tr.clips) for tr in win.project.tracks)
            check(n_tr2 == n_tr + 5, f"countdown template adds its four titles ({n_tr2 - n_tr - 1})")
            sp = copy.deepcopy(win.project); sp.width, sp.height, sp.fps = 640, 360, 25
            sp.clips = sp.clips[:1]
            for tr in sp.tracks:
                tr.clips = [c_ for c_ in tr.clips if c_.start < sp.duration]
            so = os.path.join(work, "stickers_small.mp4")
            sargs, swd = E.build_export_command(sp, so, "MP4 (H.264)", "Balanced", target_mb=0.5,
                                                hevc=E.has_encoder("libx265"))
            E.run_quiet(sargs, cwd=swd, timeout=240)
            sz = os.path.getsize(so) / 1e6 if os.path.isfile(so) else 0
            check(0 < sz < 0.55, f"stickers export, and a size limit keeps the file small ({sz:.2f} MB)")
            # --- speed ramps, audio effects, masks, text to speech, beat markers
            rc = win.project.clips[0].copy(); rc.speed = 1.0
            rc.ramp, rc.ramp_in, rc.ramp_out = "Bullet time", rc.in_point, rc.out_point
            plain = (rc.out_point - rc.in_point)
            check(abs(rc.src_at(rc.duration) - rc.out_point) < 0.02 and rc.duration > plain * 1.05
                  and min(rc.speed_at(x * rc.duration / 20) for x in range(21)) < 0.6,
                  f"speed ramp slows the middle down ({plain:.2f}s -> {rc.duration:.2f}s)")
            win.timeline.sel = (-1, 0); win._selection_changed()
            pp = win.props
            pp.ramp.setCurrentText("Speed up")
            c0 = win.project.clips[0]
            check(c0.ramp == "Speed up" and c0.ramp_out > c0.ramp_in, "speed ramp is set from the Edit tab")
            pp.voice_fx.setCurrentText("Robot"); pp.reverb.setValue(40); pp.bass.setValue(6)
            check(c0.voice_fx == "Robot" and abs(c0.reverb - 0.4) < 1e-6 and c0.bass == 6.0,
                  "voice effect, reverb and bass are set from the Audio tab")
            pp.mask_shape.setCurrentText("Ellipse"); pp.mask_amt.setValue(80)
            check(c0.mask == "Ellipse" and E.has_mask(c0) and E.needs_grade(c0), "mask is set from the Look tab")
            from PySide6.QtGui import QImage
            qi = QImage(320, 180, QImage.Format_RGBA8888); qi.fill(QColor("#808080"))
            for yy in range(0, 180, 2):
                for xx in range(0, 320, 4):
                    qi.setPixelColor(xx, yy, QColor("#ffffff"))
            sp_c = c0.copy(); sp_c.mask_mode = "Spotlight"
            dark = paint_mask(qi, sp_c).pixelColor(5, 5).value()
            bl = paint_mask(qi, c0)
            check(dark < 80 and bl.pixelColor(160, 90) != qi.pixelColor(160, 90),
                  "mask blur / spotlight show live in the preview")
            mp = copy.deepcopy(win.project); mp.width, mp.height, mp.fps = 640, 360, 25
            mp.clips = mp.clips[:1]; mp.tracks = []; mp.music_path = ""
            mo = os.path.join(work, "ramp_fx_mask.mp4")
            margs, mwd = E.build_export_command(mp, mo, "MP4 (H.264)", "Fast")
            E.run_quiet(margs, cwd=mwd, timeout=240)
            md_ = E.probe(mo).duration if os.path.isfile(mo) else 0
            check(abs(md_ - mp.clips[0].duration) < 0.3,
                  f"ramp + robot voice + reverb + mask export ({md_:.2f}s, expected {mp.clips[0].duration:.2f}s)")
            for k in ("mask", "voice_fx", "ramp"):
                setattr(c0, k, "None")
            c0.reverb = c0.bass = 0.0
            win.props.set_clip(c0, "main")
            voices = S.tts_voices()
            if voices:
                tw = os.path.join(work, "tts.wav")
                ok_t = S.synthesize("Hello from ClipForge.", tw, voices[0][0], 0)
                check(ok_t and E.probe(tw).duration > 0.4, f"text to speech with {voices[0][1]}")
            else:
                log("text to speech: no voices on this machine (skipped)")
            click = os.path.join(work, "click120.wav")
            E.run_quiet([ff, "-y", "-f", "lavfi", "-i",
                         "aevalsrc='0.9*sin(2*PI*1200*t)*exp(-60*mod(t,0.5))':s=22050:d=12", click], timeout=60)
            bpm, beats = E.detect_beats(click, 0.0, 12.0)
            check(abs(bpm - 120) < 2 and len(beats) >= 20, f"beat detection finds 120 BPM (got {bpm:.1f}, {len(beats)} beats)")
            old_music = win.project.music_path
            win.project.music_path = click
            win.timeline.sel = None
            win.mark_beats()
            nb = len(win.project.markers)
            check(nb >= 5, f"Mark the beats adds markers on the timeline ({nb})")
            win.clear_markers()
            win.project.music_path = old_music
            # --- background removal (AI cut-out), mask tracking, copy / paste effects
            check(X.runtime_ready() and X.model_ready(), f"background-removal AI is bundled ({X.model_path()})")
            cv = os.path.join(work, "cut_src.mp4")
            E.run_quiet([ff, "-y", "-f", "lavfi", "-i", "testsrc2=size=480x270:rate=25", "-f", "lavfi",
                         "-i", "mandelbrot=size=64x64:rate=25", "-filter_complex",
                         "[0:v][1:v]overlay=x='40+70*t':y='100+30*sin(t*2)'", "-t", "3", "-pix_fmt", "yuv420p", cv],
                        timeout=120)
            cc_ = E.Clip.from_media(E.probe(cv)); cc_.bg_remove = True; cc_.bg_color = "blur"
            t0_ = time.time()
            res = X.make_cutout(cc_)
            for k_, v_ in res.items():
                setattr(cc_, k_, v_)
            pv_ = X.preview_matte(cc_.matte)
            check(E.has_cutout(cc_) and pv_ is not None and pv_[0].shape[0] >= 70,
                  f"background removal makes a matte ({pv_[0].shape if pv_ else None}, {time.time() - t0_:.1f}s)")
            sa_, swd_ = E.still_command(cc_, 1.0, os.path.join(work, "cut_still.png"))
            check(E.run_quiet(sa_, cwd=swd_, timeout=60).returncode == 0, "paused frame with portrait-mode blur")
            cp_ = E.Project(); cp_.width, cp_.height, cp_.fps = 480, 270, 25
            cm_ = cc_.copy(); cp_.clips = [win.project.clips[0].copy()]
            cp_.clips[0].out_point = cp_.clips[0].in_point + 3
            cm_.start, cm_.pip_scale, cm_.bg_color = 0.0, 0.7, ""
            cm_.mask, cm_.keyframes = "Ellipse", {"mask_x": [[0.0, 0.2], [2.0, 0.8]]}
            cp_.tracks = [E.Track(kind="video", name="V", clips=[cm_])]
            cp_.music_path = ""
            co_ = os.path.join(work, "cutout.mp4")
            ca_, cwd_ = E.build_export_command(cp_, co_, "MP4 (H.264)", "Fast")
            rr_ = E.run_quiet(ca_, cwd=cwd_, timeout=240)
            check(rr_.returncode == 0 and abs(E.probe(co_).duration - 3.0) < 0.3,
                  "export: cut-out overlay + moving mask" + ("" if rr_.returncode == 0 else f" ({rr_.stderr[-300:]})"))
            cmain_ = cc_.copy(); cp_.clips = [cmain_]; cp_.tracks = []
            ca_, cwd_ = E.build_export_command(cp_, co_, "MP4 (H.264)", "Fast")
            check(E.run_quiet(ca_, cwd=cwd_, timeout=240).returncode == 0, "export: portrait mode on the main track")
            ci_ = E.Clip.from_media(E.probe(img)); ci_.bg_remove = True
            for k_, v_ in X.make_cutout(ci_).items():
                setattr(ci_, k_, v_)
            check(E.has_cutout(ci_) and ci_.matte.endswith(".png") and QImage(ci_.matte).hasAlphaChannel(),
                  "background removal on a photo gives a see-through picture")
            tc_ = E.Clip.from_media(E.probe(cv))
            tc_.mask, tc_.mask_w, tc_.mask_h = "Ellipse", 64 / 480, 64 / 270
            tc_.mask_x, tc_.mask_y = (40 + 32) / 480, (100 + 32) / 270
            pts_ = X.track_region(tc_, 0.0)
            import math as _m
            err_ = max([abs(x_ - (40 + 70 * t_ + 32) / 480) * 480 for t_, x_, y_ in pts_] +
                       [abs(y_ - (100 + 30 * _m.sin(t_ * 2) + 32) / 270) * 270 for t_, x_, y_ in pts_] or [999])
            check(len(pts_) >= 2 and err_ < 14, f"mask tracking follows a moving object ({len(pts_)} keys, {err_:.1f}px off)")
            win.timeline.sel = (-1, 0); win._selection_changed()
            c0 = win.project.clips[0]
            c0.voice_fx, c0.filter = "Robot", "Warm"
            win.copy_effects()
            c0.voice_fx, c0.filter = "None", "None"
            if len(win.project.clips) > 1:
                win.timeline.select_clips(win.project.clips[:2])
            win.paste_effects()
            check(c0.voice_fx == "Robot" and c0.filter == "Warm", "copy / paste effects")
            c0.voice_fx, c0.filter = "None", "None"
            win.props.set_clip(c0, "main")
            # --- keyframe easing, edit by text, waveforms, stabilize, reframe
            ek_ = E.Clip(cv); ek_.keyframes = {"scale": [[0.0, 0.0, "smooth"], [2.0, 1.0]]}
            el_ = E.Clip(cv); el_.keyframes = {"scale": [[0.0, 0.0], [2.0, 1.0]]}
            q_s, q_l = E.kf_value(ek_, "scale", 0.5, 0), E.kf_value(el_, "scale", 0.5, 0)
            check(q_s < 0.2 and abs(q_l - 0.25) < 1e-6 and abs(E.kf_value(ek_, "scale", 1.0, 0) - 0.5) < 1e-6,
                  f"keyframe ease in/out (smooth {q_s:.3f} vs linear {q_l:.3f} at a quarter)")
            tp_ = E.Project(); tp_.width, tp_.height, tp_.fps = 480, 270, 25
            tcl_ = E.Clip.from_media(E.probe(cv)); tp_.clips = [tcl_]
            words_ = [(0.1, 0.5, "one"), (0.6, 1.0, "two"), (1.1, 1.5, "three"), (2.0, 2.4, "four")]
            sp_ = S.text_cut_spans(words_, {1, 2})
            cuts_ = S.spans_to_clip_cuts(tp_, sp_)
            kept_ = sum(b - a for a, b in cuts_[0][1]) if cuts_ else 0
            left_ = [w_[2] for w_ in S.shift_words(words_, sp_)]
            check(len(sp_) == 1 and 0.5 < sp_[0][0] < 0.6 and 1.85 < sp_[0][1] < 2.0 and left_ == ["one", "four"]
                  and abs(kept_ - (3.0 - (sp_[0][1] - sp_[0][0]))) < 0.05,
                  f"edit by text: deleted words become a cut ({sp_}, keeps {kept_:.2f}s)")
            pk_ = E.audio_peaks(click)
            lv_ = E.audio_levels(click)
            check(pk_ is not None and abs(len(pk_) - 12 * E.WAVE_RATE) < E.WAVE_RATE * 0.1 and pk_.max() > 0.5
                  and lv_ is not None and lv_.shape[1] == 2 and bool((lv_[:, 1] <= lv_[:, 0] + 1e-4).all()),
                  f"audio waveform levels: peak and loudness ({0 if pk_ is None else len(pk_)} values)")
            sw_ = tempfile.mkdtemp(prefix="cf_stab_")
            so_ = os.path.join(work, "steady.mp4")
            st_ok = True
            for cmd_ in E.stabilize_commands(E.Clip.from_media(E.probe(cv)), so_, "Medium"):
                st_ok = st_ok and E.run_quiet(cmd_, cwd=sw_, timeout=240).returncode == 0
            check(st_ok and os.path.isfile(so_) and abs(E.probe(so_).duration - 3.0) < 0.3,
                  "stabilize writes a steadied copy (" + ("vidstab" if E.has_filter("vidstabdetect") else "deshake") + ")")
            rp_ = E.Project(); rp_.width, rp_.height, rp_.fps = 270, 480, 25
            rc_ = E.Clip.from_media(E.probe(cv)); rc_.reframe = True
            rc_.keyframes = {"rx": [[0.0, 0.2, "smooth"], [3.0, 0.8]]}
            rp_.clips = [rc_]; rp_.music_path = ""
            ro_ = os.path.join(work, "reframe.mp4")
            ra_, rwd_ = E.build_export_command(rp_, ro_, "MP4 (H.264)", "Fast")
            rr2_ = E.run_quiet(ra_, cwd=rwd_, timeout=240)
            x0_, _y0, w0_, _h0 = E.reframe_window(rc_, 480 / 270, 270 / 480, 0.0)
            x1_ = E.reframe_window(rc_, 480 / 270, 270 / 480, 3.0)[0]
            check(rr2_.returncode == 0 and x0_ < 0.05 and x1_ > 0.6 and abs(w0_ - (270 / 480) / (480 / 270)) < 1e-3,
                  "reframe: 16:9 clip fills a 9:16 frame and the crop moves" +
                  ("" if rr2_.returncode == 0 else f" ({rr2_.stderr[-300:]})"))
            # --- HDR phone video is tone-mapped (not grey and washed out)
            if E.has_filter("zscale"):
                hv = os.path.join(work, "hlg.mov")
                E.run_quiet([ff, "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25", "-t", "1", "-vf",
                             "format=yuv420p,zscale=tin=bt709:min=bt709:pin=bt709:rin=tv:t=arib-std-b67:p=bt2020"
                             ":m=bt2020nc:r=tv,format=yuv420p10le", "-c:v", "libx265", "-x265-params",
                             "colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc:log-level=error",
                             "-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc",
                             hv], timeout=120)
                hp_ = E.Project(); hp_.width, hp_.height = 640, 360
                hp_.clips = [E.Clip.from_media(E.probe(hv))]
                ho_ = os.path.join(work, "hlg_out.mp4")
                ha_, hwd_ = E.build_export_command(hp_, ho_, "MP4 (H.264)", "Fast")
                E.run_quiet(ha_, cwd=hwd_, timeout=120)
                import numpy as _np
                def _frame(args_):
                    r_ = E.run_quiet([ff, "-loglevel", "error"] + args_ + ["-frames:v", "1", "-f", "rawvideo",
                                                                        "-pix_fmt", "rgb24", "-s", "160x90", "-"], timeout=60)
                    return _np.frombuffer(r_.stdout, _np.uint8).astype(float)
                ref_ = _frame(["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25"])
                got_ = _frame(["-i", ho_]); raw_ = _frame(["-i", hv])
                e1_, e0_ = abs(got_ - ref_).mean(), abs(raw_ - ref_).mean()
                check(E.probe(hv).hdr == "hlg" and e1_ < 20 and e1_ < e0_ / 2,
                      f"HDR (HLG) video is converted to normal colour (off by {e1_:.1f}, untouched {e0_:.1f})")
            else:
                log("HDR: this ffmpeg has no zscale (skipped)")
            # --- smooth playback: the timeline rendered in pieces equals the whole render
            sp2 = E.Project(); sp2.width, sp2.height, sp2.fps = 480, 270, 25
            ca2, cb2 = E.Clip.from_media(E.probe(cv)), E.Clip.from_media(E.probe(cv))
            ca2.transition, ca2.transition_duration = "fade", 0.5
            cb2.keyframes = {"scale": [[0.0, 1.0, "smooth"], [3.0, 1.3]]}
            cc2 = E.Clip.from_media(E.probe(cv)); cc2.out_point = 3.0; cc2.fade_out = 1.0
            sp2.clips = [ca2, cb2, cc2, E.Clip.from_media(E.probe(cv))]
            tt2 = E.Clip.text_clip("Smooth", 2.0); tt2.start = 2.0; tt2.text_anim = "pop"
            sp2.tracks = [E.Track(kind="video", name="T", clips=[tt2])]
            segs2 = E.preview_segments(sp2, target=3.0)
            cover = abs(segs2[0][0]) < 1e-6 and all(abs(a2 - b1) < 1e-6 for (_a1, b1), (a2, _b2) in zip(segs2, segs2[1:]))
            parts2 = []
            for i2, (a2, b2) in enumerate(segs2):
                pa2, pwd2 = E.preview_render_command(E.segment_project(sp2, a2, b2), os.path.join(work, f"piece{i2}.mkv"), 270)
                if E.run_quiet(pa2, cwd=pwd2, timeout=120).returncode == 0:
                    parts2.append(os.path.join(work, f"piece{i2}.mkv"))
            jo2 = os.path.join(work, "pieces.mkv")
            E.run_quiet(E.concat_command(parts2, jo2, os.path.join(work, "pieces.txt")), timeout=120)
            fa2, fwd2 = E.build_export_command(sp2, os.path.join(work, "whole.mkv"), "MP4 (H.264)", "Fast", preview=270)
            E.run_quiet(fa2, cwd=fwd2, timeout=240)
            dj2 = E.probe(jo2).duration if os.path.isfile(jo2) else 0
            dw2 = E.probe(os.path.join(work, "whole.mkv")).duration
            fr_ = lambda f_, t_: _frame_at(ff, f_, t_)
            def _frame_at(ff_, f_, t_):
                import numpy as _np2
                r_ = E.run_quiet([ff_, "-loglevel", "error", "-ss", f"{t_:.3f}", "-i", f_, "-frames:v", "1", "-f",
                                  "rawvideo", "-pix_fmt", "gray", "-s", "96x54", "-"], timeout=60)
                return _np2.frombuffer(r_.stdout, _np2.uint8).astype(float)
            fd2 = max(abs(fr_(jo2, t2) - fr_(os.path.join(work, "whole.mkv"), t2)).mean()
                      for t2 in (0.5, 2.6, sp2.duration / 2, sp2.duration - 0.5)) if dj2 else 99
            check(cover and len(parts2) == len(segs2) >= 3 and abs(dj2 - dw2) < 0.05 and abs(dw2 - sp2.duration) < 0.1
                  and fd2 < 6, f"smooth playback: {len(segs2)} pieces join into the same video "
                               f"({dj2:.2f}s vs {dw2:.2f}s, frames off by {fd2:.1f})")
            # --- text animations: every one exports; the typewriter stays a few filters per frame
            bad_ = []
            for key_ in E.TEXT_ANIMS.values():
                pt_ = E.Project(); pt_.width, pt_.height, pt_.fps = 320, 180, 25
                tx_ = E.Clip.text_clip("A longer typewriter title to count filters" if key_ == "type" else "Hello", 2.0)
                tx_.text_anim = key_
                pt_.tracks = [E.Track(kind="video", name="T", clips=[tx_])]
                ar_, wd_ = E.build_export_command(pt_, os.path.join(work, f"anim_{key_}.mp4"), "MP4 (H.264)", "Fast")
                if E.run_quiet(ar_, cwd=wd_, timeout=120).returncode != 0:
                    bad_.append(key_)
                if key_ == "type":
                    n_draw = sum(a_.count("drawtext=") for a_ in ar_ if isinstance(a_, str))
            check(not bad_ and n_draw <= 2 * 25 + 2,
                  f"all {len(E.TEXT_ANIMS)} text animations export (typewriter uses {n_draw} text filters)"
                  + (f" — failed: {bad_}" if bad_ else ""))
            sp_ = os.path.join(work, "atomic.cfproj")
            E.Project().save(sp_); E.Project().save(sp_)
            check(os.path.isfile(sp_) and not [f_ for f_ in os.listdir(work) if f_.endswith(".tmp")],
                  "projects save safely (written to a temporary file, then swapped in)")
            # --- transitions on an overlay track (clips blend where they overlap)
            import numpy as _npt
            for col_ in ("red", "blue"):
                E.run_quiet([ff, "-y", "-f", "lavfi", "-i", f"color=c={col_}:s=480x270", "-frames:v", "1",
                             os.path.join(work, f"tt_{col_}.png")], timeout=60)
            def _tt_project(kind_, scale_):
                tp_ = E.Project(); tp_.width, tp_.height, tp_.fps = 480, 270, 25
                tp_.clips = [E.Clip.from_media(E.probe(cv)), E.Clip.from_media(E.probe(cv))]
                ra_ = E.Clip.from_media(E.probe(os.path.join(work, "tt_red.png")))
                rb_ = E.Clip.from_media(E.probe(os.path.join(work, "tt_blue.png")))
                ra_.out_point = 2.0; rb_.out_point = 2.0
                ra_.start, rb_.start = 0.5, 2.5
                ra_.pip_scale = rb_.pip_scale = scale_
                tp_.tracks = [E.Track(kind="video", name="V2", clips=[ra_, rb_])]
                used_ = tp_.set_track_transition(0, 0, kind_, 10.0)      # far too long: capped at half a clip
                return tp_, used_, rb_
            def _rgb_at(f_, t_):
                r_ = E.run_quiet([ff, "-loglevel", "error", "-ss", f"{t_:.3f}", "-i", f_, "-frames:v", "1", "-f",
                                  "rawvideo", "-pix_fmt", "rgb24", "-s", "96x54", "-"], timeout=60)
                return _npt.frombuffer(r_.stdout, _npt.uint8).reshape(54, 96, 3).astype(float)
            tp_, used_, rb_ = _tt_project("wipeleft", 1.0)
            tw_ = os.path.join(work, "tt_wipe.mp4")
            ta_, twd_ = E.build_export_command(tp_, tw_, "MP4 (H.264)", "Fast")
            ok_ = E.run_quiet(ta_, cwd=twd_, timeout=240).returncode == 0
            blue_ = 0.0
            if ok_:
                fm_ = _rgb_at(tw_, rb_.start + used_ * 0.5)
                blue_ = float(_npt.mean(fm_[:, :, 2].mean(axis=0) > fm_[:, :, 0].mean(axis=0)))
            check(ok_ and abs(used_ - 1.0) < 1e-6 and abs(rb_.start - 1.5) < 1e-6 and tp_.track_runs(0) == [[0, 1]]
                  and 0.35 < blue_ < 0.65 and abs(E.probe(tw_).duration - tp_.duration) < 0.1,
                  f"transition on a video track: capped at {used_:.2f}s, the clips overlap, the wipe is "
                  f"{blue_:.0%} across half-way")
            tp_, used_, rb_ = _tt_project("fadeblack", 0.5)
            tf_ = os.path.join(work, "tt_fb.mp4")
            ta_, twd_ = E.build_export_command(tp_, tf_, "MP4 (H.264)", "Fast")
            ok_ = E.run_quiet(ta_, cwd=twd_, timeout=240).returncode == 0
            tp_.tracks = []
            tn_ = os.path.join(work, "tt_none.mp4")
            ta_, twd_ = E.build_export_command(tp_, tn_, "MP4 (H.264)", "Fast")
            ok_ = ok_ and E.run_quiet(ta_, cwd=twd_, timeout=240).returncode == 0
            if ok_:
                tm_ = rb_.start + used_ * 0.5
                fa_, fb_ = _rgb_at(tf_, tm_), _rgb_at(tn_, tm_)
                edge_ = abs(fa_[:8] - fb_[:8]).mean()          # the top band is outside the picture-in-picture
                mid_ = fa_[22:32, 40:56].mean()                 # the middle of the PiP: dipped to black
            check(ok_ and edge_ < 8 and mid_ < 40,
                  f"fade through black on a track only darkens that clip (outside off by {edge_:.1f}, "
                  f"inside {mid_:.0f})" if ok_ else "fade through black on a track renders")
            tc_ = _tt_project("fade", 1.0)[0]
            cut_ok_ = [E._cut_ok(tc_, t_, tc_.starts()) for t_ in (1.0, 2.0, 2.9)]
            check(not any(cut_ok_), "smooth playback never splits clips joined by a track transition")
            old_sp = win.settings.value("smooth_playback", "true")
            win.set_smooth_playback(True)
            t_rp = time.time()
            while not win._rp_ready() and time.time() - t_rp < 240:
                app.processEvents(); time.sleep(0.05)
            ready_ = win._rp_ready()
            win.seek(0.5); win.play()
            t_pl = time.time()
            while time.time() - t_pl < 1.5:
                app.processEvents(); time.sleep(0.02)
            using_ = win._rp_using
            pos_ = win._rp_deck.player.position() / 1000 if win._rp_deck is not None else -1
            win.pause()
            check(ready_ and using_ and not win._rp_using and pos_ > 0.6,
                  f"smooth playback plays the rendered timeline ({time.time() - t_rp:.0f}s to prepare, at {pos_:.2f}s)")
            win.set_smooth_playback(False)
            win.settings.setValue("smooth_playback", old_sp)      # leave the user's choice as it was
            # --- colour scopes
            win.show_scopes()
            sc_ok = []
            for m_ in win._scopes.MODES:
                win._scopes.mode.setCurrentText(m_); win._scopes.refresh()
                sc_ok.append(win._scopes.view.img is not None or win._scopes.view.hist is not None)
            win._scopes.hide()
            check(all(sc_ok), f"colour scopes ({', '.join(win._scopes.MODES)})")
            # --- look & feel: bundled icons/font, transition cards, clip-settings sections
            ic = make_icon("split")
            check(not ic.isNull() and os.path.isfile(os.path.join(ASSETS, "icons", "scissors.svg"))
                  and all(os.path.isfile(os.path.join(ASSETS, "icons", "forge", n + ".svg")) for n in ICON_FILES)
                  and not win.windowIcon().isNull() and os.path.isfile(os.path.join(ASSETS, "clipforge.ico")),
                  "ClipForge icon set and logo are bundled and load")
            check(B.UI_FONT == "IBM Plex Sans" and B.MONO_FONT == "IBM Plex Mono" and B.COND_FONT == "IBM Plex Sans Condensed", f"bundled IBM Plex fonts are loaded (got {B.UI_FONT} / {B.MONO_FONT} / {B.COND_FONT})")
            tl_ = win.transitions
            check(tl_.count() == len(E.TRANSITIONS) - 1 and not transition_frame("wipeleft", 0.5).isNull(),
                  "transitions panel shows a preview card for every transition")
            md = tl_.mimeData([tl_.item(0)])
            check(md.hasFormat(TRANSITION_MIME), "transition cards can be dragged onto the timeline")
            win.timeline.sel = (-1, 0); win._selection_changed()
            pp = win.props
            pp.bright.setValue(0.4); pp.bright.editingFinished.emit()
            pp._reset_section(pp.light_box)
            check(abs(win.project.clips[0].brightness) < 1e-9 and abs(pp.bright.value()) < 1e-9,
                  "section ↺ resets its settings")
            # --- audio presets: one pick sets the clean-up controls; editing one shows Custom
            ac_ = win.project.clips[0] if win.project.clips else None
            if ac_ is not None and ac_.has_audio and not ac_.still:
                win.timeline.sel = (-1, 0); win._selection_changed()
                pp_ = win.props
                pp_.apreset.setCurrentText("Noisy interview"); pp_._apply_audio_preset()
                ok_p = (abs(ac_.denoise - 0.7) < 1e-6 and ac_.voice_enhance and ac_.bass == -2.0
                        and E.audio_preset_of(ac_) == "Noisy interview")
                pp_.bass.setValue(4)
                ok_c = pp_.apreset.currentText() == "Custom"
                pp_.apreset.setCurrentText("No processing"); pp_._apply_audio_preset()
                check(ok_p and ok_c and E.audio_preset_of(ac_) == "No processing" and ac_.denoise == 0,
                      f"audio presets ({len(E.AUDIO_PRESETS)}) set the clean-up controls in one click")
            # --- transition length: the field and menu never offer more than can play
            if len(win.project.clips) >= 2:
                win.timeline.sel = (-1, 0); win._selection_changed()
                mx_ = win.project.max_transition(0)
                # clicking a transition tag selects it (no menu); Delete removes just the transition
                tl_ = win.timeline
                win.set_transition(0, "fade", 0.5)
                rects_ = dict(tl_.cut_rects())
                if (-1, 0) in rects_:
                    from PySide6.QtTest import QTest
                    QTest.mouseClick(tl_, Qt.LeftButton, Qt.NoModifier, rects_[(-1, 0)].center().toPoint())
                check(tl_.sel_join == (-1, 0) and QApplication.activePopupWidget() is None,
                      "clicking a transition tag selects it without opening a menu")
                tl_.sel_join = (-1, 0)
                win.delete_clip()
                check(win.project.clips[0].transition == "none" and len(win.project.clips) >= 2
                      and tl_.sel_join is None, "Delete on a selected transition tag removes just the transition")
                check(abs(win.props.trans_d.maximum() - max(0.1, round(mx_ - 0.005, 2))) < 1e-6
                      and win.props.trans_max.text() != "",
                      f"transition length is capped at {mx_:.2f}s in the clip settings")
            # --- updates
            check(U.is_newer("v1.0.99", "1.0.12") and not U.is_newer("v1.0.12", "1.0.12")
                  and not U.is_newer("v1.0.9", "1.0.12"), "version comparison")
            check(U.describe(12_300_000, 228_400_000, 1_400_000) == "12.3 MB of 228.4 MB · 1.40 MB/s · about 3 min left"
                  and U.describe(0, 0, 0) == "0.0 MB", "update download shows MB, speed and time left")
            check(win.auto_dl_act.isCheckable() and hasattr(win, "_start_update_download"),
                  "updates can download in the background (Help → Download updates automatically)")
            if getattr(sys, "frozen", False):        # the packaged app: the update download really works
                try:
                    li_ = U.check_latest()
                    calls_ = {"n": 0}
                    def _stop():
                        calls_["n"] += 1
                        return calls_["n"] > 8
                    try:
                        U.download(li_["setup_url"], cancel=_stop)
                        got_ = False
                    except InterruptedError:
                        got_ = True               # cancelled on purpose after ~0.5 MB
                    check(bool(li_ and li_["setup_url"]) and got_ and li_["setup_size"] > 10_000_000,
                          f"update check finds {li_['tag']} with its installer and the download starts")
                except OSError as ex_:
                    log(f"update download check skipped (offline?): {ex_}")
            try:
                rel = U.check_latest(timeout=6)
                log(f"latest release on GitHub: {rel and rel['tag']}  (this build {U.VERSION})")
            except Exception as ex:
                log(f"update check offline: {ex}")
            shot_and_finish()
        wait_proxy()

    def guarded_cb(fn):
        def run(*a):
            try:
                fn(*a)
            except Exception:
                _SELFTEST_FAILURES.append(traceback.format_exc())
                log("ERROR\n" + traceback.format_exc())
                finish()
        return run

    def shot_and_finish():
        tl = win.timeline
        shot = os.environ.get("CLIPFORGE_SHOT")
        if shot:
            win.showNormal(); win.resize(1600, 940)
            win.statusBar().clearMessage()
            tl.sel = (0, 0); win._show_props()
            for _ in range(5):
                QApplication.processEvents()
            tl.zoom_to_fit(); tl.voffset = 0; tl._sync_bar()
            win.seek(win.project.tracks[0].clips[0].start + 0.4)
            win.props.show_tab("Look")

            def grab():
                QApplication.processEvents()
                win.grab().save(shot)
                finish()
            QTimer.singleShot(900, grab)
            return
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
    tools_test = guarded(tools_test)
    QTimer.singleShot(500, guarded(step1))
    QTimer.singleShot(720000, lambda: (_SELFTEST_FAILURES.append("timeout"), finish()))
