"""
Core engine for ClipForge: project model, media probing and FFmpeg rendering.
This module has no GUI dependencies so it can be tested on its own.
"""
from __future__ import annotations

import json
import math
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
HW_DECODE = True          # decode video on the graphics card when exporting with it (Preferences → Performance)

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


# Fonts offered for text clips: family -> (regular file, bold file) in C:\Windows\Fonts
TEXT_FONTS = {
    "Arial": ("arial.ttf", "arialbd.ttf"),
    "Segoe UI": ("segoeui.ttf", "segoeuib.ttf"),
    "Impact": ("impact.ttf", "impact.ttf"),
    "Georgia": ("georgia.ttf", "georgiab.ttf"),
    "Verdana": ("verdana.ttf", "verdanab.ttf"),
    "Trebuchet MS": ("trebuc.ttf", "trebucbd.ttf"),
    "Times New Roman": ("times.ttf", "timesbd.ttf"),
    "Courier New": ("cour.ttf", "courbd.ttf"),
    "Comic Sans MS": ("comic.ttf", "comicbd.ttf"),
}
TEXT_ANIMS = {"None": "none", "Fade": "fade", "Slide up": "slide", "Pop": "pop", "Typewriter": "type"}

# entrances that move / scale the text in: key -> (dx, dy as a share of the frame, scale change, curve).
# The same numbers drive the preview and the export.
MOTION_PRESETS = {
    "move_left_smooth": (-.18, 0, 0, "smooth"), "move_right_smooth": (.18, 0, 0, "smooth"),
    "move_top_smooth": (0, -.18, 0, "smooth"), "move_bottom_fast": (0, .18, 0, "fast"),
    "move_top_bounce": (0, -.18, 0, "bounce"), "move_bottom_bounce": (0, .18, 0, "bounce"),
    "scale_grow_smooth": (0, 0, -.75, "smooth"), "scale_grow_bounce": (0, 0, -.75, "bounce"),
    "scale_shrink_smooth": (0, 0, .65, "smooth"), "zoom_move_center": (0, 0, -.55, "smooth"),
}
TEXT_ANIMS.update({
    "Slide in from left": "move_left_smooth", "Slide in from right": "move_right_smooth",
    "Slide down from top": "move_top_smooth", "Rise from bottom": "move_bottom_fast",
    "Drop in (bounce)": "move_top_bounce", "Rise in (bounce)": "move_bottom_bounce",
    "Grow": "scale_grow_smooth", "Grow (bounce)": "scale_grow_bounce",
    "Shrink in": "scale_shrink_smooth", "Zoom in": "zoom_move_center",
})


def motion_progress(curve: str, p: float) -> float:
    import math
    if curve == "fast":
        return 1 - (1 - p) ** 3
    if curve == "soft":
        return p * p
    if curve == "bounce":
        return 1 - (1 - p) * math.cos(p * 9.42477796077)
    return p * p * (3 - 2 * p)


def _motion_expr(curve: str, p: str) -> str:
    return {"fast": f"1-pow(1-({p}),3)", "soft": f"pow({p},2)",
            "bounce": f"1-(1-({p}))*cos(({p})*9.42477796077)"}.get(curve, f"pow({p},2)*(3-2*({p}))")


BUNDLED_TEXT_FONTS = {      # shipped with the app (assets/fonts), so titles look the same everywhere
    "IBM Plex Sans": ("IBMPlexSans-Regular.ttf", "IBMPlexSans-Bold.ttf"),
    "IBM Plex Sans Condensed": ("IBMPlexSansCondensed-Medium.ttf", "IBMPlexSansCondensed-SemiBold.ttf"),
    "IBM Plex Mono": ("IBMPlexMono-Regular.ttf", "IBMPlexMono-Medium.ttf"),
}


