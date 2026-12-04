"""Content packs: looks, transitions, title styles and templates, stickers, fonts and export presets that
anyone can add without writing code.

A pack is a folder (shared as a .cfpack or .zip file) with a manifest.json at its top:

    {
      "format": 1,
      "id": "my-pack",                 (letters, digits and dashes; the folder name when left out)
      "name": "My pack", "version": "1.0", "author": "Me", "description": "What's inside",
      "looks":        [{"name": "Bleach", "filter": "eq=saturation=0.5:contrast=1.3", "lut": "luts/x.cube"}],
      "transitions":  [{"name": "Diamond", "shape": "abs(x-0.5)+abs(y-0.5)", "softness": 0.06}],
      "text_styles":  [{"name": "Gold", "text_color": "#ffd84a", "text_size": 110, "outline": 4}],
      "text_templates": [{"name": "Two lines", "items": [{"text": "TOP", "pip_y": 0.4, "dur": 3}, ...]}],
      "stickers":     [{"name": "Badge", "image": "stickers/badge.png"}],
      "fonts":        [{"family": "My Font", "regular": "fonts/My.ttf", "bold": "fonts/My-Bold.ttf"}],
      "export_presets": [{"name": "X / Twitter", "format": "MP4 (H.264)", "resolution": "720p  (1280×720)",
                          "fps": 30, "quality": "Balanced"}]
    }

Packs never run code. Looks may only use colour filters that work on each pixel on its own (so the live
preview is exactly what is exported); transitions are a maths formula of the pixel position, turned into
both the export filter and the preview by ClipForge itself. Files are only read from inside the pack.
"""
from __future__ import annotations

import ast
import json
import math
import os
import re
import shutil
import tempfile
import zipfile

import engine as E

FORMAT = 1
MANIFEST = "manifest.json"
PACK_EXT = (".cfpack", ".zip")
ALLOWED_FILES = (".json", ".cube", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ttf", ".otf", ".txt", ".md")
MAX_PACK_BYTES = 200 * 1024 * 1024
MAX_FILES = 2000


def user_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    d = os.path.join(base, "ClipForge", "packs")
    os.makedirs(d, exist_ok=True)
    return d


def builtin_dir() -> str:
    import sys
    root = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "assets", "packs")


class PackError(Exception):
    pass


# --------------------------------------------------------------------------- looks: colour filters only
# per-pixel colour filters: their result for a pixel depends only on that pixel, which is what lets the live
# preview (a colour lookup table made with the same filters) match the export exactly
LOOK_FILTERS = {"eq", "curves", "colorbalance", "colorchannelmixer", "hue", "colorlevels", "colortemperature",
                "vibrance", "selectivecolor", "lutrgb", "lutyuv", "exposure", "monochrome", "negate",
                "colorize", "huesaturation", "colorcontrast"}
_TIME_WORDS = {"t", "n", "T", "pos", "frame", "time", "random", "N"}


def _split_unquoted(s: str, sep: str) -> list:
    out, cur, q = [], [], False
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            cur.append(s[i:i + 2]); i += 2; continue
        if ch == "'":
            q = not q
        if ch == sep and not q:
            out.append("".join(cur)); cur = []
        else:
            cur.append(ch)
        i += 1
    if q:
        raise PackError("a quote (') is not closed")
    out.append("".join(cur))
    return out


def check_look_filter(chain: str) -> str:
    """The filter chain if it only uses allowed per-pixel colour filters, else PackError."""
    chain = (chain or "").strip()
    if not chain:
        return ""
    if len(chain) > 2000:
        raise PackError("the filter is too long")
    bare = re.sub(r"'[^']*'", "", chain)
    if any(ch in bare for ch in "[];"):
        raise PackError("only a simple chain of filters is allowed (no [labels] or ';')")
    for part in _split_unquoted(chain, ","):
        part = part.strip()
        name, _, args = part.partition("=")
        name = name.strip()
        if name not in LOOK_FILTERS:
            raise PackError(f"filter “{name}” isn't allowed in a look (allowed: {', '.join(sorted(LOOK_FILTERS))})")
        for opt in _split_unquoted(args, ":") if args else []:
            key, eq, val = opt.partition("=")
            if eq and "file" in key.lower():
                raise PackError(f"“{name}” may not read files (option {key})")
            if not eq and "file" in opt.lower():
                raise PackError(f"“{name}” may not read files")
            words = set(re.findall(r"[A-Za-z_]+", val if eq else opt))
            if words & _TIME_WORDS:
                raise PackError(f"“{name}” may not change over time (uses {', '.join(sorted(words & _TIME_WORDS))})")
    return chain


