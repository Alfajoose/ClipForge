# ClipForge — a simple video editor for Windows

A lightweight desktop video editor built with Python, Qt (PySide6) and FFmpeg.

## Features
- **Import** videos, photos and audio: click the big Import area, press Ctrl+I, or drag & drop from Explorer
- **Timeline** with thumbnails: drag clips to reorder, drag clip edges to trim, click the ruler to scrub, Ctrl+wheel to zoom
- **Edit**: split at playhead, trim to playhead, duplicate, delete, unlimited undo/redo
- **Per-clip settings**: in/out points, speed (0.1×–16×, audio pitch-preserved), volume, mute,
  fade in/out, colour (see below), black & white, rotate, mirror
- **Transitions** between clips: crossfade, dissolve, fade to black/white, wipes, slides,
  circle open/close, zoom, pixelize, radial. Drag one from the *Transitions* tab onto a join
  (while you drag, every join lights up as a place to drop it), or press **Ctrl+Shift+T** for a crossfade at the playhead.
  Cutting a clip never adds a transition. Click a transition's orange tag to select it (Delete or right-click → *Remove transition* takes it off), drop another transition on it to swap it, or drag its ends to change its length.
  Each transition is a picture card; hover one to watch it play. *Cards show* picks what the cards play between: the
  sample pictures, two frames of your own clips, or two pictures you choose. Every transition, and clip fades, play live in the preview.
  Transitions work on **every video track**, not just the main one: drop one between two clips on an overlay track and
  the clips overlap and blend (a picture-in-picture wipes, slides or dips to black on its own, leaving the rest of the frame alone).
  The timeline tag shows each transition's **length**; drag either end of it to make it longer or shorter (a bubble shows the
  length as you drag, and short tags can be dragged too when zoomed out). The Length box and the
  menu only offer what can actually play (up to half of the shorter clip), and say what the limit is.
- **Clip settings panel**: sections with an on/off tick, ↺ reset and ◇ keyframe-all buttons; sliders with
  exact number boxes next to them
- **Scrubbing**: seek bar under the preview, drag the red playhead or the ruler
- **Titles/captions** with size, color, position and background box (live in the preview)
- **Background music** track with volume control and automatic fade-out. The **Music** row header has a mute
  button, a volume slider (0–150 %) and a lock. **Right-click or double-click the music** to edit it: volume,
  mute, *Start the song at…* (skip an intro), fade in, fade out, auto-ducking, replace, remove — or
  **Edit like a clip**, which moves the song onto an audio track so you can split, trim, move it and draw its volume line
- **Video 1 (main track) header**: show/hide (eye), lock, mute and a sound volume slider, like the other tracks
- **Canvas presets**: 1080p, 720p, 4K, vertical 9:16 (TikTok/Reels/Shorts), square, 4:5
- **Layout**: category tabs at the top left — **Media**, **Audio** (music, voice-over, ducking), **Text** (add a title
  or pick a ready-made style or template), **Stickers**, **Captions** (auto captions, silence removal, .srt), **Transitions** and **Filters**
  (click a look, previewed on your own clip). The **Player** sits in the middle, clip settings in tabs on the right,
  and **Export** with the auto-save time at the top right
- **Tool row** above the timeline, all icons (hover for the name and shortcut): Select, Split tool, Hand, Zoom, undo / redo,
  split, delete left / right, delete, freeze, reverse, mirror, crop, silences, detach audio, marker, record,
  then the switches Magnet, Snap, Link, Hover preview and Smooth 4K (lit up when on) and the timeline zoom
- **Group clips** (Ctrl+G, or right-click): grouped clips select, move and delete together, across tracks too.
  Ctrl+Shift+G ungroups. A ⧉ in the clip's label shows it is grouped
- **Lock a track** (the padlock in the track header, or Ctrl+Shift+K): its clips can't be selected, moved, trimmed,
  split or deleted, nothing can be dropped on it, and linked moves on the main track leave it alone
- **Drag & drop** files from File Explorer onto the media panel (imports them), the timeline (places them where you
  drop), or anywhere else on the window (adds them to the end). Dropping a folder imports everything in it
- **Clip settings in tabs**: Edit (speed, fades, transition, rotate & crop), Audio, Look (looks, LUTs, colour, green screen),
  Motion (position, size, zoom & pan, keyframes) and Text / Caption — only the tabs that apply to the clip are shown
- **Video shape** button under the preview: 16:9, 9:16, 1:1, 4:5… and black or blurred bars
- **Text clips** on their own track (Ctrl+T or the T button): font, bold, outline, drop shadow, box,
  position, and animations: Fade / Slide up / Pop / Typewriter plus slide-in, drop and rise (with bounce), grow,
  shrink and zoom entrances. The font list shows each font in its own typeface and includes the fonts installed on your PC
- **Blurred bars**: set *Bars → Blur* under the preview to fill empty space (e.g. landscape video in 9:16)
  with a blurred copy of the picture
- **Right-click a clip** for: copy, cut, paste, duplicate, delete, detach audio, freeze frame,
  reverse, crop, mirror
- **Multi-select**: Ctrl/Shift-click clips, or drag a box over empty timeline space; move, copy or delete
  them together. Ctrl+A selects everything