def discover_windows_fonts():
    """Offer the fonts installed on this PC (TrueType / OpenType) in the text font list."""
    if sys.platform != "win32":
        return
    try:
        import winreg
    except ImportError:
        return
    found = {}
    for hive, directory in ((winreg.HKEY_LOCAL_MACHINE, os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")),
                            (winreg.HKEY_CURRENT_USER, os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"))):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                for i in range(winreg.QueryInfoKey(key)[1]):
                    label, file, _ = winreg.EnumValue(key, i)
                    if not isinstance(file, str) or not file.lower().endswith((".ttf", ".otf")):
                        continue
                    path = file if os.path.isabs(file) else os.path.join(directory, file)
                    if not os.path.isfile(path):
                        continue
                    family = re.sub(r"\s*\([^)]*\)$", "", label).strip()
                    bold = family.endswith(" Bold")
                    if bold:
                        family = family[:-5]
                    if family.endswith((" Italic", " Oblique")) or " Bold " in family:
                        continue
                    found.setdefault(family, {})[bold] = path
        except OSError:
            pass
    for family, variants in sorted(found.items()):
        if False in variants and family not in TEXT_FONTS:
            TEXT_FONTS[family] = (variants[False], variants.get(True, variants[False]))


TEXT_FONTS.update(BUNDLED_TEXT_FONTS)
discover_windows_fonts()


def find_font_file(family: str = "Arial", bold: bool = True) -> str | None:
    if family in BUNDLED_TEXT_FONTS:
        root = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        p = os.path.join(root, "assets", "fonts", BUNDLED_TEXT_FONTS[family][int(bold)])
        if os.path.isfile(p):
            return p
    files = TEXT_FONTS.get(family)
    if files:
        windir = os.environ.get("WINDIR", r"C:\Windows")
        p = files[1 if bold else 0]
        if not os.path.isabs(p):
            p = os.path.join(windir, "Fonts", p)
        if os.path.isfile(p):
            return p
    if not bold:
        for c in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",):
            if os.path.isfile(c):
                return c
    return find_font()


# Colour looks: name -> ffmpeg filter chain (applied with a strength mix)
FILTERS = {
    "None": "",
    "Warm": "colorbalance=rs=0.08:gs=0.02:bs=-0.08:rm=0.06:bm=-0.06,eq=saturation=1.1",
    "Cool": "colorbalance=rs=-0.06:bs=0.08:rm=-0.04:bm=0.06",
    "Cinematic": "curves=preset=medium_contrast,colorbalance=rs=-0.06:bs=0.08:rh=0.08:bh=-0.06,eq=saturation=0.9",
    "Teal & orange": "colorbalance=rs=-0.12:gs=0.02:bs=0.12:rh=0.12:gh=0.02:bh=-0.12,eq=saturation=1.15",
    "Vintage": "curves=preset=vintage,eq=saturation=0.85",
    "Vivid": "eq=saturation=1.45:contrast=1.08",
    "Faded": "curves=all='0/0.12 1/0.92',eq=saturation=0.8",
    "B&W film": "hue=s=0,curves=preset=strong_contrast",
    "Noir": "hue=s=0,eq=contrast=1.45:brightness=-0.05",
    "Sepia": "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131",
    "Muted editorial": "eq=saturation=0.65:contrast=1.08",
    "Cold steel": "colorbalance=rs=-0.08:bs=0.12,eq=saturation=0.7",
    "Golden hour": "colorbalance=rs=0.12:gs=0.04:bs=-0.12,eq=saturation=1.15",
    "High contrast": "eq=contrast=1.3:saturation=1.05",
    "Pastel": "eq=contrast=0.85:saturation=0.75:brightness=0.04",
    "Dreamy": "eq=brightness=0.04:saturation=1.2,curves=all='0/0.06 1/1'",
}
PACK_LOOK_LUTS: dict = {}      # look name -> .cube file of a content pack look (see packs.py)
DUCK_LEVELS = {"Light": 0.55, "Medium": 0.3, "Strong": 0.12}
KF_PROPS = ("scale", "x", "y", "opacity", "volume", "mask_x", "mask_y", "rx", "ry", "angle")


EASES = {"linear": "Linear", "smooth": "Ease in && out", "in": "Ease in (speed up)", "out": "Ease out (slow down)",
         "cubic_in": "Strong ease in", "cubic_out": "Strong ease out", "smoother": "Extra smooth in && out",
         "back_in": "Wind up (back in)", "back_out": "Overshoot (back out)", "back_inout": "Wind up && overshoot",
         "elastic_out": "Elastic (springy)", "bounce_out": "Bounce", "hold": "Hold (jump at the next keyframe)"}
# a custom curve is stored as "bez:x1,y1,x2,y2" (a CSS-style cubic Bézier from (0,0) to (1,1); y may go past 0..1)
BEZ_ITER = 8
_C1, _C3, _C2 = 1.70158, 2.70158, 1.70158 * 1.525


def parse_bez(kind):
    """(x1, y1, x2, y2) of a custom curve, or None."""
    if not isinstance(kind, str) or not kind.startswith("bez:"):
        return None
    try:
        x1, y1, x2, y2 = (float(v) for v in kind[4:].split(","))
    except ValueError:
        return None
    return (min(1.0, max(0.0, x1)), max(-2.0, min(3.0, y1)), min(1.0, max(0.0, x2)), max(-2.0, min(3.0, y2)))


def make_bez(x1, y1, x2, y2) -> str:
    b = (min(1.0, max(0.0, x1)), max(-2.0, min(3.0, y1)), min(1.0, max(0.0, x2)), max(-2.0, min(3.0, y2)))
    return "bez:" + ",".join(f"{v:.3f}".rstrip("0").rstrip(".") if v not in (0, 1) else str(int(v)) for v in b)


# the Bézier handles that match each preset (what the curve editor starts from)
EASE_BEZ = {"linear": (0.0, 0.0, 1.0, 1.0), "smooth": (0.42, 0.0, 0.58, 1.0), "in": (0.55, 0.085, 0.68, 0.53),
            "out": (0.25, 0.46, 0.45, 0.94), "cubic_in": (0.55, 0.055, 0.675, 0.19),
            "cubic_out": (0.215, 0.61, 0.355, 1.0), "smoother": (0.645, 0.045, 0.355, 1.0),
            "back_in": (0.6, -0.28, 0.735, 0.045), "back_out": (0.175, 0.885, 0.32, 1.275),
            "back_inout": (0.68, -0.55, 0.265, 1.55)}


def _bez(u: float, b) -> float:
    """y at x = u on the cubic Bézier (Newton steps, exactly like the ffmpeg expression)."""
    x1, y1, x2, y2 = b
    s = u
    for _ in range(BEZ_ITER):
        x = 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s * s * x2 + s ** 3
        dx = 3 * (1 - s) ** 2 * x1 + 6 * (1 - s) * s * (x2 - x1) + 3 * s * s * (1 - x2)
        s = min(1.0, max(0.0, s - (x - u) / max(dx, 1e-3)))
    return 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3


def _bounce(u: float) -> float:
    n, d = 7.5625, 2.75
    if u < 1 / d:
        return n * u * u
    if u < 2 / d:
        u -= 1.5 / d
        return n * u * u + 0.75
    if u < 2.5 / d:
        u -= 2.25 / d
        return n * u * u + 0.9375
    u -= 2.625 / d
    return n * u * u + 0.984375


def _ease(u: float, kind: str) -> float:
    u = min(1.0, max(0.0, u))
    b = parse_bez(kind)
    if b is not None:
        return _bez(u, b)
    if kind == "cubic_in":
        return u ** 3
    if kind == "cubic_out":
        return 1 - (1 - u) ** 3
    if kind == "smoother":
        return u ** 3 * (10 - 15 * u + 6 * u * u)
    if kind == "smooth":
        return u * u * (3 - 2 * u)
    if kind == "in":
        return u * u
    if kind == "out":
        return u * (2 - u)
    if kind == "back_in":
        return _C3 * u ** 3 - _C1 * u * u
    if kind == "back_out":
        return 1 + _C3 * (u - 1) ** 3 + _C1 * (u - 1) ** 2
    if kind == "back_inout":
        if u < 0.5:
            return ((2 * u) ** 2 * ((_C2 + 1) * 2 * u - _C2)) / 2
        return ((2 * u - 2) ** 2 * ((_C2 + 1) * (u * 2 - 2) + _C2) + 2) / 2
    if kind == "elastic_out":
        if u >= 1:
            return 1.0
        return 2 ** (-10 * u) * math.sin((u * 10 - 0.75) * (2 * math.pi / 3)) + 1
    if kind == "bounce_out":
        return _bounce(u)
    if kind == "hold":
        return 1.0 if u >= 1 else 0.0
    return u


def _ease_expr(U: str, kind: str) -> str:
    b = parse_bez(kind)
    if b is not None:
        x1, y1, x2, y2 = b
        # Newton steps on x(s) = u; each step is evaluated after the one inside it (if() runs its condition first)
        step = "ld(9)"
        X = (f"(3*pow(1-ld(9),2)*ld(9)*{x1:.5f}+3*(1-ld(9))*ld(9)*ld(9)*{x2:.5f}+pow(ld(9),3))")
        DX = (f"max(3*pow(1-ld(9),2)*{x1:.5f}+6*(1-ld(9))*ld(9)*({x2 - x1:.5f})+3*ld(9)*ld(9)*({1 - x2:.5f}),0.001)")
        cur = f"clip({U},0,1)"
        for _ in range(BEZ_ITER):
            cur = f"if(isnan(st(9,{cur})),0,clip(ld(9)-({X}-clip({U},0,1))/{DX},0,1))"
        Y = f"(3*pow(1-ld(9),2)*ld(9)*({y1:.5f})+3*(1-ld(9))*ld(9)*ld(9)*({y2:.5f})+pow(ld(9),3))"
        return f"if(isnan(st(9,{cur})),0,{Y})"
    if kind == "cubic_in":
        return f"pow(({U}),3)"
    if kind == "cubic_out":
        return f"1-pow(1-({U}),3)"
    if kind == "smoother":
        return f"pow(({U}),3)*(10-15*({U})+6*pow(({U}),2))"
    if kind == "smooth":
        return f"({U})*({U})*(3-2*({U}))"
    if kind == "in":
        return f"({U})*({U})"
    if kind == "out":
        return f"({U})*(2-({U}))"
    if kind == "back_in":
        return f"({_C3}*pow(({U}),3)-{_C1}*pow(({U}),2))"
    if kind == "back_out":
        return f"(1+{_C3}*pow(({U})-1,3)+{_C1}*pow(({U})-1,2))"
    if kind == "back_inout":
        return (f"if(lt(({U}),0.5),(pow(2*({U}),2)*(({_C2 + 1:.6f})*2*({U})-{_C2:.6f}))/2,"
                f"(pow(2*({U})-2,2)*(({_C2 + 1:.6f})*(2*({U})-2)+{_C2:.6f})+2)/2)")
    if kind == "elastic_out":
        return f"if(gte(({U}),1),1,pow(2,-10*({U}))*sin((({U})*10-0.75)*{2 * math.pi / 3:.8f})+1)"
    if kind == "bounce_out":
        n, d = 7.5625, 2.75
        u = f"({U})"
        return (f"if(lt({u},{1 / d:.8f}),{n}*{u}*{u},if(lt({u},{2 / d:.8f}),{n}*pow({u}-{1.5 / d:.8f},2)+0.75,"
                f"if(lt({u},{2.5 / d:.8f}),{n}*pow({u}-{2.25 / d:.8f},2)+0.9375,{n}*pow({u}-{2.625 / d:.8f},2)+0.984375)))")
    if kind == "hold":
        return f"gte(({U}),1)"
    return U


def ease_label(kind) -> str:
    if parse_bez(kind) is not None:
        return "Custom curve"
    return EASES.get(kind, "Linear").replace("&&", "&")


def key_ease(k) -> str:
    """How the curve leaves keyframe k ([time, value] or [time, value, ease])."""
    if len(k) > 2 and (k[2] in EASES or parse_bez(k[2]) is not None):
        return k[2]
    return "linear"


def kf_value(c, prop: str, t: float, default: float) -> float:
    """Value of a keyframed property at time t (seconds into the clip)."""
    keys = c.keyframes.get(prop) if c.keyframes else None
    if not keys:
        return default
    keys = sorted(keys, key=lambda k: k[0])
    if t <= keys[0][0]:
        return keys[0][1]
    for k0, k1 in zip(keys, keys[1:]):
        t0, v0, t1, v1 = k0[0], k0[1], k1[0], k1[1]
        if t <= t1:
            u = (t - t0) / max(1e-6, t1 - t0)
            return v0 + (v1 - v0) * _ease(u, key_ease(k0))
    return keys[-1][1]


def kf_expr(c, prop: str, default: float, var: str = "t") -> str:
    """The same curve as an ffmpeg expression in `var`."""
    keys = sorted(c.keyframes.get(prop) or [], key=lambda k: k[0]) if c.keyframes else []
    if not keys:
        return f"{default:.5f}"
    expr = f"{keys[-1][1]:.5f}"
    for k0, k1 in reversed(list(zip(keys, keys[1:]))):
        t0, v0, t1, v1 = k0[0], k0[1], k1[0], k1[1]
        U = f"(({var})-{t0:.4f})/{max(1e-6, t1 - t0):.4f}"
        seg = f"{v0:.5f}+({v1 - v0:.5f})*{_ease_expr(U, key_ease(k0))}"
        expr = f"if(lt({var},{t1:.4f}),{seg},{expr})"
    return f"if(lt({var},{keys[0][0]:.4f}),{keys[0][1]:.5f},{expr})"


# overlay blend modes: shown name -> (ffmpeg blend mode, base first?) — the base decides for overlay,
# like the preview (Qt) and photo editors
BLEND_MODES = {"normal": ("Normal", None), "screen": ("Screen (lighten: glows, light leaks)", "screen"),
               "add": ("Add (bright, fire, sparks)", "addition"), "lighten": ("Lighten", "lighten"),
               "multiply": ("Multiply (darken: shadows, paper)", "multiply"), "darken": ("Darken", "darken"),
               "overlay": ("Overlay (contrast, textures)", "overlay"), "difference": ("Difference", "difference")}


def has_blend(c) -> bool:
    return getattr(c, "blend", "normal") in BLEND_MODES and getattr(c, "blend", "normal") != "normal"


def has_kf(c, prop: str) -> bool:
    return bool(c.keyframes and c.keyframes.get(prop))


def has_angle(c) -> bool:
    """Is the clip turned by a free angle (fixed or keyframed)?"""
    return abs(getattr(c, "angle", 0.0)) > 1e-3 or has_kf(c, "angle")


def _even(v: float) -> int:
    return max(2, int(math.ceil(v / 2)) * 2)


def _rotate_filter(c, fill: str, box=None) -> str:
    """ffmpeg rotate for the clip's angle (degrees, clockwise). fill: a colour ('black@0.0' = transparent; never 'none', which leaves the previous frame behind).
    box=None keeps the frame size; 'fit' grows it to hold the whole turned picture (sized for the widest angle
    when animated, so the size never changes mid-clip)."""
    if has_kf(c, "angle"):
        a = f"({kf_expr(c, 'angle', c.angle)})*PI/180"
        size = ":ow='ceil(hypot(iw,ih)/2)*2':oh=ow" if box == "fit" else ""
    else:
        r = math.radians(c.angle)
        a = f"{r:.6f}"
        size = f":ow='ceil(rotw({r:.6f})/2)*2':oh='ceil(roth({r:.6f})/2)*2'" if box == "fit" else ""
    return f"rotate=a='{a}'{size}:c={fill}:bilinear=1"


def shift_keyframes(c, dt: float):
    """Move all keyframes of c by dt seconds (used when the clip's start is trimmed)."""
    if c.keyframes:
        c.keyframes = {p: [[k[0] + dt] + list(k[1:]) for k in keys] for p, keys in c.keyframes.items()}


def fade_gain(c, local: float) -> float:
    """0..1 level of a clip's fade in / fade out at `local` seconds into it (same as the export)."""
    dur = max(0.01, c.duration)
    g = 1.0
    if c.fade_in > 0:
        g = min(g, max(0.0, local / min(c.fade_in, dur)))
    if c.fade_out > 0:
        fo = min(c.fade_out, dur)
        g = min(g, max(0.0, (dur - local) / fo))
    return max(0.0, min(1.0, g))


def has_cutout(c) -> bool:
    """Background removal is on and its matte has been made."""
    return bool(c.bg_remove and c.matte and os.path.isfile(c.matte) and c.kind in ("video", "image")
                and not (c.kind == "image" and is_animated(c.path)))


_ALPHA: dict = {}
_DECODERS: set | None = None


def _decoders() -> set:
    global _DECODERS
    if _DECODERS is None:
        try:
            out = run_quiet([find_ffmpeg(), "-hide_banner", "-decoders"]).stdout.decode("utf-8", "replace")
            _DECODERS = {ln.split()[1] for ln in out.splitlines() if len(ln.split()) > 1 and ln.startswith(" V")}
        except Exception:
            _DECODERS = set()
    return _DECODERS


def video_alpha(path: str) -> str:
    """Does this video have see-through parts? "" (no), "vp9" / "vp8" (WebM with alpha, needs the libvpx
    decoder) or "yes" (ProRes 4444, QuickTime Animation, PNG-in-MOV… the normal decoder keeps it)."""
    if not path or os.path.splitext(path)[1].lower() in IMAGE_EXT | AUDIO_EXT:
        return ""
    try:
        key = (os.path.abspath(path), os.path.getmtime(path))
    except OSError:
        return ""
    if key not in _ALPHA:
        res = ""
        try:
            out = run_quiet([find_ffmpeg(), "-hide_banner", "-i", path]).stderr.decode("utf-8", "replace")
            vline = next((ln for ln in out.splitlines() if "Video:" in ln), "")
            if re.search(r"alpha_mode\s*:\s*1", out):
                res = "vp8" if "vp8" in vline else "vp9"
            elif re.search(r"\b(yuva\w*|rgba\w*|argb|bgra|abgr|gbrap\w*|ya8|ya16\w*)\b", vline) and \
                    not re.search(r"\b(h264|hevc|mjpeg)\b", vline):
                res = "yes"
        except Exception:
            res = ""
        _ALPHA[key] = res
    return _ALPHA[key]


def alpha_decoder(path: str) -> list:
    """Input options that keep a video's transparency (WebM alpha needs the libvpx decoder)."""
    a = video_alpha(path)
    if a in ("vp8", "vp9"):
        dec = "libvpx-vp9" if a == "vp9" else "libvpx"
        if dec in _decoders():
            return ["-c:v", dec]
    return []


COLOR_FIELDS = ("temperature", "tint", "vibrance", "exposure", "highlights", "shadows", "whites", "blacks")


def color_values(c) -> dict:
    """The clip's effective colour settings: its sliders plus Auto colour, with switched-off groups at 0."""
    av = getattr(c, "auto_vals", None) or {}
    k = max(0.0, min(1.0, getattr(c, "auto_color", 0.0) or 0.0))
    v = {f: float(getattr(c, f, 0.0) or 0.0) + (av.get(f, 0.0) * k if k else 0.0) for f in COLOR_FIELDS}
    v["brightness"], v["contrast"], v["saturation"] = c.brightness, c.contrast, c.saturation
    v["grayscale"] = c.grayscale
    if not getattr(c, "color_on", True):
        v.update(temperature=0.0, tint=0.0, vibrance=0.0, saturation=1.0, grayscale=False)
    if not getattr(c, "light_on", True):
        v.update(exposure=0.0, highlights=0.0, shadows=0.0, whites=0.0, blacks=0.0, brightness=0.0, contrast=1.0)
    on = getattr(c, "detail_on", True)
    v["sharpen"] = float(getattr(c, "sharpen", 0.0) or 0.0) if on else 0.0
    v["vignette"] = float(getattr(c, "vignette", 0.0) or 0.0) if on else 0.0
    return v


def _tone_curve(v) -> str:
    """Highlights / shadows / whites / blacks as one master curve ('' when flat)."""
    b, sh, hi, wh = v["blacks"] / 100, v["shadows"] / 100, v["highlights"] / 100, v["whites"] / 100
    if max(abs(b), abs(sh), abs(hi), abs(wh)) < 1e-3:
        return ""
    p0 = (0.0, 0.15 * b) if b >= 0 else (-0.15 * b, 0.0)
    p4 = (1.0 - 0.15 * wh, 1.0) if wh >= 0 else (1.0, 1.0 + 0.15 * wh)
    pts = [p0, (0.25, 0.25 + 0.12 * sh), (0.5, 0.5 + 0.03 * (sh + hi)), (0.75, 0.75 + 0.12 * hi), p4]
    out, last = [], -1.0
    for x, y in pts:
        if x > last + 0.02:
            out.append(f"{x:.3f}/{min(1.0, max(0.0, y)):.3f}")
            last = x
    return f"curves=master='{' '.join(out)}'"


def point_color_filters(v) -> list:
    """Per-pixel colour work (so it can go in a lookup table): exposure, temperature, tint, tone, vibrance."""
    f = []
    if abs(v["exposure"]) > 1e-3:
        f.append(f"exposure=exposure={max(-3.0, min(3.0, v['exposure'])):.3f}")
    t, g = v["temperature"] / 100, v["tint"] / 100
    if abs(t) > 1e-3 or abs(g) > 1e-3:
        r_, g_, b_ = 0.18 * t + 0.06 * g, -0.12 * g, -0.18 * t + 0.06 * g
        f.append(f"colorbalance=rs={r_ * 0.6:.3f}:gs={g_ * 0.6:.3f}:bs={b_ * 0.6:.3f}:"
                 f"rm={r_:.3f}:gm={g_:.3f}:bm={b_:.3f}:rh={r_ * 0.6:.3f}:gh={g_ * 0.6:.3f}:bh={b_ * 0.6:.3f}")
    tc = _tone_curve(v)
    if tc:
        f.append(tc)
    if abs(v["vibrance"]) > 1e-3:
        f.append(f"vibrance=intensity={max(-1.0, min(1.0, v['vibrance'] / 100)):.3f}")
    return f


def vignette_angle(amount: float) -> float:
    """Vignette strength 0..100 -> ffmpeg vignette angle (radians)."""
    return 0.15 + max(0.0, min(100.0, amount)) / 100 * 1.05


def vignette_mask(w: int, h: int, amount: float):
    """The preview's version of the export's vignette: (h, w) brightness factors."""
    import numpy as np
    a = vignette_angle(amount)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = np.sqrt((xx - w / 2) ** 2 + (yy - h / 2) ** 2) / (0.5 * np.hypot(w, h))
    return np.cos(np.minimum(np.pi / 2, d * a)) ** 4


def spatial_color_filters(v) -> list:
    """Colour work that looks at neighbouring pixels (not in the preview's lookup table): sharpen, vignette."""
    f = []
    if v["sharpen"] > 0.5:
        f.append(f"unsharp=5:5:{v['sharpen'] / 100 * 1.6:.3f}:5:5:0")
    if v["vignette"] > 0.5:
        f.append(f"vignette=angle={vignette_angle(v['vignette']):.4f}")
    return f


def auto_color_values(path: str, src_t: float = 0.0, is_image: bool = False) -> dict:
    """Auto colour: look at one frame and work out a correction — exposure towards a middle grey, black and
    white points stretched to the full range, grey-world white balance (temperature / tint) and a little
    vibrance for flat pictures. Values are in slider units; {} if the frame can't be read."""
    import numpy as np
    args = [find_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error"]
    if not is_image:
        args += ["-ss", f"{max(0.0, src_t):.3f}"]
    args += ["-i", path, "-frames:v", "1", "-vf", "scale=192:-2", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    try:
        r = run_quiet(args, timeout=30)
        a = np.frombuffer(r.stdout, np.uint8)
        if r.returncode != 0 or a.size < 192 * 3 * 4:
            return {}
        a = a[: a.size // (192 * 3) * 192 * 3].reshape(-1, 192, 3).astype(np.float32) / 255.0
    except Exception:
        return {}
    y = a[..., 0] * 0.2126 + a[..., 1] * 0.7152 + a[..., 2] * 0.0722
    p1, p99, mean = float(np.percentile(y, 1)), float(np.percentile(y, 99)), float(y.mean())
    out = {}
    if mean > 0.01 and not 0.3 < mean < 0.62:      # only clearly dark or clearly bright pictures
        ev = math.log2((0.3 if mean <= 0.3 else 0.62) / mean) * 0.8
        if abs(ev) > 0.06:
            out["exposure"] = round(max(-0.8, min(1.0, ev)), 2)
    if p1 > 0.04:
        out["blacks"] = round(-min(45.0, (p1 - 0.02) * 250), 1)
    if p99 < 0.92:
        out["whites"] = round(min(45.0, (0.97 - p99) * 250), 1)
    mid = (y > 0.12) & (y < 0.9)                    # grey world on the mid-tones only
    if mid.sum() > 50:
        m = a[mid].mean(axis=0)
        g = max(1e-3, float(m[1]))
        temp = (float(m[2]) - float(m[0])) / g * 160
        tint = (float(m[1]) - (float(m[0]) + float(m[2])) / 2) / g * 220
        if abs(temp) > 2:
            out["temperature"] = round(max(-60.0, min(60.0, temp)), 1)
        if abs(tint) > 2:
            out["tint"] = round(max(-50.0, min(50.0, tint)), 1)
    mx, mn = a.max(axis=2), a.min(axis=2)
    sat = float(((mx - mn) / np.maximum(mx, 1e-3)).mean())
    if sat < 0.3:
        out["vibrance"] = round(min(45.0, (0.3 - sat) * 220), 1)
    return out


def has_color_work(c) -> bool:
    v = color_values(c)
    return (any(abs(v[f]) > 1e-3 for f in COLOR_FIELDS) or v["sharpen"] > 0.5 or v["vignette"] > 0.5
            or abs(v["brightness"]) > 1e-3 or abs(v["contrast"] - 1) > 1e-3 or abs(v["saturation"] - 1) > 1e-3
            or v["grayscale"])


def needs_grade(c) -> bool:
    """Does this clip have colour work the live preview can't show (shown on pause instead)?"""
    return (c.kind in ("video", "image") and
            (has_mask(c) or has_cutout(c) or c.filter not in ("", "None") or bool(c.lut_path) or c.chroma_key or
             has_color_work(c)))


def _color_chain(c, tag: str, workdir: str | None, lut_name: str | None = None, fmt: str = "yuv420p",
                 spatial: bool = True) -> list:
    """Colour (exposure, white balance, tone, eq, vibrance, B&W), then look / LUT, then sharpen and vignette
    (strings joined with ',' by the caller). spatial=False leaves out sharpen and vignette (lookup tables)."""
    v = []
    cv = color_values(c)
    v += point_color_filters(cv)
    if abs(cv["brightness"]) > 1e-3 or abs(cv["contrast"] - 1) > 1e-3 or abs(cv["saturation"] - 1) > 1e-3:
        v.append(f"eq=brightness={cv['brightness']:.3f}:contrast={cv['contrast']:.3f}:saturation={cv['saturation']:.3f}")
    if cv["grayscale"]:
        v.append("hue=s=0")
    look = []
    if c.lut_path and os.path.isfile(c.lut_path):
        name = lut_name
        if name is None and workdir:
            name = f"lut_{tag}.cube"
            shutil.copyfile(c.lut_path, os.path.join(workdir, name))
        if name:
            look.append(f"lut3d=file={name}")
    plut = PACK_LOOK_LUTS.get(c.filter)
    if plut and os.path.isfile(plut) and workdir:
        pname = f"look_{tag}.cube"
        shutil.copyfile(plut, os.path.join(workdir, pname))
        look.append(f"lut3d=file={pname}")
    f = FILTERS.get(c.filter, "")
    if f:
        look.append(f)
    if look:
        s = max(0.0, min(1.0, c.filter_strength))
        if s >= 0.999:
            v.append(",".join(look))
        else:   # mix the graded picture with the original
            v.append(f"split[lo{tag}][lg{tag}];[lg{tag}]{','.join(look)},format={fmt}[lgo{tag}];"
                     f"[lo{tag}]format={fmt}[loo{tag}];"
                     f"[lgo{tag}][loo{tag}]blend=all_mode=normal:all_opacity={s:.3f}")
    if spatial:
        v += spatial_color_filters(cv)
    return v


def adjust_does_something(a) -> bool:
    """Does an adjustment layer change the colour at all?"""
    return a.filter not in ("", "None") or bool(a.lut_path) or has_color_work(a)


def adjust_chain(a, tag: str, workdir: str | None, fmt: str = "yuv420p", amount: float = 1.0,
                 spatial: bool = True) -> list:
    """An adjustment layer's colour work, mixed with the picture below by `amount` (0..1)."""
    col = _color_chain(a, tag, workdir, fmt=fmt, spatial=spatial)
    if not col:
        return []
    if amount >= 0.999:
        return col + [f"format={fmt}"]
    return [f"split[ajo{tag}][ajg{tag}];[ajg{tag}]{','.join(col)},format={fmt}[ajgo{tag}];"
            f"[ajo{tag}]format={fmt}[ajoo{tag}];"
            f"[ajgo{tag}][ajoo{tag}]blend=all_mode=normal:all_opacity={max(0.0, amount):.3f},format={fmt}"]


def _post_chain(post, wd, fmt, spatial: bool = True) -> list:
    v = []
    for i, (a, amt) in enumerate(post or ()):
        v += adjust_chain(a, f"p{i}", wd, fmt=fmt, amount=amt, spatial=spatial)
    return v


def _key_chain(c) -> list:
    if not c.chroma_key:
        return []
    col = c.key_color.lstrip("#")
    v = [f"chromakey=color=0x{col}:similarity={max(0.01, c.key_similarity):.3f}:blend={max(0.0, c.key_blend):.3f}"]
    r, g, b = int(col[0:2], 16), int(col[2:4], 16), int(col[4:6], 16)
    if g > r and g > b:
        v.append("despill=type=green")
    elif b > r and b > g:
        v.append("despill=type=blue")
    return v


LUT_LEVEL = 8            # hald level 8 = 64 steps per channel (512×512 image)


def grade_key(c, post=()) -> tuple:
    """Everything that changes a clip's colour (used to cache its preview LUT); post = adjustment layers
    above it, as (clip, amount)."""
    plut = PACK_LOOK_LUTS.get(c.filter, "")
    cv = color_values(c)
    return tuple((grade_key(a), round(amt, 2)) for a, amt in post) + (
            tuple(round(cv[f], 2) for f in COLOR_FIELDS + ("brightness", "contrast", "saturation")), cv["grayscale"],
            c.filter, round(c.filter_strength, 3),
            plut, os.path.getmtime(plut) if plut and os.path.isfile(plut) else 0,
            c.lut_path, os.path.getmtime(c.lut_path) if c.lut_path and os.path.isfile(c.lut_path) else 0,
            c.chroma_key, c.key_color, round(c.key_similarity, 3), round(c.key_blend, 3))


def grade_lut(c, post=()):
    """The clip's whole colour treatment (look, LUT, eq, key) as an RGB→RGBA lookup table, made by
    pushing an identity 'hald' image through the same ffmpeg filters the export uses. Returns a numpy
    array (64*64*64, 4) indexed by b*4096 + g*64 + r (each channel >> 2), or None."""
    import numpy as np
    wd = tempfile.mkdtemp(prefix="clipforge_lut_")
    try:
        # each colour as a 3×3 block: chromakey looks at neighbouring pixels, so they must match
        v = ["scale=iw*3:ih*3:flags=neighbor", "format=yuv444p"] + _color_chain(c, "h", wd, fmt="yuv444p",
                                                                                 spatial=False)
        if c.chroma_key:
            v += ["format=yuva444p"] + _key_chain(c)
        v += _post_chain(post, wd, "yuva444p" if c.chroma_key else "yuv444p", spatial=False)
        v.append("format=rgba")
        args = [find_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-f", "lavfi",
                "-i", f"haldclutsrc=level={LUT_LEVEL}:rate=1", "-frames:v", "1",
                "-filter_complex", "[0:v]" + ",".join(v), "-f", "rawvideo", "-pix_fmt", "rgba", "-"]
        r = subprocess.run(args, cwd=wd, capture_output=True, timeout=60, creationflags=_NO_WINDOW)
        side = LUT_LEVEL ** 3
        n = side * side
        if r.returncode != 0 or len(r.stdout) < n * 9 * 4:
            return None
        big = np.frombuffer(r.stdout[:n * 9 * 4], np.uint8).reshape(side * 3, side * 3, 4)
        return np.ascontiguousarray(big[1::3, 1::3]).reshape(n, 4)
    finally:
        shutil.rmtree(wd, ignore_errors=True)


def apply_lut(rgba, lut):
    """Grade an (h, w, 4) uint8 RGBA picture with a grade_lut() table."""
    import numpy as np
    idx = (rgba[..., 2] >> 2).astype(np.int32) << 12
    idx |= (rgba[..., 1] >> 2).astype(np.int32) << 6
    idx |= rgba[..., 0] >> 2
    return lut[idx]


def still_command(c, src_t: float, out: str, max_w: int = 960, post=()) -> tuple[list, str]:
    """ffmpeg command for one graded frame (rotation, mirror, colour, look, LUT, key) — for the
    paused preview. Returns (args, cwd)."""
    wd = tempfile.mkdtemp(prefix="clipforge_still_")
    v = []
    tm = hdr_to_sdr(hdr_kind(c.path)) if c.kind == "video" else ""
    if tm:
        v.append(tm)
    cut = has_cutout(c)
    if cut and c.kind == "video":
        v.append("format=yuva420p[stv];[1:v][stv]scale2ref[stm][stv2];[stm]format=gray[stm2];[stv2][stm2]alphamerge")
    if c.rotation == 90:
        v.append("transpose=1")
    elif c.rotation == 180:
        v.append("hflip,vflip")
    elif c.rotation == 270:
        v.append("transpose=2")
    if c.flip_h:
        v.append("hflip")
    v.append(f"scale='min({max_w},iw)':-2")
    if cut and c.bg_color:
        v.append(_fill_behind(c.bg_color, "s"))
    v.append("format=yuva420p" if cut and not c.bg_color else "format=yuv420p")
    v += mask_chain(c, "s", full_frame=True)
    v += _color_chain(c, "s", wd, fmt="yuva420p" if cut and not c.bg_color else "yuv420p")
    if c.chroma_key:
        v.append("format=yuva420p")
        v += _key_chain(c)
    v += _post_chain(post, wd, "yuva420p" if (c.chroma_key or (cut and not c.bg_color)) else "yuv420p")
    v.append("format=rgba")
    ff = find_ffmpeg()
    args = [ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
    if c.kind == "video":
        args += alpha_decoder(c.path)
    if c.kind != "image":
        args += ["-ss", f"{max(0.0, src_t):.4f}"]
    elif is_animated(c.path):
        args += ["-ss", f"{gif_time(c.path, src_t):.4f}"]
    args += ["-i", os.path.abspath(media_path(c))]
    if cut and c.kind == "video":
        args += ["-ss", f"{max(0.0, src_t - c.matte_start):.4f}", "-i", os.path.abspath(c.matte)]
    args += ["-frames:v", "1", "-filter_complex", "[0:v]" + ",".join(v), os.path.abspath(out)]
    return args, wd


def voice_intervals(project) -> list:
    """Merged [start, end] spans where speech / sound plays (what ducking reacts to)."""
    spans = []
    if project.duck == "off":
        return spans
    for tr in project.tracks:
        if tr.muted or (tr.kind == "audio" and tr.duck):
            continue
        for c in tr.clips:
            if c.still or c.muted or not c.has_audio or c.volume <= 0:
                continue
            if tr.kind == "audio" or project.duck == "all":
                spans.append([c.start, c.start + c.duration])
    if project.duck == "all":
        for s0, c in zip(project.starts(), project.clips):
            if not (c.still or c.muted or not c.has_audio or c.volume <= 0):
                spans.append([s0, s0 + c.duration])
    spans.sort()
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1] + 0.6:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged[:300]


DUCK_RAMP = 0.3


def duck_gain(project, t: float) -> float:
    lvl = max(0.0, min(1.0, project.duck_level))
    g = 0.0
    for a, b in voice_intervals(project):
        g = max(g, min(1.0, max(0.0, (t - a + DUCK_RAMP) / DUCK_RAMP)) * min(1.0, max(0.0, (b + DUCK_RAMP - t) / DUCK_RAMP)))
    return 1.0 - (1.0 - lvl) * g


def duck_expr(project, offset: float = 0.0) -> str | None:
    """ffmpeg volume expression (t = local time + offset on the timeline) or None."""
    spans = voice_intervals(project)
    if not spans:
        return None
    lvl = max(0.0, min(1.0, project.duck_level))
    T = f"(t+{offset:.4f})" if offset else "t"
    r = DUCK_RAMP
    parts = [f"min(1,max(0,({T}-{a:.3f}+{r})/{r}))*min(1,max(0,({b:.3f}+{r}-{T})/{r}))" for a, b in spans]
    return f"1-{1 - lvl:.3f}*min(1," + "+".join(parts) + ")"


# GPU encoders: name -> (ffmpeg encoder, extra args builder)
GPU_ENCODERS = {
    "NVIDIA (NVENC)": "h264_nvenc",
    "AMD (AMF)": "h264_amf",
    "Intel (Quick Sync)": "h264_qsv",
}
if sys.platform == "win32":     # Windows' own hardware encoder: any vendor's card through its driver
    GPU_ENCODERS["Windows (Media Foundation)"] = "h264_mf"


AUDIO_KBPS_SMALL = 128


_ENCODERS_CACHE = None


def has_encoder(name: str) -> bool:
    """Is this encoder in the bundled ffmpeg?"""
    global _ENCODERS_CACHE
    if not name:
        return False
    if _ENCODERS_CACHE is None:
        try:
            _ENCODERS_CACHE = run_quiet([find_ffmpeg(), "-hide_banner", "-encoders"], timeout=20).stdout.decode("utf-8", "replace")
        except Exception:
            _ENCODERS_CACHE = ""
    return re.search(r"\s" + re.escape(name) + r"\s", _ENCODERS_CACHE) is not None


def video_kbps_for_size(target_mb: float, seconds: float) -> int:
    """Video bitrate (kbit/s) that keeps a `seconds`-long file under `target_mb` megabytes."""
    if target_mb <= 0 or seconds <= 0:
        return 0
    budget = target_mb * 8 * 1000 * 0.93 / seconds        # kbit/s for everything, 7% kept for the container
    return max(120, int(budget - AUDIO_KBPS_SMALL))


def estimate_mb(project, fmt: str, quality: str, target_mb: float = 0.0, hevc: bool = False) -> float:
    """Rough file size of an export, in MB."""
    t = max(0.01, project.duration)
    if fmt == "MP3 (audio)":
        return 256 * t / 8 / 1000
    if target_mb > 0:
        return target_mb * 0.95
    px = project.width * project.height * max(1, project.fps)
    bpp = {"High": 0.11, "Balanced": 0.06, "Small file": 0.03}.get(quality, 0.06)   # bits per pixel per frame
    if fmt == "GIF":
        return min(640, project.width) ** 2 * 0.5625 * 15 * 0.4 * t / 8 / 1e6
    v = px * bpp * (0.6 if hevc else 1.0) * t / 8 / 1e6
    return v + 192 * t / 8 / 1000


def _bitrate_mode(va: list, kbps: int) -> list:
    """Turn GPU encoder arguments from constant quality into a bitrate that hits a file size."""
    out, skip = [], 0
    drop = {"-cq", "-qp_i", "-qp_p", "-global_quality", "-rc", "-b:v", "-rate_control", "-quality"}
    for i, x in enumerate(va):
        if skip:
            skip -= 1; continue
        if x in drop:
            skip = 1; continue
        out.append(x)
    enc = out[out.index("-c:v") + 1] if "-c:v" in out else ""
    rc = ["-rc", "vbr"] if "nvenc" in enc else (["-rc", "vbr_peak"] if "amf" in enc else
                                               (["-rate_control", "u_vbr"] if enc.endswith("_mf") else []))
    return out + rc + ["-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.2)}k", "-bufsize", f"{kbps * 2}k"]


def gpu_args(encoder: str, crf: int) -> list:
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", str(crf), "-b:v", "0", "-pix_fmt", "yuv420p"]
    if encoder == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf),
                "-pix_fmt", "yuv420p"]
    if encoder == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", str(crf), "-pix_fmt", "nv12"]
    if encoder == "h264_mf":
        return ["-c:v", "h264_mf", "-hw_encoding", "1", "-rate_control", "quality",
                "-quality", str(max(1, min(100, 100 - 2 * crf))), "-pix_fmt", "nv12"]
    return []


def graphics_cards() -> list:
    """[(name, driver version)] of the graphics cards Windows knows about ([] elsewhere or if it can't tell)."""
    if sys.platform != "win32":
        return []
    try:
        r = run_quiet(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                       "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name + '|' + $_.DriverVersion }"],
                      timeout=20)
        out = []
        for line in r.stdout.decode("utf-8", "replace").splitlines():
            if "|" in line:
                n, v = line.strip().split("|", 1)
                if n and "basic display" not in n.lower() and "remote" not in n.lower():
                    out.append((n.strip(), v.strip()))
        return out
    except Exception:
        return []


def nvidia_driver(win_version: str) -> str:
    """Windows driver version 31.0.15.5222 -> NVIDIA's own number 552.22."""
    d = win_version.replace(".", "")[-5:]
    return f"{d[:3]}.{d[3:]}" if len(d) == 5 and d.isdigit() else win_version


def _gpu_reason(enc: str, err: str, cards: list) -> str:
    """Why an encoder test failed, in plain words."""
    e = err.lower()
    nv = next((v for n, v in cards if "nvidia" in n.lower()), None)
    if "nvenc" in enc:
        if "api version" in e or "minimum required" in e or "driver does not support" in e:
            have = f" (you have {nvidia_driver(nv)})" if nv else ""
            return ("the NVIDIA driver is too old for this encoder" + have +
                    ". Update it with the NVIDIA app or from nvidia.com (version 570 or newer)")
        if "nvcuda" in e or "cannot load" in e or "no capable devices" in e or "no nvenc capable" in e:
            return "no NVIDIA card with a video encoder is active"
        if "out of memory" in e or "openencodesessionex failed" in e or "incompatible client key" in e:
            return "the card is busy or limited to a few encodes at once (close other recording/streaming apps)"
    if "amf" in enc:
        if "amfrt64" in e or "dll" in e:
            return "no AMD graphics driver is installed"
        return "the AMD driver couldn't start its encoder (update AMD Software: Adrenalin Edition)"
    if "qsv" in enc:
        if "mfx" in e or "session" in e or "unsupported" in e or "device" in e:
            return "Intel graphics isn't active (on PCs with another card it is often switched off)"
    if enc.endswith("_mf"):
        return "Windows has no hardware H.264 encoder for this card"
    last = [x for x in err.strip().splitlines() if x.strip()]
    return last[-1][:160] if last else "it didn't start"


def gpu_report() -> dict:
    """Test every graphics-card encoder with a tiny encode.
    {"cards": [(name, driver)], "works": [labels], "why": {label: reason it failed}}"""
    rep = {"cards": graphics_cards(), "works": [], "why": {}}
    try:
        ff = find_ffmpeg()
        listing = run_quiet([ff, "-hide_banner", "-encoders"], timeout=20).stdout.decode("utf-8", "replace")
    except Exception as ex:
        rep["why"]["ffmpeg"] = str(ex)
        return rep
    for label, enc in GPU_ENCODERS.items():
        if enc not in listing:
            rep["why"][label] = "not in this ffmpeg"
            continue
        try:
            r = run_quiet([ff, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                           "color=c=black:s=640x360:r=30", "-frames:v", "10"] + gpu_args(enc, 23) + ["-f", "null", "-"],
                          timeout=25)
            if r.returncode == 0:
                rep["works"].append(label)
            else:
                rep["why"][label] = _gpu_reason(enc, r.stderr.decode("utf-8", "replace"), rep["cards"])
        except Exception as ex:
            rep["why"][label] = f"the test didn't finish ({ex.__class__.__name__})"
    # Windows' generic encoder only matters when the card's own one doesn't work
    mf = "Windows (Media Foundation)"
    if mf in rep["works"] and len(rep["works"]) > 1:
        rep["works"].remove(mf)
        rep["works"].append(mf)
    return rep


def detect_gpu_encoders() -> list:
    """Encoders that actually work on this PC (tested with a tiny encode), best first."""
    return gpu_report()["works"]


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
PACK_TRANSITIONS: dict = {}    # "pk_…" kind -> packs.PackTransition (a shape formula from a content pack)


def xfade_arg(kind: str) -> str:
    """The xfade transition option for a transition kind (content-pack shapes become a custom formula)."""
    tr = PACK_TRANSITIONS.get(kind)
    if tr is not None:
        return f"transition=custom:expr='{tr.xfade_expr()}'"
    return f"transition={kind if kind in TRANSITION_LABEL else 'fade'}"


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
    vcodec: str = ""      # e.g. "h264", "hevc"
    bitrate: int = 0      # overall kb/s
    hdr: str = ""         # "" (normal video) | "hlg" | "pq": HDR from phones / cameras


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
    mb = re.search(r"Duration:.*bitrate:\s*(\d+)\s*kb/s", out)
    if mb:
        info.bitrate = int(mb.group(1))
    in_video = False
    for line in out.splitlines():
        if "Stream #" not in line:
            # phones store portrait video as landscape + a rotation flag
            mr = re.search(r"rotation of (-?[\d.]+) degrees", line)
            if mr and in_video and info.width and round(abs(float(mr.group(1)))) % 180 == 90:
                info.width, info.height = info.height, info.width
            continue
        in_video = False
        if "Video:" in line and "attached pic" not in line:
            first = not info.has_video
            info.has_video = True
            in_video = first
            mc = re.search(r"Video:\s*([\w-]+)", line)
            if mc and first:
                info.vcodec = mc.group(1).lower()
            mm = re.search(r",\s*(\d{2,5})x(\d{2,5})", line)
            if mm and not info.width:
                info.width, info.height = int(mm.group(1)), int(mm.group(2))
                ms = re.search(r"SAR (\d+):(\d+)", line)
                if ms and int(ms.group(2)) and ms.group(1) != ms.group(2):
                    # non-square pixels (DV, some phones / screen recorders): use the shape it's shown at
                    info.width = max(2, int(round(info.width * int(ms.group(1)) / int(ms.group(2)))))
            mf = re.search(r"(\d+(?:\.\d+)?)\s*fps", line)
            if mf:
                info.fps = float(mf.group(1))
            if first:
                info.hdr = "hlg" if "arib-std-b67" in line else ("pq" if "smpte2084" in line else "")
        elif "Audio:" in line:
            info.has_audio = True
    if "Invalid data found" in out or (not info.has_video and not info.has_audio):
        raise ValueError(f"Unsupported or unreadable file:\n{path}")
    if kind == "image":
        info.duration = DEFAULT_IMAGE_SECONDS
        info.has_audio = False
    elif kind == "video" and not info.has_video:
        info.kind = "audio"
    _HDR[os.path.abspath(path)] = info.hdr if kind == "video" else ""
    return info


# ---- HDR (iPhone / Android "HDR video", HLG or PQ): tone-mapped to normal colour everywhere it is decoded
_HDR: dict = {}


def hdr_kind(path: str) -> str:
    """"hlg" / "pq" for HDR video files, "" otherwise (cached; probes the file the first time)."""
    if not path or kind_for(path) != "video":
        return ""
    key = os.path.abspath(path)
    if key not in _HDR:
        try:
            probe(path)
        except Exception:
            _HDR[key] = ""
    return _HDR.get(key, "")


def hdr_to_sdr(kind: str) -> str:
    """Filter that turns HDR into normal (BT.709) video so it doesn't look grey and washed out.
    Empty for normal video, or when this ffmpeg has no zscale."""
    if not kind or not has_filter("zscale"):
        return ""
    if kind == "hlg":     # HLG is made to look right on normal screens: a straight conversion keeps it natural
        return ("zscale=tin=arib-std-b67:min=bt2020nc:pin=bt2020:rin=tv:t=bt709:m=bt709:p=bt709:r=tv,"
                "format=yuv420p")
    # PQ (Dolby Vision / HDR10): bring the bright highlights down with a soft knee
    return ("zscale=tin=smpte2084:min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=100,format=gbrpf32le,"
            "zscale=p=bt709,tonemap=tonemap=mobius:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def sdr_vf(path: str, vf: str = "") -> str:
    """`vf` with the HDR tone-mapping put in front when `path` is HDR."""
    tm = hdr_to_sdr(hdr_kind(path))
    return ",".join(x for x in (tm, vf) if x)


# ---- proxies: light copies of heavy footage, used only by the preview (export always uses the original)
PROXY_HEIGHT = 540
HEAVY_CODECS = {"hevc", "h265", "av1", "prores", "vp9", "dnxhd", "mjpeg", "cfhd"}


LONG_GOP = 3.0            # seconds between keyframes above which scrubbing gets sluggish
_GOP_CACHE: dict = {}


def keyframe_gap(path: str, scan: float = 20.0) -> float:
    """Longest stretch (seconds) of the first `scan` seconds with no keyframe. The preview can only jump to a
    keyframe and decode forward from it, so screen recordings / OBS / some cameras (one keyframe every
    5-10 s) scrub slowly. Reads packet flags only (no decoding), so it is quick, but it still reads the file:
    call it off the UI thread (import_files does) - the answer is cached."""
    try:
        st = os.stat(path)
        key = (os.path.abspath(path), st.st_size, int(st.st_mtime))
    except OSError:
        return 0.0
    if key in _GOP_CACHE:
        return _GOP_CACHE[key]
    gap = 0.0
    try:
        r = run_quiet([find_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-t", f"{scan:.1f}",
                       "-i", os.path.abspath(path), "-map", "0:v:0", "-c", "copy", "-f", "framecrc", "-"], timeout=60)
        out = r.stdout.decode("utf-8", "replace") if isinstance(r.stdout, bytes) else r.stdout
        tb, keys, last = 1.0, [], 0.0
        for ln in out.splitlines():
            if ln.startswith("#tb 0:"):
                n, d = ln.split(":", 1)[1].strip().split("/")
                tb = int(n) / max(1, int(d))
                continue
            if ln.startswith("#") or not ln.strip():
                continue
            parts = [x.strip() for x in ln.split(",")]
            if len(parts) < 6 or parts[0] != "0":
                continue
            t = int(parts[2]) * tb
            last = max(last, t)
            flags = next((x for x in parts[6:] if x.startswith("F=")), None)
            if flags is None or int(flags[2:], 16) & 1:
                keys.append(t)
        if keys:
            keys.sort()
            gap = max([b - a for a, b in zip(keys, keys[1:])] + [last - keys[-1], keys[0]])
    except Exception:
        gap = 0.0
    _GOP_CACHE[key] = gap
    return gap


def needs_proxy(info: MediaInfo) -> bool:
    """Footage that is likely to stutter in the preview: bigger than 1080p, heavy codecs, very high bitrate,
    HDR, or keyframes far apart (slow to scrub)."""
    if info.kind != "video" or not info.has_video or info.duration < 1.0:
        return False
    pixels = info.width * info.height
    return (pixels > 1920 * 1088 or info.vcodec in HEAVY_CODECS or info.bitrate > 40000 or bool(info.hdr)
            or (info.fps > 50 and pixels > 1280 * 720)
            or (info.duration > LONG_GOP and keyframe_gap(info.path) > LONG_GOP))


def proxy_path(path: str, folder: str) -> str:
    """Where the proxy of `path` lives (changes when the file is modified)."""
    import hashlib
    try:
        st = os.stat(path)
        sig = f"{os.path.abspath(path)}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        sig = os.path.abspath(path)
    h = hashlib.sha1(sig.encode("utf-8", "replace")).hexdigest()[:16]
    return os.path.join(folder, f"{h}.mp4")


def proxy_command(src: str, out: str, height: int = PROXY_HEIGHT) -> list:
    """Upright 540p H.264 copy with a keyframe every half second (fast scrubbing). Writes to out + '.part'."""
    return [find_ffmpeg(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-progress", "pipe:1",
            "-i", os.path.abspath(src), "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", sdr_vf(src, f"scale=-2:'min({height},ih)':flags=bilinear,setsar=1,format=yuv420p"),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-g", "15", "-bf", "0",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "+faststart",
            "-f", "mp4", out + ".part"]


def make_thumbnail(path: str, out_png: str, at: float = 0.5, width: int = 240) -> bool:
    ff = find_ffmpeg()
    args = [ff, "-hide_banner", "-loglevel", "error", "-y"]
    if kind_for(path) != "image":
        args += ["-ss", f"{at:.3f}"]
    args += ["-i", path, "-frames:v", "1", "-vf", sdr_vf(path, f"scale={width}:-2"), out_png]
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
                       "-frames:v", "1", "-vf", sdr_vf(path, f"scale=-2:{height}"), "-q:v", "4", out])
        if os.path.exists(out):
            frames.append((t, out))
    return frames


RAMPS = {   # speed multipliers along the clip (smoothly interpolated)
    "None": None,
    "Speed up": [0.35, 0.45, 0.6, 0.8, 1.0, 1.3, 1.7, 2.2, 2.8],
    "Slow down": [2.8, 2.2, 1.7, 1.3, 1.0, 0.8, 0.6, 0.45, 0.35],
    "Bullet time": [1.6, 1.5, 1.0, 0.35, 0.25, 0.35, 1.0, 1.5, 1.6],
    "Montage": [2.6, 2.2, 1.4, 0.7, 0.5, 0.7, 1.4, 2.2, 2.6],
    "Jump cut": [3.0, 3.0, 3.0, 1.0, 1.0, 1.0, 3.0, 3.0, 3.0],
}
RAMP_SEGS = 12


def _ramp_shape(pts, x):
    x = min(1.0, max(0.0, x)) * (len(pts) - 1)
    i = min(len(pts) - 2, int(x))
    return pts[i] + (pts[i + 1] - pts[i]) * (x - i)


def ramp_segments(c):
    """[(src_a, src_b, speed)] covering the clip's source range, or None without a speed ramp."""
    pts = RAMPS.get(c.ramp) if c.kind == "video" else None
    r0, r1 = c.ramp_in, c.ramp_out
    if not pts or r1 - r0 < 0.05 or c.out_point - c.in_point < 0.05:
        return None
    N = RAMP_SEGS
    edges = [r0 + (r1 - r0) * i / N for i in range(1, N)]
    bounds = [c.in_point] + [x for x in edges if c.in_point + 1e-4 < x < c.out_point - 1e-4] + [c.out_point]
    segs = []
    for a, b in zip(bounds, bounds[1:]):
        cell = min(N - 1, max(0, int(((a + b) / 2 - r0) / (r1 - r0) * N)))
        s = max(0.1, min(16.0, c.speed * _ramp_shape(pts, (cell + 0.5) / N)))
        segs.append((a, b, s))
    return segs


def _ramp_setpts(c, segs) -> str:
    """setpts expression mapping source time (0 = in point) to output time for a speed ramp."""
    expr, o, parts = "", 0.0, []
    for a, b, s in segs:
        parts.append((a - c.in_point, b - c.in_point, s, o))
        o += (b - a) / s
    expr = f"{parts[-1][3]:.5f}+(T-{parts[-1][0]:.5f})/{parts[-1][2]:.5f}"
    for u0, u1, s, o0 in reversed(parts[:-1]):
        expr = f"if(lt(T,{u1:.5f}),{o0:.5f}+(T-{u0:.5f})/{s:.5f},{expr})"
    return f"setpts=PTS-STARTPTS,setpts='({expr})/TB'"


# one-click sound clean-up: each sets the clip's noise reduction, voice enhance, EQ, reverb and voice effect
AUDIO_PRESETS = {
    "Clean dialogue": dict(denoise=0.35, voice_enhance=True, bass=0.0, treble=1.0, reverb=0.0, voice_fx="None"),
    "Noisy interview": dict(denoise=0.7, voice_enhance=True, bass=-2.0, treble=1.0, reverb=0.0, voice_fx="None"),
    "Warm narration": dict(denoise=0.15, voice_enhance=True, bass=2.0, treble=-1.0, reverb=0.0, voice_fx="None"),
    "Podcast voice": dict(denoise=0.3, voice_enhance=True, bass=1.0, treble=2.0, reverb=0.0, voice_fx="None"),
    "Music balance": dict(denoise=0.0, voice_enhance=False, bass=1.0, treble=1.0, reverb=0.0, voice_fx="None"),
    "No processing": dict(denoise=0.0, voice_enhance=False, bass=0.0, treble=0.0, reverb=0.0, voice_fx="None"),
}


def audio_preset_of(c) -> str:
    """The preset the clip's sound settings match, or "Custom"."""
    for name, vals in AUDIO_PRESETS.items():
        if all((abs(getattr(c, k) - v) < 0.006) if isinstance(v, float) else getattr(c, k) == v
               for k, v in vals.items()):
            return name
    return "Custom"


VOICE_FX = {
    "None": [],
    "Deep voice": ["asetrate=48000*0.78", "aresample=48000", "atempo=1.2821"],
    "Chipmunk": ["asetrate=48000*1.4", "aresample=48000", "atempo=0.7143"],
    "Robot": ["afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512:overlap=0.75"],
    "Phone call": ["highpass=f=320", "lowpass=f=3200", "acompressor=threshold=-18dB:ratio=4:makeup=3"],
    "Megaphone": ["highpass=f=500", "lowpass=f=4000", "acrusher=bits=10:mix=0.25", "volume=1.6"],
    "Echo": ["aecho=0.8:0.8:320|640:0.45|0.25"],
    "Cave": ["aecho=0.8:0.85:60|130|220|360:0.5|0.4|0.3|0.2"],
    "Underwater": ["lowpass=f=600", "vibrato=f=4:d=0.25", "volume=1.4"],
}


def fx_chain(c) -> list:
    """Voice effect, reverb and bass / treble for a clip's audio."""
    a = []
    p = max(-12.0, min(12.0, getattr(c, "pitch", 0.0)))
    if abs(p) > 0.05:                  # pitch: play faster/slower to change the note, then fix the speed
        r = 2 ** (p / 12)
        a += [f"asetrate=48000*{r:.6f}", "aresample=48000"] + _atempo_chain(1 / r)
    a += list(VOICE_FX.get(c.voice_fx, []))
    if c.reverb > 0.01:
        r = max(0.0, min(1.0, c.reverb))
        dec = "|".join(f"{r * k:.3f}" for k in (0.5, 0.4, 0.3, 0.22))
        a.append(f"aecho=1.0:{1 - 0.3 * r:.3f}:43|71|113|167:{dec}")
    if abs(c.bass) > 0.1:
        a.append(f"bass=g={max(-12.0, min(12.0, c.bass)):.1f}")
    if abs(c.treble) > 0.1:
        a.append(f"treble=g={max(-12.0, min(12.0, c.treble)):.1f}")
    if a:
        a.append("alimiter=limit=0.97")
    return a


def has_mask(c) -> bool:
    return c.mask in ("Rectangle", "Ellipse") and c.kind in ("video", "image")


def mask_rect(c, full_frame: bool = False) -> tuple:
    """(x0, y0, w, h) of the mask as fractions of the cropped picture (or of the whole uncropped
    frame when full_frame, for the paused preview which works before the crop)."""
    w = max(0.02, min(1.0, c.mask_w)); h = max(0.02, min(1.0, c.mask_h))
    x0 = max(0.0, min(1.0 - w, c.mask_x - w / 2)); y0 = max(0.0, min(1.0 - h, c.mask_y - h / 2))
    if full_frame and c.cropped:
        l, r_, t_, b = (max(0.0, min(0.95, x)) for x in (c.crop_l, c.crop_r, c.crop_t, c.crop_b))
        cw, ch = max(0.05, 1 - l - r_), max(0.05, 1 - t_ - b)
        x0, y0, w, h = l + x0 * cw, t_ + y0 * ch, w * cw, h * ch
    return x0, y0, w, h


def mask_chain(c, tag: str, full_frame: bool = False) -> list:
    """Blur inside the mask, or dim everything outside it ("Spotlight"), with a soft edge."""
    if not has_mask(c):
        return []
    x0, y0, w, h = mask_rect(c, full_frame)
    X0, Y0 = f"{x0:.4f}", f"{y0:.4f}"
    if not full_frame and (has_kf(c, "mask_x") or has_kf(c, "mask_y")):   # moving mask (tracked / keyframed)
        mw, mh = max(0.02, min(1.0, c.mask_w)), max(0.02, min(1.0, c.mask_h))
        X0 = f"clip(({kf_expr(c, 'mask_x', c.mask_x)})-{mw / 2:.4f},0,{1 - mw:.4f})"
        Y0 = f"clip(({kf_expr(c, 'mask_y', c.mask_y)})-{mh / 2:.4f},0,{1 - mh:.4f})"
    F = max(0.01, min(1.0, c.mask_feather))
    if c.mask == "Ellipse":
        A = f"255*clip((1-hypot((X-W/2)/(W/2),(Y-H/2)/(H/2)))/{F:.3f},0,1)"
    else:
        A = f"255*clip(min(min(X,W-X)/(W/2),min(Y,H-Y)/(H/2))/{F:.3f},0,1)"
    amt = max(0.05, min(1.0, c.mask_amount))
    crop = (f"crop=w='max(2,trunc(iw*{w:.4f}/2)*2)':h='max(2,trunc(ih*{h:.4f}/2)*2)'"
            f":x='iw*{X0}':y='ih*{Y0}'")
    alpha = f"format=yuva420p,geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='{A}'"
    if c.mask_mode == "Spotlight":
        f_ = 1 - amt
        patch = f"{crop},{alpha}"
        base = f"colorchannelmixer=rr={f_:.3f}:gg={f_:.3f}:bb={f_:.3f}"
    else:
        rad = f"max(1,min(min(w,h)/2-1,min(w,h)*{amt * 0.22:.3f}))"
        crad = f"max(0,min(min(cw,ch)/2-1,min(cw,ch)*{amt * 0.22:.3f}))"
        patch = f"{crop},boxblur=luma_radius='{rad}':luma_power=2:chroma_radius='{crad}':chroma_power=2,{alpha}"
        base = "null"
    return [f"split[mka{tag}][mkb{tag}];[mka{tag}]{patch}[mkp{tag}];[mkb{tag}]{base}[mkq{tag}];"
            f"[mkq{tag}][mkp{tag}]overlay=x='main_w*{X0}':y='main_h*{Y0}'"]


WAVE_RATE = 400          # waveform levels per second (sharp when zoomed in)


def audio_levels(path: str):
    """The sound's level WAVE_RATE times a second: an (n, 2) float32 array of [peak, RMS loudness], 0..1
    (1 = full scale), or None. Read at 16 kHz so fast sounds (claps, drums) keep their sharp peaks."""
    import numpy as np
    sr = 16000
    step = sr // WAVE_RATE
    p = subprocess.Popen([find_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-i", os.path.abspath(path),
                          "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    out = []
    rest = b""
    try:
        while True:
            buf = p.stdout.read(step * 2 * 8000)
            if not buf:
                break
            buf = rest + buf
            n = len(buf) // (step * 2) * (step * 2)
            rest = buf[n:]
            a = np.frombuffer(buf[:n], np.int16).reshape(-1, step).astype(np.float32) / 32768.0
            out.append(np.stack([np.abs(a).max(axis=1), np.sqrt((a * a).mean(axis=1))], axis=1))
    finally:
        p.wait()
    if not out:
        return None
    return np.concatenate(out).astype(np.float32)


def audio_peaks(path: str):
    """Loudness peaks of a file's sound, WAVE_RATE per second, 0..1 (numpy float32), or None."""
    lv = audio_levels(path)
    return None if lv is None else lv[:, 0].copy()


def has_sound(project) -> bool:
    """Is there anything to hear? (loudness matching pure silence gives NaN and breaks the AAC encoder)"""
    if project.music_path and not getattr(project, "music_muted", False):
        return True
    if not getattr(project, "main_muted", False) and any(c.has_audio and c.volume > 0 for c in project.clips):
        return True
    return any(c.has_audio for t in project.tracks if not getattr(t, "muted", False) for c in t.clips)


def detect_beats(path: str, start: float = 0.0, duration: float = 0.0):
    """Beats in a music file: (bpm, [times in seconds from `start`]). Uses an onset envelope and the
    strongest steady tempo between 70 and 180 BPM."""
    import numpy as np
    sr = 11025
    args = [find_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error"]
    if start > 0:
        args += ["-ss", f"{start:.3f}"]
    if duration > 0:
        args += ["-t", f"{duration:.3f}"]
    args += ["-i", os.path.abspath(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    r = run_quiet(args, timeout=180)
    x = np.frombuffer(r.stdout, np.float32)
    if r.returncode != 0 or len(x) < sr * 3:
        return 0.0, []
    hop, win = 256, 1024
    n = 1 + (len(x) - win) // hop
    idx = np.arange(win)[None, :] + hop * np.arange(n)[:, None]
    spec = np.abs(np.fft.rfft(x[idx] * np.hanning(win), axis=1))
    spec = np.log1p(spec * 10)
    flux = np.maximum(0, np.diff(spec, axis=0)).sum(axis=1)
    flux = np.concatenate([[0], flux])
    flux -= np.convolve(flux, np.ones(16) / 16, mode="same")       # remove the slow trend
    flux = np.maximum(flux, 0)
    if flux.max() <= 0:
        return 0.0, []
    flux /= flux.max()
    fps = sr / hop
    # tempo: autocorrelation peak between 70 and 180 BPM (with a mild preference for ~120)
    ac = np.correlate(flux, flux, mode="full")[len(flux) - 1:]
    lags = np.arange(len(ac))
    lo, hi = int(fps * 60 / 180), int(fps * 60 / 70)
    if hi >= len(ac):
        return 0.0, []
    bpm_l = 60 * fps / np.maximum(lags[lo:hi + 1], 1)
    weight = np.exp(-0.5 * (np.log2(bpm_l / 120) / 0.9) ** 2)
    lag = lo + int(np.argmax(ac[lo:hi + 1] * weight))
    # refine to a fractional period and find the phase: the beat grid that lands on the most energy
    best_p, best, best_s = float(lag), 0, -1.0
    for pf in np.arange(lag - 1.5, lag + 1.5001, 0.05):
        kk = np.arange(0, (len(flux) - 1) / pf)
        for off in range(int(pf)):
            pos = np.round(off + pf * kk).astype(int)
            pos = pos[pos < len(flux)]
            s_ = flux[pos].sum()
            if s_ > best_s:
                best_p, best, best_s = pf, off, s_
    period = best_p / fps
    # then nudge each beat to its onset (a beat with no onset near it stays on the grid)
    beats, fi, tol = [], float(best), max(1, lag // 6)
    while fi < len(flux):
        i = int(round(fi))
        a, b = max(0, i - tol), min(len(flux), i + tol + 1)
        j = a + int(np.argmax(flux[a:b]))
        if flux[j] < 0.05:
            j = i
        beats.append(round(j / fps + win / 2 / sr, 3))
        fi = j + best_p
    if len(beats) >= 4:      # the tempo from a straight line through the beats (finer than one frame)
        period = float(np.polyfit(np.arange(len(beats)), np.array(beats), 1)[0])
    return round(60.0 / period, 1), beats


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
    # colour (Look tab): -100..100 unless noted; each group can be switched off without losing its values
    temperature: float = 0.0
    tint: float = 0.0
    vibrance: float = 0.0
    exposure: float = 0.0       # stops, -2 .. 2
    highlights: float = 0.0
    shadows: float = 0.0
    whites: float = 0.0
    blacks: float = 0.0
    sharpen: float = 0.0        # 0 .. 100
    vignette: float = 0.0       # 0 .. 100
    color_on: bool = True       # Colour group (temperature, tint, vibrance, saturation, B&W)
    light_on: bool = True       # Light group (exposure, brightness, contrast, highlights … blacks)
    detail_on: bool = True      # Sharpen and vignette
    auto_color: float = 0.0     # Auto colour strength 0..1 (0 = off)
    auto_vals: dict = field(default_factory=dict)   # the correction Auto colour worked out for this clip
    text: str = ""
    text_size: int = 64
    text_color: str = "#ffffff"
    text_pos: str = "bottom"    # top | center | bottom
    text_box: bool = True
    transition: str = "none"          # transition INTO THE NEXT clip (ffmpeg xfade name)
    transition_duration: float = 1.0
    # used only for clips on extra (overlay / audio) tracks
    start: float = 0.0                # timeline position in seconds
    pip_x: float = 0.5                # centre of the overlay, as a fraction of the frame
    pip_y: float = 0.5
    pip_scale: float = 1.0            # 1.0 = fit the whole frame
    opacity: float = 1.0
    blend: str = "normal"             # overlay blend mode (see BLEND_MODES)
    angle: float = 0.0                # free rotation in degrees, clockwise (keyframes: "angle")
    # crop, as fractions of the (rotated) source frame
    crop_l: float = 0.0
    crop_r: float = 0.0
    crop_t: float = 0.0
    crop_b: float = 0.0
    src_w: int = 0
    src_h: int = 0
    gap_before: float = 0.0           # main track only: empty space before this clip (magnet off)
    # text clips (kind == "text"): positioned by pip_x / pip_y
    font: str = "Arial"
    bold: bool = True
    outline: int = 3
    shadow: bool = True
    text_anim: str = "fade"           # none | fade | slide | pop | type
    text_out: str = "auto"            # exit: auto (matches the entrance) | none | fade | slide | pop | zoom | fly
    text_loop: str = "none"           # while on screen: none | bounce | pulse | shake | float
    # word-by-word captions: each word's [start, end] in the clip (from auto captions), the word effect,
    # its highlight colour and the emphasised words (indices: bigger, in the highlight colour)
    word_times: list = field(default_factory=list)
    cap_fx: str = ""                  # "" | karaoke | fill | pop | pill | bounce
    hl_color: str = "#ffd84a"
    emph: list = field(default_factory=list)
    reversed_from: str = ""           # original file when this clip plays a reversed copy
    group: str = ""                   # clips with the same group id select and move together (Ctrl+G)
    stab_from: str = ""               # original file when this clip plays a stabilized copy
    stab_in: float = 0.0              # ... and where in the original that copy starts
    stab_level: str = ""              # Light | Medium | Strong
    # reframe (main track): crop the picture to the canvas shape so it fills it; the crop window's centre
    # (fractions of the picture) can be keyframed ("rx" / "ry"), e.g. by auto reframe following a person
    reframe: bool = False
    reframe_x: float = 0.5
    reframe_y: float = 0.5
    rev_in: float = 0.0               # ... and the original in/out range that was reversed
    rev_out: float = 0.0
    # main-track framing (Ken Burns): zoom >= 1 and the point the zoom is centred on
    zoom: float = 1.0
    pan_x: float = 0.5
    pan_y: float = 0.5
    # keyframes: property -> [[time in clip (s), value], ...]; property is one of KF_PROPS
    keyframes: dict = field(default_factory=dict)
    # colour look
    filter: str = "None"
    filter_strength: float = 1.0
    lut_path: str = ""
    # green screen (overlay clips)
    chroma_key: bool = False
    key_color: str = "#00ff00"
    key_similarity: float = 0.15
    key_blend: float = 0.08
    # audio clean-up
    denoise: float = 0.0          # 0 = off .. 1 = strongest background-noise reduction
    voice_enhance: bool = False   # rumble filter + gentle compression + presence boost
    dehum: int = 0                # remove mains hum: 0 = off, 50 or 60 (Hz, with its harmonics)
    level: bool = False           # even out loud and quiet parts (speech leveller)
    # audio effects
    voice_fx: str = "None"        # see VOICE_FX
    pitch: float = 0.0            # semitones up (+) or down (-), the speed stays the same
    anchor: str = ""              # layout titles: "end:4.0" (4 s before the end) or "frac:0.6" — they follow
                                  # the video's length as clips are added
    reverb: float = 0.0           # 0..1
    bass: float = 0.0             # dB, -12..12
    treble: float = 0.0           # dB, -12..12
    # speed ramp: a speed curve (RAMPS) laid over the source range [ramp_in, ramp_out]
    ramp: str = "None"
    ramp_in: float = 0.0
    ramp_out: float = 0.0
    # mask: blur part of the picture (faces, number plates) or dim everything around it
    mask: str = "None"            # None | Rectangle | Ellipse
    mask_mode: str = "Blur"       # Blur | Spotlight
    mask_x: float = 0.5           # centre and size as fractions of the (cropped) picture
    mask_y: float = 0.5
    mask_w: float = 0.35
    mask_h: float = 0.35
    mask_amount: float = 0.6      # blur strength / how dark the outside gets
    mask_feather: float = 0.15
    # background removal (AI cut-out): the matte is computed once by cutout.make_cutout
    bg_remove: bool = False
    bg_color: str = ""            # main track: colour behind the person ("" = black)
    matte: str = ""               # matte video (.mkv), or for photos the cut-out picture (.png)
    matte_start: float = 0.0      # source time of the matte's first frame
    matte_end: float = 0.0
    matte_fps: float = 30.0

    @classmethod
    def from_media(cls, info: MediaInfo) -> "Clip":
        return cls(path=info.path, kind=info.kind, src_duration=info.duration,
                   has_audio=info.has_audio, in_point=0.0, out_point=info.duration,
                   src_w=info.width, src_h=info.height)

    @property
    def cropped(self) -> bool:
        return self.crop_l + self.crop_r + self.crop_t + self.crop_b > 1e-4

    @classmethod
    def text_clip(cls, text: str = "Your text", duration: float = 3.0) -> "Clip":
        return cls(path="", kind="text", src_duration=3600.0, has_audio=False, in_point=0.0,
                   out_point=duration, text=text, text_size=96, text_box=False, pip_y=0.5)

    @classmethod
    def adjust_clip(cls, duration: float = 5.0) -> "Clip":
        """An adjustment layer: its look and colour settings change everything on the tracks below it."""
        return cls(path="", kind="adjust", src_duration=3600.0, has_audio=False, in_point=0.0, out_point=duration)

    @property
    def still(self) -> bool:
        return self.kind in ("image", "text", "adjust")

    @property
    def has_media(self) -> bool:
        """Does the clip play a file (titles and adjustment layers don't)?"""
        return self.kind not in ("text", "adjust")

    @property
    def duration(self) -> float:
        segs = ramp_segments(self)
        if segs:
            return sum((b - a) / s for a, b, s in segs)
        sp = 1.0 if self.still else max(self.speed, 0.01)
        return max(0.0, (self.out_point - self.in_point) / sp)

    def src_at(self, local: float) -> float:
        """Source-file time shown `local` seconds into the clip (speed and speed ramp included)."""
        if self.still:
            return self.in_point + local
        segs = ramp_segments(self)
        if not segs:
            return self.in_point + local * self.speed
        o = 0.0
        for a, b, s in segs:
            d = (b - a) / s
            if local <= o + d:
                return a + (local - o) * s
            o += d
        return self.out_point

    def local_at(self, src: float) -> float:
        """Inverse of src_at: seconds into the clip at which source time `src` is shown."""
        if self.still:
            return max(0.0, src - self.in_point)
        segs = ramp_segments(self)
        if not segs:
            return max(0.0, (src - self.in_point) / max(0.01, self.speed))
        o = 0.0
        for a, b, s in segs:
            if src <= b:
                return o + max(0.0, src - a) / s
            o += (b - a) / s
        return o

    def speed_at(self, local: float) -> float:
        segs = ramp_segments(self)
        if not segs:
            return 1.0 if self.still else self.speed
        o = 0.0
        for a, b, s in segs:
            o += (b - a) / s
            if local <= o:
                return s
        return segs[-1][2]

    @property
    def name(self) -> str:
        if self.kind == "adjust":
            return "Adjustment" + (f" — {self.filter}" if self.filter not in ("", "None") else "")
        if self.kind == "text":
            t = " ".join(self.text.split())
            return "T  " + (t[:40] or "Text")
        base = os.path.basename(self.reversed_from or self.stab_from or self.path)
        if base.startswith("freeze_") and self.kind == "image":
            return "Freeze frame"
        return base + ("  (reversed)" if self.reversed_from else "") + ("  (steady)" if self.stab_from else "")

    def copy(self) -> "Clip":
        return Clip(**asdict(self))


def new_group_id() -> str:
    import uuid
    return uuid.uuid4().hex[:10]


def infer_role(tr) -> str:
    """The role of a track from a project saved before tracks had roles (by its name and what is on it)."""
    if tr.kind != "video":
        return ""
    n = (tr.name or "").lower()
    kinds = {c.kind for c in tr.clips}
    if n.startswith("caption"):
        return "caption"
    if kinds == {"text"} or (not kinds and n.startswith(("text", "title"))):
        return "text"
    if n.startswith("sticker") and "text" not in kinds:
        return "sticker"
    return ""


def track_takes(tr, c) -> bool:
    """Can clip c go on track tr? Text and captions live on their own tracks; pictures and videos don't go there."""
    if tr.kind == "audio":
        return c.kind == "audio" or (c.kind == "video" and c.has_audio)
    if c.kind == "audio":
        return False
    textual = tr.role in ("text", "caption")
    if textual:
        return c.kind == "text"
    return c.kind != "text" or not tr.role and any(x.kind == "text" for x in tr.clips)


def new_track(proj, kind="video", role=""):
    """A new empty track with a fitting unused name: Video 2, Audio 1, Text, Text 2, Stickers, Captions..."""
    base = {"text": "Text", "sticker": "Stickers", "caption": "Captions"}.get(role) if kind == "video" else None
    names = {t.name for t in proj.tracks}
    if base:
        n, name = 1, base
        while name in names:
            n += 1; name = f"{base} {n}"
    else:
        label = "Video" if kind == "video" else "Audio"
        n = sum(1 for t in proj.tracks if t.kind == kind and not t.role) + (2 if kind == "video" else 1)
        name = f"{label} {n}"
        while name in names:
            n += 1; name = f"{label} {n}"
    return Track(kind=kind, name=name, role=role if kind == "video" else "")


@dataclass
class Track:
    """An extra track. Video tracks are layered over the main track (later tracks on top);
    audio tracks are mixed in. Clips on these tracks sit at a free position (`clip.start`)."""
    kind: str = "video"        # "video" | "audio"
    name: str = ""
    clips: list = field(default_factory=list)
    muted: bool = False
    hidden: bool = False
    duck: bool = False         # audio track: gets quieter under voice-overs (music tracks)
    locked: bool = False       # locked: its clips can't be selected, moved, trimmed or deleted
    role: str = ""             # video tracks: "" (videos, photos, overlays) | "text" | "caption" | "sticker"

    def end(self) -> float:
        return max((c.start + c.duration for c in self.clips), default=0.0)


@dataclass
class Project:
    clips: list = field(default_factory=list)      # the main video track
    tracks: list = field(default_factory=list)     # extra tracks
    music_path: str = ""
    music_volume: float = 0.5
    music_fade_out: float = 2.0
    music_fade_in: float = 0.0                      # seconds the music takes to come in at the start
    music_offset: float = 0.0                       # start the song this many seconds in (skip an intro)
    music_muted: bool = False
    main_volume: float = 1.0                        # the main video track's sound, on top of each clip's volume
    main_muted: bool = False
    main_hidden: bool = False                       # the main track's picture is hidden (black under the overlays)
    main_locked: bool = False
    music_locked: bool = False
    width: int = 1920
    height: int = 1080
    fps: int = 30
    markers: list = field(default_factory=list)    # marker times in seconds
    bg_fill: str = "black"                          # black | blur: what fills letterbox bars
    duck: str = "off"                               # off | voice | all: lower music under speech
    duck_level: float = 0.3                         # music volume while ducked (fraction)
    loudness: float = 0.0                           # export loudness target in LUFS (0 = off)
    sample_rate: int = 48000                        # audio sample rate of the exported file
    name: str = ""                                  # the project's title (default file name for save / export)
    media: list = field(default_factory=list)       # the media bin, in the order it's shown

    def transition_length(self, i: int) -> float:
        """Effective overlap between clip i and clip i+1 (0 for a cut)."""
        if i < 0 or i >= len(self.clips) - 1:
            return 0.0
        a, b = self.clips[i], self.clips[i + 1]
        if a.transition in ("", "none") or a.transition_duration <= 0 or b.gap_before > 1e-6:
            return 0.0
        # never let a transition eat more than half of either clip
        return max(0.0, min(a.transition_duration, a.duration / 2, b.duration / 2))

    # ---- transitions on extra video tracks: clip i blends into clip i+1 where the two overlap
    JOIN_GAP = 0.5      # clips this close (or overlapping) on a track count as joined: a transition can go there

    def track_transition_length(self, ti: int, i: int) -> float:
        """Effective transition between clip i and i+1 of video track ti: their overlap (0 for a cut)."""
        if not (0 <= ti < len(self.tracks)) or self.tracks[ti].kind != "video":
            return 0.0
        cl = self.tracks[ti].clips
        if not (0 <= i < len(cl) - 1):
            return 0.0
        a, b = cl[i], cl[i + 1]
        if a.transition in ("", "none"):
            return 0.0
        ov = a.start + a.duration - b.start
        if ov < 0.02:
            return 0.0
        return min(ov, a.duration / 2, b.duration / 2)

    def track_joins(self, ti: int) -> list:
        """Indexes i where clip i and i+1 of video track ti touch or overlap (places a transition can go)."""
        if not (0 <= ti < len(self.tracks)) or self.tracks[ti].kind != "video":
            return []
        cl = self.tracks[ti].clips
        return [i for i in range(len(cl) - 1) if cl[i + 1].start <= cl[i].start + cl[i].duration + self.JOIN_GAP]

    def track_runs(self, ti: int) -> list:
        """Clip indexes of track ti grouped into runs joined by transitions: [[0], [1, 2, 3], [4]]."""
        cl = self.tracks[ti].clips if 0 <= ti < len(self.tracks) else []
        runs = []
        for i in range(len(cl)):
            if runs and self.track_transition_length(ti, i - 1) > 0:
                runs[-1].append(i)
            else:
                runs.append([i])
        return runs

    def max_track_transition(self, ti: int, i: int) -> float:
        cl = self.tracks[ti].clips
        return max(0.0, min(cl[i].duration, cl[i + 1].duration) / 2)

    def set_track_transition(self, ti: int, i: int, kind: str, duration: float | None = None) -> float:
        """Put a transition between clip i and i+1 of track ti: clip i+1 (and the clips after it on the
        track) move so the two overlap by the transition length. Returns the length used."""
        cl = self.tracks[ti].clips
        a, b = cl[i], cl[i + 1]
        if kind in ("", "none"):
            ov = self.track_transition_length(ti, i)
            a.transition = "none"
            if ov > 0:                 # taking the transition out: the clips butt up again
                for c in cl[i + 1:]:
                    c.start += ov
            return 0.0
        a.transition = kind
        if duration is not None:
            a.transition_duration = duration
        d = max(0.05, min(a.transition_duration, self.max_track_transition(ti, i)))
        delta = (a.start + a.duration - d) - b.start
        if abs(delta) > 1e-6:
            for c in cl[i + 1:]:
                c.start = max(0.0, c.start + delta)
        return d

    def max_transition(self, i: int) -> float:
        """Longest transition the main-track join after clip i can have (half of the shorter clip)."""
        if not (0 <= i < len(self.clips) - 1):
            return 0.0
        return max(0.0, min(self.clips[i].duration, self.clips[i + 1].duration) / 2)

    def starts(self) -> list:
        out, t = [], 0.0
        for i, c in enumerate(self.clips):
            t += max(0.0, c.gap_before)
            out.append(t)
            t += c.duration - self.transition_length(i)
        return out

    @property
    def main_duration(self) -> float:
        if not self.clips:
            return 0.0
        return self.starts()[-1] + self.clips[-1].duration

    @property
    def duration(self) -> float:
        return max([self.main_duration] + [t.end() for t in self.tracks])

    def track_clips_at(self, t: float, lookahead: float = 0.0):
        """[(track_index, clip_index, clip)] on extra tracks visible at t (or starting within lookahead)."""
        out = []
        for ti, tr in enumerate(self.tracks):
            for ci, c in enumerate(tr.clips):
                if c.start - lookahead <= t < c.start + c.duration:
                    out.append((ti, ci, c))
        return out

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
        if idx < 0 or t > self.main_duration + 1e-6:
            return []
        if t < s0 - 1e-9 or (t >= s0 + self.clips[idx].duration and idx < len(self.clips) - 1):
            return []        # in an empty gap on the main track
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
        d["tracks"] = [dict(asdict(t), clips=[asdict(c) for c in t.clips]) for t in self.tracks]
        d["format"] = "clipforge-project"
        d["version"] = 1
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        known = set(Clip.__dataclass_fields__)
        def mk(c):
            return Clip(**{k: v for k, v in c.items() if k in known})
        clips = [mk(c) for c in d.get("clips", [])]
        tracks = []
        for t in d.get("tracks", []):
            tracks.append(Track(kind=t.get("kind", "video"), name=t.get("name", ""),
                                clips=[mk(c) for c in t.get("clips", [])],
                                muted=t.get("muted", False), hidden=t.get("hidden", False),
                                duck=t.get("duck", False), locked=t.get("locked", False),
                                role=t.get("role", "")))
            if "role" not in t:
                tracks[-1].role = infer_role(tracks[-1])
        p = cls(clips=clips, tracks=tracks)
        for k in ("music_path", "music_volume", "music_fade_out", "music_fade_in", "music_offset", "music_muted", "main_volume", "main_muted", "main_hidden", "main_locked", "music_locked", "width", "height", "fps", "markers", "bg_fill", "duck", "duck_level", "loudness", "sample_rate", "name", "media"):
            if k in d:
                setattr(p, k, d[k])
        return p

    def save(self, path: str):
        # write a temporary file next to it, then swap: a crash or full disk never leaves a half-written project
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f, indent=2)
                f.flush(); os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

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


def level_at(project, t: float, waves, window: float = 0.06) -> tuple:
    """How loud the mix is at timeline time t: (peak, loudness), 0..1 linear, for the level meter.

    `waves(path)` gives a file's levels (WAVE_RATE x [peak, RMS]) or None while it is still being read.
    Every clip that sounds at t counts, with its volume, its track's and the music's settings."""
    def file_level(path, src_t, gain):
        if gain <= 0 or not path:
            return 0.0, 0.0
        w = waves(path)
        if w is None or not len(w):
            return 0.0, 0.0
        a = int(max(0.0, src_t - window) * WAVE_RATE)
        b = int(src_t * WAVE_RATE) + 1
        if a >= len(w):
            return 0.0, 0.0
        seg = w[a:min(b, len(w))]
        return float(seg[:, 0].max()) * gain, float(seg[:, 1].max()) * gain

    peaks, rms = [], []

    def add(lv):
        if lv[0] > 0:
            peaks.append(lv[0]); rms.append(lv[1])

    if not project.main_muted:
        for idx, s0 in project.active_at(t):
            c = project.clips[idx]
            if c.has_audio and not c.muted and c.kind == "video":
                add(file_level(c.path, c.src_at(t - s0), c.volume * project.main_volume))
    for tr in project.tracks:
        if tr.muted:
            continue
        for c in tr.clips:
            if c.start <= t < c.start + c.duration and c.has_audio and not c.muted and c.kind in ("video", "audio"):
                add(file_level(c.path, c.src_at(t - c.start), c.volume))
    if project.music_path and not project.music_muted and t < project.duration:
        g = project.music_volume
        if project.music_fade_in > 0 and t < project.music_fade_in:
            g *= t / project.music_fade_in
        left = project.duration - t
        if project.music_fade_out > 0 and left < project.music_fade_out:
            g *= max(0.0, left / project.music_fade_out)
        add(file_level(project.music_path, t + max(0.0, getattr(project, "music_offset", 0.0)), g))
    if not peaks:
        return 0.0, 0.0
    # sounds add up: peaks can stack, loudness adds by power
    return min(1.5, sum(peaks)), min(1.5, sum(r * r for r in rms) ** 0.5)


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


_GIF_CACHE: dict = {}


def gif_delays(path: str) -> list:
    """Frame lengths (seconds) of a GIF file — more than one means it moves. [] if it isn't a GIF."""
    try:
        key = (os.path.abspath(path), os.path.getmtime(path))
    except OSError:
        return []
    if key in _GIF_CACHE:
        return _GIF_CACHE[key]
    out = []
    try:
        with open(path, "rb") as f:
            d = f.read(64 * 1024 * 1024)
        if d[:3] != b"GIF":
            raise ValueError
        i = 13
        if d[10] & 0x80:
            i += 3 * (2 << (d[10] & 7))
        delay = 0.1
        while i < len(d):
            b = d[i]
            if b == 0x3B:                      # trailer
                break
            if b == 0x21:                      # extension: graphic control holds the next frame's delay
                if d[i + 1] == 0xF9 and d[i + 2] >= 4:
                    cs = d[i + 4] | (d[i + 5] << 8)
                    delay = cs / 100.0 if cs >= 2 else 0.1   # browsers show 0/1 as 0.1 s too
                i += 2
                while i < len(d) and d[i]:
                    i += d[i] + 1
                i += 1
            elif b == 0x2C:                    # image: header, optional colour table, then data blocks
                fl = d[i + 9]
                i += 10
                if fl & 0x80:
                    i += 3 * (2 << (fl & 7))
                i += 1
                while i < len(d) and d[i]:
                    i += d[i] + 1
                i += 1
                out.append(delay)
                delay = 0.1
            else:
                break
    except (OSError, ValueError, IndexError):
        pass
    _GIF_CACHE[key] = out
    return out


def is_animated(path: str) -> bool:
    """An animated picture (a GIF with more than one frame): it plays and loops for as long as its clip lasts."""
    return bool(path) and path.lower().endswith(".gif") and len(gif_delays(path)) > 1


def gif_time(path: str, t: float) -> float:
    """Where in one loop of an animated GIF the time t falls."""
    total = sum(gif_delays(path)) or 1.0
    return max(0.0, t) % total


def media_path(c) -> str:
    """The picture file to read for c (a photo with its background removed reads the cut-out)."""
    return c.matte if c.kind == "image" and has_cutout(c) else c.path


def _fill_behind(color: str, tag: str) -> str:
    """Put a solid colour behind a picture with transparency."""
    if color == "blur":           # portrait mode: the person sharp, their own background blurred
        under = ("format=yuv420p,scale='max(2,trunc(iw/16))':'max(2,trunc(ih/16))',gblur=sigma=2,"
                 f"scale=w=iw*16:h=ih*16:flags=bicubic[fbx{tag}];[fbx{tag}][fba{tag}]scale2ref=flags=bicubic[fbc{tag}][fba2{tag}];"
                 f"[fbc{tag}][fba2{tag}]overlay=format=auto")
        return f"format=yuva420p,split[fba{tag}][fbb{tag}];[fbb{tag}]" + under
    col = _hex_to_ff(color or "#000000")
    return (f"format=yuva420p,split[fba{tag}][fbb{tag}];[fbb{tag}]format=yuv420p,"
            f"drawbox=x=0:y=0:w=iw:h=ih:color={col}:t=fill[fbc{tag}];[fbc{tag}][fba{tag}]overlay=format=auto")


def _add_input(args: list, c: Clip, fps: int, W: int = 1920, H: int = 1080, hwdec: bool = False):
    # at least two frames: a still shorter than one frame would give no picture at all, and the graph would
    # wait for it forever (the chain trims it to its real length afterwards)
    sdur = max(c.duration, 2.0 / max(1, fps))
    if c.kind == "text":
        args += ["-f", "lavfi", "-t", f"{sdur:.4f}", "-i", f"color=c=black@0.0:s={W}x{H}:r={fps},format=rgba"]
    elif c.kind == "image" and media_path(c).lower().endswith(".gif"):
        # GIFs (moving or not) go through the GIF reader, looped for as long as the clip lasts
        args += ["-stream_loop", "-1", "-t", f"{sdur:.4f}", "-i", os.path.abspath(media_path(c))]
    elif c.kind == "image":
        args += ["-loop", "1", "-framerate", str(fps), "-t", f"{sdur:.4f}", "-i", os.path.abspath(media_path(c))]
    else:
        dec = alpha_decoder(c.path) if c.kind == "video" else []
        if hwdec and c.kind == "video" and not dec:       # decode on the graphics card too (falls back by itself)
            args += ["-hwaccel", "auto"]
        args += dec
        args += ["-ss", f"{c.in_point:.4f}", "-t", f"{c.out_point - c.in_point:.4f}", "-i", os.path.abspath(c.path)]


def _text_expr(c: Clip, dur: float, centred: bool = False):
    """(alpha, x, y, fontsize) drawtext expressions for a text clip's animation.
    centred: draw around the middle of the layer (a turned title is moved to its place afterwards)."""
    G = text_group_exprs(c, dur)
    x = "w*0.5" if centred else f"w*({kf_expr(c, 'x', c.pip_x)})"
    y = "h*0.5" if centred else f"h*({kf_expr(c, 'y', c.pip_y)})"
    x += f"+w*({G['dx']})-text_w/2"
    y += f"+h*({G['dy']})-text_h/2"
    size = str(int(c.text_size))
    if has_kf(c, "scale"):
        size = f"{int(c.text_size)}*({kf_expr(c, 'scale', 1.0)})"
    if G["sc"] != "1":
        size = f"max(4,({size})*({G['sc']}))"
    alpha = G["alpha"]
    if has_kf(c, "opacity"):
        alpha = f"({alpha})*min(1,max(0,{kf_expr(c, 'opacity', c.opacity)}))"
    return alpha, x, y, size


# =========================================================================== caption / title animation
import struct as _struct
import functools as _functools


class FontMetrics:
    """Advance widths straight from a TrueType / OpenType file (cmap + hmtx), so the export can lay words
    out exactly where drawtext will draw them. No Qt, no Pillow."""

    def __init__(self, path: str):
        with open(path, "rb") as fh:
            data = fh.read()
        off = 0
        if data[:4] == b"ttcf":                       # a collection: use its first font
            off = _struct.unpack(">I", data[12:16])[0]
        n = _struct.unpack(">H", data[off + 4:off + 6])[0]
        tables = {}
        for i in range(n):
            rec = data[off + 12 + 16 * i: off + 28 + 16 * i]
            tag, _cs, toff, tlen = _struct.unpack(">4sIII", rec)
            tables[tag.decode("latin-1")] = (toff, tlen)
        head = tables["head"][0]
        self.upem = _struct.unpack(">H", data[head + 18:head + 20])[0]
        hh = tables["hhea"][0]
        self.ascender, self.descender, self.line_gap = _struct.unpack(">hhh", data[hh + 4:hh + 10])
        n_hm = _struct.unpack(">H", data[hh + 34:hh + 36])[0]
        hm = tables["hmtx"][0]
        self.adv = [_struct.unpack(">H", data[hm + 4 * i:hm + 4 * i + 2])[0] for i in range(n_hm)]
        self.cmap = self._cmap(data, tables["cmap"][0])

    @staticmethod
    def _cmap(data, base):
        n = _struct.unpack(">H", data[base + 2:base + 4])[0]
        best = None
        for i in range(n):
            pid, eid, so = _struct.unpack(">HHI", data[base + 4 + 8 * i: base + 12 + 8 * i])
            fmt = _struct.unpack(">H", data[base + so: base + so + 2])[0]
            rank = {12: 2, 4: 1}.get(fmt, 0) if (pid == 3 or pid == 0) else 0
            if rank and (best is None or rank > best[0]):
                best = (rank, base + so, fmt)
        out = {}
        if best is None:
            return out
        _r, t, fmt = best
        if fmt == 4:
            segx2 = _struct.unpack(">H", data[t + 6:t + 8])[0]
            seg = segx2 // 2
            ends = _struct.unpack(f">{seg}H", data[t + 14:t + 14 + segx2])
            starts = _struct.unpack(f">{seg}H", data[t + 16 + segx2:t + 16 + 2 * segx2])
            deltas = _struct.unpack(f">{seg}h", data[t + 16 + 2 * segx2:t + 16 + 3 * segx2])
            ro_pos = t + 16 + 3 * segx2
            ros = _struct.unpack(f">{seg}H", data[ro_pos:ro_pos + segx2])
            for s in range(seg):
                for ch in range(starts[s], min(ends[s], 0xFFFE) + 1):
                    if ros[s] == 0:
                        g = (ch + deltas[s]) & 0xFFFF
                    else:
                        p = ro_pos + 2 * s + ros[s] + 2 * (ch - starts[s])
                        g = _struct.unpack(">H", data[p:p + 2])[0]
                        if g:
                            g = (g + deltas[s]) & 0xFFFF
                    if g:
                        out[ch] = g
        else:          # format 12
            ng = _struct.unpack(">I", data[t + 12:t + 16])[0]
            for i in range(ng):
                a, b, g0 = _struct.unpack(">III", data[t + 16 + 12 * i:t + 28 + 12 * i])
                for ch in range(a, min(b, a + 70000) + 1):
                    out[ch] = g0 + ch - a
        return out

    def advance(self, text: str, size: float) -> float:
        tot = 0
        for ch in text:
            g = self.cmap.get(ord(ch), 0)
            tot += self.adv[min(g, len(self.adv) - 1)]
        return tot * size / self.upem

    def ascent(self, size: float) -> float:
        return self.ascender * size / self.upem


@_functools.lru_cache(maxsize=16)
def font_metrics(path: str):
    try:
        return FontMetrics(path)
    except Exception:
        return None


TEXT_OUTS = {"Automatic (matches the entrance)": "auto", "None (just ends)": "none", "Fade out": "fade",
             "Slide down": "slide", "Pop out": "pop", "Zoom out": "zoom", "Fly up": "fly"}
TEXT_LOOPS = {"None": "none", "Bounce": "bounce", "Pulse": "pulse", "Shake": "shake", "Float": "float"}
CAPTION_FX = {"None": "", "Karaoke (the spoken word lights up)": "karaoke",
              "Karaoke fill (spoken words stay lit)": "fill", "Word pop (words pop in as they're said)": "pop",
              "Highlight box behind the spoken word": "pill", "Bounce the spoken word": "bounce"}
EMPH_SCALE = 1.2


def _clamp01(e: str) -> str:
    return f"min(1,max(0,{e}))"


def text_group_exprs(c, dur: float) -> dict:
    """The whole title's animation as expressions of t (seconds into the clip): alpha, dx / dy (fractions of
    the frame) and a size factor — entrance, exit and loop. Only if/lt/gt/min/max/pow/sin/cos/abs and t,
    so the preview evaluates exactly the same thing (expr_fn)."""
    A = min(0.5, dur / 3)
    anim = c.text_anim
    entr = anim in ("fade", "slide", "pop") or anim in MOTION_PRESETS
    ain, dx, dy, sc = "1", [], [], []
    if entr and A > 0:
        ain = f"if(lt(t,{A:.4f}),t/{A:.4f},1)"
    if anim == "slide" and A > 0:
        dy.append(f"0.06*max(0,1-t/{A:.4f})")
    if anim == "pop" and A > 0:
        sc.append(f"(0.6+0.4*min(1,t/{A:.4f}))")
    if anim in MOTION_PRESETS and A > 0:
        mdx, mdy, msc, curve = MOTION_PRESETS[anim]
        r = f"(1-({_motion_expr(curve, _clamp01(f't/{A:.6f}'))}))"
        if mdx:
            dx.append(f"({mdx})*{r}")
        if mdy:
            dy.append(f"({mdy})*{r}")
        if msc:
            sc.append(f"(1+({msc})*{r})")
    out = getattr(c, "text_out", "auto") or "auto"
    aout = "1"
    if out == "auto":
        if entr and A > 0:
            aout = f"if(gt(t,{dur - A:.4f}),max(0,({dur:.4f}-t)/{A:.4f}),1)"
    elif out != "none":
        E_ = max(0.05, min(0.35, dur / 3))
        q = _clamp01(f"(t-{dur - E_:.4f})/{E_:.4f}")
        aout = f"(1-{q})"
        if out == "slide":
            dy.append(f"0.06*pow({q},2)")
        elif out == "fly":
            dy.append(f"(-0.12)*pow({q},2)")
        elif out == "pop":
            sc.append(f"(1-0.45*{q})")
        elif out == "zoom":
            sc.append(f"(1+0.5*{q})")
    loop = getattr(c, "text_loop", "none") or "none"
    if loop == "bounce":
        dy.append("(-0.012)*abs(sin(t*6.91150383790))")
    elif loop == "pulse":
        sc.append("(1+0.06*(0.5-0.5*cos(t*9.42477796077)))")
    elif loop == "shake":
        dx.append("0.004*sin(t*69.1150383790)")
        dy.append("0.003*sin(t*43.9822971503)")
    elif loop == "float":
        dy.append("(-0.012)*sin(t*3.14159265359)")
    return {"alpha": f"({ain})*({aout})", "dx": "+".join(dx) or "0", "dy": "+".join(dy) or "0",
            "sc": "*".join(sc) or "1"}


_EXPR_NS = {"iF": lambda a, b, c: b if a else c, "lt": lambda a, b: float(a < b), "gt": lambda a, b: float(a > b),
            "lte": lambda a, b: float(a <= b), "gte": lambda a, b: float(a >= b),
            "between": lambda x, a, b: float(a <= x <= b), "nOt": lambda a: float(not a),
            "min": min, "max": max, "pow": lambda a, b: a ** b, "abs": abs, "__builtins__": {}}


@_functools.lru_cache(maxsize=4096)
def _expr_code(expr: str):
    import re
    py = re.sub(r"\bif\(", "iF(", expr)
    py = re.sub(r"\bnot\(", "nOt(", py)
    return compile(py, "<expr>", "eval")


def expr_fn(expr: str):
    """A Python function of t for one of our ffmpeg expressions (the preview uses this, so it can't drift)."""
    code = _expr_code(expr)
    import math as _m
    ns = dict(_EXPR_NS, sin=_m.sin, cos=_m.cos, PI=_m.pi)
    return lambda t: float(eval(code, ns, {"t": t}))


def caption_words(c) -> list:
    """[(word, start, end, line)] for a word-by-word caption (evenly spread when there are no word times)."""
    lines = (c.text or "").split("\n")
    words = [(w, j) for j, ln in enumerate(lines) for w in ln.split()]
    n = len(words)
    if not n:
        return []
    d = max(0.01, c.duration)
    wt = c.word_times if c.word_times and len(c.word_times) == n else None
    out = []
    for i, (w, j) in enumerate(words):
        if wt:
            a, b = float(wt[i][0]), float(wt[i][1])
        else:
            a, b = d * i / n, d * (i + 1) / n
        out.append((w, a, b, j))
    return out


def is_word_caption(c) -> bool:
    return c.kind == "text" and bool(c.cap_fx or c.emph) and c.text_anim != "type" and bool(c.text.split())


def word_layout(c, fm) -> list:
    """Each word's place at the clip's base size: dicts with the word, its centre x and baseline y relative to
    the caption's centre (pixels), its size factor and times. fm: FontMetrics of the font (None = estimate)."""
    base = float(c.text_size)
    ws = caption_words(c)
    if not ws:
        return []
    emph = set(int(i) for i in (c.emph or []))
    adv = (lambda s, sz: fm.advance(s, sz)) if fm else (lambda s, sz: 0.56 * sz * len(s))
    asc = fm.ascent(base) if fm else 0.95 * base
    nl = max(j for _w, _a, _b, j in ws) + 1
    LH = 1.25 * base
    top = -nl * LH / 2
    out = []
    for j in range(nl):
        idx = [i for i, w in enumerate(ws) if w[3] == j]
        if not idx:
            continue
        f = [EMPH_SCALE if i in emph else 1.0 for i in idx]
        widths = [adv(ws[i][0], base * k) for i, k in zip(idx, f)]
        gap = adv(" ", base)
        total = sum(widths) + gap * (len(idx) - 1)
        x = -total / 2
        bl = top + j * LH + asc + (LH - base * 1.2) / 2
        for i, k, wd in zip(idx, f, widths):
            out.append({"i": i, "w": ws[i][0], "cx": x + wd / 2, "by": bl, "k": k, "t0": ws[i][1], "t1": ws[i][2],
                        "emph": i in emph})
            x += wd + gap
    out.sort(key=lambda d: d["i"])
    for n_, d in enumerate(out):        # a word stays "current" until the next one starts
        d["tend"] = out[n_ + 1]["t0"] if n_ + 1 < len(out) else max(c.duration, d["t1"]) + 1
    return out


def word_state_exprs(c, d) -> dict:
    """A word's own animation, as expressions of t: hl (1 = highlight colour), alpha, scale and lift (a share
    of the text size)."""
    fx = c.cap_fx
    t0, te = d["t0"], max(d["t0"] + 0.02, d["tend"] - 0.001)
    active = f"between(t,{t0:.4f},{te:.4f})"
    hl, alpha, sc, lift = "0", "1", "1", "0"
    if fx in ("karaoke", "pill", "bounce", "pop"):
        hl = active
    elif fx == "fill":
        hl = f"gte(t,{t0:.4f})"
    if fx == "pop":
        p = _clamp01(f"(t-{t0:.4f})/0.18")
        alpha = _clamp01(f"(t-{t0:.4f})/0.06")
        sc = f"(0.55+0.45*({_motion_expr('bounce', p)}))"
    if fx == "bounce":
        k = f"{_clamp01(f'(t-{t0:.4f})/0.08')}*{_clamp01(f'({te:.4f}-t)/0.08')}"
        sc = f"(1+0.2*{k})"
        lift = f"(-0.08*{k})"
    if d.get("emph"):
        hl = "1" if fx != "pill" else hl
    return {"hl": hl, "alpha": alpha, "sc": sc, "lift": lift}


def _text_chain(k: int, c: Clip, W: int, H: int, FPS: int, font_name, workdir: str, overlay: bool) -> str:
    """A text clip: transparent full-frame layer with the text drawn on it."""
    dur = c.duration
    v = [f"[{k}:v]setpts=PTS-STARTPTS,format=rgba"]
    turned = has_angle(c)
    font = find_font_file(c.font, c.bold) or font_name
    fname = None
    if font:
        fname = f"font_t{k}" + os.path.splitext(font)[1]
        if not os.path.exists(os.path.join(workdir, fname)):
            shutil.copyfile(font, os.path.join(workdir, fname))
    text = c.text if c.text.strip() else " "
    if fname:
        if c.text_anim == "type" and len(text) > 1:
            # typewriter: one drawtext per prefix, each shown for its slice of the intro
            A = min(1.2, dur / 2)
            n = len(text)
            # at most one step per frame (a long title no longer means hundreds of filters), and the
            # time windows don't overlap, so two prefixes are never drawn at once
            steps = min(n, max(1, int(A * FPS) + 1))
            op = f"min(1,max(0,{kf_expr(c, 'opacity', c.opacity)}))" if has_kf(c, "opacity") else "1"
            _a, tx, ty, tsz = _text_expr(c, dur, turned)
            for j in range(steps):
                i = 1 + round(j * (n - 1) / (steps - 1)) if steps > 1 else n
                txt = f"text{k}_{j}.txt"
                with open(os.path.join(workdir, txt), "w", encoding="utf-8") as fh:
                    fh.write(text[:i])
                t0, t1 = A * j / steps, (A * (j + 1) / steps if j < steps - 1 else dur + 1)
                v.append(_drawtext(c, fname, txt, tx, ty, tsz, op)
                         + f":enable='gte(t,{t0:.6f})*lt(t,{t1:.6f})'")
        elif is_word_caption(c):
            v.extend(_word_drawtexts(c, k, fname, font, workdir, dur, turned))
        else:
            txt = f"text{k}.txt"
            with open(os.path.join(workdir, txt), "w", encoding="utf-8") as fh:
                fh.write(text)
            alpha, x, y, size = _text_expr(c, dur, turned)
            v.append(_drawtext(c, fname, txt, x, y, size, alpha))
    if turned:
        # turn the title about its own middle, then put that middle where the title goes
        D = _even(math.hypot(W, H))
        v.append(f"pad={D}:{D}:(ow-iw)/2:(oh-ih)/2:color=black@0.0," + _rotate_filter(c, "black@0.0") + f"[trt{k}];"
                 f"color=c=black@0.0:s={W}x{H}:r={FPS},format=rgba[trc{k}];"
                 f"[trc{k}][trt{k}]overlay=x='W*({kf_expr(c, 'x', c.pip_x)})-w/2':y='H*({kf_expr(c, 'y', c.pip_y)})-h/2'"
                 f":eval=frame:shortest=1:format=auto")
    v.append(f"setsar=1,fps={FPS},format={'yuva420p' if overlay else 'yuv420p'}")
    if c.fade_in > 0:
        v.append(f"fade=t=in:st=0:d={min(c.fade_in, dur):.3f}" + (":alpha=1" if overlay else ""))
    if c.fade_out > 0:
        fo = min(c.fade_out, dur)
        v.append(f"fade=t=out:st={max(0.0, dur - fo):.3f}:d={fo:.3f}" + (":alpha=1" if overlay else ""))
    if overlay and c.opacity < 0.999 and not has_kf(c, "opacity"):
        v.append(f"colorchannelmixer=aa={max(0.0, c.opacity):.3f}")
    v.append(f"trim=duration={dur:.4f},setpts=PTS-STARTPTS")
    if overlay:
        v.append(f"setpts=PTS+{c.start:.4f}/TB")
    return ",".join(v)


def _word_drawtexts(c: Clip, k: int, fname: str, font_path: str, workdir: str, dur: float, turned: bool) -> list:
    """A word-by-word caption: one drawtext per word (two where it switches colour), all moving together."""
    lay = word_layout(c, font_metrics(font_path) if font_path else None)
    G = text_group_exprs(c, dur)
    X = "w*0.5" if turned else f"w*({kf_expr(c, 'x', c.pip_x)})"
    Y = "h*0.5" if turned else f"h*({kf_expr(c, 'y', c.pip_y)})"
    S = f"({kf_expr(c, 'scale', 1.0)})" if has_kf(c, "scale") else "1"
    SG = f"({S})*({G['sc']})"
    ga = G["alpha"]
    if has_kf(c, "opacity"):
        ga = f"({ga})*min(1,max(0,{kf_expr(c, 'opacity', c.opacity)}))"
    base = float(c.text_size)
    out = []
    for d in lay:
        st = word_state_exprs(c, d)
        txt = f"text{k}_w{d['i']}.txt"
        with open(os.path.join(workdir, txt), "w", encoding="utf-8") as fh:
            fh.write(d["w"])
        size = f"max(2,{base * d['k']:.3f}*{SG}*({st['sc']}))"
        x = f"{X}+w*({G['dx']})+({d['cx']:.3f})*{SG}-text_w/2"
        y = f"{Y}+h*({G['dy']})+({d['by']:.3f}+({st['lift']})*{base:.3f})*{SG}-max_glyph_a"
        alpha = f"({ga})*({st['alpha']})"
        norm = c.hl_color if d["emph"] else c.text_color
        pill = c.cap_fx == "pill"
        if st["hl"] == "0":
            out.append(_drawtext(c, fname, txt, x, y, size, alpha, color=norm))
        elif st["hl"] == "1":
            out.append(_drawtext(c, fname, txt, x, y, size, alpha, color=c.hl_color))
        else:
            out.append(_drawtext(c, fname, txt, x, y, size, alpha, color=norm) + f":enable='not({st['hl']})'")
            if pill:
                bw = max(4, int(base * 0.16))
                out.append(_drawtext(c, fname, txt, x, y, size, alpha, color=norm, outline=False, shadow=False,
                                     box=(c.hl_color, bw)) + f":enable='{st['hl']}'")
            else:
                out.append(_drawtext(c, fname, txt, x, y, size, alpha, color=c.hl_color) + f":enable='{st['hl']}'")
    return out


def _drawtext(c: Clip, fname, txt, x, y, size, alpha, color=None, outline=True, shadow=True, box=None) -> str:
    dt = (f"drawtext=fontfile={fname}:textfile={txt}:expansion=none:fontsize='{size}'"
          f":fontcolor={_hex_to_ff(color or c.text_color)}:x='{x}':y='{y}':alpha='{alpha}'")
    if c.outline > 0 and outline:
        dt += f":borderw={int(c.outline)}:bordercolor=black@0.85"
    if c.shadow and shadow:
        dt += ":shadowx=4:shadowy=4:shadowcolor=black@0.55"
    if box is not None:
        dt += f":box=1:boxcolor={_hex_to_ff(box[0])}:boxborderw={int(box[1])}"
    elif c.text_box:
        dt += ":box=1:boxcolor=black@0.5:boxborderw=18"
    return dt


def reverse_command(c: Clip, dest: str) -> list:
    """ffmpeg command that writes the clip's in..out range played backwards."""
    ff = find_ffmpeg()
    args = [ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-ss", f"{c.in_point:.4f}",
            "-t", f"{c.out_point - c.in_point:.4f}", "-i", os.path.abspath(c.path), "-vf", sdr_vf(c.path, "reverse")]
    if c.has_audio:
        args += ["-af", "areverse", "-c:a", "aac", "-b:a", "192k"]
    else:
        args += ["-an"]
    args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", os.path.abspath(dest)]
    return args


def reframe_crop(c, aspect: float) -> str:
    """Crop to the canvas shape around the (possibly moving) reframe centre. Uses the full source
    resolution, so the picture stays sharp."""
    RX = kf_expr(c, "rx", c.reframe_x)
    RY = kf_expr(c, "ry", c.reframe_y)
    return (f"crop=w='trunc(min(iw,ih*{aspect:.5f})/2)*2':h='trunc(min(ih,iw/{aspect:.5f})/2)*2'"
            f":x='clip(iw*({RX})-ow/2,0,iw-ow)':y='clip(ih*({RY})-oh/2,0,ih-oh)'")


def reframe_window(c, pic_aspect: float, aspect: float, local: float) -> tuple:
    """(x0, y0, w, h) of the reframe crop as fractions of the picture, at `local` seconds into the clip."""
    if pic_aspect > aspect:
        w, h = aspect / pic_aspect, 1.0
    else:
        w, h = 1.0, pic_aspect / aspect
    rx = kf_value(c, "rx", local, c.reframe_x); ry = kf_value(c, "ry", local, c.reframe_y)
    return (min(max(0.0, rx - w / 2), 1 - w), min(max(0.0, ry - h / 2), 1 - h), w, h)


STAB_LEVELS = {"Light": 10, "Medium": 25, "Strong": 50}     # frames of camera-path smoothing


def has_filter(name: str) -> bool:
    if not hasattr(has_filter, "_cache"):
        try:
            r = subprocess.run([find_ffmpeg(), "-hide_banner", "-filters"], capture_output=True, text=True,
                               timeout=30, creationflags=_NO_WINDOW)
            has_filter._cache = r.stdout
        except Exception:
            has_filter._cache = ""
    return f" {name} " in has_filter._cache


def stabilize_commands(c: Clip, dest: str, level: str = "Medium") -> list:
    """ffmpeg commands (run in order, in a scratch folder) that write a steadied copy of the clip's
    in..out range: a motion-analysis pass, then the smoothed, slightly zoomed picture."""
    ff = find_ffmpeg()
    src = ["-ss", f"{c.in_point:.4f}", "-t", f"{c.out_point - c.in_point:.4f}", "-i", os.path.abspath(c.path)]
    base = [ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-progress", "pipe:1", "-nostats"]
    enc = ["-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p"]
    enc += (["-c:a", "aac", "-b:a", "192k"] if c.has_audio else ["-an"])
    sm = STAB_LEVELS.get(level, 25)
    if has_filter("vidstabdetect"):
        shaky = {"Light": 4, "Medium": 6, "Strong": 9}.get(level, 6)
        return [base + src + ["-an", "-vf", sdr_vf(c.path, f"vidstabdetect=shakiness={shaky}:accuracy=12:result=motion.trf"),
                                     "-f", "null", "-"],
                base + src + ["-vf", sdr_vf(c.path, f"vidstabtransform=input=motion.trf:smoothing={sm}:optzoom=1:zoomspeed=0.25"
                                                ":interpol=bicubic,unsharp=5:5:0.5:3:3:0.3")] + enc + [os.path.abspath(dest)]]
    rx = {"Light": 16, "Medium": 32, "Strong": 64}.get(level, 32)
    return [base + src + ["-vf", sdr_vf(c.path, f"deshake=rx={rx}:ry={rx}:edge=mirror")] + enc + [os.path.abspath(dest)]]


def _video_chain(k: int, c: Clip, W: int, H: int, FPS: int, font_name, workdir: str, overlay: bool,
                 bg: str = "black") -> str:
    """Filter chain for input k. Main-track clips are letterboxed to WxH; overlays are scaled
    to their picture-in-picture size and keep an alpha channel."""
    dur = c.duration
    if c.kind == "text":
        return _text_chain(k, c, W, H, FPS, font_name, workdir, overlay)
    sp = 1.0 if c.kind == "image" else max(c.speed, 0.01)
    segs = ramp_segments(c)
    pts = _ramp_setpts(c, segs) if segs else f"setpts=(PTS-STARTPTS)/{sp:.5f}"
    v = [f"[{k}:v]" + pts]
    if c.kind == "video":
        tm = hdr_to_sdr(hdr_kind(c.path))
        if tm:
            v.append(tm)
    cut = has_cutout(c)
    if cut and c.kind == "video":
        # the AI matte becomes the alpha channel (timed like the picture: same trim and speed)
        mname = f"matte{k}{os.path.splitext(c.matte)[1]}"
        dst = os.path.join(workdir, mname)
        if not os.path.isfile(dst):
            try:
                os.link(c.matte, dst)
            except OSError:
                shutil.copyfile(c.matte, dst)
        sp_ = max(0.0, c.in_point - c.matte_start)
        v.append(f"format=yuva420p[mtv{k}];movie={mname}:sp={sp_:.4f},{pts},format=gray[mtm{k}];"
                 f"[mtm{k}][mtv{k}]scale2ref[mtm2{k}][mtv2{k}];[mtv2{k}][mtm2{k}]alphamerge")
    if c.rotation == 90:
        v.append("transpose=1")
    elif c.rotation == 180:
        v.append("hflip,vflip")
    elif c.rotation == 270:
        v.append("transpose=2")
    if c.flip_h:
        v.append("hflip")
    if c.cropped:
        l, r_, t_, b = (max(0.0, min(0.95, x)) for x in (c.crop_l, c.crop_r, c.crop_t, c.crop_b))
        v.append(f"crop=iw*{max(0.05, 1 - l - r_):.4f}:ih*{max(0.05, 1 - t_ - b):.4f}:iw*{l:.4f}:ih*{t_:.4f}")
    if cut and not overlay:
        v.append(_fill_behind(c.bg_color, str(k)))
    if c.reframe and not overlay:
        v.append(reframe_crop(c, W / H))
    if has_mask(c):
        v.append("format=yuv420p" if not overlay else "format=yuva420p")
        v += mask_chain(c, str(k))
    if overlay:
        # with size keyframes: work at the largest size here, animate the size at the very end
        top = max([c.pip_scale] + [k_[1] for k_ in c.keyframes.get("scale", [])]) if has_kf(c, "scale") else c.pip_scale
        bw = max(2, int(W * min(3.0, top)) // 2 * 2)
        bh = max(2, int(H * min(3.0, top)) // 2 * 2)
        v.append(f"scale={bw}:{bh}:force_original_aspect_ratio=decrease")
        v.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
        v.append(f"setsar=1,fps={FPS},format=yuva420p")
        v += _key_chain(c)
    elif bg == "blur":
        # letterbox bars filled with a blurred, zoomed copy of the picture
        v.append(f"setsar=1,split[fg{k}][bg{k}];"
                 f"[bg{k}]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                 f"scale={max(2, W // 8)}:{max(2, H // 8)},gblur=sigma=6,scale={W}:{H},eq=brightness=-0.06[bgb{k}];"
                 f"[fg{k}]scale={W}:{H}:force_original_aspect_ratio=decrease[fgs{k}];"
                 f"[bgb{k}][fgs{k}]overlay=(W-w)/2:(H-h)/2")
        v.append(f"setsar=1,fps={FPS},format=yuv420p")
    else:
        v.append(f"scale={W}:{H}:force_original_aspect_ratio=decrease")
        v.append(f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black")
        v.append(f"setsar=1,fps={FPS},format=yuv420p")
    if not overlay and has_angle(c):
        # turn the frame first, so zooming in (below) hides the corners
        v.append(_rotate_filter(c, "black"))
    if not overlay and (abs(c.zoom - 1) > 1e-3 or has_kf(c, "scale") or has_kf(c, "x") or has_kf(c, "y")):
        tv = f"on/{FPS}"
        Z = kf_expr(c, "scale", c.zoom, tv)
        PX = kf_expr(c, "x", c.pan_x, tv)
        PY = kf_expr(c, "y", c.pan_y, tv)
        # zoom in on a 2x larger frame so slow zooms don't wobble
        v.append(f"scale={W * 2}:{H * 2}:flags=bicubic")
        v.append(f"zoompan=z='max(1,{Z})':x='(iw-iw/zoom)*min(1,max(0,{PX}))':y='(ih-ih/zoom)*min(1,max(0,{PY}))'"
                 f":d=1:s={W}x{H}:fps={FPS},setsar=1,format=yuv420p")
    col = _color_chain(c, str(k), workdir, fmt="yuva420p" if overlay else "yuv420p")
    if col:
        v += col
        v.append("format=yuva420p" if overlay else "format=yuv420p")
    if c.text.strip() and font_name:
        txt = f"caption{k}.txt"
        with open(os.path.join(workdir, txt), "w", encoding="utf-8") as fh:
            fh.write(c.text)
        y = {"top": "h*0.07", "center": "(h-text_h)/2"}.get(c.text_pos, "h-text_h-h*0.07")
        dt = (f"drawtext=fontfile={font_name}:textfile={txt}:expansion=none:fontsize={int(c.text_size)}"
              f":fontcolor={_hex_to_ff(c.text_color)}:x=(w-text_w)/2:y={y}"
              f":borderw=2:bordercolor=black@0.6")
        if c.text_box:
            dt += ":box=1:boxcolor=black@0.45:boxborderw=14"
        v.append(dt)
    alpha = ":alpha=1" if overlay else ""
    if c.fade_in > 0:
        v.append(f"fade=t=in:st=0:d={min(c.fade_in, dur):.3f}{alpha}")
    if c.fade_out > 0:
        fo = min(c.fade_out, dur)
        v.append(f"fade=t=out:st={max(0.0, dur - fo):.3f}:d={fo:.3f}{alpha}")
    if overlay and has_kf(c, "opacity"):
        OP = kf_expr(c, "opacity", c.opacity, "T")
        v.append(f"geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='alpha(X,Y)*min(1,max(0,{OP}))'")
    elif overlay and c.opacity < 0.999:
        v.append(f"colorchannelmixer=aa={max(0.0, c.opacity):.3f}")
    if overlay and has_angle(c):
        v.append("format=yuva420p," + _rotate_filter(c, "black@0.0", box="fit"))
    if overlay and has_kf(c, "scale") and has_angle(c):
        # the turned box was made at the largest size: shrink it by size / largest size, every frame
        S = kf_expr(c, "scale", c.pip_scale)
        v.append(f"scale=w='max(2,trunc(iw*({S})/{min(3.0, top):.5f}/2)*2)':h=-2:eval=frame")
    elif overlay and has_kf(c, "scale"):
        S = kf_expr(c, "scale", c.pip_scale)
        # fit inside (W*S x H*S), keeping the aspect ratio; evaluated every frame
        v.append(f"scale=w='max(2,trunc(min({W}*({S}),{H}*({S})*iw/ih)/2)*2)':h=-2:eval=frame")
    v.append(f"trim=duration={dur:.4f},setpts=PTS-STARTPTS")
    if overlay:
        v.append(f"setpts=PTS+{c.start:.4f}/TB")
    return ",".join(v)


def _apply_adjust(filters: list, base_v: str, c: Clip, tag: str, workdir: str) -> str:
    """Grade the picture below an adjustment layer for its length; its opacity and fades set how much."""
    s0, s1 = c.start, c.start + c.duration
    v = [f"trim=start={s0:.4f}:end={s1:.4f}"] + adjust_chain(c, tag, workdir, "yuv420p") + ["format=yuva420p"]
    if has_kf(c, "opacity"):
        op = kf_expr(c, "opacity", c.opacity, f"(T-{s0:.4f})")
        v.append(f"geq=lum='lum(X,Y)':cb='cb(X,Y)':cr='cr(X,Y)':a='255*min(1,max(0,{op}))'")
    elif c.opacity < 0.999:
        v.append(f"colorchannelmixer=aa={max(0.0, c.opacity):.3f}")
    if c.fade_in > 0:
        v.append(f"fade=t=in:st={s0:.4f}:d={min(c.fade_in, c.duration):.3f}:alpha=1")
    if c.fade_out > 0:
        fo = min(c.fade_out, c.duration)
        v.append(f"fade=t=out:st={s1 - fo:.4f}:d={fo:.3f}:alpha=1")
    filters.append(f"{base_v}split[{tag}k][{tag}f]")
    filters.append(f"[{tag}f]" + ",".join(v) + f"[{tag}g]")
    filters.append(f"[{tag}k][{tag}g]overlay=x=0:y=0:eof_action=pass:format=auto"
                   f":enable='between(t,{s0:.4f},{s1:.4f})',format=yuv420p[{tag}o]")
    return f"[{tag}o]"


def _audio_chain(k: int, c: Clip, volume_mult: float = 1.0, delay: float = 0.0,
                 duck: str | None = None, xin: float = 0.0, xout: float = 0.0) -> str | None:
    if c.still or not c.has_audio or c.muted or (c.volume * volume_mult <= 0 and not has_kf(c, "volume")):
        return None
    dur = c.duration
    sp = max(c.speed, 0.01)
    segs = ramp_segments(c)
    if segs:      # speed ramp: each piece at its own tempo, then joined
        n = len(segs)
        outs = "".join(f"[rpa{k}_{i}]" for i in range(n))
        parts = [f"[{k}:a]asetpts=PTS-STARTPTS,aresample=48000,asplit={n}{outs}"]
        for i, (sa, sb, s) in enumerate(segs):
            parts.append(f"[rpa{k}_{i}]atrim=start={sa - c.in_point:.4f}:end={sb - c.in_point:.4f},asetpts=PTS-STARTPTS,"
                         + ",".join(_atempo_chain(s)) + f"[rpb{k}_{i}]")
        a = [";".join(parts) + ";" + "".join(f"[rpb{k}_{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1"]
    else:
        a = [f"[{k}:a]asetpts=PTS-STARTPTS"]
        if abs(sp - 1.0) > 1e-3:
            a += _atempo_chain(sp)
    a.append("aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo")
    a += clean_chain(c)
    a += fx_chain(c)
    vol = c.volume * volume_mult
    if has_kf(c, "volume"):
        a.append(f"volume='max(0,{kf_expr(c, 'volume', c.volume)})*{volume_mult:.3f}':eval=frame")
    elif abs(vol - 1.0) > 1e-3:
        a.append(f"volume={vol:.3f}")
    if duck:
        a.append(f"volume='{duck}':eval=frame")
    if c.fade_in > 0:
        a.append(f"afade=t=in:st=0:d={min(c.fade_in, dur):.3f}")
    if c.fade_out > 0:
        fo = min(c.fade_out, dur)
        a.append(f"afade=t=out:st={max(0.0, dur - fo):.3f}:d={fo:.3f}")
    if xin > 0:            # a transition on a track: the sound crossfades too
        a.append(f"afade=t=in:st=0:d={min(xin, dur):.3f}")
    if xout > 0:
        a.append(f"afade=t=out:st={max(0.0, dur - xout):.3f}:d={min(xout, dur):.3f}")
    a.append(f"apad,atrim=duration={dur:.4f},asetpts=PTS-STARTPTS")
    if delay > 0:
        a.append(f"adelay={int(round(delay * 1000))}:all=1")
    return ",".join(a)


LOUDNESS = {"Off": 0.0, "YouTube / TikTok / Instagram (−14 LUFS)": -14.0,
            "Podcast / voice (−16 LUFS)": -16.0, "TV broadcast (−23 LUFS)": -23.0}


def clean_chain(c) -> list:
    """Noise reduction / voice enhancement filters for a clip's audio."""
    a = []
    hz = int(getattr(c, "dehum", 0) or 0)
    if hz in (50, 60):                 # notch the hum and its first harmonics
        a += [f"bandreject=f={hz * k}:width_type=q:w=12" for k in (1, 2, 3, 4)]
    if c.voice_enhance:
        a.append("highpass=f=80")
    if c.denoise > 0.001:
        nr = 6 + 24 * max(0.0, min(1.0, c.denoise))
        a.append(f"afftdn=nr={nr:.1f}:nf=-45:tn=1")
    if c.voice_enhance:
        a.append("acompressor=threshold=-21dB:ratio=3:attack=8:release=180:makeup=2")
        a.append("equalizer=f=3200:t=q:w=1.1:g=3")
        a.append("alimiter=limit=0.95")
    if getattr(c, "level", False):     # quiet words up, loud ones down (works on the whole clip as it plays)
        a.append("dynaudnorm=f=250:g=15:p=0.9:m=8")
        a.append("alimiter=limit=0.97")
    return a


def listen_command(c, src_t: float, out: str, seconds: float = 8.0) -> list:
    """ffmpeg command rendering a few seconds of a clip's cleaned audio (for 'Listen')."""
    ch = ["aresample=48000"] + clean_chain(c) + fx_chain(c)
    vol = c.volume
    if abs(vol - 1) > 1e-3:
        ch.append(f"volume={vol:.3f}")
    return [find_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
            "-ss", f"{max(0.0, src_t):.3f}", "-t", f"{seconds:.2f}", "-i", os.path.abspath(c.path),
            "-vn", "-af", ",".join(ch), "-ac", "2", os.path.abspath(out)]


def build_export_command(project: Project, output: str, fmt: str = "MP4 (H.264)",
                         quality: str = "Balanced", workdir: str | None = None,
                         encoder: str = "", hevc: bool = False, target_mb: float = 0.0,
                         preview: int = 0, piece: bool = False, video_kbps: int = 0) -> tuple[list[str], str]:
    """Build the ffmpeg argument list. Returns (args, workdir).

    `piece`: render one section of a sectioned export (see export_steps): the final video codec,
    plain PCM sound and Matroska, so the sections join without re-encoding the picture.
    `video_kbps` overrides the bitrate worked out from `target_mb` (a section is shorter than the video).

    Font and caption text files are copied into `workdir` and ffmpeg runs there,
    so the filter graph never contains Windows drive-letter paths that need escaping.
    """
    if not project.clips and not any(t.clips for t in project.tracks) and not getattr(project, "_length", None):
        raise ValueError("The timeline is empty.")
    workdir = workdir or tempfile.mkdtemp(prefix="clipforge_")
    ff = find_ffmpeg()
    W, H, FPS = int(project.width), int(project.height), int(project.fps)
    W -= W % 2; H -= H % 2
    spec = FORMATS[fmt]
    audio_only = spec["v"] is None
    is_gif = fmt == "GIF"
    total = getattr(project, "_length", None) or project.duration

    all_clips = list(project.clips) + [c for t in project.tracks for c in t.clips]
    font_name = None
    if any(c.text.strip() for c in all_clips if c.kind != "text"):
        f = find_font()
        if f:
            font_name = "font" + os.path.splitext(f)[1]
            shutil.copyfile(f, os.path.join(workdir, font_name))

    args = [ff, "-hide_banner", "-nostdin", "-y"]
    filters = []
    k = 0   # next input index

    # ---------------- main track
    if project.clips:
        vlabels, alabels = [], []
        for i, c in enumerate(project.clips):
            _add_input(args, c, FPS, W, H, hwdec=bool(encoder) and HW_DECODE)
            filters.append(_video_chain(k, c, W, H, FPS, font_name, workdir, overlay=False,
                                        bg=project.bg_fill) + f"[v{i}]")
            ach = None if project.main_muted else _audio_chain(k, c, volume_mult=project.main_volume)
            if ach:
                filters.append(ach + f"[a{i}]")
            else:
                filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={c.duration:.4f},"
                               f"aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
            vlabels.append(f"[v{i}]"); alabels.append(f"[a{i}]")
            k += 1

        # Join: runs of plain cuts are concatenated, then groups are blended with xfade/acrossfade.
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
            parts, glen = [], 0.0
            for i in g:
                gap = project.clips[i].gap_before
                if gap > 1e-3:   # empty space on the main track (magnet off): black + silence
                    filters.append(f"color=c=black:s={W}x{H}:r={FPS}:d={max(gap, 2.0 / FPS):.4f},format=yuv420p,"
                                   f"setsar=1,trim=duration={gap:.4f}[gapv{i}]")
                    filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={gap:.4f},"
                                   f"aformat=sample_fmts=fltp:channel_layouts=stereo[gapa{i}]")
                    parts.append(f"[gapv{i}][gapa{i}]")
                    glen += gap
                parts.append(vlabels[i] + alabels[i])
                glen += project.clips[i].duration
            filters.append(f"{''.join(parts)}concat=n={len(parts)}:v=1:a=1[gv{g_i}r][ga{g_i}]")
            filters.append(f"[gv{g_i}r]settb=AVTB,fps={FPS}[gv{g_i}]")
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
            filters.append(f"{cv}{gv}xfade={xfade_arg(kind)}:duration={d:.4f}:offset={off:.4f}[xv{g_i}]")
            filters.append(f"{ca}{ga}acrossfade=d={d:.4f}[xa{g_i}]")
            cv, ca, clen = f"[xv{g_i}]", f"[xa{g_i}]", clen + glen - d
        main_len = project.main_duration
        if total > main_len + 1e-3:   # extra tracks run longer than the main track: pad with black/silence
            filters.append(f"{cv}tpad=stop_mode=add:stop_duration={total - main_len:.4f}:color=black[vcat]")
        else:
            filters.append(f"{cv}null[vcat]")
        filters.append(f"{ca}apad=whole_dur={total:.4f}[acat]")
    else:
        filters.append(f"color=c=black:s={W}x{H}:r={FPS}:d={total:.4f},format=yuv420p,settb=AVTB[vcat]")
        filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={total:.4f},"
                       f"aformat=sample_fmts=fltp:channel_layouts=stereo[acat]")

    # ---------------- extra tracks: overlays and audio
    base_v = "[vcat]"
    if project.main_hidden:                # hidden main track: its picture goes black, the tracks above still show
        filters.append("[vcat]drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill[vcath]")
        base_v = "[vcath]"
    mix = ["[acat]"]
    for ti, tr in enumerate(project.tracks):
        # clips joined by transitions: each becomes a full-frame transparent layer, blended with xfade
        run_of = {}
        if tr.kind == "video" and not tr.hidden:
            for run in project.track_runs(ti):
                if len(run) > 1 and all(tr.clips[j].kind in ("video", "image", "text") for j in run):
                    for j in run:
                        run_of[j] = run
        layers = {}
        for ci, c in enumerate(tr.clips):
            if tr.kind == "video" and tr.hidden:
                continue
            if tr.kind == "audio" and (tr.muted or c.still):
                continue
            tag = f"t{ti}c{ci}"
            if c.kind == "adjust":         # no input: it changes the picture made so far (the tracks below)
                if tr.kind == "video" and adjust_does_something(c) and c.duration > 0:
                    base_v = _apply_adjust(filters, base_v, c, tag, workdir)
                continue
            _add_input(args, c, FPS, W, H, hwdec=bool(encoder) and HW_DECODE)
            if ci in run_of:
                run = run_of[ci]
                cz = c.copy(); cz.start = 0.0
                filters.append(_video_chain(k, cz, W, H, FPS, font_name, workdir, overlay=True) + f"[{tag}v]")
                ox, oy = ("0", "0") if c.kind == "text" else (
                    f"'main_w*({kf_expr(c, 'x', c.pip_x, 't')})-overlay_w/2'",
                    f"'main_h*({kf_expr(c, 'y', c.pip_y, 't')})-overlay_h/2'")
                filters.append(f"color=c=black@0.0:s={W}x{H}:r={FPS}:d={c.duration:.4f},format=yuva420p[{tag}bg]")
                filters.append(f"[{tag}bg][{tag}v]overlay=x={ox}:y={oy}:eof_action=pass:format=auto,"
                               f"trim=duration={c.duration:.4f},settb=AVTB,fps={FPS},format=yuva420p[{tag}L]")
                layers[ci] = f"[{tag}L]"
                if ci == run[-1]:            # the whole run is ready: blend, then lay it over the picture
                    cur, clen = layers[run[0]], tr.clips[run[0]].duration
                    for j in run[1:]:
                        d = project.track_transition_length(ti, j - 1)
                        kind = tr.clips[j - 1].transition
                        if kind not in TRANSITION_LABEL:
                            kind = "fade"
                        xf = f"duration={d:.4f}:offset={max(0.0, clen - d):.4f}"
                        if kind in ("fadeblack", "fadewhite"):
                            # xfade would fill the transparent canvas with the colour too: blend the
                            # picture with the chosen kind but keep the outline with a plain crossfade
                            filters.append(f"{cur}split[t{ti}x{j}a][t{ti}x{j}b]")
                            filters.append(f"{layers[j]}split[t{ti}x{j}c][t{ti}x{j}d]")
                            filters.append(f"[t{ti}x{j}a][t{ti}x{j}c]xfade={xfade_arg(kind)}:{xf}[t{ti}x{j}p]")
                            filters.append(f"[t{ti}x{j}b]alphaextract[t{ti}x{j}e]")
                            filters.append(f"[t{ti}x{j}d]alphaextract[t{ti}x{j}f]")
                            filters.append(f"[t{ti}x{j}e][t{ti}x{j}f]xfade=transition=fade:{xf}[t{ti}x{j}m]")
                            filters.append(f"[t{ti}x{j}p][t{ti}x{j}m]alphamerge,format=yuva420p[t{ti}x{j}]")
                        else:
                            filters.append(f"{cur}{layers[j]}xfade={xfade_arg(kind)}:{xf}[t{ti}x{j}]")
                        cur, clen = f"[t{ti}x{j}]", clen + tr.clips[j].duration - d
                    s0 = tr.clips[run[0]].start
                    filters.append(f"{cur}setpts=PTS+{s0:.4f}/TB[t{ti}r{run[0]}]")
                    filters.append(f"{base_v}[t{ti}r{run[0]}]overlay=x=0:y=0:eof_action=pass"
                                   f":enable='between(t,{s0:.4f},{s0 + clen:.4f})'[t{ti}o{run[0]}]")
                    base_v = f"[t{ti}o{run[0]}]"
                if not tr.muted:
                    i_ = run.index(ci)
                    xin = project.track_transition_length(ti, ci - 1) if i_ > 0 else 0.0
                    xout = project.track_transition_length(ti, ci) if i_ < len(run) - 1 else 0.0
                    ach = _audio_chain(k, c, delay=c.start, xin=xin, xout=xout)
                    if ach:
                        filters.append(ach + f"[{tag}a]")
                        mix.append(f"[{tag}a]")
                k += 1
                continue
            if tr.kind == "video" and c.kind in ("video", "image", "text"):
                filters.append(_video_chain(k, c, W, H, FPS, font_name, workdir, overlay=True) + f"[{tag}v]")
                end = c.start + c.duration
                lt = f"(t-{c.start:.4f})"
                ox, oy = ("0", "0") if c.kind == "text" else (
                    f"'main_w*({kf_expr(c, 'x', c.pip_x, lt)})-overlay_w/2'",
                    f"'main_h*({kf_expr(c, 'y', c.pip_y, lt)})-overlay_h/2'")
                if has_blend(c):
                    # the clip on a see-through full frame, blended with the picture below, then laid over it
                    # through its own shape (alpha) so only where the clip is changes
                    mode = BLEND_MODES[c.blend][1]
                    tl = max(project.duration, end) + 1.0
                    filters.append(f"color=c=black@0.0:s={W}x{H}:r={FPS}:d={tl:.4f},format=yuva444p[{tag}cv]")
                    filters.append(f"[{tag}cv][{tag}v]overlay=x={ox}:y={oy}:eof_action=pass:format=auto"
                                   f":enable='between(t,{c.start:.4f},{end:.4f})',format=yuva444p,split=2[{tag}L1][{tag}L2]")
                    filters.append(f"[{tag}L2]alphaextract[{tag}A]")
                    filters.append(f"{base_v}split=2[{tag}B1][{tag}B2]")
                    filters.append(f"[{tag}B1]format=gbrp[{tag}Bg]")
                    filters.append(f"[{tag}L1]format=gbrp[{tag}Lg]")
                    # blend: the first input is "top"; overlay is decided by the base, so the base goes first
                    first, second = (f"[{tag}Bg]", f"[{tag}Lg]") if mode == "overlay" else (f"[{tag}Lg]", f"[{tag}Bg]")
                    filters.append(f"{first}{second}blend=all_mode={mode}:shortest=1,format=yuva444p[{tag}M]")
                    filters.append(f"[{tag}M][{tag}A]alphamerge[{tag}MA]")
                    filters.append(f"[{tag}B2][{tag}MA]overlay=x=0:y=0:eof_action=pass:format=auto"
                                   f":enable='between(t,{c.start:.4f},{end:.4f})'[{tag}o]")
                else:
                    filters.append(f"{base_v}[{tag}v]overlay=x={ox}"
                                   f":y={oy}:eof_action=pass"
                                   f":enable='between(t,{c.start:.4f},{end:.4f})'[{tag}o]")
                base_v = f"[{tag}o]"
            if not tr.muted:
                dk = duck_expr(project, c.start) if (tr.kind == "audio" and tr.duck) else None
                ach = _audio_chain(k, c, delay=c.start, duck=dk)
                if ach:
                    filters.append(ach + f"[{tag}a]")
                    mix.append(f"[{tag}a]")
            k += 1

    if project.music_path and os.path.isfile(project.music_path) and not getattr(project, "music_muted", False):
        args += ["-stream_loop", "-1", "-i", os.path.abspath(project.music_path)]
        mfrom = getattr(project, "_music_from", 0.0)
        mtotal = getattr(project, "_music_total", total)
        m = [f"[{k}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
             f"volume={project.music_volume:.3f}"]
        moff = max(0.0, getattr(project, "music_offset", 0.0))
        if mfrom + moff > 1e-4:            # skip the intro, and/or a piece of the timeline: the music carries on from there
            m.append(f"atrim=start={mfrom + moff:.4f},asetpts=PTS-STARTPTS")
        m.append(f"atrim=duration={total:.4f}")
        fi = max(0.0, getattr(project, "music_fade_in", 0.0))
        if fi > 1e-3 and mfrom < fi:
            m.append(f"volume='min(1,max(0,({mfrom:.4f}+t)/{fi:.4f}))':eval=frame")
        dk = duck_expr(project)
        if dk:
            m.append(f"volume='{dk}':eval=frame")
        if project.music_fade_out > 0:
            fo = min(project.music_fade_out, mtotal)
            if mfrom > 1e-4 or abs(mtotal - total) > 1e-4:
                fs = mtotal - fo - mfrom
                if fs < total:
                    m.append(f"volume='min(1,max(0,({fs + fo:.4f}-t)/{fo:.4f}))':eval=frame")
            else:
                m.append(f"afade=t=out:st={max(0.0, total - fo):.3f}:d={fo:.3f}")
        filters.append(",".join(m) + "[music]")
        mix.append("[music]")
        k += 1

    final_a = "[acat]"
    if len(mix) > 1:
        filters.append("".join(mix) + f"amix=inputs={len(mix)}:duration=first:normalize=0[amix]")
        final_a = "[amix]"
    if project.loudness < -1 and spec["a"] is not None and not preview and has_sound(project):
        filters.append(f"{final_a}loudnorm=I={project.loudness:.1f}:TP=-1.5:LRA=11,"
                       f"aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[anorm]")
        final_a = "[anorm]"
    final_v = base_v
    if base_v != "[vcat]":
        filters.append(f"{base_v}format=yuv420p[vout]")
        final_v = "[vout]"
    if is_gif:
        gw = min(W, 640)
        filters.append(f"{final_v}fps=15,scale={gw}:-2:flags=lanczos,split[g1][g2];"
                       f"[g1]palettegen=stats_mode=diff[pal];[g2][pal]paletteuse=dither=sierra2_4a[gif]")
        final_v = "[gif]"

    if preview:
        filters.append(f"{final_v}scale=-2:{min(int(preview), H)}:flags=bilinear,setsar=1,format=yuv420p[vprev]")
        args += ["-filter_complex", ";".join(filters), "-map", "[vprev]", "-map", final_a,
                 "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24", "-g", str(max(1, FPS // 2)), "-bf", "0",
                 "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
                 "-t", f"{total:.4f}", "-progress", "pipe:1", "-nostats", "-f", "matroska", os.path.abspath(output)]
        return args, workdir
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
    h26x = "libx264" in (spec["v"] or [])
    vkbps = video_kbps or (video_kbps_for_size(target_mb, total) if target_mb > 0 and not audio_only
                           and not is_gif else 0)
    if not audio_only and not is_gif:
        if encoder and h26x:
            va = gpu_args(encoder, crf)
            if hevc:
                va = [x.replace("h264_", "hevc_") for x in va] + ["-tag:v", "hvc1"]
            if vkbps:
                va = _bitrate_mode(va, vkbps)
            args += va
        elif h26x:
            args += ["-c:v", "libx265", "-tag:v", "hvc1", "-x265-params", "log-level=error"] if hevc else spec["v"]
            args += ["-preset", SPEED_PRESETS.get(quality, "medium")]
            if vkbps:
                args += ["-b:v", f"{vkbps}k", "-maxrate", f"{int(vkbps * 1.2)}k", "-bufsize", f"{vkbps * 2}k"]
            else:
                args += ["-crf", str(crf + 4 if hevc else crf)]
            args += ["-pix_fmt", "yuv420p"]
        else:
            args += spec["v"]
            args += (["-b:v", f"{vkbps}k"] if vkbps else ["-crf", str(crf + 8)]) + ["-pix_fmt", "yuv420p"]
        args += ["-r", str(FPS)]
    if piece:
        for i in range(len(args) - 1, 0, -1):     # the hvc1 tag is set when the sections are joined
            if args[i - 1] == "-tag:v":
                del args[i - 1:i + 1]
                break
        args += ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
                 "-t", f"{total:.4f}", "-progress", "pipe:1", "-nostats", "-f", "matroska", os.path.abspath(output)]
        return args, workdir
    if spec["a"] is not None:
        a = list(spec["a"])
        if vkbps and "-b:a" in a:
            a[a.index("-b:a") + 1] = f"{AUDIO_KBPS_SMALL}k"
        args += a + ["-ar", str(out_sample_rate(project, a))]
    args += spec["extra"]
    args += ["-t", f"{total:.4f}", "-progress", "pipe:1", "-nostats", os.path.abspath(output)]
    return args, workdir


def out_sample_rate(project, audio_args) -> int:
    """The exported file's sample rate (Project settings); Opus (WebM) only does 48 kHz."""
    sr = getattr(project, "sample_rate", 48000)
    if sr not in (44100, 48000) or "libopus" in audio_args:
        return 48000
    return sr


# ---- rendered preview: the timeline is rendered in short pieces (with the export engine, at preview size)
# so playback is always smooth. A piece is named by what is in it, so after an edit only the pieces that
# changed are rendered again (and undo finds the old ones).
PREVIEW_H = 540
SEG_TARGET = 6.0


def _splittable(c) -> bool:
    """Can a piece boundary fall inside this clip? (Not for speed ramps or animated titles.)"""
    return c.kind in ("video", "audio", "image") and not ramp_segments(c)


def _stateful_audio(c) -> bool:
    """Sound effects that carry over time (echo tails, adaptive noise reduction, compression)."""
    return c.kind in ("video", "audio") and c.has_audio and not c.muted and (
        c.reverb > 0.01 or bool(VOICE_FX.get(c.voice_fx)) or abs(getattr(c, "pitch", 0.0)) > 0.05 or c.denoise > 0.001 or bool(c.voice_enhance)
        or int(getattr(c, "dehum", 0) or 0) in (50, 60) or bool(getattr(c, "level", False)))


def _inside_clip_ok(c, s0: float, t: float, strict: bool) -> bool:
    """May a piece boundary fall at timeline time t, inside clip c (which starts at s0)?"""
    eps = 1e-4
    if not (s0 + eps < t < s0 + c.duration - eps):
        return True
    if not _splittable(c) or (strict and _stateful_audio(c)):
        return False
    if c.fade_in > 0 and t < s0 + min(c.fade_in, c.duration) - eps:
        return False                      # a cut would lose the rest of the fade
    if c.fade_out > 0 and t > s0 + c.duration - min(c.fade_out, c.duration) + eps:
        return False
    return True


def _cut_ok(project, t: float, starts: list, strict: bool = False) -> bool:
    eps = 1e-4
    for i in range(len(project.clips) - 1):
        d = project.transition_length(i)
        if d > 0 and starts[i + 1] - eps <= t <= starts[i + 1] + d + eps:
            return False                  # never inside a transition
    for i, c in enumerate(project.clips):
        if not _inside_clip_ok(c, starts[i], t, strict):
            return False
    for ti, tr in enumerate(project.tracks):
        for ci, c in enumerate(tr.clips):
            if not _inside_clip_ok(c, c.start, t, strict):
                return False
            d = project.track_transition_length(ti, ci)
            nb = tr.clips[ci + 1] if d > 0 else None
            if nb is not None and c.start - eps <= t <= nb.start + nb.duration + eps:
                return False              # never through clips joined by a transition on a track either
    return True


def preview_segments(project, target: float = SEG_TARGET, strict: bool = False) -> list:
    """[(a, b)] pieces covering the timeline, on whole frames, cut preferably where clips meet.
    `strict` (export): never cut through a clip whose sound effects carry over time."""
    total = project.duration
    if total <= 0:
        return []
    fps = max(1, int(project.fps))
    snap = lambda x: round(x * fps) / fps
    st = project.starts()
    edges = set()
    for i, c in enumerate(project.clips):
        edges.add(snap(st[i])); edges.add(snap(st[i] + c.duration))
    for tr in project.tracks:
        for c in tr.clips:
            edges.add(snap(c.start)); edges.add(snap(c.start + c.duration))
    edges = sorted(e for e in edges if 0 < e < total - 0.5)
    grid = [snap(k * 0.5) for k in range(1, int(total / 0.5) + 1)]
    cuts = [0.0]
    end = snap(total)
    while True:
        last = cuts[-1]
        if end - last < target * 1.5:
            break
        nxt = None
        for e in edges:                  # a clip boundary a little after the target length…
            if last + target <= e <= last + target * 1.8 and _cut_ok(project, e, st, strict):
                nxt = e; break
        if nxt is None:                  # …or a point inside a clip
            for g in grid:
                if g >= last + target and g < end - 1.0 and _cut_ok(project, g, st, strict):
                    nxt = g; break
        if nxt is None:
            break
        cuts.append(nxt)
    cuts.append(max(end, cuts[-1] + 1.0 / fps))
    return list(zip(cuts, cuts[1:]))


def _trim_copy(c, la: float, lb: float):
    """Copy of clip c showing only its local time la..lb (same picture and sound as the full clip there)."""
    cc = c.copy()
    eps = 1e-4
    if la > eps:
        cc.in_point = c.src_at(la)
        shift_keyframes(cc, -la)
        cc.fade_in = 0.0
    if lb < c.duration - eps:
        cc.out_point = c.src_at(lb)
        cc.fade_out = 0.0
        cc.transition = "none"
    return cc


def segment_project(project, a: float, b: float):
    """A project holding just timeline time a..b of `project`, starting at 0 (for rendering one piece)."""
    eps = 0.5 / max(1, int(project.fps))     # a sliver under half a frame belongs to the neighbouring piece
    sub = Project(width=project.width, height=project.height, fps=project.fps, music_path=project.music_path,
                  music_volume=project.music_volume, music_fade_out=project.music_fade_out,
                  music_fade_in=project.music_fade_in, music_offset=project.music_offset,
                  music_muted=project.music_muted, main_volume=project.main_volume,
                  main_muted=project.main_muted, main_hidden=project.main_hidden,
                  bg_fill=project.bg_fill, duck=project.duck, duck_level=project.duck_level, loudness=0.0)
    st = project.starts()
    prev = None
    for i, c in enumerate(project.clips):
        s0, e0 = st[i], st[i] + c.duration
        if e0 <= a + eps or s0 >= b - eps:
            continue
        cc = _trim_copy(c, max(a, s0) - s0, min(b, e0) - s0)
        if prev is None:
            cc.gap_before = max(0.0, s0 - a)
        elif prev != i - 1:
            cc.gap_before = max(0.0, s0 - a - sum(x.duration for x in sub.clips))
        if i + 1 < len(project.clips) and st[i + 1] >= b - eps:
            cc.transition = "none"
        sub.clips.append(cc)
        prev = i
    for tr in project.tracks:
        nt = Track(kind=tr.kind, name=tr.name, clips=[], muted=tr.muted, hidden=tr.hidden, duck=tr.duck, role=tr.role)
        for c in tr.clips:
            s0, e0 = c.start, c.start + c.duration
            if e0 <= a + eps or s0 >= b - eps:
                continue
            cc = _trim_copy(c, max(a, s0) - s0, min(b, e0) - s0)
            cc.start = max(a, s0) - a
            nt.clips.append(cc)
        sub.tracks.append(nt)
    sub._length = b - a
    sub._music_from = a
    sub._music_total = project.duration
    return sub


# ---- sectioned export: a long timeline is rendered in sections (each its own small ffmpeg graph, so memory
# stays low however many clips and transitions there are), then the sections are joined without
# re-encoding the picture; the sound is encoded once over the whole video (and loudness-matched there).
EXPORT_SECTION = 10.0


def _input_count(project) -> int:
    return len(project.clips) + sum(len(t.clips) for t in project.tracks)


def export_steps(project: Project, output: str, fmt: str = "MP4 (H.264)", quality: str = "Balanced",
                 encoder: str = "", hevc: bool = False, target_mb: float = 0.0, sections=None):
    """[(args, workdir, seconds)] ffmpeg runs that make the export, in order, and a scratch folder to delete
    afterwards (or None). Each run reports `-progress` over its own `seconds`.
    Short or simple timelines, GIFs and MP3s are one run, as before."""
    spec = FORMATS[fmt]
    total = project.duration
    segs = []
    if fmt != "GIF" and spec["v"] is not None:
        if sections is None:
            sections = total >= 30.0 or _input_count(project) >= 8
        if sections:
            segs = preview_segments(project, EXPORT_SECTION, strict=True)
    if len(segs) < 2:
        args, wd = build_export_command(project, output, fmt, quality, encoder=encoder, hevc=hevc,
                                        target_mb=target_mb)
        return [(args, wd, total)], None
    scratch = tempfile.mkdtemp(prefix="clipforge_export_")
    h26x = "libx264" in (spec["v"] or [])
    vkbps = video_kbps_for_size(target_mb, total) if target_mb > 0 else 0
    steps, parts = [], []
    for n, (a, b) in enumerate(segs):
        sub = segment_project(project, a, b)
        part = os.path.join(scratch, f"part{n:04d}.mkv")
        wd = os.path.join(scratch, f"w{n:04d}")
        os.makedirs(wd)
        args, wd = build_export_command(sub, part, fmt, quality, workdir=wd, encoder=encoder, hevc=hevc,
                                        piece=True, video_kbps=vkbps)
        steps.append((args, wd, b - a))
        parts.append(part)
    listfile = os.path.join(scratch, "parts.txt")
    with open(listfile, "w", encoding="utf-8") as f:
        for p in parts:
            f.write("file '" + os.path.basename(p) + "'\n")
    args = [find_ffmpeg(), "-hide_banner", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", "parts.txt",
            "-map", "0:v:0", "-c:v", "copy"]
    if hevc and h26x:
        args += ["-tag:v", "hvc1"]
    if spec["a"] is not None:
        args += ["-map", "0:a:0"]
        if project.loudness < -1 and has_sound(project):
            args += ["-af", f"loudnorm=I={project.loudness:.1f}:TP=-1.5:LRA=11,"
                            f"aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"]
        a = list(spec["a"])
        if vkbps and "-b:a" in a:
            a[a.index("-b:a") + 1] = f"{AUDIO_KBPS_SMALL}k"
        args += a + ["-ar", str(out_sample_rate(project, a))]
    args += spec["extra"] + ["-t", f"{total:.4f}", "-progress", "pipe:1", "-nostats", os.path.abspath(output)]
    steps.append((args, scratch, total))
    return steps, scratch


def _file_sig(path: str) -> str:
    try:
        st = os.stat(path)
        return f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        return "missing"


def segment_key(sub, height: int = PREVIEW_H) -> str:
    """Name of a rendered piece: changes whenever anything that shows or sounds in it changes."""
    import hashlib
    d = sub.to_dict()
    files = sorted({c.path for c in list(sub.clips) + [x for t in sub.tracks for x in t.clips] if c.path}
                   | {getattr(c, "matte", "") for c in list(sub.clips) + [x for t in sub.tracks for x in t.clips]
                      if getattr(c, "matte", "")} | ({sub.music_path} if sub.music_path else set()))
    extra = [height, round(sub._length, 4), [(f, _file_sig(f)) for f in files], "v1"]
    if sub.music_path:
        extra += [round(sub._music_from, 4), round(sub._music_total, 4)]
    blob = json.dumps([d, extra], sort_keys=True, default=str)
    return hashlib.sha1(blob.encode("utf-8", "replace")).hexdigest()[:20]


def preview_render_command(sub, out: str, height: int = PREVIEW_H):
    """(args, workdir) rendering one piece to a small Matroska file (H.264 + plain PCM sound,
    so the pieces join without gaps or clicks)."""
    return build_export_command(sub, out, "MP4 (H.264)", "Balanced", preview=height)


def concat_command(parts: list, out: str, listfile: str) -> list:
    with open(listfile, "w", encoding="utf-8") as f:
        for p in parts:
            f.write("file '" + os.path.abspath(p).replace("\\", "/").replace("'", "'\\''") + "'\n")
    return [find_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
            "-i", listfile, "-c", "copy", "-f", "matroska", os.path.abspath(out)]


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
