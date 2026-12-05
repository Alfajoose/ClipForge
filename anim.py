"""Animation presets for ClipForge: one-click In / Out / Loop animations that write ordinary keyframes
(so they can be fine-tuned in the graph editor afterwards), plus the user's own saved animations.
No Qt in here."""
from __future__ import annotations

import copy
import math

import engine as E

ANIM_PROPS = ("x", "y", "scale", "opacity", "angle")
PACK_ANIMS: dict = {}          # name -> {"props": …} added by content packs (same format as capture())


def where_of(c, on_main: bool) -> str:
    if on_main:
        return "main"
    return "text" if c.kind == "text" else "pip"


def base_value(c, prop: str, where: str) -> float:
    """The value a setting has when it isn't animated."""
    if prop == "opacity":
        return c.opacity
    if prop == "angle":
        return c.angle
    if where == "main":
        return {"scale": c.zoom, "x": c.pan_x, "y": c.pan_y}[prop]
    if where == "text" and prop == "scale":
        return 1.0                       # text: "scale" multiplies the text size
    return {"scale": c.pip_scale, "x": c.pip_x, "y": c.pip_y}[prop]


def allowed(prop: str, where: str) -> bool:
    if where == "main":                  # the main picture fills the frame: no sliding, fading is the clip fade
        return prop in ("scale", "angle")
    return True


# ---- the presets: each returns {prop: [(fraction of the animation time, value, ease), ...]} for an "in"
# animation from the base values b (dict); "out" animations play an "in" backwards.
def _off(b, where):
    s = b["scale"] if where == "pip" else 0.6
    return s / 2 + 0.03


def _fade(b, w):
    return {"opacity": [(0, 0.0, "out"), (1, b["opacity"], None)]}


def _slide(dx, dy):
    def f(b, w):
        o = _off(b, w)
        out = {"opacity": [(0, 0.0, "out"), (0.35, b["opacity"], None)]}
        if dx:
            out["x"] = [(0, b["x"] + dx * (abs(b["x"] - (0 if dx < 0 else 1)) + o), "cubic_out"), (1, b["x"], None)]
        if dy:
            out["y"] = [(0, b["y"] + dy * (abs(b["y"] - (0 if dy < 0 else 1)) + o), "cubic_out"), (1, b["y"], None)]
        return out
    return f


def _pop(b, w):
    return {"scale": [(0, b["scale"] * 0.2, "back_out"), (1, b["scale"], None)],
            "opacity": [(0, 0.0, "out"), (0.4, b["opacity"], None)]}


def _zoom_in(b, w):
    if w == "main":
        return {"scale": [(0, b["scale"] * 1.5, "cubic_out"), (1, b["scale"], None)]}
    return {"scale": [(0, b["scale"] * 2.2, "cubic_out"), (1, b["scale"], None)],
            "opacity": [(0, 0.0, "out"), (0.6, b["opacity"], None)]}


def _spin_in(b, w):
    out = {"angle": [(0, b["angle"] - 360, "cubic_out"), (1, b["angle"], None)]}
    if w == "main":
        out["scale"] = [(0, b["scale"] * 2.0, "cubic_out"), (1, b["scale"], None)]
    else:
        out["scale"] = [(0, b["scale"] * 0.2, "cubic_out"), (1, b["scale"], None)]
        out["opacity"] = [(0, 0.0, "out"), (0.3, b["opacity"], None)]
    return out


def _drop(b, w):
    return {"y": [(0, -_off(b, w), "bounce_out"), (1, b["y"], None)]}


def _rise(b, w):
    return {"y": [(0, b["y"] + 0.08, "cubic_out"), (1, b["y"], None)],
            "opacity": [(0, 0.0, "out"), (1, b["opacity"], None)]}


def _swing(b, w):
    return {"angle": [(0, b["angle"] - 25, "elastic_out"), (1, b["angle"], None)],
            "opacity": [(0, 0.0, "out"), (0.25, b["opacity"], None)]}


def _blur_zoom(b, w):          # a gentle zoom-out landing (works on the main track too)
    return {"scale": [(0, b["scale"] * 1.15, "smoother"), (1, b["scale"], None)]}


