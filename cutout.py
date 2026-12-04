"""Background removal (AI portrait matting, offline) and object tracking for ClipForge. No Qt in here.

Background removal runs the MODNet portrait-matting model (Apache-2.0) with onnxruntime over a
clip once and stores the result as a "matte": a grey video where white = keep, black = remove.
Export, the paused preview and live playback all use that matte, so it is only computed once.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import urllib.request

import engine as E

MODEL_URL = "https://huggingface.co/Xenova/modnet/resolve/main/onnx/model.onnx"
MODEL_NAME = "modnet.onnx"
MODEL_MB = 25
MATTE_LONG = 512              # the model works on pictures this big (long side, multiple of 32)
PREVIEW_LONG = 192            # small copy of the matte for live playback
MAX_FPS = 30.0


class Cancelled(Exception):
    pass


def _assets_dir() -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets")


def data_dir(*sub) -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    d = os.path.join(base, "ClipForge", *sub)
    os.makedirs(d, exist_ok=True)
    return d


def model_path() -> str:
    """Where the model is: bundled with the app, or downloaded once into the user's data folder."""
    bundled = os.path.join(_assets_dir(), "models", MODEL_NAME)
    if os.path.isfile(bundled):
        return bundled
    return os.path.join(data_dir("models"), MODEL_NAME)


def model_ready() -> bool:
    p = model_path()
    return os.path.isfile(p) and os.path.getsize(p) > 1_000_000


def runtime_ready() -> bool:
    try:
        import onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def download_model(progress=lambda f: None, cancel=lambda: False) -> str:
    dest = os.path.join(data_dir("models"), MODEL_NAME)
    tmp = dest + ".part"
    req = urllib.request.Request(MODEL_URL, headers={"User-Agent": "ClipForge"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or MODEL_MB * 1_000_000)
        got = 0
        while True:
            if cancel():
                raise Cancelled()
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk); got += len(chunk)
            progress(min(1.0, got / total))
    os.replace(tmp, dest)
    return dest


_SESSION = None


def _session():
    global _SESSION
    if _SESSION is None:
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.log_severity_level = 3
        _SESSION = ort.InferenceSession(model_path(), so, providers=["CPUExecutionProvider"])
    return _SESSION


def _model_size(w: int, h: int) -> tuple:
    s = MATTE_LONG / max(w, h, 1)
    return max(32, int(round(w * s / 32)) * 32), max(32, int(round(h * s / 32)) * 32)


def matte_frame(rgb):
    """(h, w, 3) uint8 RGB at model size -> (h, w) uint8 matte."""
    import numpy as np
    x = rgb.astype(np.float32) / 127.5 - 1.0
    x = x.transpose(2, 0, 1)[None]
    m = _session().run(None, {"input": x})[0][0, 0]
    return (np.clip(m, 0, 1) * 255 + 0.5).astype(np.uint8)


def _key(path: str, a: float, b: float) -> str:
    st = os.stat(path)
    return hashlib.md5(f"{os.path.abspath(path)}|{st.st_size}|{st.st_mtime}|{a:.3f}|{b:.3f}|v1".encode()).hexdigest()[:16]


def preview_matte(matte: str):
    """(frames array (n, h, w) uint8 memmap, fps, start) of a video matte's small live-preview copy, or None."""
    import numpy as np
    meta = os.path.splitext(matte)[0] + ".json"
    raw = os.path.splitext(matte)[0] + ".raw"
    try:
        with open(meta, encoding="utf-8") as f:
            m = json.load(f)
        arr = np.memmap(raw, np.uint8, "r", shape=(m["n"], m["ph"], m["pw"]))
        return arr, m["fps"], m["start"]
    except Exception:
        return None


_ALPHA_JOBS: dict = {}