- **Auto-save** every minute; after a crash ClipForge offers to restore your work
- **Crop** with a drag-able frame and aspect presets (16:9, 9:16, 1:1, 4:3, 4:5…)
- **Voice-over**: record from your microphone while the video plays; it lands on an audio track at the playhead
- **Markers**: press M; click a marker on the ruler to jump to it, right-click to delete
- **Magnetic main track** (on by default). Turn it off to place clips freely and keep gaps (gaps export as black)
- **Linkage**: overlays and audio clips move with the main clip they sit on
- **Multiple tracks**: extra video tracks (picture-in-picture, logos, B-roll) and audio tracks
- **Keyframes**: click the ◆ next to position, size, opacity, angle, volume, zoom or pan to animate it.
  Set keys at different times and ClipForge animates between them. Keys show as ◆ on the clip; click one to jump to it.
  New keys **ease in and out** smoothly; right-click a ◆ to pick a curve (or delete it)
- **Animation curves — graph editor** (View → *Animation curves*, Ctrl+Alt+G; the ∿ button on a settings section; or
  right-click a ◆ → *Edit the curve…*): every animated setting of the clip drawn over time in its own colour.
  Click a piece of a curve to shape the motion between two keyframes; drag the ◆ dots to move keys in time and value
  (Shift: value only); click empty graph to move the playhead. The curve editor has two **Bézier handles** you drag
  (above the top line = overshoot, Shift = no snapping) with a ball that plays the motion, the numbers as
  `cubic-bezier(…)` (type or paste your own), and 13 ready curves: Linear, Ease in-out, Ease in / out, Strong in / out,
  Extra smooth, Wind up, Overshoot, Wind & over, Elastic, Bounce and Hold (jump). *Apply to*: this piece, every
  piece of this setting, or every keyframe on the clip. **Save to my curves** keeps your own curves for later.
  The export uses exactly the same curves as the preview
  In the graph, **select several keys** (Ctrl/Shift-click or drag a box; Ctrl+A for all) to move or delete them
  together, and switch *Value* to **Speed** to see how fast each setting changes over time
- **Motion paths** (View → *Show motion paths*): a selected overlay, title or sticker with moving position keys shows
  its path on the preview — a dashed line with a bead every 0.1 s (close beads = slow, far apart = fast). Drag a ◆ on
  the path to move that key
- **Animate presets** (Clip → *Animate*, Ctrl+Alt+N): one click **In** (fade, slide from any side, pop, zoom, spin,
  drop & bounce, rise, swing, settle), **Out** (the same, reversed), **In & out** (in, hold, then out — slide through,
  pop in & out, zoom in & out…) and **Loop** (pulse, float, wiggle, shake, spin, blink, heartbeat) animations, shown as
  **picture cards** of the movement, with a live preview and a length you choose. **Save** your own animation from any clip
  and use it again under *My animations*. **Copy / paste animation** (Ctrl+Alt+Shift+C / V) moves all keyframes to
  other clips, stretched to fit each clip's length
- **Blend modes** for overlays (Position & size → *Blend*): Normal, Screen, Add, Lighten, Multiply, Darken, Overlay
  and Difference — the same in the preview and the export
- **Beat sync** (Audio tab → *Beat sync…*, or Tools → Audio → Beat sync): ClipForge listens to the background music
  (or a selected music clip) and **cuts to the beat** — every clip lasts 1, 2 or 4 beats — or **snaps the cuts you
  already have to the nearest beat**. *Pulse on the beat* adds a quick zoom pump on every beat to the selected clips.
  **Captions on the beat** (same menu): captions *pop on the beat*, *start on a beat* and/or have their *words
  light up on the beat* — each only moves a little (to a beat that is close), so the captions still match the voice.
  *Mark the beats* still puts a marker on each beat so clips snap to them
- **Sound effects** (Audio tab → *Sounds*, or Tools → Audio → *Sound effects…*, Ctrl+Alt+F): 140 effects in 9 groups —
  whooshes, impacts, risers & sweeps, notifications & UI, clicks & foley, comedy & social, digital & glitch,
  stingers & reveals and ambience. 120 come bundled (`assets/sfx`, original synthesis made for ClipForge, free to use
  in your videos) and 20 more are made by ClipForge itself. Search by name or tag, pick a group, double-click to listen,
  drag one onto the timeline or *Add at playhead*, and **Put this on every cut and transition** in one click.
  **Add my own sounds ▾** copies your own sounds into ClipForge (kept in your data folder, shown first): single files go
  in *My sounds*, and a whole folder or `.zip` becomes its own group (e.g. a meme pack → "TikTok Meme Sounds"), with
  tidy names; a zip or folder holding several packs gives one group per pack. You can also drop files, folders or
  zips on the window. Duplicates are skipped by *sound*, not just by file — the same meme cut from two videos, louder,
  quieter or re-encoded, goes in once — and **Remove duplicates in my sounds…** cleans up what's already there
  (keeping the one added first). Right-click to remove a sound or a whole group
- **Export queue** (File → Export → *Export queue…*, Ctrl+Alt+Q): *Add to queue* in the Export window, or tick several
  platforms (YouTube, TikTok/Reels/Shorts, Instagram 4:5 and square, WhatsApp, GIF, MP3) to get one file for each.
  *Start the queue* renders them one after another in the background while you keep editing
- **Photo slideshow** (File → *Photo slideshow…*, Ctrl+Alt+P): pick photos (drag to reorder, shuffle, sort) and a song;
  choose seconds per photo, **fit to the song**, or **change photo on the beat**; Ken Burns motion, one transition or a
  mix, and an optional title. Everything lands on the timeline to keep editing
