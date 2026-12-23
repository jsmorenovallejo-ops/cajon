"""Decodificación rápida con PyAV (FFmpeg): cualquier formato, con salto a cualquier punto.

Se usa para el análisis por lotes (calidad + huella acústica) en hilos, sin pasar por Qt.
"""
from __future__ import annotations

import numpy as np

from .paths import lp

try:
    import av
    av.logging.set_level(av.logging.ERROR)
except Exception:  # pragma: no cover
    av = None


def available() -> bool:
    return av is not None


def probe(path: str) -> dict:
    """{'duration': s, 'sr': Hz, 'channels': n, 'codec': str} o {} si no se puede abrir."""
    if av is None:
        return {}
    try:
        with av.open(lp(path)) as c:
            if not c.streams.audio:
                return {}
            st = c.streams.audio[0]
            dur = 0.0
            if c.duration:
                dur = c.duration / 1_000_000
            elif st.duration and st.time_base:
                dur = float(st.duration * st.time_base)
            cc = st.codec_context
            return {"duration": dur, "sr": cc.sample_rate or 0, "channels": cc.channels or 0,
                    "codec": cc.name or ""}
    except Exception:
        return {}


def decode(path: str, start: float = 0.0, seconds: float | None = None, rate: int | None = None
           ) -> tuple[np.ndarray, int]:
    """Audio mono float32. start/seconds en segundos. rate=None mantiene la frecuencia original."""
    if av is None:
        raise RuntimeError("PyAV no está instalado")
    with av.open(lp(path)) as c:
        if not c.streams.audio:
            raise ValueError("no hay pista de audio")
        st = c.streams.audio[0]
        st.thread_type = "AUTO"
        sr_in = st.codec_context.sample_rate or 44100
        out_rate = int(rate or sr_in)
        rs = av.AudioResampler(format="flt", layout="mono", rate=out_rate)
        if start > 0 and st.time_base:
            try:
                c.seek(int(start / float(st.time_base)), stream=st)
            except Exception:
                start = 0.0
        need = int(seconds * out_rate) if seconds else None
        chunks: list[np.ndarray] = []
        got = 0
        skip_until = start if start > 0 else None
        done = False
        for frame in c.decode(st):
            if skip_until is not None and frame.time is not None:
                if frame.time + frame.samples / max(1, frame.sample_rate) < skip_until:
                    continue
                skip_until = None
            for f in rs.resample(frame):
                a = f.to_ndarray().reshape(-1).astype(np.float32, copy=False)
                chunks.append(a)
                got += a.size
            if need is not None and got >= need:
                done = True
                break
        if not done:
            for f in rs.resample(None):
                a = f.to_ndarray().reshape(-1).astype(np.float32, copy=False)
                chunks.append(a)
    x = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
    if need is not None:
        x = x[:need]
    return np.nan_to_num(x), out_rate


def encode(path: str, samples: np.ndarray, sr: int, codec: str, bitrate: int | None = None) -> None:
    """Para pruebas y la demo: escribe float32 (mono, se duplica a estéreo) como mp3/flac/aac."""
    if av is None:
        raise RuntimeError("PyAV no está instalado")
    with av.open(path, "w") as c:
        st = c.add_stream(codec, rate=sr)
        st.layout = "stereo"
        if bitrate:
            st.bit_rate = bitrate * 1000
        fmt = st.codec_context.format.name if st.codec_context.format else "fltp"
        x = np.clip(samples, -1, 1).astype(np.float32)
        step = 1152 * 4
        rs = av.AudioResampler(format=fmt, layout="stereo", rate=sr)
        for i in range(0, x.size, step):
            seg = x[i:i + step]
            inter = np.repeat(seg, 2).reshape(1, -1)  # L R L R...
            fr = av.AudioFrame.from_ndarray(inter, format="flt", layout="stereo")
            fr.sample_rate = sr
            for f2 in rs.resample(fr):
                for pkt in st.encode(f2):
                    c.mux(pkt)
        for f2 in rs.resample(None):
            for pkt in st.encode(f2):
                c.mux(pkt)
        for pkt in st.encode(None):
            c.mux(pkt)
