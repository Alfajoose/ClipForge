"""Speech and silence analysis for ClipForge: auto captions (offline Whisper),
filler-word detection and silence detection. No Qt in here."""
from __future__ import annotations

import copy
import os
import re
import shutil
import subprocess
import tempfile

import engine as E

# shown name -> faster-whisper model name (downloaded once, then works offline)
MODELS = {
    "Fast (base, 140 MB)": "base",
    "Fastest (tiny, 75 MB)": "tiny",
    "Accurate (small, 460 MB)": "small",
}
LANGUAGES = {
    "Detect automatically": None, "English": "en", "Spanish": "es", "French": "fr", "German": "de",
    "Italian": "it", "Portuguese": "pt", "Dutch": "nl", "Polish": "pl", "Turkish": "tr", "Russian": "ru",
    "Ukrainian": "uk", "Arabic": "ar", "Hindi": "hi", "Indonesian": "id", "Japanese": "ja",
    "Korean": "ko", "Chinese": "zh", "Vietnamese": "vi", "Swedish": "sv", "Greek": "el",
}
FILLERS = {"um", "umm", "uh", "uhh", "uhm", "erm", "er", "ah", "hmm", "hm", "mm", "mhm", "eh"}

# caption looks: (text colour, size as fraction of canvas height, vertical position, outline,
#                 box, animation, words per caption (0 = by length), uppercase)
CAPTION_STYLES = {
    "Classic (white, outlined)": ("#ffffff", 0.055, 0.86, 3, False, "none", 0, False),
    "Bold yellow": ("#ffd84a", 0.065, 0.80, 5, False, "pop", 0, False),
    "Mint punch": ("#aaffcf", 0.075, 0.76, 5, False, "pop", 1, True),
    "Editorial minimal": ("#ffffff", 0.045, 0.88, 2, False, "fade", 0, False),
    "Orange emphasis": ("#ff9c45", 0.07, 0.78, 5, False, "pop", 1, True),
    "Boxed": ("#ffffff", 0.05, 0.86, 0, True, "fade", 0, False),
    "Word by word (TikTok)": ("#ffffff", 0.085, 0.70, 6, False, "pop", 2, True),
    # word-by-word looks (the extras are in CAPTION_EXTRAS)
    "Karaoke yellow": ("#ffffff", 0.07, 0.78, 5, False, "pop", 4, True),
    "Highlight box": ("#ffffff", 0.075, 0.75, 4, False, "pop", 3, True),
    "Word pop": ("#ffffff", 0.08, 0.72, 6, False, "none", 4, True),
    "Bouncy": ("#ffffff", 0.075, 0.75, 5, False, "pop", 3, True),
    "Karaoke fill": ("#ffffff", 0.065, 0.80, 4, False, "fade", 5, False),
    "Neon pulse": ("#aaffcf", 0.07, 0.78, 4, False, "pop", 2, True),
    "Big & loud": ("#ffffff", 0.09, 0.70, 7, False, "pop", 2, True),
    "Minimal karaoke": ("#ffffff", 0.05, 0.87, 2, False, "fade", 0, False),
}
# word effect, highlight colour, loop, exit, emphasise keywords
CAPTION_EXTRAS = {
    "Karaoke yellow": ("karaoke", "#ffd84a", "none", "auto", False),
    "Highlight box": ("pill", "#22c55e", "none", "pop", False),
    "Word pop": ("pop", "#ffd84a", "none", "fade", True),
    "Bouncy": ("bounce", "#4ade80", "none", "auto", False),
    "Karaoke fill": ("fill", "#38bdf8", "none", "auto", False),
    "Neon pulse": ("karaoke", "#ff4fd8", "pulse", "auto", False),
    "Big & loud": ("bounce", "#ff3b3b", "none", "pop", True),
    "Minimal karaoke": ("karaoke", "#9ae6ff", "none", "auto", False),
}