- **Zoom & pan / Ken Burns** for main-track clips: one click for a slow zoom-in (or zoom-out) with a drift
- **Adjustment layers** (Filters → *Add adjustment layer*, Ctrl+Alt+L): a clip on a video track whose look,
  LUT and colour settings change everything on the tracks below it for as long as it lasts. *Amount* (keyframable)
  and fades blend the grade in and out. The paused and live preview show it on the video, photos and titles below
- **Free rotation**: *Angle* turns a clip by any amount (Position & size for overlays, titles and stickers;
  Zoom & pan for main-track clips, where zooming in hides the corners). Keyframe it to spin or tilt
- **Looks**: one-click colour looks (Warm, Cool, Cinematic, Teal & orange, Vintage, Noir…) with a strength slider,
  plus your own `.cube` LUTs. Looks, colour and green screen show **live while the video plays**, and exactly when paused
- **Colour** (Look tab), in groups you can switch off without losing the values: **Auto colour** with a strength slider
  (exposure, black and white points, white balance and dull colours, judged on the frame under the playhead);
  **Colour**: temperature, tint, vibrance, saturation, black & white; **Light**: exposure, brightness, contrast,
  highlights, shadows, whites, blacks; **Detail**: sharpen and vignette. Adjustment layers have them too
- **Edit right on the preview**: click a title or overlay to select it, drag it to move it (it snaps to the centre;
  hold Alt to stop snapping), drag a corner or turn the mouse wheel to resize, double-click a title to edit the words.
  On animated clips this sets a keyframe at the playhead
- **Smooth preview for heavy footage**: 4K, HEVC/H.265, high-frame-rate and very high-bitrate files, plus files whose
  keyframes are far apart (screen recordings, some phone and action-cam footage, which scrub badly), get a light 540p
  copy with a keyframe every half second in the background (progress in the status bar). The preview plays the copy; export always uses the original.
  Turn it off or delete the copies in the ⚙ menu
- **Smooth playback of any timeline**: ClipForge renders the timeline in the background, in short pieces, with the
  same engine as the export. When it is ready (green strip under the time ruler, *Smooth playback ready* in the
  status bar) playback is smooth however many effects, titles and overlays you stack — and it is exactly what the
  export will look and sound like. After an edit only the pieces that changed are made again (undo brings the old
  ones back instantly). Pausing or editing switches back to the live preview. File menu → *Smooth playback*
- **HDR phone video** (iPhone / Android "HDR", HLG and Dolby Vision / HDR10 PQ) is converted to normal colour, so it
  doesn't look grey and washed out — in the preview, the export and everywhere else
- **Colour scopes** (View → *Colour scopes*, Ctrl+Alt+K): waveform, RGB parade, vectorscope with a skin-tone
  line, and histogram of what the preview shows, updated while you grade and while it plays
- **Big projects stay quick**: the timeline is drawn from a cache while playing, so hundreds of clips don't slow
  playback down
- **Phone videos** are shown the right way up (portrait iPhone / Android clips), including non-square-pixel files
- **Auto-ducking**: the ♪↓ button lowers the music while voice-overs play (Light / Medium / Strong).
  Mark an audio track as music with its ↓♪ header button so it ducks too
- **Green screen**: on overlay clips, remove a green or blue background (or pick any colour), with similarity and smoothness
- **Text templates**: intro title, lower third, 3-2-1 countdown, chapter, quote, breaking news, subscribe, the end —
  several animated titles placed at once, each one editable
- **Stickers**: hearts, stars, likes, fire, arrows, a highlight circle, *Subscribe*, *NEW!*, *Wow!* and more; they pop in
  and fade out, and can be moved and resized on the preview like any overlay. **Moving stickers** (beating heart, spinning
  star, bouncing arrow, ringing bell, twinkle, fire flicker) loop for as long as they last
- **Drag and drop stickers**: drag a sticker from the Stickers panel onto the preview and it lands exactly where you
  let go; drag it onto the timeline and it starts at that time (on the track row you drop it on, or a Stickers track of
  its own). A click still adds it at the playhead
- **Text tracks**: text and titles always go on a **Text** track, never on a video track — *Add text*, title styles and
  templates put them there (a second Text track is added when the first is busy at that time). Videos and photos can't
  be dragged onto a Text track (dropped there, they get a video track of their own), and text can't be dragged onto a
  video track. Stickers get a **Stickers** track; captions keep their **Captions** track. The *+* track button also
  offers *Add text track*. Older projects are sorted out when opened
- **Moving overlays**: animated **GIFs** play and loop for the length of their clip, and **transparent video**
  (WebM with alpha, ProRes 4444, QuickTime Animation…) keeps its see-through parts — in the preview and the export
- **Export presets** as one-click cards: YouTube 1080p / 4K, TikTok / Reels / Shorts, Instagram post and square,
  WhatsApp, GIF, MP3. The dialog shows the expected file size and can fill empty bars with a blurred copy
- **Size limit**: keep the file under 16 MB (WhatsApp), 10 MB (Discord), 25 MB (email) or any size you type
- **H.265 (HEVC)** option for files about half the size
- **Background export**: keep editing while it renders, with progress and cancel in the status bar
- **Graphics-card export** (NVIDIA NVENC, AMD AMF, Intel Quick Sync) is detected automatically and is several times faster
  (it also decodes the source videos on the graphics card);
  if it fails, ClipForge retries on the CPU by itself
