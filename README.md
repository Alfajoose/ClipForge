# ClipForge — a simple video editor for Windows

A lightweight desktop video editor built with Python, Qt (PySide6) and FFmpeg.

## Features
- **Import** videos, photos and audio (button, Ctrl+I, or drag & drop from Explorer)
- **Timeline** with thumbnails: drag clips to reorder, drag clip edges to trim, click the ruler to scrub, Ctrl+wheel to zoom
- **Edit**: split at playhead, trim to playhead, duplicate, delete, unlimited undo/redo
- **Per-clip settings**: in/out points, speed (0.1×–16×, audio pitch-preserved), volume, mute,
  fade in/out, brightness/contrast/saturation, black & white, rotate, mirror
- **Transitions** between clips: crossfade, dissolve, fade to black/white, wipes, slides,
  circle open/close, zoom, pixelize, radial. Drag one from the *Transitions* tab onto a join,
  click a ⇄ marker on the timeline, or press **T** for a crossfade at the playhead
- **Scrubbing**: seek bar under the preview, drag the red playhead or the ruler
- **Titles/captions** with size, color, position and background box (live in the preview)
- **Background music** track with volume control and automatic fade-out
- **Canvas presets**: 1080p, 720p, 4K, vertical 9:16 (TikTok/Reels/Shorts), square, 4:5
- **Export** to MP4, MOV, MKV (H.264), WebM (VP9), GIF, or MP3 audio, with a progress bar and cancel
- Save a still frame as PNG/JPG; save and open projects (`.cfproj`)

## Run it on Windows
1. Install **Python 3.10+** from https://www.python.org/downloads/ (tick **"Add python.exe to PATH"**).
2. Double-click **`run.bat`**. The first launch installs dependencies (PySide6, plus an FFmpeg build via `imageio-ffmpeg`).

## Build a standalone .exe
Double-click **`build.bat`**. It creates:
- `dist\ClipForge\ClipForge.exe` (with `ffmpeg.exe` bundled next to it)
- `ClipForge-win64.zip`, which you can copy to any Windows 10/11 PC. Python isn't needed there.

## Keyboard shortcuts
| Key | Action | Key | Action |
|---|---|---|---|
| Space | Play / pause | S | Split at playhead | 
| ← / → | Frame step | Q / W | Trim start / end to playhead |
| J / L | −5 s / +5 s | Delete | Delete clip |
| Home / End | Start / end | Ctrl+D | Duplicate |
| Ctrl+Z / Ctrl+Y | Undo / redo | Ctrl+← / → | Move clip |
| Ctrl+E | Export | Ctrl+S | Save project |
| T | Crossfade at playhead | F1 | All shortcuts |

## Files
- `clipforge.py`: the application (UI, timeline, preview, playback)
- `engine.py`: project model, media probing and the FFmpeg render pipeline (no GUI code)

FFmpeg lookup order: `ffmpeg.exe` next to the app → `PATH` → the `imageio-ffmpeg` package.

## Download (no Python needed)
Grab **ClipForge-win64.zip** from the [latest release](../../releases/latest), extract it,
and run `ClipForge\ClipForge.exe`. Every push to `main` builds a new release automatically.
