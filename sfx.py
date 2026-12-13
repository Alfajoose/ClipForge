"""Sound effects: the bundled library (assets/sfx, 120 original sounds), a few made on the fly with numpy,
and the user's own sounds ("My sounds", copied into their data folder).

The made-on-the-fly ones are written as small WAVs in the user's data folder the first time they're used.
No Qt here."""
from __future__ import annotations

import json
import os
import shutil
import sys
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
    "Whoosh": ("Whooshes", whoosh, "Air rushing past — for cuts and slides"),
    "Whoosh up": ("Whooshes", lambda: whoosh(0.8, True, 4), "A rising whoosh into the next shot"),
    "Long whoosh": ("Whooshes", lambda: whoosh(1.6, False, 6), "A slow, wide pass"),
    "Swish": ("Whooshes", swish, "A short, bright swipe"),
    "Riser": ("Risers & sweeps", riser, "Builds up tension before a reveal"),
    "Downer": ("Risers & sweeps", downer, "A falling tone — the drop after a riser"),
    "Glitch": ("Digital & glitch", glitch, "Digital stutter for glitch cuts"),
    "Pop": ("Comedy & social", pop, "For text, stickers and emoji appearing"),
    "Click": ("Clicks & foley", click, "A mouse or button click"),
    "Typing": ("Clicks & foley", typing, "Keyboard typing under a typewriter title"),
    "Camera shutter": ("Clicks & foley", shutter, "Photo snap — freeze frames and photos"),
    "Coin": ("Notifications & UI", coin, "Retro game coin"),
    "Success": ("Notifications & UI", success, "A happy little arpeggio"),
    "Error": ("Notifications & UI", error, "A wrong-answer buzz"),
    "Ding": ("Notifications & UI", ding, "A bright bell — ideas, highlights"),
    "Chime": ("Notifications & UI", chime, "A sparkly four-note chime"),
    "Boom": ("Impacts", boom, "A deep cinematic boom"),
    "Hit": ("Impacts", hit, "A punchy impact for titles"),
    "Heartbeat": ("Clicks & foley", heartbeat, "One heartbeat (lub-dub)"),
    "Tick tock": ("Clicks & foley", tick_tock, "A clock ticking"),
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


MY = "My sounds"
AUDIO_EXT = (".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac", ".opus", ".wma")
CATEGORY_ORDER = (MY, "Whooshes", "Impacts", "Risers & sweeps", "Notifications & UI", "Clicks & foley",
                  "Comedy & social", "Digital & glitch", "Stingers & reveals", "Ambience")
_LIB = None


def lib_dir() -> str:
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "assets", "sfx")


def library() -> dict:
    """name -> {category, file, duration, tags} for the bundled sounds."""
    global _LIB
    if _LIB is None:
        _LIB = {}
        try:
            with open(os.path.join(lib_dir(), "catalog.json"), encoding="utf-8") as f:
                for e in json.load(f).get("effects", []):
                    if os.path.exists(os.path.join(lib_dir(), e["file"])):
                        _LIB[e["name"]] = e
        except (OSError, ValueError, KeyError):
            pass
    return _LIB


def my_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    d = os.path.join(base, "ClipForge", "my_sounds")
    os.makedirs(d, exist_ok=True)
    return d


GENERIC_DIRS = {"wav", "wavs", "mp3", "mp3s", "audio", "sounds", "sound", "sfx", "files", "ogg", "flac"}


def _group_dir(group: str) -> str:
    safe = "".join(ch for ch in group if ch not in '<>:"/\\|?*').strip(" .") or "Sounds"
    d = os.path.join(my_dir(), safe)
    os.makedirs(d, exist_ok=True)
    return d