# keyword -> emoji (matched on the bare lower-case word or its start)
EMOJI_WORDS = {
    "money": "💰", "cash": "💰", "dollar": "💰", "dollars": "💰", "rich": "💰", "paid": "💰", "price": "💰",
    "fire": "🔥", "hot": "🔥", "amazing": "🔥", "awesome": "🔥", "insane": "🤯", "crazy": "🤯", "mind": "🤯",
    "wow": "😮", "funny": "😂", "laugh": "😂", "lol": "😂", "joke": "😂", "love": "❤️", "heart": "❤️",
    "win": "🏆", "winner": "🏆", "best": "🏆", "champion": "🏆", "idea": "💡", "ideas": "💡", "think": "🤔",
    "question": "🤔", "why": "🤔", "fast": "⚡", "quick": "⚡", "power": "⚡", "energy": "⚡", "time": "⏰",
    "today": "📅", "tomorrow": "📅", "happy": "😄", "smile": "😄", "sad": "😢", "cry": "😢", "start": "🚀",
    "launch": "🚀", "grow": "📈", "growth": "📈", "up": "📈", "food": "🍕", "eat": "🍕", "hungry": "🍕",
    "music": "🎵", "song": "🎵", "sing": "🎵", "game": "🎮", "games": "🎮", "phone": "📱", "camera": "📷",
    "photo": "📷", "video": "🎬", "film": "🎬", "movie": "🎬", "book": "📚", "learn": "📚", "school": "📚",
    "work": "💼", "job": "💼", "business": "💼", "home": "🏠", "house": "🏠", "car": "🚗", "travel": "✈️",
    "world": "🌍", "earth": "🌍", "sun": "☀️", "summer": "☀️", "rain": "🌧️", "cold": "🥶", "cool": "😎",
    "secret": "🤫", "warning": "⚠️", "danger": "⚠️", "stop": "🛑", "yes": "✅", "correct": "✅", "no": "❌",
    "wrong": "❌", "never": "❌", "goal": "🎯", "target": "🎯", "party": "🎉", "celebrate": "🎉", "gift": "🎁",
    "dog": "🐶", "cat": "🐱", "strong": "💪", "gym": "💪", "sleep": "😴", "tired": "😴", "look": "👀", "see": "👀",
}

_STOP = set("the a an and or but so to of in on at for with from this that these those it its is are was were be "
            "been being have has had do does did you your yours we our i me my he she they them their his her "
            "what which who whom will would can could should just really very there here then than about into "
            "because because".split())


def emphasis_index(text: str):
    """The word to emphasise in a caption (index), or None: a number / money, else the longest word with
    5+ letters that isn't a filler."""
    words = text.split()
    best, score = None, 0
    for i, w in enumerate(words):
        b = _bare(w)
        if not b or b in _STOP or b in FILLERS:
            continue
        sc = 0
        if any(ch.isdigit() for ch in w) or "$" in w or "%" in w:
            sc = 100
        elif len(b) >= 5:
            sc = len(b)
        if sc > score:
            best, score = i, sc
    return best


def emoji_for(text: str):
    """An emoji that fits the caption (from its keywords), or None."""
    for w in text.split():
        b = _bare(w)
        if b in EMOJI_WORDS:
            return EMOJI_WORDS[b]
    return None


HALLUCINATIONS = {"you", "thankyou", "thanksforwatching", "thankyouforwatching", "bye", ""}


class NoSound(RuntimeError):
    pass


class Cancelled(Exception):
    pass


def model_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    d = os.path.join(base, "ClipForge", "models")
    os.makedirs(d, exist_ok=True)
    return d


MODEL_FILES = ("config.json", "tokenizer.json", "vocabulary.txt", "model.bin")
MODEL_URL = "https://huggingface.co/Systran/faster-whisper-{name}/resolve/main/{file}"


def local_model_dir(name: str) -> str:
    return os.path.join(model_dir(), f"faster-whisper-{name}")


def _model_path(name: str) -> str | None:
    """Folder holding a complete downloaded model, or None."""
    import glob
    d = local_model_dir(name)
    if all(os.path.isfile(os.path.join(d, f)) for f in MODEL_FILES) and \
            os.path.getsize(os.path.join(d, "model.bin")) > 1_000_000:
        return d
    # downloaded by an older version (Hugging Face cache layout)
    for snap in glob.glob(os.path.join(model_dir(), f"models--Systran--faster-whisper-{name}", "snapshots", "*")):
        if os.path.isfile(os.path.join(snap, "model.bin")) and os.path.isfile(os.path.join(snap, "config.json")):
            return snap
    return None


def model_ready(name: str) -> bool:
    """Is this model already downloaded?"""
    return _model_path(name) is not None


