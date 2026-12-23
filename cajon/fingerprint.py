"""Huella acústica propia (estilo Haitsma–Kalker): reconoce la misma canción aunque sea otro formato,
otro bitrate o tenga otro nombre y otras etiquetas.

32 bits por fotograma = signo de cómo cambian las diferencias de energía entre 33 bandas (300–2000 Hz)
de un fotograma al siguiente. Dos copias de la misma grabación difieren en < 25 % de los bits; dos
canciones distintas, ~50 %.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np

SECONDS = 40.0
WIN_S = 0.37
HOP_S = 0.0232
TARGET_SR = 11025
MATCH_BER = 0.30


def _downsample(x: np.ndarray, sr: int) -> tuple[np.ndarray, float]:
    q = max(1, int(round(sr / TARGET_SR)))
    if q == 1:
        return x, float(sr)
    n = (x.size // q) * q
    return x[:n].reshape(-1, q).mean(axis=1).astype(np.float32), sr / q  # media por bloques: rápido


def fingerprint(x: np.ndarray, sr: int) -> np.ndarray:
    """uint32 por fotograma. x: mono float32 (al menos unos segundos)."""
    x = x[: int(SECONDS * sr)]
    y, sr2 = _downsample(x, sr)
    win = int(WIN_S * sr2)
    hop = max(1, int(HOP_S * sr2))
    if y.size < win + hop * 4:
        return np.zeros(0, dtype=np.uint32)
    nfft = 1 << (win - 1).bit_length()
    window = np.hanning(win).astype(np.float32)
    freqs = np.fft.rfftfreq(nfft, 1 / sr2)
    edges = np.geomspace(300, 2000, 34)
    idx = np.searchsorted(freqs, edges)
    frames = np.lib.stride_tricks.sliding_window_view(y, win)[::hop]
    energies = []
    for i in range(0, frames.shape[0], 256):
        blk = frames[i:i + 256] * window
        spec = np.abs(np.fft.rfft(blk, n=nfft, axis=1)) ** 2
        cs = np.cumsum(spec, axis=1)
        e = cs[:, idx[1:] - 1] - cs[:, idx[:-1] - 1]
        energies.append(e)
    E = np.concatenate(energies).astype(np.float64)
    D = E[:, :-1] - E[:, 1:]
    bits = (D[1:] - D[:-1]) > 0
    weights = (1 << np.arange(32, dtype=np.uint64)).astype(np.uint64)
    return (bits.astype(np.uint64) @ weights).astype(np.uint32)


def to_blob(fp: np.ndarray) -> bytes:
    return fp.astype("<u4").tobytes()


def from_blob(b: bytes | None) -> np.ndarray:
    if not b:
        return np.zeros(0, dtype=np.uint32)
    return np.frombuffer(b, dtype="<u4")


def ber(a: np.ndarray, b: np.ndarray, max_shift: int = 12, min_frames: int = 200) -> float:
    """Tasa de bits distintos en el mejor desplazamiento (0 = idénticas, ~0,5 = distintas)."""
    best = 1.0
    for s in range(-max_shift, max_shift + 1):
        if s >= 0:
            x, y = a[s:], b
        else:
            x, y = a, b[-s:]
        n = min(x.size, y.size)
        if n < min_frames:
            continue
        diff = np.bitwise_xor(x[:n], y[:n])
        bits = int(np.unpackbits(diff.view(np.uint8)).sum())
        best = min(best, bits / (32 * n))
    return best


def candidate_pairs(fps: dict[int, np.ndarray], min_shared: int = 2, max_bucket: int = 40) -> set[tuple[int, int]]:
    """Pares de pistas que comparten subhuellas exactas (índice invertido: no compara todo con todo)."""
    index: dict[int, list[int]] = defaultdict(list)
    for tid, fp in fps.items():
        for h in np.unique(fp):
            if h != 0 and h != 0xFFFFFFFF:
                index[int(h)].append(tid)
    counts: Counter = Counter()
    for ids in index.values():
        if 1 < len(ids) <= max_bucket:
            ids = sorted(ids)
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    counts[(ids[i], ids[j])] += 1
    return {p for p, c in counts.items() if c >= min_shared}