def my_sounds() -> dict:
    """name -> file for the user's own sounds. Loose files are "stem"; sounds in a group folder are "Group/stem"."""
    out = {}
    root = my_dir()
    for f in sorted(os.listdir(root), key=str.lower):
        full = os.path.join(root, f)
        if os.path.isfile(full) and f.lower().endswith(AUDIO_EXT):
            out[os.path.splitext(f)[0]] = full
    for g in sorted(os.listdir(root), key=str.lower):
        gd = os.path.join(root, g)
        if os.path.isdir(gd):
            for f in sorted(os.listdir(gd), key=str.lower):
                if f.lower().endswith(AUDIO_EXT) and os.path.isfile(os.path.join(gd, f)):
                    out[f"{g}/{os.path.splitext(f)[0]}"] = os.path.join(gd, f)
    gone = _pending()
    if gone:
        out = {n: f for n, f in out.items() if os.path.abspath(f) not in gone}
    return out


def my_groups() -> list:
    return sorted({n.split("/", 1)[0] for n in my_sounds() if "/" in n}, key=str.lower)


def _same_file(a, b) -> bool:
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            x, y = fa.read(1 << 16), fb.read(1 << 16)
            if x != y:
                return False
            if not x:
                return True


# ---- "sounds like": the same sound cut from different videos is never byte-identical, so compare how it sounds
_FP_SR = 8000
_FP_EDGES = np.unique(np.geomspace(2, 128, 17).astype(int))
SAME_SOUND = 0.90          # similarity above which two sounds are the same sound
SAME_SOUND_NAMED = 0.85    # …or above this when their names mostly agree
_FP_MEM = {}
LAST_SKIPPED = []          # (file, name it duplicates) from the last add_*


