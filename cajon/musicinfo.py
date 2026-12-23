"""BPM, tonalidad (Camelot / Open Key / nombre) y energía, con numpy (sin librerías GPL).

- BPM: envolvente de ataques (flujo espectral) → autocorrelación → refinado con múltiplos del periodo
  (precisión de ~0,1 BPM) → se lleva al rango de DJ (por defecto 85–175: 70 → 140, 87 → 174).
- Tonalidad: cromagrama 55–2000 Hz correlado con los perfiles de Krumhansl–Kessler (24 tonalidades).
- Energía 1–10: volumen RMS + densidad de ataques. Es una estimación para ordenar sets, no una medida.
"""
from __future__ import annotations

import numpy as np

PITCHES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def _mono_lowrate(x: np.ndarray, sr: int, target: int = 11025) -> tuple[np.ndarray, float]:
    q = max(1, int(round(sr / target)))
    if q == 1:
        return x.astype(np.float32), float(sr)
    n = (x.size // q) * q
    return x[:n].reshape(-1, q).mean(axis=1).astype(np.float32), sr / q


# ---------------------------------------------------------------------------
# BPM
# ---------------------------------------------------------------------------
def onset_envelope(x: np.ndarray, sr: int) -> tuple[np.ndarray, float]:
    y, sr2 = _mono_lowrate(x, sr)
    n, hop = 1024, 128
    if y.size < n * 4:
        return np.zeros(0, np.float32), sr2 / hop
    frames = np.lib.stride_tricks.sliding_window_view(y, n)[::hop]
    win = np.hanning(n).astype(np.float32)
    env = []
    prev = None
    for i in range(0, frames.shape[0], 512):
        mag = np.abs(np.fft.rfft(frames[i:i + 512] * win, axis=1))
        logm = np.log1p(1000.0 * mag)
        if prev is not None:
            logm = np.vstack([prev[None, :], logm])
        d = np.diff(logm, axis=0)
        env.append(np.maximum(d, 0).sum(axis=1))
        prev = logm[-1]
    o = np.concatenate(env).astype(np.float64)
    fps = sr2 / hop
    # quitar la tendencia lenta y normalizar
    k = max(1, int(fps * 0.5))
    trend = np.convolve(o, np.ones(k) / k, mode="same")
    o = np.maximum(o - trend, 0)
    if o.std() > 0:
        o = o / o.std()
    return o, fps


def _autocorr(o: np.ndarray) -> np.ndarray:
    n = o.size
    f = np.fft.rfft(o - o.mean(), n=2 * n)
    ac = np.fft.irfft(f * np.conj(f))[:n]
    return ac / (ac[0] + 1e-12)


def _ac_at(ac: np.ndarray, lag: float) -> float:
    i = int(lag)
    if i + 1 >= ac.size:
        return 0.0
    t = lag - i
    return float(ac[i] * (1 - t) + ac[i + 1] * t)


def estimate_bpm(x: np.ndarray, sr: int, lo: float = 85.0, hi: float = 175.0) -> tuple[float, float]:
    """(bpm, confianza 0–1). 0 si no hay ritmo claro."""
    o, fps = onset_envelope(x, sr)
    if o.size < fps * 8:
        return 0.0, 0.0
    ac = _autocorr(o)
    lag_min = int(fps * 60 / 220)
    lag_max = min(ac.size - 1, int(fps * 60 / 50))
    if lag_max <= lag_min + 2:
        return 0.0, 0.0
    lags = np.arange(lag_min, lag_max)
    bpms = 60 * fps / lags
    # preferencia suave por tempos de DJ (log-gaussiana centrada en 120)
    prior = np.exp(-0.5 * (np.log2(bpms / 120.0) / 0.9) ** 2)
    score = np.array([ac[L] + 0.5 * _ac_at(ac, 2 * L) + 0.25 * _ac_at(ac, L / 2) for L in lags]) * prior
    best = int(lags[int(np.argmax(score))])
    # refinar el periodo usando varios múltiplos (precisión fina)
    period = float(best)
    for step in (0.25, 0.05, 0.01):
        cands = np.arange(period - 4 * step * 4, period + 4 * step * 4 + 1e-9, step)
        vals = []
        for p in cands:
            ks = [k for k in range(1, 17) if k * p < ac.size - 2]
            vals.append(sum(_ac_at(ac, k * p) for k in ks) / max(1, len(ks)))
        period = float(cands[int(np.argmax(vals))])
    bpm = 60 * fps / period
    while bpm < lo:
        bpm *= 2
    while bpm >= hi:
        bpm /= 2
    conf = float(np.clip(ac[best] * 1.5, 0, 1))
    if abs(bpm - round(bpm)) < 0.12:
        bpm = float(round(bpm))
    return round(bpm, 2), conf


# ---------------------------------------------------------------------------
# Tonalidad
# ---------------------------------------------------------------------------
def chroma(x: np.ndarray, sr: int) -> np.ndarray:
    y, sr2 = _mono_lowrate(x, sr)
    n, hop = 8192, 4096
    if y.size < n:
        return np.zeros(12)
    freqs = np.fft.rfftfreq(n, 1 / sr2)
    sel = (freqs >= 55) & (freqs <= 2000)
    pcs = (np.round(69 + 12 * np.log2(freqs[sel] / 440.0)).astype(int)) % 12
    frames = np.lib.stride_tricks.sliding_window_view(y, n)[::hop]
    win = np.hanning(n).astype(np.float32)
    total = np.zeros(12)
    for i in range(0, frames.shape[0], 64):
        mag = np.abs(np.fft.rfft(frames[i:i + 64] * win, axis=1))[:, sel]
        mag = np.sqrt(mag)  # comprimir: que los graves no lo dominen todo
        c = np.zeros((mag.shape[0], 12))
        for pc in range(12):
            c[:, pc] = mag[:, pcs == pc].sum(axis=1)
        energy = c.sum(axis=1, keepdims=True)
        c = c / (energy + 1e-9)
        total += (c * energy).sum(axis=0)
    return total / (total.sum() + 1e-12)


def estimate_key(x: np.ndarray, sr: int) -> tuple[int, bool, float]:
    """(tónica 0–11, menor?, confianza)."""
    c = chroma(x, sr)
    if not c.any():
        return 0, False, 0.0
    scores = []
    for minor, prof in ((False, _MAJOR), (True, _MINOR)):
        for t in range(12):
            r = np.corrcoef(c, np.roll(prof, t))[0, 1]
            scores.append((r, t, minor))
    scores.sort(reverse=True)
    best, second = scores[0], scores[1]
    return best[1], best[2], float(max(0.0, best[0] - second[0]))


def camelot(tonic: int, minor: bool) -> str:
    rel = (tonic + 3) % 12 if minor else tonic  # mayor relativa
    num = (8 + 7 * rel) % 12 or 12
    return f"{num}{'A' if minor else 'B'}"


def key_name(tonic: int, minor: bool) -> str:
    return PITCHES[tonic] + ("m" if minor else "")


def open_key(cam: str) -> str:
    num, letter = int(cam[:-1]), cam[-1]
    return f"{(num + 4) % 12 + 1}{'m' if letter == 'A' else 'd'}"


def parse_camelot(cam: str) -> tuple[int, bool] | None:
    """'8A' -> (9 [A], True)."""
    try:
        num, letter = int(cam[:-1]), cam[-1].upper()
    except (ValueError, IndexError):
        return None
    if not 1 <= num <= 12 or letter not in "AB":
        return None
    for t in range(12):
        for m in (False, True):
            if camelot(t, m) == f"{num}{letter}":
                return t, m
    return None


_NOTE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11,
         "do": 0, "re": 2, "mi": 4, "fa": 5, "sol": 7, "la": 9, "si": 11}