def alpha_preview(path: str):
    """The see-through parts of a transparent video (WebM alpha, ProRes 4444…) as a small matte for the
    live preview — Qt's player drops them. Made once in the background: None until it is ready.
    Same shape as preview_matte: (frames (n, h, w) uint8, fps, start)."""
    import threading
    if not E.video_alpha(path):
        return None
    key = _key(path, 0, 0)
    raw = os.path.join(data_dir("mattes"), f"alpha_{key}.raw")
    meta = os.path.splitext(raw)[0] + ".json"
    if os.path.isfile(meta):
        return preview_matte(raw)
    if key not in _ALPHA_JOBS:
        def work():
            try:
                info = E.probe(path)
                fps = min(MAX_FPS, info.fps or 30.0) or 30.0
                w0, h0 = info.width or 640, info.height or 360
                sc = min(1.0, 320 / max(w0, h0))
                pw, ph = max(2, int(w0 * sc)), max(2, int(h0 * sc))
                tmp = raw + ".part"
                r = subprocess.run([E.find_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
                                    *E.alpha_decoder(path), "-i", os.path.abspath(path), "-an",
                                    "-vf", f"fps={fps:.4f},format=rgba,alphaextract,scale={pw}:{ph}",
                                    "-pix_fmt", "gray", "-f", "rawvideo", tmp],
                                   capture_output=True, timeout=600, creationflags=E._NO_WINDOW)
                n = os.path.getsize(tmp) // (pw * ph) if r.returncode == 0 and os.path.isfile(tmp) else 0
                if n:
                    os.replace(tmp, raw)
                    with open(meta, "w", encoding="utf-8") as f:
                        json.dump({"n": n, "pw": pw, "ph": ph, "fps": fps, "start": 0.0}, f)
            except Exception:
                pass
        _ALPHA_JOBS[key] = threading.Thread(target=work, daemon=True)
        _ALPHA_JOBS[key].start()
    return None