def download_model(name: str, progress=lambda f, msg: None, cancel=lambda: False) -> str:
    """Download the Whisper model's files into the models folder, with progress, cancel, time-outs, retries and
    resume. (The Hugging Face downloader inside the app could sit at 0 % forever on some PCs.)"""
    import time
    import urllib.error
    import urllib.request
    d = local_model_dir(name)
    os.makedirs(d, exist_ok=True)
    sizes = {}
    for f in MODEL_FILES:                       # sizes first, so the bar shows the whole download
        if cancel():
            raise Cancelled()
        try:
            req = urllib.request.Request(MODEL_URL.format(name=name, file=f), method="HEAD",
                                         headers={"User-Agent": "ClipForge"})
            with urllib.request.urlopen(req, timeout=30) as r:
                sizes[f] = int(r.headers.get("Content-Length") or 0)
        except Exception:
            sizes[f] = 0
    total = max(1, sum(sizes.values()))
    done = 0
    for f in MODEL_FILES:
        dest = os.path.join(d, f)
        if os.path.isfile(dest) and (not sizes[f] or os.path.getsize(dest) == sizes[f]):
            done += os.path.getsize(dest)
            continue
        tmp = dest + ".part"
        last_err = None
        for attempt in range(5):
            if cancel():
                raise Cancelled()
            have = os.path.getsize(tmp) if os.path.isfile(tmp) else 0
            headers = {"User-Agent": "ClipForge"}
            if have:
                headers["Range"] = f"bytes={have}-"
            try:
                req = urllib.request.Request(MODEL_URL.format(name=name, file=f), headers=headers)
                with urllib.request.urlopen(req, timeout=30) as r:
                    if have and r.status != 206:         # server ignored the resume: start over
                        have = 0
                    with open(tmp, "ab" if have else "wb") as out:
                        got = have
                        while True:
                            if cancel():
                                raise Cancelled()
                            chunk = r.read(1 << 17)
                            if not chunk:
                                break
                            out.write(chunk); got += len(chunk)
                            mb, tmb = (done + got) / 1e6, total / 1e6
                            progress(min(0.99, (done + got) / total),
                                     f"Downloading the speech model (only the first time)… {mb:.0f} / {tmb:.0f} MB")
                if sizes[f] and os.path.getsize(tmp) != sizes[f]:
                    raise IOError(f"{f}: got {os.path.getsize(tmp)} of {sizes[f]} bytes")
                os.replace(tmp, dest)
                last_err = None
                break
            except Cancelled:
                raise
            except Exception as e:                       # dropped connection, time-out…: try again
                last_err = e
                progress(min(0.99, done / total), f"Connection problem, trying again ({attempt + 2}/5)…")
                time.sleep(min(8, 1 + attempt * 2))
        if last_err is not None:
            raise RuntimeError(
                "Couldn't download the speech model. Auto captions need the internet once to download it "
                f"(about {total / 1e6:.0f} MB from huggingface.co); after that they work offline.\n\n"
                "Check your internet connection, or whether a firewall or antivirus blocks huggingface.co, "
                f"then try again.\n\nDetails: {last_err}")
        done += os.path.getsize(dest)
    return d


def model_size_mb(name: str) -> int:
    """The shown download size of a model (from its menu name)."""
    import re
    for label, n in MODELS.items():
        if n == name:
            m = re.search(r"(\d+) MB", label)
            return int(m.group(1)) if m else 0
    return 0