def try_look_filter(chain: str) -> str | None:
    """Run the chain on one tiny frame: None if FFmpeg accepts it, else its error message."""
    if not chain:
        return None
    import subprocess
    try:
        r = subprocess.run([E.find_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-f", "lavfi",
                            "-i", "color=c=0x806040:s=32x18:d=0.04", "-frames:v", "1", "-vf", chain,
                            "-f", "null", "-"], capture_output=True, timeout=20, creationflags=E._NO_WINDOW)
    except Exception as ex:
        return str(ex)
    if r.returncode != 0:
        return (r.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:][0] if r.stderr else "FFmpeg refused it"
    return None


# --------------------------------------------------------------------------- transitions: a shape formula
_FUNCS = {  # name: (arity, ffmpeg template, numpy function)
    "sin": (1, "sin({0})", "sin"), "cos": (1, "cos({0})", "cos"), "tan": (1, "tan({0})", "tan"),
    "abs": (1, "abs({0})", "abs"), "sqrt": (1, "sqrt(max({0},0))", None), "exp": (1, "exp({0})", "exp"),
    "log": (1, "log(max({0},1e-9))", None), "floor": (1, "floor({0})", "floor"), "ceil": (1, "ceil({0})", "ceil"),
    "atan": (1, "atan({0})", "arctan"),
    "min": (2, "min({0},{1})", "minimum"), "max": (2, "max({0},{1})", "maximum"), "pow": (2, "pow({0},{1})", None),
    "atan2": (2, "atan2({0},{1})", "arctan2"), "hypot": (2, "hypot({0},{1})", "hypot"),
    "mod": (2, "mod({0},{1})", None), "lt": (2, "lt({0},{1})", None), "gt": (2, "gt({0},{1})", None),
    "step": (2, "gte({1},{0})", None),
    "clip": (3, "clip({0},{1},{2})", None), "where": (3, "if({0},{1},{2})", None),
    "mix": (3, "(({0})+(({1})-({0}))*({2}))", None),
}
_NAMES = {"x": "(X/W)", "y": "(Y/H)", "aspect": "(W/H)", "pi": "PI", "e": "E"}