IN_PRESETS = {
    "Fade in": (_fade, 0.5),
    "Slide in from left": (_slide(-1, 0), 0.6),
    "Slide in from right": (_slide(1, 0), 0.6),
    "Slide in from top": (_slide(0, -1), 0.6),
    "Slide in from bottom": (_slide(0, 1), 0.6),
    "Pop in": (_pop, 0.5),
    "Zoom in": (_zoom_in, 0.6),
    "Spin in": (_spin_in, 0.8),
    "Drop & bounce": (_drop, 0.9),
    "Rise up": (_rise, 0.6),
    "Swing in": (_swing, 0.9),
    "Settle (zoom)": (_blur_zoom, 0.8),
}
OUT_PRESETS = {n.replace(" in from ", " out to ").replace(" in", " out").replace("Rise up", "Sink down")
               .replace("Drop & bounce", "Fall away").replace("Settle (zoom)", "Push (zoom)"): v
               for n, v in IN_PRESETS.items()}
REVERSE_EASE = {"out": "in", "in": "out", "cubic_out": "cubic_in", "cubic_in": "cubic_out", "back_out": "back_in",
                "back_in": "back_out", "bounce_out": "cubic_in", "elastic_out": "back_in", "smooth": "smooth",
                "smoother": "smoother", "linear": "linear"}


def _loop_keys(dur, period, fn, ease):
    n = max(2, int(math.ceil(dur / period * 2)))
    return [(min(dur, i * period / 2), fn(i), ease) for i in range(n + 1) if i * period / 2 <= dur + 1e-6]