def can_reach_models(timeout: float = 5.0) -> bool:
    """Can this PC reach the model download site right now? (Nothing about the user is sent.)"""
    import urllib.request
    try:
        req = urllib.request.Request(MODEL_URL.format(name="tiny", file="config.json"), method="HEAD",
                                     headers={"User-Agent": "ClipForge"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status < 400
    except Exception:
        return False


def ensure_model(name: str, progress=lambda f, msg: None, cancel=lambda: False) -> str:
    return _model_path(name) or download_model(name, progress, cancel)


def load_audio(path: str, start: float | None = None, dur: float | None = None):
    """16 kHz mono float32 samples of a file (what Whisper wants)."""
    import numpy as np
    args = [E.find_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error"]
    if start is not None:
        args += ["-ss", f"{max(0.0, start):.3f}"]
    if dur is not None:
        args += ["-t", f"{max(0.01, dur):.3f}"]
    args += ["-i", os.path.abspath(path), "-vn", "-f", "f32le", "-ac", "1", "-ar", "16000", "-"]
    r = E.run_quiet(args, timeout=3600)
    if r.returncode != 0:
        raise RuntimeError("Could not read the audio:\n" + r.stderr.decode("utf-8", "replace")[-800:])
    return np.frombuffer(r.stdout, np.float32).copy()


def voice_mix(project, cancel=lambda: False) -> str:
    """Render the timeline's speech (no music bed, no ducked music tracks) to a temp audio file."""
    p = copy.deepcopy(project)
    p.music_path = ""
    p.loudness = 0.0
    p.tracks = [t for t in p.tracks if not (t.kind == "audio" and t.duck)]
    # listen to everything that might be speech, even if it is muted or hidden for the video itself
    p.main_muted, p.main_volume = False, 1.0
    if hasattr(p, "main_hidden"):
        p.main_hidden = False
    for t in p.tracks:
        t.muted = t.hidden = False
    wd = tempfile.mkdtemp(prefix="clipforge_voice_")
    out = os.path.join(wd, "voice.mp3")
    args, workdir = E.build_export_command(p, out, "MP3 (audio)", "Balanced")
    proc = subprocess.Popen(args, cwd=workdir, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            creationflags=E._NO_WINDOW)
    while True:
        try:
            _o, err = proc.communicate(timeout=0.3)
            break
        except subprocess.TimeoutExpired:
            if cancel():
                proc.kill()
                raise Cancelled()
    if proc.returncode != 0 or not os.path.isfile(out):
        raise RuntimeError("Could not mix the timeline audio:\n" + err.decode("utf-8", "replace")[-800:])
    return out


_MODEL = {"key": None, "m": None}      # the loaded speech model, kept for the next run


def _is_memory_error(ex) -> bool:
    t = f"{ex.__class__.__name__} {ex}".lower()
    return isinstance(ex, MemoryError) or any(k in t for k in ("alloc", "memory", "bad_alloc", "out of mem"))


def free_model():
    """Let go of the loaded speech model (frees a few hundred MB)."""
    import gc
    _MODEL["key"] = _MODEL["m"] = None
    gc.collect()


def _load_model(path, threads):
    key = (path, threads)
    if _MODEL["key"] != key:
        free_model()
        from faster_whisper import WhisperModel
        _MODEL["m"] = WhisperModel(path, device="cpu", compute_type="int8", local_files_only=True,
                                   cpu_threads=threads, num_workers=1)
        _MODEL["key"] = key
    return _MODEL["m"]


CHUNK_S = 120.0       # listen in two-minute pieces, so a long timeline doesn't need a lot of memory at once


def transcribe(samples, model: str = "base", language: str | None = None,
               progress=lambda f, msg: None, cancel=lambda: False, fillers: bool = False) -> tuple[list, str]:
    """Words [(start, end, text)] spoken in the samples, and the detected language.
    Downloads the model the first time (needs internet once). If the PC runs out of memory it tries again
    in a lighter way (fewer threads, simpler search, shorter pieces, then a smaller model)."""
    import numpy as np
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    if peak < 0.003:
        raise NoSound("There's no sound on the timeline to listen to.\n\n"
                      "Check that the clip with the talking isn't muted (or its volume at 0) and that its "
                      "sound wasn't removed. Music on the background-music bed is skipped on purpose.")
    if peak < 0.5:
        samples = (samples * min(30.0, 0.9 / peak)).astype(np.float32)   # quiet recordings: turn them up
    threads = max(1, min(4, (os.cpu_count() or 4)))
    tries = [(model, threads, 5, CHUNK_S), (model, 2, 1, 30.0)]
    smaller = {"small": "base", "base": "tiny"}
    m2 = model
    while m2 in smaller:
        m2 = smaller[m2]
        tries.append((m2, 2, 1, 30.0))
    last = None
    for i, (name, th, beam, chunk) in enumerate(tries):
        try:
            if i:
                progress(0.02, f"Not enough memory — trying again in a lighter way ({name})…")
            res = _transcribe_once(samples, name, language, progress, cancel, fillers, th, beam, chunk)
            free_model()              # don't keep hundreds of MB tied up while editing
            return res
        except Cancelled:
            free_model()
            raise
        except Exception as ex:
            if not _is_memory_error(ex):
                raise
            last = ex
            free_model()
    raise RuntimeError("Your PC ran out of memory while listening, even in the lightest mode.\n\n"
                       "Close other programs (browsers use a lot), save and restart ClipForge, then try again. "
                       f"\n\n({last})")


def _transcribe_once(samples, model, language, progress, cancel, fillers, threads, beam, chunk):
    import numpy as np
    if not model_ready(model):
        progress(0.0, "Downloading the speech model (only the first time)…")
    path = ensure_model(model, lambda f, msg: progress(f * 0.9, msg), cancel)
    if cancel():
        raise Cancelled()
    progress(0.95, "Loading the speech model…")
    m = _load_model(path, threads)
    total = max(0.01, len(samples) / 16000.0)
    progress(0.02, "Listening…")
    words, lang = [], language
    n = int(chunk * 16000)
    pos = 0
    while pos < len(samples):
        end = min(len(samples), pos + n)
        if end < len(samples):          # cut in the quietest moment near the end of the piece
            lo = max(pos + n // 2, end - 5 * 16000)
            win = np.abs(samples[lo:end])
            k = 1600
            if len(win) > k:
                energy = np.convolve(win, np.ones(k, np.float32), "valid")
                end = lo + int(np.argmin(energy)) + k // 2
        piece = samples[pos:end]
        off = pos / 16000.0
        if len(piece) and float(np.max(np.abs(piece))) >= 0.003:
            segs, info = m.transcribe(piece, language=lang, word_timestamps=True, vad_filter=False,
                                      beam_size=beam, condition_on_previous_text=False,
                                      # Whisper leaves out "um"/"uh" unless primed to write them down
                                      initial_prompt=("Umm, let me think, uh... like, hmm. Okay, so, um, here's "
                                                      "what I was, uh, thinking." if fillers else None))
            lang = lang or info.language
            for s in segs:
                if cancel():
                    raise Cancelled()
                # Whisper makes up "you" / "Thank you." over silence and noise — leave those out
                if getattr(s, "no_speech_prob", 0.0) > 0.6 and getattr(s, "avg_logprob", 0.0) < -0.8:
                    continue
                if _bare(s.text) in HALLUCINATIONS and getattr(s, "no_speech_prob", 0.0) > 0.3:
                    continue
                for w in (s.words or []):
                    t = w.word.strip()
                    if t:
                        words.append((off + float(w.start), off + float(w.end), t))
                progress(min(0.99, (off + s.end) / total), f"Listening… {int(off + s.end)} / {int(total)} s")
        pos = end
    if words and all(_bare(w[2]) in HALLUCINATIONS or _bare(w[2]) == "thank" for w in words):
        words = []          # only "you" / "thank you" heard: that's silence, not speech
    return words, lang or ""


def _bare(word: str) -> str:
    return re.sub(r"[^\w']", "", word.lower())


def make_captions(words, max_chars: int = 32, max_dur: float = 4.0, max_gap: float = 0.7,
                  per_caption: int = 0, upper: bool = False, with_words: bool = False) -> list:
    """Group words into captions [(start, end, text)]. per_caption>0 = that many words each.
    with_words: (start, end, text, [[word start, word end] relative to the caption, one per word])."""
    caps, cur, wts = [], [], []

    def flush():
        if cur:
            parts = [w[2].strip() for w in cur if w[2].strip()]
            text = " ".join(parts)
            caps.append([cur[0][0], cur[-1][1], text.upper() if upper else text])
            wts.append([[round(w[0] - cur[0][0], 3), round(w[1] - cur[0][0], 3)] for w in cur if w[2].strip()
                        for _ in range(len(w[2].split()))])
            cur.clear()
    for w in words:
        if per_caption and _bare(w[2]) in FILLERS:
            continue
        if cur:
            text_len = len(" ".join(x[2] for x in cur)) + 1 + len(w[2])
            if (per_caption and len(cur) >= per_caption) or (not per_caption and (
                    text_len > max_chars or w[1] - cur[0][0] > max_dur)) or w[0] - cur[-1][1] > max_gap:
                flush()
            elif not per_caption and cur[-1][2][-1:] in ".?!" and len(" ".join(x[2] for x in cur)) > max_chars * 0.4:
                flush()
        cur.append(w)
    flush()
    # captions stay up until the next one starts (if close), and at least 0.4 s
    for i, c in enumerate(caps):
        nxt = caps[i + 1][0] if i + 1 < len(caps) else c[1] + 0.6
        c[1] = max(c[1], min(nxt, c[1] + 0.5), c[0] + 0.4)
        if i + 1 < len(caps):
            c[1] = min(c[1], nxt)
    if with_words:
        return [tuple(c) + (w,) for c, w in zip(caps, wts)]
    return [tuple(c) for c in caps]


def _ts(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def to_srt(caps) -> str:
    out = []
    for i, (a, b, t) in enumerate(caps, 1):
        out.append(f"{i}\n{_ts(a)} --> {_ts(b)}\n{t}\n")
    return "\n".join(out)


def filler_spans(words) -> list:
    """[(start, end)] of um / uh / erm… in a word list."""
    return [(a, b) for a, b, t in words if _bare(t) in FILLERS]


def detect_silence(path: str, start: float, end: float, noise_db: float = -35.0,
                   min_len: float = 0.6) -> list:
    """Silent spans [(s, e)] in source time between start and end (ffmpeg silencedetect)."""
    args = [E.find_ffmpeg(), "-hide_banner", "-nostdin", "-ss", f"{max(0.0, start):.3f}",
            "-t", f"{max(0.05, end - start):.3f}", "-i", os.path.abspath(path), "-vn",
            "-af", f"silencedetect=noise={noise_db:.1f}dB:d={min_len:.2f}", "-f", "null", "-"]
    r = E.run_quiet(args, timeout=3600)
    log = r.stderr.decode("utf-8", "replace")
    spans, s0 = [], None
    for line in log.splitlines():
        m = re.search(r"silence_start:\s*(-?[\d.]+)", line)
        if m:
            s0 = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end:\s*([\d.]+)", line)
        if m and s0 is not None:
            spans.append((start + s0, start + float(m.group(1))))
            s0 = None
    if s0 is not None:
        spans.append((start + s0, end))
    return spans


def keep_ranges(start: float, end: float, cuts, pad: float = 0.12, min_keep: float = 0.15) -> list:
    """Source ranges to keep after removing `cuts` (each shrunk by `pad` so speech isn't clipped)."""
    cs = []
    for a, b in sorted(cuts):
        a2, b2 = (a + pad if a > start + 0.01 else a), (b - pad if b < end - 0.01 else b)
        if b2 - a2 > 0.05:
            cs.append([max(start, a2), min(end, b2)])
    merged = []
    for a, b in cs:
        if merged and a <= merged[-1][1] + 0.02:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    keep, t = [], start
    for a, b in merged:
        if a - t >= min_keep:
            keep.append((t, a))
        t = max(t, b)
    if end - t >= min_keep:
        keep.append((t, end))
    return keep


# ---------------------------------------------------------------- text to speech (offline)
_PS_LIST = ("Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            "$s.GetInstalledVoices()|?{$_.Enabled}|%{$v=$_.VoiceInfo;"
            "[Console]::Out.WriteLine($v.Name+'|'+$v.Culture+'|'+$v.Gender)}")
_PS_SAY = ("Add-Type -AssemblyName System.Speech;"
           "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
           "$t=[IO.File]::ReadAllText($env:CF_TTS_TEXT,[Text.Encoding]::UTF8);"
           "if($env:CF_TTS_VOICE){$s.SelectVoice($env:CF_TTS_VOICE)};"
           "$s.Rate=[int]$env:CF_TTS_RATE;"
           "$s.SetOutputToWaveFile($env:CF_TTS_OUT);$s.Speak($t);$s.Dispose()")


def _powershell() -> str | None:
    if os.name != "nt":
        return None
    return shutil.which("powershell") or shutil.which("powershell.exe")


def _espeak() -> str | None:
    return shutil.which("espeak-ng") or shutil.which("espeak")


_VOICES = None


def tts_voices() -> list:
    """[(id, label)] of the computer's voices: Windows voices, else espeak voices (Linux/test)."""
    global _VOICES
    if _VOICES is None:
        _VOICES = _list_voices()
    return list(_VOICES)


def _list_voices() -> list:
    ps = _powershell()
    if ps:
        try:
            r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", _PS_LIST],
                               capture_output=True, text=True, timeout=30, creationflags=E._NO_WINDOW)
            out = []
            for line in r.stdout.splitlines():
                parts = line.strip().split("|")
                if len(parts) >= 3 and parts[0]:
                    name = parts[0].replace("Microsoft ", "").replace(" Desktop", "")
                    out.append((parts[0], f"{name}  ({parts[1]}, {parts[2].lower()})"))
            if out:
                return out
        except Exception:
            pass
    if _espeak():
        return [("en", "English"), ("en-us", "English (US)"), ("en+f3", "English, female"),
                ("es", "Spanish"), ("fr", "French"), ("de", "German")]
    return []


def synthesize(text: str, out_wav: str, voice: str = "", rate: int = 0) -> bool:
    """Speak `text` into a WAV file. rate: -10 (slow) .. 10 (fast). Works offline."""
    text = (text or "").strip()
    if not text:
        return False
    rate = max(-10, min(10, int(rate)))
    ps = _powershell()
    if ps:
        fd, tpath = tempfile.mkstemp(suffix=".txt")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            env = dict(os.environ, CF_TTS_TEXT=tpath, CF_TTS_VOICE=voice or "", CF_TTS_RATE=str(rate),
                       CF_TTS_OUT=out_wav)
            r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", _PS_SAY], env=env,
                               capture_output=True, text=True, timeout=300, creationflags=E._NO_WINDOW)
            if r.returncode == 0 and os.path.isfile(out_wav) and os.path.getsize(out_wav) > 100:
                return True
            print("tts (windows) failed:", r.stderr[-400:])
        finally:
            try:
                os.remove(tpath)
            except OSError:
                pass
    es = _espeak()
    if es:
        args = [es, "-v", voice or "en", "-s", str(int(175 * (1.0 + rate / 15.0))), "-w", out_wav, "--", text]
        r = subprocess.run(args, capture_output=True, timeout=300)
        return r.returncode == 0 and os.path.isfile(out_wav) and os.path.getsize(out_wav) > 100
    return False


# ---------------------------------------------------------------- edit by text
def text_cut_spans(words, removed, lead: float = 0.04, tail: float = 0.06) -> list:
    """Timeline spans [(a, b)] to cut for the removed word indexes: each run of removed words, plus the
    pause after it (so the next kept word follows naturally), never eating into kept words."""
    spans = []
    n = len(words)
    i = 0
    while i < n:
        if i not in removed:
            i += 1
            continue
        j = i
        while j + 1 < n and (j + 1) in removed:
            j += 1
        prev_end = words[i - 1][1] if i > 0 else None
        next_start = words[j + 1][0] if j + 1 < n else None
        a = words[i][0] - lead
        if prev_end is not None:
            a = max(a, prev_end + 0.02)
        b = words[j][1] + tail
        if next_start is not None:
            b = max(b, next_start - 0.08)          # take the pause before the next kept word too
            b = min(b, next_start - 0.02)
        if b > a + 0.02:
            spans.append((max(0.0, a), b))
        i = j + 1
    return spans


def spans_to_clip_cuts(project, spans) -> list:
    """Main-track cuts for timeline spans: [(ref, keep ranges in source time, n cuts, 0)] for each clip
    touched (what MainWindow.apply_silence_cuts takes)."""
    out = []
    for i, c in enumerate(project.clips):
        if c.kind not in ("video", "audio") or c.still:
            continue
        s0 = project.start_of(i)
        d = c.duration
        cuts = []
        for a, b in spans:
            la, lb = max(a, s0) - s0, min(b, s0 + d) - s0
            if lb - la > 0.02:
                cuts.append((c.src_at(la), c.src_at(lb)))
        if cuts:
            out.append(((-1, i), keep_ranges(c.in_point, c.out_point, cuts, pad=0.0, min_keep=0.05), len(cuts), 0))
    return out


def shift_words(words, spans) -> list:
    """Word times after the spans are cut out of the timeline (words inside a span are dropped)."""
    spans = sorted(spans)
    out = []
    for a, b, t in words:
        mid = (a + b) / 2
        if any(s <= mid <= e for s, e in spans):
            continue
        before = sum(min(e, a) - s for s, e in spans if s < a)
        out.append((a - before, b - before, t))
    return out