class Shape:
    """A transition's reveal formula f(x, y) in 0..1: the new clip appears where f < progress."""

    def __init__(self, src: str):
        src = (src or "").strip()
        if not src or len(src) > 600:
            raise PackError("the shape formula is empty or too long")
        try:
            self.tree = ast.parse(src.replace("^", "**"), mode="eval").body
        except SyntaxError as ex:
            raise PackError(f"the shape formula can't be read: {ex.msg}")
        self._check(self.tree)
        self.ff = self._ff(self.tree)

    def _check(self, n, depth=0):
        if depth > 60:
            raise PackError("the shape formula is nested too deeply")
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod)):
            self._check(n.left, depth + 1); self._check(n.right, depth + 1)
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            self._check(n.operand, depth + 1)
        elif isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            pass
        elif isinstance(n, ast.Name) and n.id in _NAMES:
            pass
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and not n.keywords:
            if len(n.args) != _FUNCS[n.func.id][0]:
                raise PackError(f"{n.func.id}() takes {_FUNCS[n.func.id][0]} value(s)")
            for a in n.args:
                self._check(a, depth + 1)
        else:
            raise PackError("the shape formula may only use numbers, x, y, aspect, pi, + - * / ^ % and "
                            + ", ".join(sorted(_FUNCS)))

    def _ff(self, n) -> str:
        if isinstance(n, ast.BinOp):
            a, b = self._ff(n.left), self._ff(n.right)
            if isinstance(n.op, ast.Pow):
                return f"pow({a},{b})"
            if isinstance(n.op, ast.Mod):
                return f"mod({a},{b})"
            return f"({a}{ {ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.Div: '/'}[type(n.op)] }{b})"
        if isinstance(n, ast.UnaryOp):
            return f"(-{self._ff(n.operand)})" if isinstance(n.op, ast.USub) else self._ff(n.operand)
        if isinstance(n, ast.Constant):
            return repr(float(n.value))
        if isinstance(n, ast.Name):
            return _NAMES[n.id]
        f = _FUNCS[n.func.id]
        return f[1].format(*[self._ff(a) for a in n.args])

    def values(self, w: int, h: int):
        """f(x, y) on a w×h grid (numpy), clipped to 0..1."""
        import numpy as np
        ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)
        env = {"x": xs / w, "y": ys / h,  # same sampling as ffmpeg (X/W)
                "aspect": float(w) / h, "pi": math.pi, "e": math.e}
        with np.errstate(all="ignore"):
            v = self._np(self.tree, env, np)
        v = np.broadcast_to(np.asarray(v, dtype=np.float64), (h, w))
        return np.clip(np.nan_to_num(v, nan=0.0, posinf=1.0, neginf=0.0), 0.0, 1.0).astype(np.float32)

    def _np(self, n, env, np):
        if isinstance(n, ast.BinOp):
            a, b = self._np(n.left, env, np), self._np(n.right, env, np)
            op = type(n.op)
            if op is ast.Add: return a + b
            if op is ast.Sub: return a - b
            if op is ast.Mult: return a * b
            if op is ast.Div: return a / b
            if op is ast.Pow: return np.power(np.asarray(a, dtype=np.float64), b)
            return np.where(b == 0, 0.0, a - b * np.trunc(a / np.where(b == 0, 1, b)))      # ffmpeg's mod
        if isinstance(n, ast.UnaryOp):
            v = self._np(n.operand, env, np)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.Constant):
            return float(n.value)
        if isinstance(n, ast.Name):
            return env[n.id]
        name = n.func.id
        a = [self._np(x, env, np) for x in n.args]
        if name == "sqrt": return np.sqrt(np.maximum(a[0], 0))
        if name == "log": return np.log(np.maximum(a[0], 1e-9))
        if name == "pow": return np.power(np.asarray(a[0], dtype=np.float64), a[1])
        if name == "mod": return np.where(a[1] == 0, 0.0, a[0] - a[1] * np.floor(a[0] / np.where(a[1] == 0, 1, a[1])))
        if name == "lt": return (np.asarray(a[0]) < a[1]).astype(np.float64)
        if name == "gt": return (np.asarray(a[0]) > a[1]).astype(np.float64)
        if name == "step": return (np.asarray(a[1]) >= a[0]).astype(np.float64)
        if name == "clip": return np.clip(a[0], a[1], a[2])
        if name == "where": return np.where(np.asarray(a[0]) != 0, a[1], a[2])
        if name == "mix": return a[0] + (np.asarray(a[1]) - a[0]) * a[2]
        return getattr(np, _FUNCS[name][2])(a[0], *a[1:])


class PackTransition:
    def __init__(self, shape: Shape, softness: float):
        self.shape = shape
        self.soft = max(0.002, min(0.5, float(softness)))
        self._grid = {}

    def xfade_expr(self) -> str:
        """xfade transition=custom:expr — A where the shape hasn't been reached yet, B where it has."""
        s = self.soft
        F = f"clip({self.shape.ff},0,1)"
        th = f"((1-P)*{1 + s:.5f}-{s / 2:.5f})"
        S = f"clip(({th}-{F})/{s:.5f}+0.5,0,1)"
        # No st()/ld(): xfade runs the expression on several threads that share those registers.
        expr = f"A+(B-A)*{S}"
        return expr.replace(",", "\\,").replace(";", "\\;")

    def amount(self, p: float, w: int = 320, h: int = 180):
        """How much of the new clip shows at progress p, per pixel (numpy float 0..1) — same maths as the export."""
        import numpy as np
        key = (w, h)
        if key not in self._grid:
            self._grid[key] = self.shape.values(w, h)
        F = self._grid[key]
        s = self.soft
        th = p * (1 + s) - s / 2
        return np.clip((th - F) / s + 0.5, 0.0, 1.0)


# --------------------------------------------------------------------------- registry
LOADED: list = []          # every Pack found, enabled or not
_ADDED = {"looks": [], "transitions": [], "styles": [], "templates": [], "stickers": [], "fonts": [], "presets": [],
          "animations": []}