- **Auto captions** (CC button, Ctrl+Shift+C): ClipForge listens to the speech and writes timed captions on a
  *Captions* track, 20+ languages. Pick from **15 looks** shown as cards. Runs offline on your PC (the speech
  model downloads once, 75–460 MB). The model list marks the ones already **✓ on this PC** (they work offline);
  *Download now* fetches one ahead of time with a progress bar, and with no internet ClipForge says so and points you
  to a downloaded model instead of failing. File → Export captions as .srt
- **Animated captions, word by word**: captions remember when each word is said, so the words can move with the
  voice. *Word effects*: **Karaoke** (the spoken word lights up), **Karaoke fill** (spoken words stay lit), **Word
  pop** (each word pops in as it's said), **Highlight box** (a coloured box behind the spoken word) and **Bounce**
  (the spoken word jumps up). Looks built on them: Karaoke yellow, Highlight box, Word pop, Bouncy, Karaoke fill,
  Neon pulse, Big & loud and Minimal karaoke. **Keyword emphasis** makes one key word per caption bigger and in the
  highlight colour; **emoji** (💰 🔥 💡 😂 …) pop in above captions with matching keywords, on an *Emoji* track
- **Edit all captions** (Captions tab, or Tools → Text, Ctrl+Alt+J): every caption in one list with its times.
  Double-click to fix the words (click a row to jump there), **find & replace** across all captions (keeps UPPER /
  Capital case), change the case of all of them, **move all captions** earlier or later when they're out of sync,
  merge, split or delete. Word timings and emoji follow the changes; Ctrl+Z undoes each step.
  **Live edit**: pick a caption and type in the box under the list — the caption changes on the video with every
  key (one undo step per caption). Its start and end times can be changed there too, and with *Follow the playhead*
  the list picks the caption on screen while the video plays. Captions are found even if their track was renamed;
  with no caption track, the list shows your text tracks
- **Restyle all captions** (Tools → Text, Ctrl+Alt+R): change every caption at once — look, font, size, position,
  text and highlight colours, entrance, exit, loop, word effect, keyword emphasis and emoji
- **Exit and loop animations for any title** (Text tab): *Exit* — fade, slide down, pop out, zoom out, fly up;
  *While on screen* — bounce, pulse, shake, float. The preview and the export run the very same animation formulas
- **Remove silences & filler words** (Ctrl+Shift+X): cuts the quiet pauses out of talking clips and, optionally,
  "um" / "uh"; everything after moves up. Adjust how quiet, how long a pause, and how much breathing room to keep
- **Edit by text** (Ctrl+Alt+E, or Captions → *Edit by text…*): ClipForge writes out what is said; cross out
  words (select them and press Delete) and click *Cut the video* — the clips, captions and other tracks are cut to
  match. *Mark all um / uh* crosses out the filler words in one go. Offline
- **Speed ramps** (Edit tab): Speed up, Slow down, Bullet time, Montage, Jump cut — the speed changes smoothly over
  the clip, in the preview and the export
- **Audio effects** (Audio tab → Effects): voice changer (Deep voice, Chipmunk, Robot, Phone call, Megaphone, Echo,
  Cave, Underwater), reverb, bass and treble, with *Listen*
- **Text to speech** (Audio → *Text to speech…*): type a line, pick one of your PC's voices and a speed, preview it,
  and it lands on an audio track at the playhead (optionally with a matching caption). Offline
- **Beat markers** (Audio → *Mark the beats*): finds the tempo of the music (or the selected music clip) and puts a
  marker on every beat, so cuts and clips snap to the rhythm
- **Masks** (Look tab → Mask): a rectangle or ellipse that blurs a face or a number plate, or spotlights one part of
  the picture by dimming the rest; position, size, strength and soft edge. Shown live in the preview
- **Remove background** (Look tab): AI cut-out of the people in a video or photo, no green screen needed. On the main
  track put a colour behind them or use **Portrait mode** (their own background blurred); on an overlay track the
  background becomes see-through. Made once per clip in the background (runs on your PC), then shown live while playing
- **Masks that follow**: put a mask on a face or number plate and click *Follow the object* — ClipForge tracks it to
  the end of the clip and keyframes the mask. The mask position can also be keyframed by hand with ◆
- **Stabilize** (Edit tab → Rotate & crop, or right-click → *Stabilize shaky video*): Light, Medium or Strong
  smooths out a shaky handheld shot. A steadied copy is made once, then the clip plays it; set it back to Off any time
- **Auto reframe**: the canvas menu's *Make it vertical 9:16* / *Make it square 1:1, following the person* turns a
  landscape video into a phone video, with the AI keeping the person in frame as they move. Per clip: Motion tab →
  Reframe (*Fill the frame*, *Follow the person*, and the framing can be keyframed by hand)
- **Real audio waveforms** on the timeline for audio clips and for the sound of video clips, sized by their volume
- **Copy / paste effects** (Ctrl+Alt+C / Ctrl+Alt+V, or right-click): copy a clip's look, colour, mask, cut-out,
  audio effects and fades onto any number of other clips
- **Audio clean-up** per clip: noise reduction (hum, hiss, fans, wind) and Enhance voice, with *Listen* to hear the result
  — or one-click **presets** (Clean dialogue, Noisy interview, Warm narration, Podcast voice, Music balance, No processing)
  at the top of the Audio tab that set noise reduction, Enhance voice, bass, treble, reverb and voice effect together
- **Remove hum** (50 or 60 Hz mains buzz, with its harmonics) and **Even out loud and quiet parts** (a speech
  leveller) in the Audio tab; **Use these sound settings for the whole track** copies a clip's clean-up and
  effects to every clip on its track
- **Follow something in the video** (Position & size, for stickers, titles and overlays): put it over a face or
  object at the playhead and click — it moves with that thing to the end, as position keyframes you can fix by
  dragging on the preview
- **Volume line**: select a clip and drag its yellow volume line; double-click to add points, right-click a point to remove it
- **Loudness** on export: −14 LUFS for YouTube / TikTok / Instagram, −16 for podcasts, −23 for TV
- **Name and folder in the Export window**: type the video's name (it starts as the project name) and pick the
  folder with *Change…* — *Export* then saves straight away, no second save window. The file ending follows the format,
  the last folder is remembered, and you're warned when a file with that name is already there
- **Export** to MP4, MOV, MKV (H.264), WebM (VP9), GIF, or MP3 audio, with a progress bar and cancel
- **New track on the fly**: drag a clip (or a file from the media bin) above the top track and a new track
  opens there for it
- **Skim media**: move the mouse across a video in the media bin to see what's in it, without adding it
- **Long videos export in sections** (about 10 s each, never through a transition) that are joined without
  re-encoding the picture, and the sound is encoded once over the whole video. Memory stays around 1–1.5 GB
  however many clips and transitions there are (a 20-clip 1080p timeline used 7–9 GB in one pass)
- Save a still frame as PNG/JPG; save and open projects (`.cfproj`)
- **Quick start guide** on first launch (and in Help); **automatic updates**: when a new version is out, a bar offers
  *Update now*. The new installer downloads **in the background** while you keep editing (the bar shows MB, speed and
  time left), then the bar says *Restart to update*. A dropped or stalled connection, or closing ClipForge, carries on
  where it stopped. Turn it off with *Help → Download updates automatically* (then *Update now* downloads on demand)
- **Preferences** (Edit → Preferences, Ctrl+,): how often to check for updates and whether to download them in the
  background; default folders for projects and exports; auto-save every N minutes and a `.bak` of the previous save;
  default lengths for photos, transitions, text, freeze frames and adjustment layers, and the default text font;
  **Storage** shows how much space each cache takes (smooth-preview copies, thumbnails, temporary files, downloaded
  updates, speech models, sound effects) with *Clear* and *Open*, and can clean old temporary files on start-up;
  **Performance**: graphics-card export and decoding, a *Check my graphics card* test that names your card and
  driver and says why an encoder can't be used (e.g. an NVIDIA driver older than 570), with Windows' own hardware
  encoder (Media Foundation) as a fallback; smooth playback and light copies for heavy footage
- **Project settings** (File → Project settings…, Ctrl+Shift+,): aspect ratio and resolution (or any size), frame
  rate, what fills empty space, and the audio sample rate (44.1 or 48 kHz). *Save as default* makes new projects
  start that way
- **Start screen** when ClipForge opens (and File → Start screen, Ctrl+Shift+H): *New project* in the shape you pick
  (16:9, 9:16, 1:1, 4:5, 21:9), quick starts (template, photo slideshow, import, voice-over) and your **recent projects
  as picture cards** with search; right-click to show one in its folder or remove it from the list
- **Templates** (File → New from template…, Ctrl+Shift+N): ready-made project layouts — YouTube video, TikTok /
  Reels / Shorts, Instagram post, Memories slideshow, Interview, Square promo. Each sets the video shape and frame
  rate and adds an intro, name strap, call to action and ending (plus a look and crossfades for the slideshow). Pick
  your videos and photos in the same window; the ending titles always move to the last seconds as clips are added
- **Project name**: click the name above the preview (or File → Rename project…). It shows in the window title and is
  the suggested file name when saving and exporting
- **Media offline**: a clip whose file was moved or deleted turns red and striped on the timeline and the preview says
  which file is missing. Right-click → *Relink media…* (or File → Relink missing media…) — other missing files found
  in the same new folder are relinked too. Opening a project with missing files offers to find them
- **Before / after** (the mirror button under the preview, or `\`): while paused, the left half shows the original
  frame without any edits and the right half the edited picture
- **Level meter** next to the transport: how loud the mix is while it plays (dBFS) with peak hold and a CLIP light;
  **Pitch** in Audio → Effects changes a clip's note by ±12 semitones without changing its length
- **Filter cards** always show the look on a picture: the clip under the playhead, or a sample photo before you've
  added anything
- **Content packs** (File → Content packs…): add looks, transitions, title styles, templates, stickers, fonts
  and export presets by installing a `.cfpack` — double-click it, drop it on the window or use *Install…*.
  Packs are data only (no code), so they're safe to share, and they're ready to use as soon as they're installed.
  The window's **gallery** shows a card for everything the selected pack adds (looks on a sample picture, transitions,
  title styles, stickers, fonts, presets); double-click one to use it. See [Content packs](#content-packs) below
- **Track headers say what each track is for** (overlay video, text and titles, captions, stickers, adjustment
  layer, audio) with a coloured stripe. **Trim any clip by its edge** without selecting it first — the selected clip
  shows grips on both ends. Silent clips don't show an empty Audio tab
- **Check my PC** (Help menu): ClipForge makes short 1080p, 4K and phone-style HEVC test clips, plays and exports
  them, and tells you in plain words how this PC copes — how smoothly each plays, how long a 1-minute export takes on
  the processor and on the graphics card, and memory. The results are kept and can be copied. ClipForge also uses
  them: *Auto* export picks whichever of the processor and graphics card was faster, and on a PC that can't keep up
  with 1080p it offers **light copies for every video** (also in Preferences → Performance)
- **Make a problem report** (Help menu): one `.zip` with what you write about the problem, ClipForge's log, this PC's
  details, your settings, the PC check results and (if you like) the project — not your videos or photos. Your Windows
  user name is taken out of file paths and nothing is sent anywhere; attach the file to a GitHub issue

## Install
Download **`ClipForge-Setup-<version>.exe`** from the [latest release](https://github.com/Alfajoose/ClipForge/releases/latest)
and run it. It asks whether to install **for all users** (in `C:\Program Files\ClipForge`; Windows asks for permission,
also on each update) or **only for you** (in `%LOCALAPPDATA%\Programs\ClipForge`, no admin rights). It adds a Start-menu shortcut, an uninstaller
(Settings → Apps) and `.cfproj` files opening in ClipForge. The app isn't code-signed, so Windows SmartScreen may say
"Windows protected your PC": click **More info → Run anyway**.
The portable `ClipForge-win64.zip` is still available if you'd rather not install.

## Run it from source
1. Install **Python 3.10+** from https://www.python.org/downloads/ (tick **"Add python.exe to PATH"**).
2. Double-click **`run.bat`**. The first launch installs dependencies (PySide6, plus an FFmpeg build via `imageio-ffmpeg`).

## Build a standalone .exe
Double-click **`build.bat`**. It creates:
- `dist\ClipForge\ClipForge.exe` (with `ffmpeg.exe` bundled next to it)
- `ClipForge-win64.zip`, which you can copy to any Windows 10/11 PC. Python isn't needed there.

## Keyboard shortcuts
Press **F1** in ClipForge for this list. Single-key shortcuts don't fire while you are typing in a text or number box.

**General**

| Key | Action |
|---|---|
| Ctrl+N | New project |
| Ctrl+O | Open project |
| Ctrl+S | Save project |
| Ctrl+Shift+S | Save as |
| Ctrl+Shift+W | Close project |
| Ctrl+I | Import media |
| Ctrl+Shift+N | New from template |
| Ctrl+Shift+H | Start screen |
| Ctrl+Alt+P | Photo slideshow |
| Ctrl+, | Preferences |
| Ctrl+Shift+, | Project settings |
| \\ | Compare with the original (before / after) |
| Ctrl+Z | Undo |
| Ctrl+Shift+Z / Ctrl+Y | Redo |
| Ctrl+M / Ctrl+E | Export video |
| Ctrl+Alt+Q | Export queue (several files at once) |
| Ctrl+Alt+S | Save the current frame as an image |
| Ctrl+R | Record voice-over |
| Ctrl+Alt+F | Sound effects |
| F1 | This list |

**Timeline editing**

| Key | Action |
|---|---|
| Space | Play / pause |
| Ctrl+K / S | Split clip at playhead |
| Delete | Delete selected clip |
| Shift+Delete | Ripple delete (closes the gap) |
| Alt+drag | Duplicate a clip as you drag it |
| Ctrl+C / Ctrl+X / Ctrl+V | Copy / cut / paste at the playhead |
| Ctrl+D | Duplicate clip |
| Ctrl+A | Select all |
| Ctrl+Shift+A | Deselect all |
| Ctrl+G | Group the selected clips (they select and move together) |
| Ctrl+Shift+G | Ungroup |
| Ctrl+L | Link audio and overlays to the clip under them |
| M | Add / remove marker |
| N | Toggle snapping |
| , | Insert the media selected in the Media panel at the playhead |
| Q / W | Delete left / right of the playhead |
| Ctrl+← / Ctrl+→ | Move clip earlier / later |
| Ctrl+Alt+C / Ctrl+Alt+V | Copy / paste effects |
| Ctrl+Alt+L | Add adjustment layer |
| Shift+F | Freeze frame |
| Ctrl+Shift+R | Reverse clip |
| Ctrl+Shift+D | Detach audio |
| Ctrl+Shift+T | Crossfade at the cut nearest the playhead |
| Ctrl+Shift+X | Remove silences & filler words |

**Playback & navigation**

| Key | Action |
|---|---|
| J | Play backwards (press again for faster) |
| K | Pause |
| L | Play forwards |
| ← / → | Previous / next frame |
| Shift+← / Shift+→ | 5 frames back / forward |
| ↑ / ↓ | Previous / next edit point |
| Home / End | Beginning / end |
| I / O | Mark in / out |
| Alt+X | Clear in / out |
| Ctrl+Shift+L | Loop playback (between in and out) |

**Tools**

| Key | Action |
|---|---|
| V | Select tool |
| B | Split (blade) tool |
| T | Trim the nearer end of the clip to the playhead |
| H | Hand tool (drag to pan) |
| Z | Zoom tool (click in, Alt-click out) |
| C | Crop clip |

**Timeline zoom & tracks**

| Key | Action |
|---|---|
| + / − | Zoom in / out |
| Shift+Z | Fit the whole timeline |
| Alt+Z | Zoom to selection |
| Ctrl+↑ / Ctrl+↓ | Taller / shorter tracks |
| Shift+W | Show / hide audio waveforms |
| Shift+T | Show / hide video thumbnails |
| Shift+M | Mute the selected clip's track |
| Shift+H | Hide the selected clip's track |
| Ctrl+Shift+K | Lock the selected clip's track (press again to unlock) |
| Ctrl+Shift+V | Add video track |
| Ctrl+Alt+A | Add audio track |

**Text, captions & effects**

| Key | Action |
|---|---|
| Ctrl+T | Add text |
| Ctrl+Shift+C | Auto captions |
| Ctrl+Alt+R | Restyle all captions |
| Ctrl+Alt+J | Edit all captions |
| Ctrl+Alt+E | Edit by text |
| Ctrl+Alt+T | Text panel |
| Ctrl+Shift+E | Apply the last look again |
| Ctrl+5 / Ctrl+6 / Ctrl+7 | Effects / transitions / fonts and titles |
| K | Add / remove a keyframe on the selected setting (one with a ◇ button) |
| Ctrl+Alt+G | Animation curves (graph editor) |
| Ctrl+Alt+N | Animate (in / out / loop presets) |
| Ctrl+Alt+Shift+C / V | Copy / paste animation |
| Shift+K | Remove that keyframe |
| Alt+← / Alt+→ | Previous / next keyframe of the clip |
| Ctrl+Alt+K | Colour scopes |

**Workspace**

| Key | Action |
|---|---|
| Ctrl+1 / 2 / 3 / 4 | Media / effects / audio / text panel |
| Ctrl+Shift+F / F11 | Fullscreen preview (Esc to leave) |
| Ctrl+` | Show / hide the timeline |
| Ctrl+Shift+0 | Reset layout |

## Content packs
A content pack is a folder (or a `.cfpack`, which is that folder zipped) with a `manifest.json` and the files it
points to. ClipForge ships a **Starter pack** you can copy from (`assets/packs/starter`), and
*File → Content packs… → Make a new pack…* writes a ready-to-edit one for you. *Share as .cfpack…* zips it up.

Installed packs live in `%LOCALAPPDATA%\ClipForge\packs`. Tick or untick a pack to turn it on or off; changes
apply straight away, no restart. Editing a pack's `manifest.json`? Press *Reload* in the packs window to see the
result. A broken pack is listed with what's wrong and never stops
ClipForge from starting.

```json
{
  "format": 1,
  "id": "my-pack",
  "name": "My pack",
  "version": "1.0",
  "author": "You",
  "description": "What's inside.",
  "looks":          [{"name": "Bleach", "filter": "eq=saturation=0.45:contrast=1.25"},
                     {"name": "Warm print", "lut": "luts/warm.cube"}],
  "transitions":    [{"name": "Diamond", "shape": "abs(x-0.5)+abs(y-0.5)", "softness": 0.05}],
  "text_styles":    [{"name": "Pink pop", "text_color": "#ff6fb1", "text_size": 120, "outline": 6, "text_anim": "pop"}],
  "text_templates": [{"name": "Handle", "items": [{"sticker": "Badge", "pip_x": 0.16, "pip_y": 0.82, "pip_scale": 0.14},
                                                  {"text": "@you", "pip_x": 0.36, "pip_y": 0.82, "at": 0.2, "dur": 3.8}]}],
  "stickers":       [{"name": "Badge", "image": "stickers/badge.png"}],
  "fonts":          [{"family": "My Font", "regular": "fonts/My.ttf", "bold": "fonts/My-Bold.ttf"}],
  "export_presets": [{"name": "Vimeo 1080p", "format": "MP4 (H.264)", "resolution": "1920x1080", "fps": 25, "quality": "High"}],
  "animations":     [{"name": "Jelly pop", "props": {"scale": [[0, 0.0, "mul", "back_out"], [0.35, 1.12, "mul", "smooth"], [0.6, 1.0, "mul"]]}}]
}
```

| Section | What it adds |
|---|---|
| `looks` | Colour looks in the Effects tab. `filter` is a chain of FFmpeg colour filters (`eq`, `curves`, `colorbalance`, `hue`, `huesaturation`, `colortemperature`, `colorchannelmixer`, `exposure`, `vibrance`, `selectivecolor`, `lutrgb`, `lutyuv`, `colorlevels`, `colorcontrast`, `colorize`, `monochrome`, `negate`), and/or `lut` a `.cube` 3D LUT. The preview shows exactly what the export gives |
| `transitions` | Transitions drawn from a **shape**: a formula of `x` and `y` (0..1 across and down the frame, plus `aspect`, `pi`, `e`) giving 0..1. The new clip appears where the shape is lowest first. Allowed: `+ - * / % **`, `sin cos tan atan atan2 abs sqrt exp log pow floor ceil min max hypot mod lt gt step clip where mix`. `softness` (0.002–0.5) blurs the edge |
| `text_styles` | Title styles: `text`, `text_color`, `text_size`, `outline`, `shadow`, `text_box`, `text_anim` (`none` `fade` `slide` `pop` `type`), `pip_x`, `pip_y`, `font`, `bold` |
| `text_templates` | Several titles/stickers added at once; each item takes the style keys plus `at`, `dur`, `sticker`, `pip_scale` |
| `stickers` | PNG / JPG / WebP images, or a moving GIF, in the Stickers list |
| `fonts` | TTF / OTF fonts for titles (used by the export too) |
| `export_presets` | One-click export settings; `resolution` is `WxH` or one of the export window's sizes |
| `animations` | Animations for *Animate → My animations*. Per setting (`x`, `y`, `scale`, `opacity`, `angle`) a list of `[time, value, "mul" or "add", ease]`: `mul` multiplies the clip's own value (size, opacity), `add` adds to it (position, degrees). `ease` is any curve name (`smooth`, `back_out`, `bounce_out`, …) or `bez:x1,y1,x2,y2`. *Save this clip's animation…* in the Animate window writes the same format |

Safety: packs can't run code. Only `.json .cube .png .jpg .jpeg .webp .ttf .otf .txt .md` files are kept,
paths can't leave the pack folder, packs are limited to 200 MB / 2000 files, looks are checked against the list
above (no file access, no time-based expressions) and tried in FFmpeg before a pack is installed. If a name is
already taken, the pack's item gets the pack's name after it, e.g. "Bleach (My pack)".

## Files
- `clipforge.py` (main window) with `ui_base.py`, `timeline.py`, `preview.py`, `panels.py`, `dialogs.py`: the application
- `engine.py`: project model, media probing and the FFmpeg render pipeline (no GUI code)
- `packs.py`: content packs — finding, checking, installing and registering them

FFmpeg lookup order: `ffmpeg.exe` next to the app → `PATH` → the `imageio-ffmpeg` package.

## Download (no Python needed)
Grab **ClipForge-win64.zip** from the [latest release](../../releases/latest), extract it,
and run `ClipForge\ClipForge.exe`. Every push to `main` builds a new release automatically.

## Code signing
Unsigned programs make Windows SmartScreen show *"Windows protected your PC"* the first time they run. The build can
sign `ClipForge.exe` and the installer automatically:

1. Buy a code-signing certificate (an OV or EV certificate from e.g. Sectigo, DigiCert, Certum, SSL.com) and export
   it as a `.pfx` file with a password. (Cloud-only certificates on a hardware token can't be exported this way.)
2. In GitHub: *Settings → Secrets and variables → Actions → New repository secret*, add
   - `WINDOWS_CERT_PFX`: the `.pfx` file as base64 (PowerShell:
     `[Convert]::ToBase64String([IO.File]::ReadAllBytes("cert.pfx")) | Set-Clipboard`)
   - `WINDOWS_CERT_PASSWORD`: its password
3. Push. Every build after that is signed and time-stamped (`.github/sign.ps1`); with no secrets the signing steps are
   skipped and the build stays unsigned.

SmartScreen trusts an EV certificate straight away; an OV certificate builds up reputation over the first downloads.

## Code layout
| File | What's in it |
|---|---|
| `clipforge.py` | The main window (menus, playback, editing actions, smooth playback) and `main()` |
| `ui_base.py` | Shared UI pieces: icons, fonts, theme, thumbnail / filmstrip / waveform caches, media and transition panels, logging |
| `timeline.py` | The timeline widget |
| `preview.py` | The preview (one media player per layer, live looks, cut-outs, transitions) |
| `panels.py` | The clip settings panel |
| `dialogs.py` | Colour scopes, captions, edit by text, silences, export, crop, text to speech, recording, welcome, sound effects, export queue, photo slideshow |
| `engine.py` | Project model and everything FFmpeg: probing, export filter graph, stills, colour LUTs, proxies, HDR, rendered-preview pieces |
| `graph.py` | The animation curves window (graph editor, Bézier ease editor) and the Animate dialog |
| `anim.py` | Animation presets, saved animations, copy / paste animation (no GUI code) |
| `sfx.py` | Sound effects: the bundled library (`assets/sfx`), effects synthesised on first use, and *My sounds* (no GUI code) |
| `speech.py` | Auto captions (offline Whisper), filler words, silence detection, edit by text |
| `updater.py` | Update check against GitHub releases and installer download |
| `home.py` | The start screen (new project, quick starts, recent projects with pictures) |
| `layouts.py` | Project templates (layouts that fit their titles to your video) and the New from template window |
| `prefs.py` | The Preferences and Project settings windows, and the defaults they keep |
| `selftest.py` | End-to-end test (`ClipForge.exe --selftest`), run on Windows by CI for every build |
| `clicktest.py` | Click test (`ClipForge.exe --clicktest`): opens every menu and right-click menu, clicks every button and moves every control, failing on any crash — run by CI for every build |
| `installer.iss` | Inno Setup script for the installer |
| `assets/` | ClipForge's own icon set and logo (`assets/icons/forge`, `assets/clipforge.svg`), with [Lucide](https://lucide.dev) icons (ISC licence) as the fallback, and the [IBM Plex](https://github.com/IBM/plex) Sans, Sans Condensed and Mono fonts (SIL OFL); the build adds the [MODNet](https://github.com/ZHKKKe/MODNet) portrait-matting model (Apache 2.0) |
| `pccheck.py` | Help → Check my PC (playback and export speed test) and Help → Make a problem report |
| `cutout.py` | Background removal (MODNet via onnxruntime), mask tracking, finding the person for auto reframe |

## Licence
ClipForge is free to download and use — for personal or commercial videos, and the videos you make are yours.
The source code is **all rights reserved**: it's public so it can be read, but it may not be copied, reused or
sold without permission. The icons, fonts, FFmpeg and other parts made by other people keep their own licences.
See [LICENSE](LICENSE).
