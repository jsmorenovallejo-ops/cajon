"""Decodifica cualquier formato con QAudioDecoder (FFmpeg) y lo pasa al analizador en streaming."""
from __future__ import annotations

import os
from collections import OrderedDict

import numpy as np
from PySide6.QtCore import QObject, QUrl, Signal

from ..analysis import Analysis, StreamAnalyzer

try:
    from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat
except Exception:  # pragma: no cover
    QAudioDecoder = None
    QAudioFormat = None


def to_mono_float(raw: bytes, fmt) -> np.ndarray:
    """Convierte un buffer de QAudioBuffer (cualquier formato) a float32 mono en [-1, 1]."""
    SF = QAudioFormat.SampleFormat
    sf = fmt.sampleFormat()
    if sf == SF.Float:
        x = np.frombuffer(raw, dtype=np.float32)
    elif sf == SF.Int16:
        x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sf == SF.Int32:
        x = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif sf == SF.UInt8:
        x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        return np.zeros(0, dtype=np.float32)
    ch = max(1, fmt.channelCount())
    if ch > 1:
        n = x.size // ch
        x = x[: n * ch].reshape(n, ch).mean(axis=1)
    return np.nan_to_num(x, nan=0.0, posinf=1.0, neginf=-1.0).astype(np.float32, copy=False)


class AudioAnalyzer(QObject):
    progress = Signal(str, float)
    finished = Signal(str, object)
    failed = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.available = QAudioDecoder is not None
        self.cache: OrderedDict[str, Analysis] = OrderedDict()
        self.decoder = None
        self.path = ""
        self.stream: StreamAnalyzer | None = None
        self.hint = 0.0
        self._last = 0.0

    def cached(self, path: str) -> Analysis | None:
        key = os.path.normcase(path)
        a = self.cache.get(key)
        if a is not None:
            self.cache.move_to_end(key)
        return a

    def analyze(self, path: str, duration_hint: float = 0.0) -> None:
        a = self.cached(path)
        if a is not None:
            self.finished.emit(path, a)
            return
        if not self.available:
            self.failed.emit(path, "El decodificador de audio no está disponible")
            return
        self.cancel()
        self.path = path
        self.hint = duration_hint
        self.stream = None
        self._last = 0.0
        d = QAudioDecoder(self)
        d.setSource(QUrl.fromLocalFile(path))
        d.bufferReady.connect(self._ready)
        d.finished.connect(self._done)
        d.error.connect(self._error)
        self.decoder = d
        d.start()

    def cancel(self) -> None:
        if self.decoder is not None:
            try:
                self.decoder.bufferReady.disconnect()
                self.decoder.finished.disconnect()
                self.decoder.error.disconnect()
            except Exception:
                pass
            self.decoder.stop()
            self.decoder.deleteLater()
            self.decoder = None

    def _ready(self) -> None:
        d = self.decoder
        if d is None:
            return
        buf = d.read()
        if not buf.isValid():
            return
        fmt = buf.format()
        if self.stream is None:
            sr = fmt.sampleRate() or 44100
            dur = self.hint if self.hint > 0 else (d.duration() / 1000 if d.duration() > 0 else 600)
            self.stream = StreamAnalyzer(sr, int(dur * sr))
        self.stream.feed(to_mono_float(bytes(buf.constData()), fmt))
        p = self.stream.progress()
        if p - self._last >= 0.02:
            self._last = p
            self.progress.emit(self.path, p)

    def _done(self) -> None:
        path, stream = self.path, self.stream
        self.cancel()
        if stream is None or stream.seen == 0:
            self.failed.emit(path, "No hay audio que analizar")
            return
        a = stream.finish()
        self.cache[os.path.normcase(path)] = a
        while len(self.cache) > 24:
            self.cache.popitem(last=False)
        self.finished.emit(path, a)

    def _error(self, *_):
        path = self.path
        msg = self.decoder.errorString() if self.decoder is not None else "error"
        self.cancel()
        self.failed.emit(path, msg or "No se puede leer este archivo")