TEXT_KEYS = {"text": str, "text_color": str, "text_size": (int, float), "outline": (int, float), "shadow": bool,
             "text_box": bool, "text_anim": str, "pip_x": (int, float), "pip_y": (int, float), "font": str,
             "bold": bool, "angle": (int, float)}
TEMPLATE_KEYS = dict(TEXT_KEYS, at=(int, float), dur=(int, float), sticker=str, pip_scale=(int, float))
TEXT_ANIMS = {"none", "fade", "slide", "pop", "type"}


class Pack:
    def __init__(self, path: str, builtin: bool):
        self.path, self.builtin = path, builtin
        self.id = os.path.basename(path.rstrip("/\\"))
        self.name, self.version, self.author, self.description = self.id, "", "", ""
        self.enabled = True
        self.errors: list = []
        self.contents: dict = {}
        self.items: dict = {}         # what it added, by kind (shown in the pack gallery)
        self.manifest: dict = {}

    def summary(self) -> str:
        parts = [f"{n} {k}" for k, n in self.contents.items() if n]
        return ", ".join(parts) or "nothing usable"

    def file(self, rel) -> str:
        """A file inside the pack (never outside it)."""
        if not isinstance(rel, str) or not rel or os.path.isabs(rel) or ".." in re.split(r"[\\/]", rel):
            raise PackError(f"bad file name {rel!r}")
        p = os.path.normpath(os.path.join(self.path, rel))
        if not p.startswith(os.path.normpath(self.path) + os.sep) or not os.path.isfile(p):
            raise PackError(f"file {rel!r} is missing from the pack")
        if not p.lower().endswith(ALLOWED_FILES):
            raise PackError(f"file {rel!r} isn't a kind of file packs may use")
        return p


