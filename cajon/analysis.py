"""Análisis de audio sin Qt: forma de onda, espectrograma y estimación de calidad (corte de frecuencias).

Se alimenta en trozos (streaming) para que una sesión de 2 horas no ocupe gigas de memoria:
se guardan solo los picos de la onda y ~900 columnas de FFT repartidas por toda la canción.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .models import LOSSLESS_EXT

NFFT = 4096
DB_FLOOR = -120.0


@dataclass
class Analysis:
    sr: int
    samples: int
    peaks_min: np.ndarray
    peaks_max: np.ndarray
    spec: np.ndarray            # uint8, forma (columnas, NFFT//2+1), 0 = -120 dB, 255 = 0 dB
    mean_db: np.ndarray         # espectro medio en dB por bin
    cutoff_hz: float
    cliff: bool                 # caída brusca típica del filtro de un codificador con pérdida
    rms_db: float = DB_FLOOR
    peak_db: float = DB_FLOOR
    clipped: float = 0.0        # fracción de muestras a tope

    @property
    def duration(self) -> float:
        return self.samples / self.sr if self.sr else 0.0

    @property
    def nyquist(self) -> float:
        return self.sr / 2


class StreamAnalyzer:
    def __init__(self, sr: int, total_samples_est: int, n_cols: int = 900, n_peaks: int = 1600):
        self.sr = int(sr)
        self.total_est = max(int(total_samples_est), NFFT * 4)
        self.n_cols = n_cols
        self.n_peaks = n_peaks
        self.col_step = max(1, (self.total_est - NFFT) // n_cols)
        self.peak_block = max(1, self.total_est // n_peaks)
        self.window = np.hanning(NFFT).astype(np.float32)
        self.norm = (NFFT / 4.0) ** 2  # potencia de un seno a 0 dBFS con ventana Hann
        self.buf = np.zeros(0, dtype=np.float32)
        self.buf_start = 0          # índice absoluto de buf[0]
        self.next_col = 0           # índice absoluto donde empieza la próxima columna FFT
        self.next_peak = 0
        self.cols: list[np.ndarray] = []
        self.pmin: list[float] = []
        self.pmax: list[float] = []
        self.seen = 0
        self.sumsq = 0.0
        self.peak = 0.0
        self.clip = 0

    def feed(self, chunk: np.ndarray) -> None:
        if chunk.size == 0:
            return
        chunk = np.asarray(chunk, dtype=np.float32)
        self.seen += chunk.size
        self.sumsq += float(np.dot(chunk, chunk))
        a = float(np.max(np.abs(chunk)))
        self.peak = max(self.peak, a)
        self.clip += int(np.count_nonzero(np.abs(chunk) >= 0.999))
        self.buf = np.concatenate((self.buf, chunk)) if self.buf.size else chunk.copy()
        end = self.buf_start + self.buf.size
        # picos de la onda
        while self.next_peak + self.peak_block <= end:
            s = self.next_peak - self.buf_start
            blk = self.buf[s: s + self.peak_block]
            self.pmin.append(float(blk.min()))
            self.pmax.append(float(blk.max()))
            self.next_peak += self.peak_block
        # columnas del espectrograma
        while self.next_col + NFFT <= end:
            s = self.next_col - self.buf_start
            frame = self.buf[s: s + NFFT] * self.window
            spec = np.fft.rfft(frame)
            self.cols.append((spec.real ** 2 + spec.imag ** 2).astype(np.float32) / self.norm)
            self.next_col += self.col_step
        # descartar lo ya usado por ambos
        keep_from = min(self.next_peak, self.next_col)
        drop = keep_from - self.buf_start
        if drop > 0:
            self.buf = self.buf[drop:]
            self.buf_start = keep_from

    def progress(self) -> float:
        return min(1.0, self.seen / self.total_est)

    def finish(self) -> Analysis:
        # último bloque de onda incompleto
        rest_s = self.next_peak - self.buf_start
        if 0 <= rest_s < self.buf.size:
            blk = self.buf[rest_s:]
            self.pmin.append(float(blk.min()))
            self.pmax.append(float(blk.max()))
        if not self.cols and self.buf.size:
            frame = np.zeros(NFFT, dtype=np.float32)
            frame[: min(NFFT, self.buf.size)] = self.buf[:NFFT]
            spec = np.fft.rfft(frame * self.window)
            self.cols.append((spec.real ** 2 + spec.imag ** 2).astype(np.float32) / self.norm)
        power = np.array(self.cols, dtype=np.float32) if self.cols else np.zeros((1, NFFT // 2 + 1), np.float32)
        db = 10.0 * np.log10(power + 1e-14)
        spec8 = np.clip((db - DB_FLOOR) / -DB_FLOOR * 255.0, 0, 255).astype(np.uint8)
        # espectro medio solo con las columnas con música (no silencios)
        energy = power.sum(axis=1)
        loud = power[energy > (np.median(energy) * 0.05 if energy.size else 0)]
        if loud.size == 0:
            loud = power
        mean_db = 10.0 * np.log10(loud.mean(axis=0) + 1e-14)
        cutoff, cliff = estimate_cutoff(mean_db, self.sr)
        n = max(1, self.seen)
        rms = np.sqrt(self.sumsq / n)
        return Analysis(
            sr=self.sr, samples=self.seen,
            peaks_min=np.array(self.pmin, dtype=np.float32), peaks_max=np.array(self.pmax, dtype=np.float32),
            spec=spec8, mean_db=mean_db, cutoff_hz=cutoff, cliff=cliff,
            rms_db=float(20 * np.log10(rms + 1e-12)), peak_db=float(20 * np.log10(self.peak + 1e-12)),
            clipped=self.clip / n,
        )


def analyze_array(samples: np.ndarray, sr: int, chunk: int = 8192) -> Analysis:
    a = StreamAnalyzer(sr, samples.size)
    for i in range(0, samples.size, chunk):
        a.feed(samples[i: i + chunk])
    return a.finish()


def _smooth(x: np.ndarray, n: int) -> np.ndarray:
    if n <= 1 or x.size < n:
        return x
    k = np.ones(n, dtype=np.float64) / n
    pad = n // 2
    xp = np.pad(x, (pad, n - 1 - pad), mode="edge")  # sin ceros en los bordes (0 dB falsearía el corte)
    return np.convolve(xp, k, mode="valid")


def estimate_cutoff(mean_db: np.ndarray, sr: int) -> tuple[float, bool]:
    """Frecuencia más alta con contenido real y si termina en un «acantilado» (filtro de MP3/AAC)."""
    bins = mean_db.size
    nyq = sr / 2
    hz_per_bin = nyq / (bins - 1)
    s = _smooth(mean_db.astype(np.float64), 7)
    lo, hi = int(2000 / hz_per_bin), int(6000 / hz_per_bin)
    ref = float(np.median(s[lo:hi])) if hi > lo else float(np.max(s))
    above = s > ref - 48
    # bin más alto con 3 bins seguidos por encima del umbral
    run = np.convolve(above.astype(int), np.ones(3, dtype=int), mode="same") >= 3
    idx = np.nonzero(run)[0]
    if idx.size == 0:
        return 0.0, False
    c = int(idx[-1])
    cutoff = c * hz_per_bin
    span = max(2, int(500 / hz_per_bin))
    gap = max(1, int(150 / hz_per_bin))
    below_band = s[max(0, c - span): max(1, c - gap)]
    above_band = s[min(bins - 1, c + gap): min(bins, c + span)]
    if above_band.size == 0 or cutoff >= nyq - 700:
        return float(nyq), False
    drop = float(np.mean(below_band) - np.mean(above_band))
    return float(cutoff), drop > 18


@dataclass
class Verdict:
    level: str     # bueno | dudoso | malo | info
    title: str
    detail: str = ""


def lossy_equivalent(cutoff_hz: float) -> str:
    k = cutoff_hz / 1000
    if k < 11.5:
        return "≈ 64 kbps o menos"
    if k < 15.5:
        return "≈ 96–128 kbps"
    if k < 16.8:
        return "≈ 128 kbps"
    if k < 18.3:
        return "≈ 160–192 kbps"
    if k < 19.4:
        return "≈ 192–256 kbps (V2/V0)"
    if k < 20.6:
        return "≈ 256–320 kbps"
    return "320 kbps o sin pérdida"


def khz(hz: float) -> str:
    return f"{hz / 1000:.1f}".replace(".", ",") + " kHz"


def verdict(a: Analysis, ext: str, bitrate: int) -> Verdict:
    ext = ext.lower()
    if a.peak_db < -70:
        return Verdict("info", "Silencio o casi", "No hay señal suficiente para juzgar la calidad.")
    cut = a.cutoff_hz
    full = cut >= a.nyquist - 700
    where = "sin corte (hasta el final)" if full else f"corte en {khz(cut)}"
    if ext in LOSSLESS_EXT:
        if a.cliff and cut < 19500:
            return Verdict("malo", f"Falso sin pérdida: {where}",
                           f"Un {ext.lstrip('.').upper()} auténtico llega a {khz(a.nyquist)}. Este parece un MP3/AAC "
                           f"convertido ({lossy_equivalent(cut)}).")
        if a.cliff and cut < 21000:
            return Verdict("dudoso", f"Sospechoso: {where}",
                           f"Puede venir de un MP3 320 o AAC. Equivale a {lossy_equivalent(cut)}.")
        if not a.cliff and not full and cut < 16000:
            return Verdict("info", f"Pocos agudos: {where}",
                           "La caída es suave (no parece el filtro de un codificador). Grabación antigua o mezcla "
                           "oscura: no es concluyente.")
        return Verdict("bueno", f"Parece sin pérdida auténtico · {where}",
                       f"Contenido hasta {khz(cut)} de {khz(a.nyquist)} posibles.")
    eq = lossy_equivalent(cut) if not full else "320 kbps o sin filtro"
    if bitrate >= 256 and a.cliff and cut < 17500:
        return Verdict("malo", f"Falso {bitrate} kbps: {where}",
                       f"Dice {bitrate} kbps pero el corte es de {eq}. Lo han reconvertido desde peor calidad.")
    if bitrate >= 300 and a.cliff and cut < 19000:
        return Verdict("dudoso", f"Sospechoso para {bitrate} kbps: {where}",
                       f"Un 320 normal corta sobre 20 kHz. Este equivale a {eq}.")
    if bitrate and bitrate < 160:
        return Verdict("dudoso", f"Baja calidad · {bitrate} kbps · {where}", f"Equivale a {eq}.")
    return Verdict("bueno", f"Coherente · {where}",
                   f"Equivale a {eq}" + (f" y el archivo dice {bitrate} kbps." if bitrate else "."))