LOOP_PRESETS = {
    "Pulse": lambda b, w, d: {"scale": _loop_keys(d, 0.8, lambda i: b["scale"] * (1.08 if i % 2 else 1.0), "smooth")},
    "Float": lambda b, w, d: {"y": _loop_keys(d, 2.4, lambda i: b["y"] - (0.025 if i % 2 else 0.0), "smooth")},
    "Wiggle": lambda b, w, d: {"angle": _loop_keys(d, 0.3, lambda i: b["angle"] + (6 if i % 4 == 1 else -6 if i % 4 == 3 else 0),
                                                    "smooth")},
    "Shake": lambda b, w, d: {"x": _loop_keys(d, 0.12, lambda i: b["x"] + ((-1) ** i) * 0.008 * (i > 0), "linear"),
                              "y": _loop_keys(d, 0.18, lambda i: b["y"] + ((-1) ** (i // 2)) * 0.006 * (i > 0), "linear")},
    "Spin": lambda b, w, d: {"angle": [(0, b["angle"], "linear"), (d, b["angle"] + 180 * d, None)]},
    "Blink": lambda b, w, d: {"opacity": _loop_keys(d, 1.0, lambda i: b["opacity"] * (0.25 if i % 2 else 1.0), "hold")},
    "Heartbeat": lambda b, w, d: {"scale": [k for j in range(int(d / 1.0) + 1) for k in (
        (j * 1.0, b["scale"], "out"), (j * 1.0 + 0.12, b["scale"] * 1.12, "in"), (j * 1.0 + 0.24, b["scale"], "out"),
        (j * 1.0 + 0.36, b["scale"] * 1.08, "in"), (j * 1.0 + 0.5, b["scale"], "linear")) if k[0] <= d + 1e-6]},
}
LOOP_PROPS = {"Pulse": ("scale",), "Float": ("y",), "Wiggle": ("angle",), "Shake": ("x", "y"), "Spin": ("angle",),
              "Blink": ("opacity",), "Heartbeat": ("scale",)}


def _bases(c, where):
    return {p: base_value(c, p, where) for p in ANIM_PROPS}


def _value_at(c, prop, t, where):
    return E.kf_value(c, prop, t, base_value(c, prop, where))


def _put(keys_out, c, prop, where, keys, lo, hi):
    """Replace prop's keyframes in [lo, hi] by `keys` (absolute times); keep the value outside steady."""
    if c.keyframes is None:
        c.keyframes = {}
    old = sorted(c.keyframes.get(prop) or [], key=lambda k: k[0])
    if not old:      # not animated yet: hold the base value outside the animation
        bv = base_value(c, prop, where)
        old = [[0.0, bv, "linear"], [round(c.duration, 3), bv]]
    kept = [list(k) for k in old if k[0] < lo - 1e-3 or k[0] > hi + 1e-3]
    new = [[round(t, 3), round(v, 5)] + ([e] if e and e != "linear" else []) for t, v, e in keys]
    allk = sorted(kept + new, key=lambda k: k[0])
    # drop keys that sit on the same time (keep the new one)
    out = []
    for k in allk:
        if out and abs(out[-1][0] - k[0]) < 1e-3:
            out[-1] = k
        else:
            out.append(k)
    c.keyframes[prop] = out
    keys_out.append(prop)


def apply_in(c, name, length=None, on_main=False):
    fn, d0 = IN_PRESETS[name]
    w = where_of(c, on_main)
    d = min(length or d0, max(0.05, c.duration * 0.9))
    b = {p: _value_at(c, p, d + 1e-3, w) for p in ANIM_PROPS}
    done = []
    for prop, ks in fn(b, w).items():
        if not allowed(prop, w):
            continue
        _put(done, c, prop, w, [(f * d, v, e) for f, v, e in ks], 0.0, d)
    if on_main and name == "Fade in":
        c.fade_in = d; done.append("fade")
    return done


def apply_out(c, name, length=None, on_main=False):
    fn, d0 = OUT_PRESETS[name]
    w = where_of(c, on_main)
    D = c.duration
    d = min(length or d0, max(0.05, D * 0.9))
    b = {p: _value_at(c, p, D - d - 1e-3, w) for p in ANIM_PROPS}
    done = []
    for prop, ks in fn(b, w).items():
        if not allowed(prop, w):
            continue
        # play the "in" backwards: time f -> D - f*d, and each piece's ease reversed (it now belongs to the
        # key on its other side)
        rev = sorted(((D - f * d, v) for f, v, _e in ks), key=lambda x: x[0])
        eases = [e for _f, _v, e in ks][:-1][::-1]
        keys = [(t, v, REVERSE_EASE.get(eases[i], "smooth") if i < len(eases) else None)
                for i, (t, v) in enumerate(rev)]
        _put(done, c, prop, w, keys, D - d, D)
    if on_main and name == "Fade out":
        c.fade_out = d; done.append("fade")
    return done


# In, hold, then out: both ends at once (the picture rests in between)
COMBOS = {
    "Fade in & out": ("Fade in", "Fade out"),
    "Slide through (left → right)": ("Slide in from left", "Slide out to right"),
    "Slide through (right → left)": ("Slide in from right", "Slide out to left"),
    "Drop in, rise away": ("Slide in from top", "Slide out to top"),
    "Rise up & sink": ("Rise up", "Sink down"),
    "Pop in & out": ("Pop in", "Pop out"),
    "Zoom in & out": ("Zoom in", "Zoom out"),
    "Spin in & out": ("Spin in", "Spin out"),
    "Bounce in, fall away": ("Drop & bounce", "Fall away"),
    "Swing in & out": ("Swing in", "Swing out"),
}


def apply_combo(c, name, length=None, on_main=False):
    """An In at the start and an Out at the end (each at most a third of the clip, so it holds in between)."""
    i, o = COMBOS[name]
    d = min(length or IN_PRESETS[i][1], max(0.05, c.duration / 3))
    done = apply_in(c, i, d, on_main)
    done += apply_out(c, o, d, on_main)
    return list(dict.fromkeys(done))


def apply_loop(c, name, on_main=False):
    w = where_of(c, on_main)
    b = _bases(c, w)
    done = []
    for prop, ks in LOOP_PRESETS[name](b, w, c.duration).items():
        if not allowed(prop, w):
            continue
        if c.keyframes is None:
            c.keyframes = {}
        c.keyframes.pop(prop, None)
        _put(done, c, prop, w, ks, 0.0, c.duration)
    return done


def clear(c, which="all"):
    """Remove the animation: "in" (first keys), "out", or "all" keyframes of the animatable settings."""
    if not c.keyframes:
        return
    for p in ANIM_PROPS:
        c.keyframes.pop(p, None)


# ---- your own animations: keyframes stored relative to the clip's values
def capture(c, on_main=False) -> dict:
    w = where_of(c, on_main)
    out = {}
    for p in ANIM_PROPS:
        ks = (c.keyframes or {}).get(p)
        if not ks:
            continue
        b = base_value(c, p, w)
        mult = p in ("scale", "opacity") and abs(b) > 1e-6
        out[p] = [[k[0], (k[1] / b) if mult else (k[1] - b), "mul" if mult else "add"] + list(k[2:3]) for k in ks]
    return {"props": out, "len": round(c.duration, 3)}


def apply_saved(c, data, on_main=False):
    w = where_of(c, on_main)
    done = []
    for p, ks in (data.get("props") or {}).items():
        if p not in ANIM_PROPS or not allowed(p, w):
            continue
        b = base_value(c, p, w)
        new = []
        for k in ks:
            if k[0] > c.duration + 1e-3:
                continue
            v = b * k[1] if k[2] == "mul" else b + k[1]
            new.append([k[0], round(v, 5)] + list(k[3:4]))
        if new:
            c.keyframes = c.keyframes or {}
            c.keyframes[p] = new
            done.append(p)
    return done


def copy_animation(c) -> dict:
    return {p: copy.deepcopy(k) for p, k in (c.keyframes or {}).items()}


def paste_animation(c, data, scale_time=False, src_len=None):
    """Put copied keyframes on c (times beyond the clip are dropped, or stretched to fit with scale_time)."""
    f = (c.duration / src_len) if scale_time and src_len else 1.0
    c.keyframes = c.keyframes or {}
    for p, ks in data.items():
        new = [[round(k[0] * f, 3)] + list(k[1:]) for k in ks if k[0] * f <= c.duration + 1e-3]
        if new:
            c.keyframes[p] = new
        else:
            c.keyframes.pop(p, None)


# ---- beat sync ---------------------------------------------------------------------------------------------------
def _max_len(c) -> float:
    """The longest this main-track clip can be (photos: any length; ramped clips: as they are)."""
    if c.still:
        return 1e9
    if getattr(c, "ramp", "None") not in ("", "None", None):
        return c.duration
    return max(0.0, (c.src_duration - c.in_point) / max(c.speed, 0.01))


def _set_len(c, d: float):
    if c.still:
        c.out_point = c.in_point + d
    elif getattr(c, "ramp", "None") in ("", "None", None):
        c.out_point = min(c.src_duration, c.in_point + d * max(c.speed, 0.01))


def beat_fit(project, beats, every: int = 1, mode: str = "fit") -> int:
    """Put the cuts of the main track on the beat.
    mode "fit": each clip lasts `every` beats (shorter clips: as many whole beats as they have).
    mode "snap": each cut moves to the nearest beat (as far as the clip allows).
    Returns how many cuts moved."""
    beats = sorted(b for b in beats if b >= 0)
    if not beats or not project.clips:
        return 0
    moved = 0
    n = len(project.clips) if mode == "fit" else len(project.clips) - 1
    for i in range(n):
        c = project.clips[i]
        if getattr(c, "ramp", "None") not in ("", "None", None):
            continue
        st = project.starts()[i]
        tl = project.transition_length(i)
        cut = st + c.duration - tl                       # where the next clip starts
        hi = st + _max_len(c) - tl
        if mode == "fit":
            k = next((j for j, b in enumerate(beats) if b >= st - 0.02), None)
            if k is None:
                break
            k += (every if beats[k] - st <= 0.15 else every - 1)
            cand = [b for b in beats[:k + 1] if st + 0.25 < b <= hi + 1e-6]
            target = cand[-1] if cand else None
        else:
            cand = [b for b in beats if st + 0.25 < b <= hi + 1e-6]
            target = min(cand, key=lambda b: abs(b - cut)) if cand else None
        if target is None or abs(target - cut) < 1e-3:
            continue
        _set_len(c, target - st + tl)
        moved += 1
    return moved


def beat_pulse(c, beats_local, where: str, amount: float = 0.08) -> int:
    """A quick zoom pulse on every beat (beat times relative to the clip). Returns the number of pulses."""
    d = c.duration
    bs = [b for b in sorted(beats_local) if 0 <= b < d - 0.05]
    if not bs:
        return 0
    base = base_value(c, "scale", where)
    peak = base * (1 + amount)
    keys = [(0.0, base, "linear")]
    for j, b in enumerate(bs):
        nxt = bs[j + 1] if j + 1 < len(bs) else d
        back = min(b + 0.25, b + (nxt - b) * 0.6, d)
        if b > keys[-1][0] + 1e-3:
            keys.append((b, base, "linear"))
        keys[-1] = (b, peak, "cubic_out")
        keys.append((back, base, "linear"))
    if keys[-1][0] < d - 1e-3:
        keys.append((d, base, "linear"))
    _put([], c, "scale", where, keys, 0.0, d)
    return len(bs)


def ken_burns(c, zoom_out: bool = False, rng=None, amount: float = 0.2):
    """A slow zoom with a gentle drift over the whole main-track clip (photo slideshows)."""
    import random
    r = rng or random
    d = round(max(0.1, c.duration), 3)
    a, b = (1.0 + amount, 1.0) if zoom_out else (1.0, 1.0 + amount)
    x0, x1 = r.choice([(0.4, 0.6), (0.6, 0.4), (0.5, 0.5), (0.45, 0.55)])
    y0, y1 = r.choice([(0.45, 0.55), (0.55, 0.45), (0.5, 0.5)])
    kf = dict(c.keyframes or {})
    kf["scale"] = [[0.0, a], [d, b]]
    kf["x"] = [[0.0, x0], [d, x1]]
    kf["y"] = [[0.0, y0], [d, y1]]
    c.keyframes = kf
