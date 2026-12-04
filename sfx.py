"""Built-in sound effects, made on the fly (no downloads, no licences): whooshes, pops, hits, risers, UI clicks…

Each effect is synthesised with numpy into a small WAV in the user's data folder the first time it is used.
No Qt here."""
from __future__ import annotations

import os
import tempfile
import wave

import numpy as np

SR = 44100
VERSION = 1          # bump when a sound changes so the cached files are made again

_rng = np.random.default_rng


def sfx_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    d = os.path.join(base, "ClipForge", "sfx", f"v{VERSION}")
    os.makedirs(d, exist_ok=True)
    return d


def _t(d):
    return np.arange(int(SR * d)) / SR


def _noise(n, seed=1):
    return _rng(seed).standard_normal(n)


def _lowpass(x, cut):
    """One-pole low-pass; `cut` may be an array (a sweeping filter)."""
    cut = np.broadcast_to(np.asarray(cut, float), x.shape)
    a = 1 - np.exp(-2 * np.pi * cut / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i in range(len(x)):       # small sounds only: fine in pure numpy/python
        acc += a[i] * (x[i] - acc)
        y[i] = acc
    return y


def _bandish(x, lo, hi):
    return _lowpass(x, hi) - _lowpass(x, lo)


def _env(t, attack, decay):
    return np.minimum(1, t / max(attack, 1e-4)) * np.exp(-np.maximum(0, t - attack) / max(decay, 1e-4))


def _sweep(f0, f1, t, d):
    f = f0 * (f1 / f0) ** (t / d)
    return np.sin(2 * np.pi * np.cumsum(f) / SR)


# ---- the sounds (each returns mono or (n, 2) stereo float in -1..1)
def whoosh(d=0.9, up=False, seed=3):
    t = _t(d)
    shape = np.sin(np.pi * np.clip(t / d, 0, 1)) ** 2
    cut = 300 + 4200 * (shape if not up else (t / d) ** 2)
    x = _bandish(_noise(len(t), seed), 120, cut) * shape
    pan = np.linspace(-0.8, 0.8, len(t))
    return np.stack([x * (1 - pan) / 2, x * (1 + pan) / 2], 1) * 2


def swish():
    t = _t(0.35)
    x = _bandish(_noise(len(t), 7), 900, 2500 + 6000 * np.sin(np.pi * t / 0.35)) * np.sin(np.pi * t / 0.35) ** 3
    return x


def pop():
    t = _t(0.18)
    return _sweep(900, 180, t, 0.18) * _env(t, 0.002, 0.035)


def click():
    t = _t(0.05)
    return (_noise(len(t), 11) * 0.4 + np.sin(2 * np.pi * 2400 * t)) * _env(t, 0.0005, 0.006)


def ding():
    t = _t(1.6)
    x = sum(a * np.sin(2 * np.pi * 1320 * m * t) * np.exp(-t * dk) for a, m, dk in
            ((1, 1, 3), (0.5, 2.76, 5), (0.25, 5.4, 8)))
    return x * _env(t, 0.002, 10)


def chime():
    t = _t(2.2)
    out = np.zeros_like(t)
    for k, f in enumerate((1047, 1319, 1568, 2093)):
        tt = np.maximum(0, t - k * 0.09)
        out += np.sin(2 * np.pi * f * tt) * np.exp(-tt * 2.5) * (t >= k * 0.09)
    return out * 0.5


def boom():
    t = _t(1.8)
    body = _sweep(90, 32, t, 1.8) * np.exp(-t * 2.2)
    thump = _lowpass(_noise(len(t), 5), 400) * np.exp(-t * 18) * 2
    return body + thump


def hit():
    t = _t(0.7)
    return (_sweep(160, 45, t, 0.7) * np.exp(-t * 6) + _bandish(_noise(len(t), 9), 200, 5000) * np.exp(-t * 25))


def riser(d=2.5):
    t = _t(d)
    g = (t / d) ** 2
    tone = _sweep(200, 1600, t, d) * 0.35 + _sweep(203, 1612, t, d) * 0.35
    air = _bandish(_noise(len(t), 13), 300, 800 + 9000 * g) * 0.8
    return (tone + air) * g


def downer(d=1.4):
    t = _t(d)
    return _sweep(1400, 60, t, d) * (1 - t / d) ** 1.5 * 0.8


def shutter():
    t = _t(0.25)
    a = _bandish(_noise(len(t), 17), 1500, 9000) * _env(t, 0.001, 0.012)
    b = np.roll(a, int(0.09 * SR)) * 0.8
    return a + b


def typing(d=1.6):
    t = _t(d)
    out = np.zeros_like(t)
    r = _rng(21)
    pos = 0.0
    while pos < d - 0.05:
        i = int(pos * SR)
        n = int(0.03 * SR)
        tt = np.arange(n) / SR
        k = _bandish(r.standard_normal(n), 1200, 7000) * np.exp(-tt * 300) * r.uniform(0.6, 1.0)
        out[i:i + n] += k[:len(out) - i]
        pos += r.uniform(0.07, 0.16)
    return out


def glitch():
    t = _t(0.6)
    r = _rng(31)
    step = int(0.03 * SR)
    out = np.zeros_like(t)
    for i in range(0, len(t), step):
        f = r.choice([220, 440, 880, 1760, 3520])
        seg = t[i:i + step]
        out[i:i + step] = np.sign(np.sin(2 * np.pi * f * seg)) * r.uniform(0.2, 0.6) * (r.random() > 0.25)
    return out * 0.6


def heartbeat():
    t = _t(1.1)
    def thump(at, amp):
        tt = np.maximum(0, t - at)
        return np.sin(2 * np.pi * 55 * tt) * np.exp(-tt * 18) * (t >= at) * amp
    return thump(0.0, 1.0) + thump(0.22, 0.7)


def coin():
    t = _t(0.5)
    f = np.where(t < 0.08, 988, 1319)
    return np.sign(np.sin(2 * np.pi * np.cumsum(f) / SR)) * 0.35 * _env(t, 0.001, 0.25)


def error():
    t = _t(0.5)
    return (np.sign(np.sin(2 * np.pi * 180 * t)) * 0.3 + np.sin(2 * np.pi * 120 * t) * 0.3) * (t < 0.45)


def success():
    t = _t(0.9)
    out = np.zeros_like(t)
    for k, f in enumerate((523, 659, 784, 1047)):
        tt = np.maximum(0, t - k * 0.08)
        out += np.sin(2 * np.pi * f * tt) * np.exp(-tt * 4) * (t >= k * 0.08)
    return out * 0.45


def tick_tock(d=2.0):
    t = _t(d)
    out = np.zeros_like(t)
    for k in range(int(d / 0.5)):
        tt = np.maximum(0, t - k * 0.5)
        out += np.sin(2 * np.pi * (2000 if k % 2 == 0 else 1500) * tt) * np.exp(-tt * 120) * (t >= k * 0.5)
    return out


# name -> (category, function, description)
EFFECTS = {
    "Whoosh": ("Transitions", whoosh, "Air rushing past — for cuts and slides"),
    "Whoosh up": ("Transitions", lambda: whoosh(0.8, True, 4), "A rising whoosh into the next shot"),
    "Long whoosh": ("Transitions", lambda: whoosh(1.6, False, 6), "A slow, wide pass"),
    "Swish": ("Transitions", swish, "A short, bright swipe"),
    "Riser": ("Transitions", riser, "Builds up tension before a reveal"),
    "Downer": ("Transitions", downer, "A falling tone — the drop after a riser"),
    "Glitch": ("Transitions", glitch, "Digital stutter for glitch cuts"),
    "Pop": ("UI & text", pop, "For text, stickers and emoji appearing"),
    "Click": ("UI & text", click, "A mouse or button click"),
    "Typing": ("UI & text", typing, "Keyboard typing under a typewriter title"),
    "Camera shutter": ("UI & text", shutter, "Photo snap — freeze frames and photos"),
    "Coin": ("UI & text", coin, "Retro game coin"),
    "Success": ("UI & text", success, "A happy little arpeggio"),
    "Error": ("UI & text", error, "A wrong-answer buzz"),
    "Ding": ("Hits & bells", ding, "A bright bell — ideas, highlights"),
    "Chime": ("Hits & bells", chime, "A sparkly four-note chime"),
    "Boom": ("Hits & bells", boom, "A deep cinematic boom"),
    "Hit": ("Hits & bells", hit, "A punchy impact for titles"),
    "Heartbeat": ("Hits & bells", heartbeat, "One heartbeat (lub-dub)"),
    "Tick tock": ("Hits & bells", tick_tock, "A clock ticking"),
}


def _write_wav(path, x):
    x = np.asarray(x, float)
    if x.ndim == 1:
        x = np.stack([x, x], 1)
    peak = float(np.abs(x).max()) or 1.0
    x = x / peak * 0.89                         # about -1 dBFS
    n = min(len(x), int(0.004 * SR))            # tiny fade in/out: no clicks at the edges
    if n:
        ramp = np.linspace(0, 1, n)[:, None]
        x[:n] *= ramp
        x[-n:] *= ramp[::-1]
    data = (x * 32767).astype("<i2").tobytes()
    tmp = path + ".part"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(data)
    os.replace(tmp, path)


def path_of(name: str) -> str:
    """The WAV for effect `name`, made the first time it's asked for."""
    if name not in EFFECTS:
        raise KeyError(name)
    safe = "".join(ch if ch.isalnum() else "_" for ch in name.lower())
    p = os.path.join(sfx_dir(), f"{safe}.wav")
    if not os.path.exists(p):
        _write_wav(p, EFFECTS[name][1]())
    return p


def categories() -> list:
    out = []
    for _n, (cat, _f, _d) in EFFECTS.items():
        if cat not in out:
            out.append(cat)
    return out