def make_cutout(c, progress=lambda f: None, cancel=lambda: False) -> dict:
    """Compute the matte for clip c's source range. Returns the fields to set on the clip:
    {matte, matte_start, matte_end, matte_fps}. Cached: the same file and range is never redone."""
    import numpy as np
    out_dir = data_dir("mattes")
    if c.kind == "image":
        key = _key(c.path, 0, 0)
        out = os.path.join(out_dir, f"cut_{key}.png")
        if not os.path.isfile(out):
            _image_cutout(c.path, out)
        progress(1.0)
        return {"matte": out, "matte_start": 0.0, "matte_end": 0.0, "matte_fps": 1.0}
    a, b = max(0.0, c.in_point), max(c.in_point + 0.05, c.out_point)
    key = _key(c.path, a, b)
    out = os.path.join(out_dir, f"matte_{key}.mkv")
    meta = os.path.join(out_dir, f"matte_{key}.json")
    if os.path.isfile(out) and os.path.isfile(meta):
        with open(meta, encoding="utf-8") as f:
            m = json.load(f)
        progress(1.0)
        return {"matte": out, "matte_start": m["start"], "matte_end": m["end"], "matte_fps": m["fps"]}
    info = E.probe(c.path)
    fps = min(MAX_FPS, info.fps or 30.0) or 30.0
    w0, h0 = _display_size(c.path, info)
    W, H = _model_size(w0, h0)
    k = max(1, round(max(W, H) / PREVIEW_LONG))
    pw, ph = len(range(0, W, k)), len(range(0, H, k))
    ff = E.find_ffmpeg()
    dec = subprocess.Popen([ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{a:.4f}", "-t", f"{b - a:.4f}",
                            "-i", os.path.abspath(c.path), "-an", "-vf", E.sdr_vf(c.path, f"fps={fps:.4f},scale={W}:{H}:flags=bilinear"),
                            "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=E._NO_WINDOW)
    tmp = out + ".part.mkv"
    enc = subprocess.Popen([ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "rawvideo",
                            "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", f"{fps:.4f}", "-i", "-",
                            "-c:v", "ffv1", "-g", "1", "-pix_fmt", "gray", tmp],
                           stdin=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=E._NO_WINDOW)
    raw_path = os.path.join(out_dir, f"matte_{key}.raw")
    n, total = 0, max(1, int((b - a) * fps))
    prev = None
    fsize = W * H * 3
    try:
        with open(raw_path, "wb") as raw:
            while True:
                if cancel():
                    raise Cancelled()
                buf = dec.stdout.read(fsize)
                if len(buf) < fsize:
                    break
                m = matte_frame(np.frombuffer(buf, np.uint8).reshape(H, W, 3))
                if prev is not None:      # a touch of smoothing over time against flicker
                    m = ((m.astype(np.uint16) * 3 + prev) // 4).astype(np.uint8)
                prev = m
                enc.stdin.write(m.tobytes())
                raw.write(np.ascontiguousarray(m[::k, ::k]).tobytes())
                n += 1
                progress(min(0.99, n / total))
        enc.stdin.close()
        enc.wait(timeout=120)
    except BaseException:
        for p in (dec, enc):
            try:
                p.kill()
            except Exception:
                pass
        for p in (tmp, raw_path):
            try:
                os.remove(p)
            except OSError:
                pass
        raise
    finally:
        try:
            dec.kill()
        except Exception:
            pass
    if n == 0 or enc.returncode != 0:
        raise RuntimeError("could not read the video")
    os.replace(tmp, out)
    with open(meta, "w", encoding="utf-8") as f:
        json.dump({"n": n, "pw": pw, "ph": ph, "fps": fps, "start": a, "end": b, "w": W, "h": H}, f)
    progress(1.0)
    return {"matte": out, "matte_start": a, "matte_end": b, "matte_fps": fps}


def _display_size(path, info):
    w, h = info.width or 1280, info.height or 720
    return w, h


def _image_cutout(src: str, out: str):
    """Photo -> PNG with the background made transparent (full resolution, soft edges)."""
    import numpy as np
    ff = E.find_ffmpeg()
    info = E.probe(src)
    w, h = info.width, info.height
    if not w or not h:
        raise RuntimeError("could not read the picture")
    big = max(w, h)
    if big > 4096:                       # keep it reasonable
        s = 4096 / big
        w, h = int(w * s) // 2 * 2, int(h * s) // 2 * 2
    W, H = _model_size(w, h)
    r = subprocess.run([ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-i", os.path.abspath(src),
                        "-frames:v", "1", "-vf", f"scale={W}:{H}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                       capture_output=True, timeout=60, creationflags=E._NO_WINDOW)
    if len(r.stdout) < W * H * 3:
        raise RuntimeError("could not read the picture")
    m = matte_frame(np.frombuffer(r.stdout[:W * H * 3], np.uint8).reshape(H, W, 3))
    wd = tempfile.mkdtemp(prefix="clipforge_cut_")
    try:
        mp = os.path.join(wd, "m.png")
        subprocess.run([ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray",
                        "-s", f"{W}x{H}", "-i", "-", mp], input=m.tobytes(), capture_output=True, timeout=60,
                       creationflags=E._NO_WINDOW)
        r = subprocess.run([ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", os.path.abspath(src), "-i", mp,
                            "-frames:v", "1", "-filter_complex",
                            f"[0:v]scale={w}:{h},format=rgba[i];[1:v]scale={w}:{h}:flags=bicubic,format=gray[m];"
                            f"[i][m]alphamerge,format=rgba", out],
                           capture_output=True, timeout=120, creationflags=E._NO_WINDOW)
        if r.returncode != 0 or not os.path.isfile(out):
            raise RuntimeError(r.stderr.decode(errors="replace")[-300:])
    finally:
        import shutil
        shutil.rmtree(wd, ignore_errors=True)


# ------------------------------------------------------------------ object tracking (for masks)
def _ncc(S, T):
    """Normalised cross-correlation of template T over search image S (valid positions)."""
    import numpy as np
    th, tw = T.shape
    sh, sw = S.shape
    T0 = T - T.mean()
    nT = float(np.sqrt((T0 * T0).sum())) or 1.0
    fh, fw = sh + th, sw + tw
    F = np.fft.rfft2(S, (fh, fw)) * np.conj(np.fft.rfft2(T0, (fh, fw)))
    corr = np.fft.irfft2(F, (fh, fw))[:sh - th + 1, :sw - tw + 1]
    ii = np.pad(S, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    i2 = np.pad(S * S, ((1, 0), (1, 0))).cumsum(0).cumsum(1)

    def box(I):
        return I[th:, tw:] - I[:-th, tw:] - I[th:, :-tw] + I[:-th, :-tw]
    n = th * tw
    s1, s2 = box(ii), box(i2)
    var = np.maximum(s2 - s1 * s1 / n, 1e-6)
    return corr / (np.sqrt(var) * nT)


def _simplify(pts, tol):
    """Ramer-Douglas-Peucker on [(t, x, y)] -> fewer keyframes with the same path."""
    if len(pts) < 3:
        return list(pts)
    import numpy as np
    keep = [0, len(pts) - 1]
    stack = [(0, len(pts) - 1)]
    P = np.asarray(pts, float)
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        t0, t1 = P[i, 0], P[j, 0]
        f = (P[i + 1:j, 0] - t0) / max(1e-9, t1 - t0)
        lin = P[i, 1:] + (P[j, 1:] - P[i, 1:]) * f[:, None]
        err = np.abs(P[i + 1:j, 1:] - lin).max(axis=1)
        m = int(err.argmax())
        if err[m] > tol:
            k = i + 1 + m
            keep.append(k)
            stack += [(i, k), (k, j)]
    return [pts[k] for k in sorted(set(keep))]


def track_region(c, local0: float, progress=lambda f: None, cancel=lambda: False, fps: float = 15.0):
    """Follow what is inside the clip's mask from `local0` seconds into the clip to its end.
    Returns [(local_time, x, y)] mask centres (fractions of the cropped picture)."""
    import numpy as np
    TW = 320
    src0 = c.src_at(local0)
    src1 = c.out_point
    if src1 - src0 < 0.1:
        return []
    tm = E.hdr_to_sdr(E.hdr_kind(c.path))
    vf = [tm] if tm else []
    if c.rotation == 90:
        vf.append("transpose=1")
    elif c.rotation == 180:
        vf.append("hflip,vflip")
    elif c.rotation == 270:
        vf.append("transpose=2")
    if c.flip_h:
        vf.append("hflip")
    if c.cropped:
        l, r_, t_, b = (max(0.0, min(0.95, x)) for x in (c.crop_l, c.crop_r, c.crop_t, c.crop_b))
        vf.append(f"crop=iw*{max(0.05, 1 - l - r_):.4f}:ih*{max(0.05, 1 - t_ - b):.4f}:iw*{l:.4f}:ih*{t_:.4f}")
    vf.append(f"fps={fps}")
    vf.append(f"scale={TW}:-2")
    ff = E.find_ffmpeg()
    info = subprocess.run([ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{src0:.4f}",
                           "-i", os.path.abspath(c.path), "-frames:v", "1", "-vf", ",".join(vf),
                           "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=60,
                          creationflags=E._NO_WINDOW)
    n1 = len(info.stdout)
    if n1 < TW * 2:
        return []
    H = n1 // TW
    p = subprocess.Popen([ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{src0:.4f}",
                          "-t", f"{src1 - src0:.4f}", "-i", os.path.abspath(c.path), "-an", "-vf", ",".join(vf),
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=E._NO_WINDOW)
    mx = E.kf_value(c, "mask_x", local0, c.mask_x)
    my = E.kf_value(c, "mask_y", local0, c.mask_y)
    tw = max(8, int(TW * min(0.9, c.mask_w)))
    th = max(8, int(H * min(0.9, c.mask_h)))
    cx, cy = mx * TW, my * H
    T = None
    out = []
    total = max(1, int((src1 - src0) * fps))
    i = 0
    vx = vy = 0.0
    try:
        while True:
            if cancel():
                raise Cancelled()
            buf = p.stdout.read(TW * H)
            if len(buf) < TW * H:
                break
            F = np.frombuffer(buf, np.uint8).reshape(H, TW).astype(np.float32)
            if T is None:
                x0 = int(round(cx - tw / 2)); y0 = int(round(cy - th / 2))
                x0 = max(0, min(TW - tw, x0)); y0 = max(0, min(H - th, y0))
                T = F[y0:y0 + th, x0:x0 + tw].copy()
                T0 = T.copy()
            else:
                R = int(max(12, 0.6 * max(tw, th)))
                px, py = cx + vx, cy + vy              # predict with the last motion
                sx0 = int(max(0, px - tw / 2 - R)); sy0 = int(max(0, py - th / 2 - R))
                sx1 = int(min(TW, px + tw / 2 + R)); sy1 = int(min(H, py + th / 2 + R))
                S = F[sy0:sy1, sx0:sx1]
                if S.shape[0] > th and S.shape[1] > tw:
                    score = _ncc(S, T)
                    yy, xx = np.unravel_index(int(score.argmax()), score.shape)
                    best = float(score[yy, xx])
                    if best > 0.35:
                        ncx, ncy = sx0 + xx + tw / 2, sy0 + yy + th / 2
                        vx, vy = 0.5 * vx + 0.5 * (ncx - cx), 0.5 * vy + 0.5 * (ncy - cy)
                        cx, cy = ncx, ncy
                        if best > 0.6:          # follow slow changes in looks, but never drift far from the start
                            x0, y0 = int(sx0 + xx), int(sy0 + yy)
                            T = 0.85 * T + 0.1 * F[y0:y0 + th, x0:x0 + tw] + 0.05 * T0
                    else:
                        vx = vy = 0.0
            t = c.local_at(src0 + i / fps)
            out.append((t, cx / TW, cy / H))
            i += 1
            progress(min(0.99, i / total))
    finally:
        try:
            p.kill()
        except Exception:
            pass
    if len(out) > 4:        # smooth the jitter
        A = np.asarray(out, float)
        k = 2
        for j in (1, 2):
            col = A[:, j].copy()
            for q in range(len(A)):
                A[q, j] = col[max(0, q - k):q + k + 1].mean()
        out = [tuple(r) for r in A]
    progress(1.0)
    return _simplify(out, 0.004)


# ------------------------------------------------------------------ auto reframe (follow the person)
def _geometry_filters(c) -> list:
    tm = E.hdr_to_sdr(E.hdr_kind(c.path)) if c.kind == "video" else ""
    vf = [tm] if tm else []
    if c.rotation == 90:
        vf.append("transpose=1")
    elif c.rotation == 180:
        vf.append("hflip,vflip")
    elif c.rotation == 270:
        vf.append("transpose=2")
    if c.flip_h:
        vf.append("hflip")
    if c.cropped:
        l, r_, t_, b = (max(0.0, min(0.95, x)) for x in (c.crop_l, c.crop_r, c.crop_t, c.crop_b))
        vf.append(f"crop=iw*{max(0.05, 1 - l - r_):.4f}:ih*{max(0.05, 1 - t_ - b):.4f}:iw*{l:.4f}:ih*{t_:.4f}")
    return vf


def subject_path(c, progress=lambda f: None, cancel=lambda: False, fps: float = 4.0):
    """Where the person is in clip c over time: [(local_time, x, y)] as fractions of the (rotated,
    cropped) picture, smoothed like a calm camera operator. Empty if nobody is found."""
    import numpy as np
    ff = E.find_ffmpeg()
    vf = _geometry_filters(c)
    W, H = 320, 320
    probe = subprocess.run([ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{c.src_at(0):.4f}",
                            "-i", os.path.abspath(c.path), "-frames:v", "1",
                            "-vf", ",".join(vf + ["scale=640:-2"]), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                           capture_output=True, timeout=60, creationflags=E._NO_WINDOW)
    if len(probe.stdout) >= 640 * 2:
        h0 = len(probe.stdout) // 640
        sc = 320 / max(640, h0)
        W, H = max(64, round(640 * sc / 32) * 32), max(64, round(h0 * sc / 32) * 32)
    if c.kind == "image":
        src0, dur = 0.0, 0.0
        args = ["-i", os.path.abspath(c.path), "-frames:v", "1"]
    else:
        src0, src1 = c.in_point, c.out_point
        dur = src1 - src0
        args = ["-ss", f"{src0:.4f}", "-t", f"{dur:.4f}", "-i", os.path.abspath(c.path), "-an"]
    p = subprocess.Popen([ff, "-hide_banner", "-nostdin", "-loglevel", "error"] + args +
                         ["-vf", ",".join(vf + ([f"fps={fps}"] if dur else []) + [f"scale={W}:{H}"]),
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=E._NO_WINDOW)
    raw = []
    total = max(1, int(dur * fps) + 1)
    xs = np.arange(W, dtype=np.float32)[None, :]
    ys = np.arange(H, dtype=np.float32)[:, None]
    i = 0
    try:
        while True:
            if cancel():
                raise Cancelled()
            buf = p.stdout.read(W * H * 3)
            if len(buf) < W * H * 3:
                break
            m = matte_frame(np.frombuffer(buf, np.uint8).reshape(H, W, 3)).astype(np.float32) / 255.0
            mass = float(m.sum())
            if mass > 0.01 * W * H:
                cx = float((m * xs).sum() / mass) / W
                rows = np.nonzero(m.max(axis=1) > 0.5)[0]
                top = rows[0] / H if len(rows) else 0.3
                cy = float((m * ys).sum() / mass) / H
                cy = top + 0.35 * (cy - top) + 0.08          # lean towards the head
                raw.append((src0 + i / fps, cx, cy, True))
            else:
                raw.append((src0 + i / fps, None, None, False))
            i += 1
            progress(min(0.99, i / total))
    finally:
        try:
            p.kill()
        except Exception:
            pass
    found = [r for r in raw if r[3]]
    if not found:
        return []
    # fill the gaps with the nearest sighting, then smooth like a camera operator (no jitter, no whip pans)
    lastx, lasty = found[0][1], found[0][2]
    pts = []
    for t, x, y, ok in raw:
        if ok:
            lastx, lasty = x, y
        pts.append([t, lastx, lasty])
    A = np.asarray(pts, float)
    for j in (1, 2):
        # centred moving average (looks ahead, so the framing doesn't lag), then hold still through small moves
        col = A[:, j].copy()
        k = 3
        n = len(col)
        avg = [col[q - kk:q + kk + 1].mean() for q in range(n) for kk in [min(k, q, n - 1 - q)]]
        sm, out = avg[0], []
        for v in avg:
            if abs(v - sm) > 0.025:
                sm = v - np.sign(v - sm) * 0.025
            out.append(sm)
        A[:, j] = out
    progress(1.0)
    res = [(c.local_at(float(t)) if c.kind != "image" else 0.0, float(x), float(y)) for t, x, y in A]
    return _simplify(res, 0.012)