def parse_key(text: str) -> tuple[int, bool] | None:
    """Lo que escribe la gente en el campo Tono: «8A», «Am», «F#m», «Bb», «A minor», «La menor», «Abmaj»…"""
    s = (text or "").strip().lower().replace("♯", "#").replace("♭", "b")
    if not s:
        return None
    cam = parse_camelot(s.upper())
    if cam is not None:
        return cam
    import re
    m = re.fullmatch(r"(do|re|mi|fa|sol|la|si|[a-g])\s*(#|b|sharp|flat|sostenido|bemol)?\s*"
                     r"(m|min|minor|menor|maj|major|mayor|dur|moll)?", s)
    if not m:
        return None
    tonic = _NOTE[m.group(1)]
    acc = m.group(2) or ""
    if acc in ("#", "sharp", "sostenido"):
        tonic += 1
    elif acc in ("b", "flat", "bemol"):
        tonic -= 1
    minor = (m.group(3) or "") in ("m", "min", "minor", "menor", "moll")
    return tonic % 12, minor


def compatible(cam: str) -> list[str]:
    """Mezcla armónica: misma, ±1 y relativa."""
    try:
        num, letter = int(cam[:-1]), cam[-1].upper()
    except (ValueError, IndexError):
        return []
    up = num % 12 + 1
    down = (num - 2) % 12 + 1
    other = "B" if letter == "A" else "A"
    return [f"{num}{letter}", f"{down}{letter}", f"{up}{letter}", f"{num}{other}"]


