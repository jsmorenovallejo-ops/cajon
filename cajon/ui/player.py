"""Reproductor: empieza en un cuarto de la canción (escucha rápida de digger) y se puede saltar con la onda."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, QUrl, Signal

try:
    from PySide6.QtMultimedia import QAudio, QAudioOutput, QMediaPlayer
except Exception:  # pragma: no cover
    QMediaPlayer = None
    QAudioOutput = None
    QAudio = None


class Preview(QObject):
    started = Signal(str)
    stopped = Signal()
    paused = Signal(bool)
    position = Signal(int, int)  # ms, duración ms
    ended = Signal(str)          # la canción ha llegado al final (para pasar a la siguiente)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = ""
        self.available = QMediaPlayer is not None
        self._seek_to: float | None = None
        if not self.available:
            return
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.volume = 80
        self.set_volume(80)
        self.player.setAudioOutput(self.audio)
        self.player.mediaStatusChanged.connect(self._status)
        self.player.playbackStateChanged.connect(self._state)
        self.player.positionChanged.connect(lambda ms: self.position.emit(ms, self.player.duration()))

    def set_volume(self, v: int) -> None:
        """v de 0 a 100, como lo oye el oído (escala logarítmica, igual que iTunes)."""
        self.volume = max(0, min(100, int(v)))
        if not self.available:
            return
        lin = self.volume / 100
        try:
            lin = QAudio.convertVolume(lin, QAudio.VolumeScale.LogarithmicVolumeScale,
                                       QAudio.VolumeScale.LinearVolumeScale)
        except Exception:
            lin = lin ** 2
        self.audio.setVolume(float(lin))

    def toggle(self, path: str) -> None:
        if not self.available:
            return
        if self.path and os.path.normcase(path) == os.path.normcase(self.path) and self.is_active():
            self.pause_resume()
        else:
            self.play(path)

    def is_playing(self) -> bool:
        return self.available and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    def is_active(self) -> bool:
        return self.available and self.player.playbackState() != QMediaPlayer.PlaybackState.StoppedState

    def play(self, path: str, at: float | None = None) -> None:
        """at: fracción de la canción donde empezar (None = un cuarto si dura más de 90 s)."""
        if not self.available:
            return
        self.path = path
        self._seek_to = at
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.play()
        self.started.emit(path)

    def pause_resume(self) -> None:
        if not self.available:
            return
        if self.is_playing():
            self.player.pause()
            self.paused.emit(True)
        else:
            self.player.play()
            self.paused.emit(False)

    def seek(self, frac: float) -> None:
        if not self.available:
            return
        dur = self.player.duration()
        if dur > 0:
            self.player.setPosition(int(dur * max(0.0, min(0.999, frac))))
            if not self.is_playing():
                self.player.play()
                self.paused.emit(False)

    def set_position(self, sec: float) -> None:
        """Mueve la posición sin cambiar si suena o no (para el editor de grid y cues)."""
        if self.available and self.player.duration() > 0:
            self.player.setPosition(int(max(0.0, sec) * 1000))

    def position_sec(self) -> float:
        return self.player.position() / 1000.0 if self.available else 0.0

    def stop(self) -> None:
        """Para y suelta el archivo (si no, Windows no deja mover su carpeta)."""
        if not self.available:
            return
        self.player.stop()
        self.player.setSource(QUrl())

    def _status(self, st):
        if st in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia) and \
                self._seek_to != -1:
            dur = self.player.duration()
            target = self._seek_to
            self._seek_to = -1
            if target is None:
                target = 0.25 if dur > 90_000 else 0.0
            if dur > 0 and target > 0:
                self.player.setPosition(int(dur * target))
        elif st == QMediaPlayer.MediaStatus.EndOfMedia:
            self.ended.emit(self.path)
        elif st == QMediaPlayer.MediaStatus.InvalidMedia:
            self.stop()

    def _state(self, st):
        if st == QMediaPlayer.PlaybackState.StoppedState:
            self.stopped.emit()