def _decode(path) -> np.ndarray:
    """Mono float32 at 8 kHz."""
    if path.lower().endswith(".wav"):
        try:
            with wave.open(path, "rb") as w:
                ch, sw, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
                if sw == 2:
                    x = np.frombuffer(w.readframes(n), "<i2").astype(np.float32) / 32768
                    x = x.reshape(-1, ch).mean(1)
                    k = max(1, sr // _FP_SR)
                    x = x[: len(x) // k * k].reshape(-1, k).mean(1)
                    sr_k = sr / k
                    return np.interp(np.arange(0, len(x) / sr_k, 1 / _FP_SR) * sr_k,
                                     np.arange(len(x)), x).astype(np.float32)
        except (wave.Error, EOFError, ValueError):
            pass
    import subprocess
    import engine
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run([engine.find_ffmpeg(), "-v", "error", "-i", path, "-ac", "1", "-ar", str(_FP_SR),
                        "-f", "f32le", "-"], capture_output=True, creationflags=flags, timeout=120)
    return np.frombuffer(r.stdout, np.float32)


def fingerprint(path):
    """A small picture of how a sound sounds (log band energies, 32 ms steps), or None if it's too short."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (os.path.abspath(path), st.st_size, int(st.st_mtime))
    if key in _FP_MEM:
        return _FP_MEM[key]
    f = None
    try:
        x = _decode(path)
        if len(x) >= 400 and np.abs(x).max() > 0:
            pk = np.abs(x).max()
            idx = np.nonzero(np.abs(x) > pk * 0.03)[0]
            x = x[idx[0]: idx[-1] + 1]
            n = len(x) // 256
            if n >= 3:
                fr = x[: n * 256].reshape(n, 256) * np.hanning(256)
                mag = np.abs(np.fft.rfft(fr, axis=1)) ** 2
                bands = np.stack([mag[:, a:b].sum(1) for a, b in zip(_FP_EDGES[:-1], _FP_EDGES[1:])], 1)
                f = np.log1p(bands / (bands.max() or 1) * 1e4)
                f = ((f - f.mean()) / (f.std() or 1)).astype(np.float32)
    except Exception:       # noqa: BLE001 — an unreadable file just has no fingerprint
        f = None
    _FP_MEM[key] = f
    return f


def similarity(a, b) -> float:
    if a is None or b is None:
        return 0.0
    la, lb = len(a), len(b)
    if max(la, lb) > 1.35 * min(la, lb) + 4:
        return 0.0
    best = 0.0
    for off in range(-6, 7):
        A, B = a[max(0, off):], b[max(0, -off):]
        L = min(len(A), len(B))
        if L < 0.7 * max(la, lb):
            continue
        u, v = A[:L].ravel(), B[:L].ravel()
        u, v = u - u.mean(), v - v.mean()
        best = max(best, float(np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-9)))
    return best


def _words(name: str) -> set:
    import re
    return {w for w in re.findall(r"[a-z0-9]+", _pretty(name.rpartition("/")[2]).lower()) if not w.isdigit()}


def _take(name: str):
    """("slap", 2) for "022_slap_2": numbered takes of one sound."""
    import re
    m = re.match(r"(.*?)[\s_-]*(\d{1,2})$", _pretty(name.rpartition("/")[2]).lower())
    return (m.group(1).strip(), int(m.group(2))) if m and m.group(1).strip() else None


def same_sound(fa, fb, name_a="", name_b="") -> bool:
    s = similarity(fa, fb)
    ta, tb = _take(name_a), _take(name_b)
    if ta and tb and ta[0] == tb[0] and ta[1] != tb[1]:
        return s >= 0.97                    # "Slap 1" / "Slap 2": different takes unless really identical
    if s >= SAME_SOUND:
        return True
    wa, wb = _words(name_a), _words(name_b)
    return s >= SAME_SOUND_NAMED and bool(wa) and len(wa & wb) / len(wa | wb) > 0.5


def _fingerprints(paths, progress=None) -> dict:
    """Fingerprints for many files at once (several at a time); progress(done, total) on this thread."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    out, todo = {}, list(dict.fromkeys(paths))
    with ThreadPoolExecutor(max_workers=max(2, min(8, (os.cpu_count() or 4)))) as ex:
        futs = {ex.submit(fingerprint, p): p for p in todo}
        for k, fu in enumerate(as_completed(futs), 1):
            out[futs[fu]] = fu.result()
            if progress:
                progress(k, len(todo))
    return out


def add_my(paths, group: str | None = None, progress=None, skip_alike=True) -> list:
    """Copy audio files into My sounds, or into their own group (a folder) when `group` is given.
    A sound you already have — the same file, or one that sounds the same — isn't added again: its existing
    name is returned instead (and noted in LAST_SKIPPED). Returns the names."""
    del LAST_SKIPPED[:]
    added = []
    dest_dir = _group_dir(group) if group else my_dir()
    paths = [p for p in paths if p.lower().endswith(AUDIO_EXT) and os.path.isfile(p)]
    have = my_sounds()
    fps = _fingerprints(list(have.values()) + paths, progress) if skip_alike else {}
    known = [(n, f, fps.get(f)) for n, f in have.items()]
    for p in paths:
        same = next((n for n, f, _fp in known if _same_file(f, p)), None)
        if same is None and skip_alike and fps.get(p) is not None:
            same = next((n for n, _f, fp in known
                         if same_sound(fps[p], fp, os.path.splitext(os.path.basename(p))[0], n)), None)
        if same is not None:
            LAST_SKIPPED.append((p, same))
        if same is None:
            stem, ext = os.path.splitext(os.path.basename(p))
            dest, k = os.path.join(dest_dir, stem + ext), 2
            while os.path.exists(dest):
                dest = os.path.join(dest_dir, f"{stem} ({k}){ext}"); k += 1
            shutil.copyfile(p, dest)          # its time = when it was added (used to keep the first of duplicates)
            same = os.path.splitext(os.path.relpath(dest, my_dir()).replace(os.sep, "/"))[0]
            known.append((same, dest, fps.get(p)))
        if same not in added:
            added.append(same)
    return added


def find_duplicates(progress=None) -> list:
    """Sounds in My sounds that are copies of another one: [(extra name, the one it copies)]."""
    have = my_sounds()
    fps = _fingerprints(list(have.values()), progress)
    keep, extra = [], []
    def added_at(item):
        try:
            return os.stat(item[1]).st_mtime
        except OSError:
            return 0
    for n, f in sorted(have.items(), key=added_at):        # the one added first is the one kept
        same = next((k for k, kf, kfp in keep if _same_file(kf, f) or same_sound(fps.get(f), kfp, n, k)), None)
        if same is None:
            keep.append((n, f, fps.get(f)))
        else:
            extra.append((n, same))
    return extra


def remove_duplicates(progress=None) -> list:
    dups = find_duplicates(progress)
    for n, _same in dups:
        remove_my(n)
    return dups


def _group_name(path: str) -> str:
    """A readable group name for a folder or zip ("…/Meme-Sounds/WAV" -> "Meme Sounds")."""
    import re
    p = os.path.abspath(path).rstrip("\\/")
    stem = os.path.basename(p)
    if os.path.isfile(p) or stem.lower().endswith(".zip"):
        stem = os.path.splitext(stem)[0]
    if stem.lower() in GENERIC_DIRS and os.path.dirname(p):
        stem = os.path.basename(os.path.dirname(p))
    stem = re.sub(r"^[0-9a-f]{8}[-_]", "", stem)              # an id some downloads put in front
    stem = re.sub(r"(?:[_ ]\(?\d\)?|\s\(\d+\))$", "", stem)        # "name_1", "name (2)": copies
    return _pretty(stem.replace("ClipForge-", "").replace("ClipForge ", ""))


def _grouped(root: str, files: list, fallback: str) -> dict:
    """group -> files. A folder holding several packs (sub-folders) gives one group per pack."""
    def pack_of(f):
        parts = [q for q in os.path.relpath(os.path.dirname(f), root).replace(os.sep, "/").split("/")
                 if q not in ("", ".") and q.lower() not in GENERIC_DIRS]
        return parts
    tops = {tuple(pack_of(f)) for f in files}
    common = os.path.commonprefix([list(t) for t in tops]) if tops else []
    out = {}
    for f in files:
        rest = pack_of(f)[len(common):]
        g = _group_name(rest[0]) if rest else (_group_name(common[-1]) if common else fallback)
        out.setdefault(g, []).append(f)
    return out


def _add_tree(root: str, fallback: str, progress=None) -> list:
    files = []
    for dp, _dn, fn in os.walk(root):
        files += [os.path.join(dp, f) for f in fn if f.lower().endswith(AUDIO_EXT) and "__MACOSX" not in dp]
    files.sort(key=lambda q: q.lower())
    groups = _grouped(root, files, fallback)
    if len(groups) == 1:                       # one pack: name it after what the user picked
        groups = {fallback: files}
    skipped, names = [], []
    for g, fs in groups.items():
        names += add_my(fs, g, progress)
        skipped += LAST_SKIPPED
    LAST_SKIPPED[:] = skipped
    return names


def add_folder(folder: str, group: str | None = None, progress=None) -> list:
    """Every sound in a folder as a group named after it (several packs inside: one group each)."""
    if group:
        files = sorted((os.path.join(dp, f) for dp, _d, fn in os.walk(folder) for f in fn), key=str.lower)
        return add_my(files, group, progress)
    return _add_tree(folder, _group_name(folder), progress)


def add_zip(path: str, group: str | None = None, progress=None) -> list:
    """Every sound inside a .zip as a group named after the zip (several packs inside: one group each)."""
    import zipfile
    tmp = tempfile.mkdtemp(prefix="clipforge_sounds_")
    try:
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                name = info.filename.replace("\\", "/")
                if info.is_dir() or not name.lower().endswith(AUDIO_EXT) or "__MACOSX" in name:
                    continue
                parts = [q for q in name.split("/")[:-1] if q not in ("", ".", "..") and ":" not in q]
                out = os.path.join(tmp, *parts, os.path.basename(name))     # inside tmp, always
                if not os.path.abspath(out).startswith(os.path.abspath(tmp) + os.sep):
                    continue
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with z.open(info) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        if group:
            files = sorted((os.path.join(dp, f) for dp, _d, fn in os.walk(tmp) for f in fn), key=str.lower)
            return add_my(files, group, progress)
        return _add_tree(tmp, _group_name(path), progress)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def add_any(paths, progress=None) -> list:
    """Files, folders and zips, each the way it should go in."""
    out, loose, skipped = [], [], []
    for p in paths:
        if os.path.isdir(p):
            out += add_folder(p, progress=progress)
        elif p.lower().endswith(".zip"):
            out += add_zip(p, progress=progress)
        else:
            loose.append(p)
            continue
        skipped += LAST_SKIPPED
    if loose:
        out = add_my(loose, progress=progress) + out
        skipped += LAST_SKIPPED
    LAST_SKIPPED[:] = skipped
    return out


def _pending_file() -> str:
    return os.path.join(my_dir(), ".removed.txt")


def _pending() -> set:
    try:
        with open(_pending_file(), encoding="utf-8") as f:
            return {ln.strip() for ln in f if ln.strip()}
    except OSError:
        return set()


def _save_pending(paths: set):
    try:
        if paths:
            with open(_pending_file(), "w", encoding="utf-8") as f:
                f.write("\n".join(sorted(paths)))
        elif os.path.exists(_pending_file()):
            os.remove(_pending_file())
    except OSError:
        pass


def _delete(path: str) -> bool:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError:                       # Windows: still open (on the timeline, or just played)
        return False
    d = os.path.dirname(path)
    try:
        if os.path.abspath(d) != os.path.abspath(my_dir()) and not os.listdir(d):
            os.rmdir(d)
    except OSError:
        pass
    return True


def purge_removed():
    """Delete sounds removed while they were still open (they're hidden until then)."""
    left = {p for p in _pending() if not _delete(p)}
    _save_pending(left)


def remove_my(name: str) -> bool:
    """Remove one of your sounds. If Windows still has it open it's hidden now and deleted later."""
    p = my_sounds().get(name)
    if p and not _delete(p):
        _save_pending(_pending() | {os.path.abspath(p)})
    return bool(p)


def remove_group(group: str) -> int:
    names = [n for n in my_sounds() if n.startswith(group + "/")]
    for n in names:
        remove_my(n)
    return len(names)


def key_mine(name: str) -> str:
    return "my:" + name


def _pretty(stem: str) -> str:
    """"boom-impact-645942" -> "Boom impact", "04_Undertakers_Bell" -> "Undertakers Bell"."""
    import re
    t = re.sub(r"[-_ ]+\d{5,}$", "", stem)          # download ids at the end
    t = re.sub(r"^\d{1,3}[_ .]+", "", t)             # track numbers at the start
    t = t.replace("_", " ")
    t = re.sub(r"(?<=\w)-(?=\w)", " ", t)
    t = re.sub(r"\s+", " ", t).strip() or stem
    return t[:1].upper() + t[1:]


def entries() -> list:
    """Every effect, grouped and ordered: (key, display name, category, description, search text).
    My sounds first, then the user's own groups, then the library."""
    out = []
    for n in my_sounds():
        grp, _, stem = n.rpartition("/")
        cat = grp or MY
        out.append((key_mine(n), _pretty(stem), cat, "", f"{stem} {cat}".lower()))
    for n, e in library().items():
        out.append((n, n, e["category"], f"{e['duration']:.1f} s", f"{n} {e['tags']} {e['category']}".lower()))
    for n, (cat, _f, desc) in EFFECTS.items():
        out.append((n, n, cat, desc, f"{n} {desc} {cat}".lower()))
    rank = {c: i + 1 for i, c in enumerate(CATEGORY_ORDER[1:])}
    rank[MY] = -1
    groups = {g: 0 for g in my_groups()}
    return sorted(out, key=lambda e: (groups.get(e[2], rank.get(e[2], 99)), e[2] if e[2] in groups else ""))


def path_of(name: str) -> str:
    """The audio file for effect `name` (a library sound, "my:<name>", or one made the first time it's asked for)."""
    if name.startswith("my:"):
        p = my_sounds().get(name[3:])
        if not p:
            raise KeyError(name)
        return p
    e = library().get(name)
    if e is not None:
        return os.path.join(lib_dir(), e["file"])
    if name not in EFFECTS:
        raise KeyError(name)
    safe = "".join(ch if ch.isalnum() else "_" for ch in name.lower())
    p = os.path.join(sfx_dir(), f"{safe}.wav")
    if not os.path.exists(p):
        _write_wav(p, EFFECTS[name][1]())
    return p


def categories() -> list:
    out = []
    for e in entries():
        if e[2] not in out:
            out.append(e[2])
    return out