# ---------------------------------------------------------------------------
# Huella de sonido (para «suena parecido a esta»)
# ---------------------------------------------------------------------------
FEATURE_DIM = 47
# bloques: timbre (MFCC media+desviación + forma del espectro), ritmo, energía, armonía
BLOCKS = {"timbre": slice(0, 32), "ritmo": slice(32, 34), "energia": slice(34, 35), "armonia": slice(35, 47)}


def _mel_filterbank(n_fft: int, sr: float, n_mels: int = 40, fmin: float = 40.0, fmax: float = 5000.0) -> np.ndarray:
    def hz2mel(f):
        return 2595 * np.log10(1 + f / 700)

    def mel2hz(m):
        return 700 * (10 ** (m / 2595) - 1)
    fmax = min(fmax, sr / 2)
    mels = np.linspace(hz2mel(fmin), hz2mel(fmax), n_mels + 2)
    hz = mel2hz(mels)
    bins = np.fft.rfftfreq(n_fft, 1 / sr)
    fb = np.zeros((n_mels, bins.size))
    for m in range(1, n_mels + 1):
        lo, c, hi = hz[m - 1], hz[m], hz[m + 1]
        up = (bins - lo) / max(c - lo, 1e-9)
        down = (hi - bins) / max(hi - c, 1e-9)
        fb[m - 1] = np.clip(np.minimum(up, down), 0, None)
    return fb


def _dct_matrix(n_in: int, n_out: int) -> np.ndarray:
    k = np.arange(n_out)[:, None]
    n = np.arange(n_in)[None, :]
    return np.cos(np.pi / n_in * (n + 0.5) * k)


def features(x: np.ndarray, sr: int, rms_db: float = -20.0) -> np.ndarray:
    """Vector de 47 números que resume cómo suena una canción (no depende del formato ni del volumen)."""
    y, sr2 = _mono_lowrate(x[: int(sr * 90)], sr)
    n, hop = 1024, 512
    out = np.zeros(FEATURE_DIM, dtype=np.float32)
    if y.size < n * 8:
        return out
    peak = float(np.max(np.abs(y))) or 1.0
    y = y / peak  # el volumen no cuenta para el timbre
    frames = np.lib.stride_tricks.sliding_window_view(y, n)[::hop]
    win = np.hanning(n).astype(np.float32)
    fb = _mel_filterbank(n, sr2)
    dct = _dct_matrix(fb.shape[0], 14)
    freqs = np.fft.rfftfreq(n, 1 / sr2)
    mf, cen, rol, fla = [], [], [], []
    for i in range(0, frames.shape[0], 256):
        p = np.abs(np.fft.rfft(frames[i:i + 256] * win, axis=1)) ** 2
        tot = p.sum(axis=1) + 1e-12
        logmel = np.log(p @ fb.T + 1e-10)
        mf.append(logmel @ dct.T)
        cen.append((p @ freqs) / tot / (sr2 / 2))
        cum = np.cumsum(p, axis=1)
        rol.append(np.argmax(cum >= 0.85 * cum[:, -1:], axis=1) / p.shape[1])
        fla.append(np.exp(np.mean(np.log(p + 1e-12), axis=1)) / (p.mean(axis=1) + 1e-12))
    mf = np.concatenate(mf)[:, 1:14]
    cen, rol, fla = np.concatenate(cen), np.concatenate(rol), np.concatenate(fla)
    out[0:13] = mf.mean(axis=0)
    out[13:26] = mf.std(axis=0)
    out[26:32] = [cen.mean(), cen.std(), rol.mean(), rol.std(), fla.mean(), fla.std()]
    o, fps = onset_envelope(x[: int(sr * 60)], sr)
    if o.size > fps * 4:
        out[32] = float((o > 1.5).mean())
        ac = _autocorr(o)
        lo_, hi_ = int(fps * 60 / 200), min(ac.size - 1, int(fps * 60 / 60))
        out[33] = float(ac[lo_:hi_].max()) if hi_ > lo_ else 0.0
    out[34] = float(rms_db)
    out[35:47] = chroma(x[: int(sr * 90)], sr)
    return out


TRAKTOR_KEY = {key_name(t, m): (t + (12 if m else 0)) for t in range(12) for m in (False, True)}


def energy_level(x: np.ndarray, sr: int, rms_db: float) -> int:
    o, fps = onset_envelope(x[: int(sr * 60)], sr)
    density = float((o > 1.5).mean()) if o.size else 0.0
    e = (rms_db + 24) / 2.0 + density * 12
    return int(np.clip(round(e), 1, 10))