def read_manifest(path: str) -> dict:
    mp = os.path.join(path, MANIFEST)
    try:
        with open(mp, encoding="utf-8") as f:
            m = json.load(f)
    except FileNotFoundError:
        raise PackError("there is no manifest.json in it")
    except (OSError, ValueError) as ex:
        raise PackError(f"manifest.json can't be read: {ex}")
    if not isinstance(m, dict):
        raise PackError("manifest.json must be a { … } object")
    if int(m.get("format", 1)) > FORMAT:
        raise PackError("this pack needs a newer ClipForge")
    if not isinstance(m.get("name", ""), str) or not m.get("name", "").strip():
        raise PackError("the manifest needs a \"name\"")
    pid = m.get("id") or os.path.basename(path.rstrip("/\\"))
    if not isinstance(pid, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", pid):
        raise PackError("the pack \"id\" may only use letters, digits, dots, dashes and underscores")
    m["id"] = pid
    return m


def _items(m, key):
    v = m.get(key, [])
    if not isinstance(v, list):
        raise PackError(f"\"{key}\" must be a list")
    return v


def _name(it, taken, pack) -> str:
    n = it.get("name") if isinstance(it, dict) else None
    if not isinstance(n, str) or not n.strip() or len(n) > 48:
        raise PackError("every item needs a short \"name\"")
    n = n.strip()
    return n if n not in taken else f"{n} ({pack.name})"


def _text_settings(d, keys, what) -> dict:
    out = {}
    for k, v in d.items():
        if k == "name" or k == "items":
            continue
        if k not in keys:
            raise PackError(f"{what}: unknown setting “{k}”")
        if not isinstance(v, keys[k]) or (keys[k] != bool and isinstance(v, bool)):
            raise PackError(f"{what}: “{k}” has the wrong type")
        if k == "text_color" and not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            raise PackError(f"{what}: text_color must look like #ffcc00")
        if k == "text_anim" and v not in TEXT_ANIMS:
            raise PackError(f"{what}: text_anim must be one of {', '.join(sorted(TEXT_ANIMS))}")
        if k == "text_size" and not 8 <= v <= 600:
            raise PackError(f"{what}: text_size must be 8–600")
        if k in ("pip_x", "pip_y") and not -0.5 <= v <= 1.5:
            raise PackError(f"{what}: {k} must be about 0–1")
        out[k] = v
    return out


def _register(pack: Pack, m: dict):
    """Add one pack's content to the app (raises PackError on the first bad item, adding nothing of it)."""
    import ui_base as B
    import dialogs as D
    staged = {k: [] for k in _ADDED}
    for it in _items(m, "looks"):
        n = _name(it, E.FILTERS, pack)
        chain = check_look_filter(it.get("filter", ""))
        lut = pack.file(it["lut"]) if it.get("lut") else ""
        if lut and not lut.lower().endswith(".cube"):
            raise PackError(f"look “{n}”: the LUT must be a .cube file")
        if not chain and not lut:
            raise PackError(f"look “{n}” needs a \"filter\" or a \"lut\"")
        staged["looks"].append((n, chain, lut))
    for it in _items(m, "transitions"):
        n = _name(it, E.TRANSITIONS, pack)
        try:
            tr = PackTransition(Shape(it.get("shape", "")), it.get("softness", 0.06))
        except (TypeError, ValueError):
            raise PackError(f"transition “{n}”: softness must be a number")
        except PackError as ex:
            raise PackError(f"transition “{n}”: {ex}")
        kind = "pk_" + re.sub(r"[^a-z0-9]+", "_", f"{pack.id}_{it['name']}".lower()).strip("_")
        staged["transitions"].append((n, kind, tr))
    for it in _items(m, "text_styles"):
        n = _name(it, B.TEXT_PRESETS, pack)
        staged["styles"].append((n, _text_settings(it, TEXT_KEYS, f"text style “{n}”")))
    for it in _items(m, "text_templates"):
        n = _name(it, B.TEXT_TEMPLATES, pack)
        rows = it.get("items")
        if not isinstance(rows, list) or not rows or len(rows) > 12:
            raise PackError(f"template “{n}” needs 1–12 \"items\"")
        staged["templates"].append((n, [_text_settings(r, TEMPLATE_KEYS, f"template “{n}”") for r in rows
                                        if isinstance(r, dict)]))
    for it in _items(m, "stickers"):
        n = _name(it, {s[0] for s in B.STICKERS}, pack)
        p = pack.file(it.get("image", ""))
        if not p.lower().endswith((".png", ".webp", ".jpg", ".jpeg", ".gif")):
            raise PackError(f"sticker “{n}” must be a .png, .webp, .jpg or (moving) .gif picture")
        staged["stickers"].append((n, p))
    for it in _items(m, "fonts"):
        if not isinstance(it, dict):
            raise PackError("each font is { \"regular\": … }")
        reg = pack.file(it.get("regular", ""))
        bold = pack.file(it["bold"]) if it.get("bold") else reg
        for f in (reg, bold):
            if not f.lower().endswith((".ttf", ".otf")):
                raise PackError("fonts must be .ttf or .otf files")
        staged["fonts"].append((it.get("family"), reg, bold))
    for it in _items(m, "export_presets"):
        n = _name(it, D.EXPORT_PRESETS, pack)
        fmt, res, q = it.get("format"), it.get("resolution"), it.get("quality", "Balanced")
        fps = it.get("fps")
        if fmt not in E.FORMATS:
            raise PackError(f"export preset “{n}”: format must be one of {', '.join(E.FORMATS)}")
        if res is not None and res not in B.RESOLUTIONS:
            m_ = re.fullmatch(r"\s*(\d+)\s*[x×]\s*(\d+)\s*", str(res))
            hit = [k for k, v in B.RESOLUTIONS.items() if m_ and v == (int(m_.group(1)), int(m_.group(2)))]
            if not hit:
                raise PackError(f"export preset “{n}”: unknown resolution {res!r}")
            res = hit[0]
        if fps is not None and fps not in (15, 24, 25, 30, 50, 60):
            raise PackError(f"export preset “{n}”: fps must be 15, 24, 25, 30, 50 or 60")
        if q not in E.QUALITY:
            raise PackError(f"export preset “{n}”: quality must be one of {', '.join(E.QUALITY)}")
        staged["presets"].append((n, (fmt, res, fps, q)))

    import anim as A
    for it in _items(m, "animations"):
        n = _name(it, A.PACK_ANIMS, pack)
        props = it.get("props")
        if not isinstance(props, dict) or not props:
            raise PackError(f"animation “{n}” needs \"props\": {{\"scale\": [[time, value, \"mul\"], …]}}")
        clean = {}
        for p, ks in props.items():
            if p not in A.ANIM_PROPS:
                raise PackError(f"animation “{n}”: unknown setting {p!r} (use {', '.join(A.ANIM_PROPS)})")
            if not isinstance(ks, list) or not ks or len(ks) > 400:
                raise PackError(f"animation “{n}”: {p} needs a list of keyframes")
            rows = []
            for k in ks:
                if not (isinstance(k, list) and len(k) >= 3 and all(isinstance(v, (int, float)) for v in k[:2])
                        and k[2] in ("mul", "add") and (len(k) < 4 or E.key_ease([0, 0, k[3]]) == k[3])):
                    raise PackError(f"animation “{n}”: each keyframe is [time, value, \"mul\" or \"add\", ease]")
                rows.append([float(k[0]), float(k[1]), k[2]] + list(k[3:4]))
            clean[p] = rows
        staged["animations"].append((n, {"props": clean}))

    # everything checked: now add it
    for n, chain, lut in staged["looks"]:
        E.FILTERS[n] = chain
        if lut:
            E.PACK_LOOK_LUTS[n] = lut
    for n, kind, tr in staged["transitions"]:
        E.TRANSITIONS[n] = kind
        E.TRANSITION_LABEL[kind] = n
        E.PACK_TRANSITIONS[kind] = tr
    for n, st in staged["styles"]:
        B.TEXT_PRESETS[n] = st
    for n, rows in staged["templates"]:
        B.TEXT_TEMPLATES[n] = rows
    for n, p in staged["stickers"]:
        B.PACK_STICKERS[n] = p
        B.STICKERS.append((n, None, "#ffffff"))
    for fam, reg, bold in staged["fonts"]:
        fam = _add_font(fam, reg, bold)
        if fam:
            staged.setdefault("font_names", []).append(fam)
    for n, preset in staged["presets"]:
        D.EXPORT_PRESETS[n] = preset
        D.PACK_PRESETS.append(n)
    for n, data in staged["animations"]:
        A.PACK_ANIMS[n] = data
    for k in _ADDED:
        _ADDED[k] += [x[0] for x in staged[k]]
    pack.items = {"looks": [x[0] for x in staged["looks"]], "transitions": [(x[0], x[1]) for x in staged["transitions"]],
                  "text styles": [x[0] for x in staged["styles"]], "templates": [x[0] for x in staged["templates"]],
                  "stickers": [x[0] for x in staged["stickers"]], "fonts": list(staged.get("font_names", [])),
                  "export presets": [x[0] for x in staged["presets"]],
                  "animations": [x[0] for x in staged["animations"]]}
    pack.contents = {"looks": len(staged["looks"]), "transitions": len(staged["transitions"]),
                     "text styles": len(staged["styles"]), "templates": len(staged["templates"]),
                     "stickers": len(staged["stickers"]), "fonts": len(staged["fonts"]),
                     "export presets": len(staged["presets"]), "animations": len(staged["animations"])}


def _add_font(family, regular, bold) -> str | None:
    try:
        from PySide6.QtGui import QFontDatabase
        fid = QFontDatabase.addApplicationFont(regular)
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        if bold != regular:
            QFontDatabase.addApplicationFont(bold)
    except Exception:
        fams = []
    fam = family if isinstance(family, str) and family.strip() else (fams[0] if fams else None)
    if not fam:
        return None
    E.TEXT_FONTS[fam] = (regular, bold)
    return fam


def disabled_ids(settings) -> set:
    v = settings.value("packs_disabled", []) if settings is not None else []
    if isinstance(v, str):
        v = [v]
    return {x for x in (v or []) if isinstance(x, str)}


def scan() -> list:
    """Every pack folder: built-in ones first, then the user's (sorted by name)."""
    out = []
    for root, builtin in ((builtin_dir(), True), (user_dir(), False)):
        if not os.path.isdir(root):
            continue
        for d in sorted(os.listdir(root), key=str.lower):
            p = os.path.join(root, d)
            if os.path.isdir(p) and not d.startswith("."):
                out.append(Pack(p, builtin))
    return out


_BASE = None   # the registries as they were before any pack was added


def _snapshot():
    import ui_base as B
    import dialogs as D
    return (dict(E.FILTERS), dict(E.PACK_LOOK_LUTS), dict(E.TRANSITIONS), dict(E.TRANSITION_LABEL),
            dict(E.PACK_TRANSITIONS), dict(B.TEXT_PRESETS), dict(B.TEXT_TEMPLATES), dict(B.PACK_STICKERS),
            list(B.STICKERS), dict(E.TEXT_FONTS), dict(D.EXPORT_PRESETS), list(D.PACK_PRESETS),
            {k: list(v) for k, v in _ADDED.items()}, dict(__import__("anim").PACK_ANIMS))


def _restore(saved):
    import ui_base as B
    import dialogs as D
    _restore_dict(E.FILTERS, saved[0]); _restore_dict(E.PACK_LOOK_LUTS, saved[1])
    _restore_dict(E.TRANSITIONS, saved[2]); _restore_dict(E.TRANSITION_LABEL, saved[3])
    _restore_dict(E.PACK_TRANSITIONS, saved[4]); _restore_dict(B.TEXT_PRESETS, saved[5])
    _restore_dict(B.TEXT_TEMPLATES, saved[6]); _restore_dict(B.PACK_STICKERS, saved[7])
    B.STICKERS[:] = saved[8]; _restore_dict(E.TEXT_FONTS, saved[9]); _restore_dict(D.EXPORT_PRESETS, saved[10])
    D.PACK_PRESETS[:] = saved[11]
    for k, v in saved[12].items():
        _ADDED[k] = list(v)
    if len(saved) > 13:
        _restore_dict(__import__("anim").PACK_ANIMS, saved[13])


def load_all(settings=None, log=None) -> list:
    """Find and register every enabled pack, before the window is built. Calling it again starts from the
    built-in content, so nothing is added twice."""
    global _BASE
    if _BASE is None:
        _BASE = _snapshot()
    else:
        _restore(_BASE)
    LOADED.clear()
    off = disabled_ids(settings)
    seen = set()
    for pack in scan():
        try:
            m = read_manifest(pack.path)
            pack.manifest = m
            pack.id = m["id"]
            pack.name = m["name"].strip()[:60]
            pack.version = str(m.get("version", ""))[:20]
            pack.author = str(m.get("author", ""))[:60]
            pack.description = str(m.get("description", ""))[:400]
            if pack.id in seen:
                raise PackError(f"another pack already uses the id “{pack.id}”")
            seen.add(pack.id)
            pack.enabled = pack.id not in off
            if pack.enabled:
                _register(pack, m)
        except PackError as ex:
            pack.errors.append(str(ex))
            if log:
                log(f"pack {pack.path}: {ex}")
        except Exception as ex:        # a broken pack must never stop ClipForge from starting
            pack.errors.append(f"couldn't be loaded: {ex}")
            if log:
                log(f"pack {pack.path}: {ex!r}")
        LOADED.append(pack)
    if log:
        log("packs: " + (", ".join(f"{p.id}{'' if p.enabled else ' (off)'}{' !' if p.errors else ''}"
                                     for p in LOADED) or "none"))
    return LOADED


# --------------------------------------------------------------------------- install / remove
def _unpack(src: str, tmp: str) -> str:
    """Copy or extract a pack into tmp; returns the folder that holds manifest.json."""
    if os.path.isdir(src):
        dst = os.path.join(tmp, "p")
        total, count = 0, 0
        for r, _ds, fs in os.walk(src):
            for f in fs:
                total += os.path.getsize(os.path.join(r, f)); count += 1
        if total > MAX_PACK_BYTES or count > MAX_FILES:
            raise PackError("the pack is too big")
        shutil.copytree(src, dst, ignore=lambda d, names: [n for n in names if not os.path.isdir(os.path.join(d, n))
                                                            and not n.lower().endswith(ALLOWED_FILES)])
        return dst
    if not zipfile.is_zipfile(src):
        raise PackError("that isn't a pack (.cfpack / .zip) or a pack folder")
    dst = os.path.join(tmp, "p")
    os.makedirs(dst)
    with zipfile.ZipFile(src) as z:
        infos = z.infolist()
        if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_PACK_BYTES:
            raise PackError("the pack is too big")
        for i in infos:
            name = i.filename.replace("\\", "/")
            if i.is_dir():
                continue
            parts = [p for p in name.split("/") if p not in ("", ".")]
            if not parts or ".." in parts or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                raise PackError(f"the pack has a bad file path ({i.filename})")
            if not parts[-1].lower().endswith(ALLOWED_FILES):
                continue                 # only the kinds of files packs use are copied
            out = os.path.join(dst, *parts)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(i) as fi, open(out, "wb") as fo:
                shutil.copyfileobj(fi, fo)
    # a zip of the folder itself: the manifest is one level down
    if not os.path.isfile(os.path.join(dst, MANIFEST)):
        subs = [d for d in os.listdir(dst) if os.path.isdir(os.path.join(dst, d))]
        if len(subs) == 1 and os.path.isfile(os.path.join(dst, subs[0], MANIFEST)):
            return os.path.join(dst, subs[0])
    return dst


def check_pack(path: str) -> tuple:
    """(manifest, Pack, problems) for a pack folder, checked like at start-up but without adding anything
    (and each look's filter is tried in FFmpeg)."""
    m = read_manifest(path)
    pack = Pack(path, False)
    pack.name, pack.id = m["name"], m["id"]
    problems = []
    saved = _snapshot()
    try:
        _register(pack, m)
    finally:   # put everything back: a new pack is used after the restart
        _restore(saved)
    for it in m.get("looks", []):
        err = try_look_filter(it.get("filter", "")) if isinstance(it, dict) else None
        if err:
            problems.append(f"look “{it.get('name')}”: FFmpeg can't use the filter ({err})")
    return m, pack, problems


def _restore_dict(live: dict, saved: dict):
    live.clear(); live.update(saved)


def install(src: str, replace: bool = False) -> tuple:
    """Install a pack file or folder into the user's packs. Returns (pack id, name, replaced?).
    Raises PackError (with a message for people) when it can't be used."""
    tmp = tempfile.mkdtemp(prefix="clipforge_pack_")
    try:
        folder = _unpack(src, tmp)
        m, _pack, problems = check_pack(folder)
        if problems:
            raise PackError("; ".join(problems))
        if any(p.builtin and p.id == m["id"] for p in scan_ids()):
            raise PackError(f"“{m['id']}” is the id of a pack that comes with ClipForge — pick another id")
        dst = os.path.join(user_dir(), m["id"])
        existed = os.path.exists(dst)
        if existed and not replace:
            raise FileExistsError(m["id"])
        if existed:
            shutil.rmtree(dst)
        shutil.copytree(folder, dst)
        return m["id"], m["name"], existed
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def scan_ids() -> list:
    out = []
    for p in scan():
        try:
            p.id = read_manifest(p.path)["id"]
        except PackError:
            pass
        out.append(p)
    return out


def remove(pack: Pack):
    if pack.builtin:
        raise PackError("packs that come with ClipForge can be switched off, not removed")
    shutil.rmtree(pack.path)


def make_template(name: str = "My pack") -> str:
    """A ready-to-edit pack folder in the user's packs (switched on after a restart)."""
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "my-pack"
    pid, k = base, 2
    while os.path.exists(os.path.join(user_dir(), pid)):
        pid = f"{base}-{k}"; k += 1
    d = os.path.join(user_dir(), pid)
    os.makedirs(d)
    manifest = {
        "format": FORMAT, "id": pid, "name": name, "version": "1.0", "author": "", "description": "My own looks and titles",
        "looks": [{"name": "Soft warm", "filter": "colorbalance=rm=0.05:bm=-0.05,eq=saturation=1.1:contrast=0.95"}],
        "transitions": [{"name": "Diamond", "shape": "abs(x-0.5)+abs(y-0.5)", "softness": 0.05}],
        "text_styles": [{"name": "Gold title", "text_color": "#ffd84a", "text_size": 120, "outline": 5,
                         "shadow": True, "text_anim": "pop"}],
    }
    with open(os.path.join(d, MANIFEST), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    return d


def export_pack(folder: str, out: str):
    """Zip a pack folder into a .cfpack file to share."""
    read_manifest(folder)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for r, _ds, fs in os.walk(folder):
            for f in fs:
                if f.lower().endswith(ALLOWED_FILES):
                    full = os.path.join(r, f)
                    z.write(full, os.path.relpath(full, folder).replace(os.sep, "/"))
