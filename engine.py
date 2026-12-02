"""
Core engine for ClipForge: project model, media probing and FFmpeg rendering.
This module has no GUI dependencies so it can be tested on its own.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field, asdict

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"}
AUDIO_EXT = {".mp3", ".wav", ".aac", ".m4a", ".flac", ".ogg", ".wma", ".opus"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".wmv", ".webm", ".m4v", ".flv",
             ".mpg", ".mpeg", ".3gp", ".ts", ".mts", ".m2ts"}
DEFAULT_IMAGE_SECONDS = 5.0

# Hide the console window that would otherwise flash up for each ffmpeg call on Windows.
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


# --------------------------------------------------------------------------- ffmpeg
def find_ffmpeg() -> str:
    """Locate ffmpeg: next to the app, on PATH, or bundled with imageio-ffmpeg."""
    base = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
    exe = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    for cand in (os.path.join(base, exe), os.path.join(base, "ffmpeg", "bin", exe)):
        if os.path.isfile(cand):
            return cand
    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    raise FileNotFoundError(
        "FFmpeg was not found. Put ffmpeg.exe next to ClipForge.exe, add it to PATH, "
        "or run: pip install imageio-ffmpeg")


def run_quiet(args, **kw):
    # stdin=DEVNULL: a windowed .exe has no console handles, which can break child processes.
    return subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL,
                          creationflags=_NO_WINDOW, **kw)


def find_font() -> str | None:
    candidates = [
        r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


# --------------------------------------------------------------------------- model
# Transition name shown in the UI -> ffmpeg xfade transition name
TRANSITIONS = {
    "None (cut)": "none",
    "Crossfade": "fade",
    "Dissolve": "dissolve",
    "Fade to black": "fadeblack",
    "Fade to white": "fadewhite",
    "Wipe left": "wipeleft",
    "Wipe right": "wiperight",
    "Wipe up": "wipeup",
    "Wipe down": "wipedown",
    "Slide left": "slideleft",
    "Slide right": "slideright",
    "Slide up": "slideup",
    "Slide down": "slidedown",
    "Circle open": "circleopen",
    "Circle close": "circleclose",
    "Zoom in": "zoomin",
    "Pixelize": "pixelize",
    "Radial": "radial",
}
TRANSITION_LABEL = {v: k for k, v in TRANSITIONS.items()}


@dataclass
class MediaInfo:
    path: str
    kind: str            # "video" | "image" | "audio"
    duration: float
    width: int = 0
    height: int = 0
    fps: float = 30.0
    has_audio: bool = False
    has_video: bool = False


def kind_for(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in AUDIO_EXT:
        return "audio"
    return "video"


def probe(path: str) -> MediaInfo:
    """Read basic stream info by parsing `ffmpeg -i` output (works without ffprobe)."""
    ff = find_ffmpeg()
    out = run_quiet([ff, "-hide_banner", "-i", path]).stderr.decode("utf-8", "replace")
    kind = kind_for(path)
    dur = 0.0
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", out)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    info = MediaInfo(path=path, kind=kind, duration=dur)
    for line in out.splitlines():
        if "Stream #" not in line:
            continue
        if "Video:" in line and "attached pic" not in line:
            info.has_video = True
            mm = re.search(r",\s*(\d{2,5})x(\d{2,5})", line)
            if mm and not info.width:
                info.width, info.height = int(mm.group(1)), int(mm.group(2))
            mf = re.search(r"(\d+(?:\.\d+)?)\s*fps", line)
            if mf:
                info.fps = float(mf.group(1))
        elif "Audio:" in line:
            info.has_audio = True
    if "Invalid data found" in out or (not info.has_video and not info.has_audio):
        raise ValueError(f"Unsupported or unreadable file:\n{path}")
    if kind == "image":
        info.duration = DEFAULT_IMAGE_SECONDS
        info.has_audio = False
    elif kind == "video" and not info.has_video:
        info.kind = "audio"
    return info


def make_thumbnail(path: str, out_png: str, at: float = 0.5, width: int = 240) -> bool:
    ff = find_ffmpeg()
    args = [ff, "-hide_banner", "-loglevel", "error", "-y"]
    if kind_for(path) != "image":
        args += ["-ss", f"{at:.3f}"]
    args += ["-i", path, "-frames:v", "1", "-vf", f"scale={width}:-2", out_png]
    r = run_quiet(args)
    if (r.returncode != 0 or not os.path.exists(out_png)) and at > 0:
        return make_thumbnail(path, out_png, 0, width)
    return os.path.exists(out_png)


def make_filmstrip(path: str, duration: float, out_dir: str, count: int, height: int = 90) -> list:
    """Extract `count` frames spread evenly across the video. Returns [(source_seconds, png_path), ...]."""
    ff = find_ffmpeg()
    os.makedirs(out_dir, exist_ok=True)
    frames = []
    for i in range(count):
        t = (i + 0.5) * duration / count
        out = os.path.join(out_dir, f"f{i:03d}.jpg")
        if not os.path.exists(out):
            # -ss before -i seeks fast (keyframe-based), which is plenty for a timeline strip
            run_quiet([ff, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", path,
                       "-frames:v", "1", "-vf", f"scale=-2:{height}", "-q:v", "4", out])
        if os.path.exists(out):
            frames.append((t, out))
    return frames


@dataclass
class Clip:
    path: str
    kind: str = "video"
    src_duration: float = 0.0
    has_audio: bool = True
    in_point: float = 0.0
    out_point: float = 0.0
    speed: float = 1.0
    volume: float = 1.0
    muted: bool = False
    fade_in: float = 0.0
    fade_out: float = 0.0
    brightness: float = 0.0     # -1 .. 1
    contrast: float = 1.0       # 0 .. 3
    saturation: float = 1.0     # 0 .. 3
    rotation: int = 0           # 0, 90, 180, 270
    flip_h: bool = False
    grayscale: bool = False
    text: str = ""
    text_size: int = 64
    text_color: str = "#ffffff"
    text_pos: str = "bottom"    # top | center | bottom
    text_box: bool = True
    transition: str = "none"          # transition INTO THE NEXT clip (ffmpeg xfade name)
    transition_duration: float = 1.0

    @classmethod
    def from_media(cls, info: MediaInfo) -> "Clip":
        return cls(path=info.path, kind=info.kind, src_duration=info.duration,
                   has_audio=info.has_audio, in_point=0.0, out_point=info.duration)

    @property
    def duration(self) -> float:
        sp = 1.0 if self.kind == "image" else max(self.speed, 0.01)
        return max(0.0, (self.out_point - self.in_point) / sp)

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    def copy(self) -> "Clip":
        return Clip(**asdict(self))


@dataclass
class Project:
    clips: list = field(default_factory=list)
    music_path: str = ""
    music_volume: float = 0.5
    music_fade_out: float = 2.0
    width: int = 1920
    height: int = 1080
    fps: int = 30

    def transition_length(self, i: int) -> float:
        """Effective overlap between clip i and clip i+1 (0 for a cut)."""
        if i < 0 or i >= len(self.clips) - 1:
            return 0.0
        a, b = self.clips[i], self.clips[i + 1]
        if a.transition in ("", "none") or a.transition_duration <= 0:
            return 0.0
        # never let a transition eat more than half of either clip
        return max(0.0, min(a.transition_duration, a.duration / 2, b.duration / 2))

    def starts(self) -> list:
        out, t = [], 0.0
        for i, c in enumerate(self.clips):
            out.append(t)
            t += c.duration - self.transition_length(i)
        return out

    @property
    def duration(self) -> float:
        if not self.clips:
            return 0.0
        return self.starts()[-1] + self.clips[-1].duration

    def clip_at(self, t: float):
        """Return (index, clip_start_time) of the main clip at timeline time t
        (during a transition that is the incoming clip)."""
        st = self.starts()
        if not st:
            return -1, 0.0
        idx = 0
        for i, s0 in enumerate(st):
            if t >= s0 - 1e-9:
                idx = i
        return idx, st[idx]

    def active_at(self, t: float) -> list:
        """Clips visible at time t, oldest first: [(index, start)] — two during a transition."""
        idx, s0 = self.clip_at(t)
        if idx < 0:
            return []
        out = [(idx, s0)]
        if idx > 0:
            ps = self.starts()[idx - 1]
            if t < ps + self.clips[idx - 1].duration - 1e-6:
                out.insert(0, (idx - 1, ps))
        return out

    def start_of(self, index: int) -> float:
        st = self.starts()
        return st[index] if index < len(st) else self.duration

    def to_dict(self) -> dict:
        d = asdict(self)
        d["clips"] = [asdict(c) for c in self.clips]
        d["format"] = "clipforge-project"
        d["version"] = 1
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        known = set(Clip.__dataclass_fields__)
        clips = [Clip(**{k: v for k, v in c.items() if k in known}) for c in d.get("clips", [])]
        p = cls(clips=clips)
        for k in ("music_path", "music_volume", "music_fade_out", "width", "height", "fps"):
            if k in d:
                setattr(p, k, d[k])
        return p

    def save(self, path: str):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)

    @classmethod
    def load(cls, path: str) -> "Project":
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))


# --------------------------------------------------------------------------- export
FORMATS = {
    "MP4 (H.264)":  {"ext": ".mp4",  "v": ["-c:v", "libx264"], "a": ["-c:a", "aac", "-b:a", "192k"],
                     "extra": ["-movflags", "+faststart"]},
    "MOV (H.264)":  {"ext": ".mov",  "v": ["-c:v", "libx264"], "a": ["-c:a", "aac", "-b:a", "192k"], "extra": []},
    "MKV (H.264)":  {"ext": ".mkv",  "v": ["-c:v", "libx264"], "a": ["-c:a", "aac", "-b:a", "192k"], "extra": []},
    "WebM (VP9)":   {"ext": ".webm", "v": ["-c:v", "libvpx-vp9", "-b:v", "0", "-row-mt", "1"],
                     "a": ["-c:a", "libopus", "-b:a", "160k"], "extra": []},
    "GIF":          {"ext": ".gif",  "v": [], "a": None, "extra": []},
    "MP3 (audio)":  {"ext": ".mp3",  "v": None, "a": ["-c:a", "libmp3lame", "-b:a", "256k"], "extra": []},
}
QUALITY = {"High": 18, "Balanced": 23, "Small file": 28}
SPEED_PRESETS = {"High": "slow", "Balanced": "medium", "Small file": "medium"}


def _atempo_chain(speed: float) -> list[str]:
    parts, s = [], speed
    while s > 2.0:
        parts.append("atempo=2.0"); s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5"); s /= 0.5
    parts.append(f"atempo={s:.5f}")
    return parts


def _hex_to_ff(color: str) -> str:
    c = color.lstrip("#")
    return "0x" + c if re.fullmatch(r"[0-9a-fA-F]{6}", c) else "white"


def build_export_command(project: Project, output: str, fmt: str = "MP4 (H.264)",
                         quality: str = "Balanced", workdir: str | None = None) -> tuple[list[str], str]:
    """Build the ffmpeg argument list. Returns (args, workdir).

    Font and caption text files are copied into `workdir` and ffmpeg runs there,
    so the filter graph never contains Windows drive-letter paths that need escaping.
    """
    if not project.clips:
        raise ValueError("The timeline is empty.")
    workdir = workdir or tempfile.mkdtemp(prefix="clipforge_")
    ff = find_ffmpeg()
    W, H, FPS = int(project.width), int(project.height), int(project.fps)
    W -= W % 2; H -= H % 2
    spec = FORMATS[fmt]
    audio_only = spec["v"] is None
    is_gif = fmt == "GIF"

    font_name = None
    if any(c.text.strip() for c in project.clips):
        f = find_font()
        if f:
            font_name = "font" + os.path.splitext(f)[1]
            shutil.copyfile(f, os.path.join(workdir, font_name))

    args = [ff, "-hide_banner", "-nostdin", "-y"]
    filters, vlabels, alabels = [], [], []

    for i, c in enumerate(project.clips):
        dur = c.duration
        if c.kind == "image":
            args += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.4f}", "-i", os.path.abspath(c.path)]
        else:
            args += ["-ss", f"{c.in_point:.4f}", "-t", f"{c.out_point - c.in_point:.4f}",
                     "-i", os.path.abspath(c.path)]
        sp = 1.0 if c.kind == "image" else max(c.speed, 0.01)

        # ---- video chain
        v = [f"[{i}:v]setpts=(PTS-STARTPTS)/{sp:.5f}"]
        if c.rotation == 90:
            v.append("transpose=1")
        elif c.rotation == 180:
            v.append("hflip,vflip")
        elif c.rotation == 270:
            v.append("transpose=2")
        if c.flip_h:
            v.append("hflip")
        v.append(f"scale={W}:{H}:force_original_aspect_ratio=decrease")
        v.append(f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black")
        v.append(f"setsar=1,fps={FPS},format=yuv420p")
        if abs(c.brightness) > 1e-3 or abs(c.contrast - 1) > 1e-3 or abs(c.saturation - 1) > 1e-3:
            v.append(f"eq=brightness={c.brightness:.3f}:contrast={c.contrast:.3f}:saturation={c.saturation:.3f}")
        if c.grayscale:
            v.append("hue=s=0")
        if c.text.strip() and font_name:
            txt = f"caption{i}.txt"
            with open(os.path.join(workdir, txt), "w", encoding="utf-8") as fh:
                fh.write(c.text)
            y = {"top": "h*0.07", "center": "(h-text_h)/2"}.get(c.text_pos, "h-text_h-h*0.07")
            dt = (f"drawtext=fontfile={font_name}:textfile={txt}:expansion=none:fontsize={int(c.text_size)}"
                  f":fontcolor={_hex_to_ff(c.text_color)}:x=(w-text_w)/2:y={y}"
                  f":borderw=2:bordercolor=black@0.6")
            if c.text_box:
                dt += ":box=1:boxcolor=black@0.45:boxborderw=14"
            v.append(dt)
        if c.fade_in > 0:
            v.append(f"fade=t=in:st=0:d={min(c.fade_in, dur):.3f}")
        if c.fade_out > 0:
            fo = min(c.fade_out, dur)
            v.append(f"fade=t=out:st={max(0.0, dur - fo):.3f}:d={fo:.3f}")
        v.append(f"trim=duration={dur:.4f},setpts=PTS-STARTPTS")
        filters.append(",".join(v) + f"[v{i}]")
        vlabels.append(f"[v{i}]")

        # ---- audio chain
        if c.kind != "image" and c.has_audio and not c.muted and c.volume > 0:
            a = [f"[{i}:a]asetpts=PTS-STARTPTS"]
            if abs(sp - 1.0) > 1e-3:
                a += _atempo_chain(sp)
            a.append("aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo")
            if abs(c.volume - 1.0) > 1e-3:
                a.append(f"volume={c.volume:.3f}")
            if c.fade_in > 0:
                a.append(f"afade=t=in:st=0:d={min(c.fade_in, dur):.3f}")
            if c.fade_out > 0:
                fo = min(c.fade_out, dur)
                a.append(f"afade=t=out:st={max(0.0, dur - fo):.3f}:d={fo:.3f}")
            a.append(f"apad,atrim=duration={dur:.4f},asetpts=PTS-STARTPTS")
            filters.append(",".join(a) + f"[a{i}]")
        else:
            filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={dur:.4f},"
                           f"aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
        alabels.append(f"[a{i}]")

    # Join clips: runs of plain cuts are concatenated, then groups are blended with xfade/acrossfade.
    n = len(project.clips)
    groups, cur = [], [0]
    for i in range(1, n):
        if project.transition_length(i - 1) > 0:
            groups.append(cur); cur = [i]
        else:
            cur.append(i)
    groups.append(cur)
    glabels = []
    for g_i, g in enumerate(groups):
        inter = "".join(vlabels[i] + alabels[i] for i in g)
        filters.append(f"{inter}concat=n={len(g)}:v=1:a=1[gv{g_i}r][ga{g_i}]")
        filters.append(f"[gv{g_i}r]settb=AVTB,fps={FPS}[gv{g_i}]")
        glen = sum(project.clips[i].duration for i in g)
        glabels.append((f"[gv{g_i}]", f"[ga{g_i}]", glen, g))
    cv, ca, clen, _g = glabels[0]
    for g_i in range(1, len(glabels)):
        gv, ga, glen, g = glabels[g_i]
        prev = g[0] - 1
        d = project.transition_length(prev)
        kind = project.clips[prev].transition
        if kind not in TRANSITION_LABEL:
            kind = "fade"
        off = max(0.0, clen - d)
        filters.append(f"{cv}{gv}xfade=transition={kind}:duration={d:.4f}:offset={off:.4f}[xv{g_i}]")
        filters.append(f"{ca}{ga}acrossfade=d={d:.4f}[xa{g_i}]")
        cv, ca, clen = f"[xv{g_i}]", f"[xa{g_i}]", clen + glen - d
    filters.append(f"{cv}null[vcat]")
    filters.append(f"{ca}anull[acat]")
    total = project.duration
    final_a = "[acat]"

    if project.music_path and os.path.isfile(project.music_path):
        mi = n
        args += ["-stream_loop", "-1", "-i", os.path.abspath(project.music_path)]
        m = [f"[{mi}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
             f"volume={project.music_volume:.3f}", f"atrim=duration={total:.4f}"]
        if project.music_fade_out > 0:
            fo = min(project.music_fade_out, total)
            m.append(f"afade=t=out:st={max(0.0, total - fo):.3f}:d={fo:.3f}")
        filters.append(",".join(m) + "[music]")
        filters.append("[acat][music]amix=inputs=2:duration=first:normalize=0[amix]")
        final_a = "[amix]"

    final_v = "[vcat]"
    if is_gif:
        gw = min(W, 640)
        filters.append(f"[vcat]fps=15,scale={gw}:-2:flags=lanczos,split[g1][g2];"
                       f"[g1]palettegen=stats_mode=diff[pal];[g2][pal]paletteuse=dither=sierra2_4a[gif]")
        final_v = "[gif]"

    # Streams the chosen format doesn't use must still be terminated in the graph.
    if audio_only:
        filters.append(f"{final_v}nullsink")
    if spec["a"] is None:
        filters.append(f"{final_a}anullsink")
    args += ["-filter_complex", ";".join(filters)]
    if not audio_only:
        args += ["-map", final_v]
    if spec["a"] is not None:
        args += ["-map", final_a]

    crf = QUALITY.get(quality, 23)
    if not audio_only and not is_gif:
        args += spec["v"]
        if "libx264" in spec["v"]:
            args += ["-preset", SPEED_PRESETS.get(quality, "medium"), "-crf", str(crf), "-pix_fmt", "yuv420p"]
        else:
            args += ["-crf", str(crf + 8), "-pix_fmt", "yuv420p"]
        args += ["-r", str(FPS)]
    if spec["a"] is not None:
        args += spec["a"] + ["-ar", "48000"]
    args += spec["extra"]
    args += ["-t", f"{total:.4f}", "-progress", "pipe:1", "-nostats", os.path.abspath(output)]
    return args, workdir


def export_frame(clip: Clip, source_time: float, output: str, project: Project | None = None) -> bool:
    ff = find_ffmpeg()
    args = [ff, "-hide_banner", "-loglevel", "error", "-y"]
    if clip.kind != "image":
        args += ["-ss", f"{source_time:.4f}"]
    args += ["-i", clip.path, "-frames:v", "1", output]
    return run_quiet(args).returncode == 0


def parse_progress_seconds(line: str):
    """Parse a line of `-progress` output; return seconds or None."""
    if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
        try:
            return int(line.split("=", 1)[1]) / 1_000_000
        except ValueError:
            return None
    return None
