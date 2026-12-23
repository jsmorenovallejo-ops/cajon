"""Tareas en segundo plano: la interfaz nunca se congela."""
from __future__ import annotations

import itertools
import threading
import time
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot


class _Signals(QObject):
    progress = Signal(int, str, int, int)
    done = Signal(int, object)
    failed = Signal(int, str)


class Task(QRunnable):
    def __init__(self, tid: int, fn: Callable, signals: _Signals):
        super().__init__()
        self.tid = tid
        self.fn = fn
        self.signals = signals
        self.cancel = threading.Event()
        self._last = 0.0
        self.setAutoDelete(False)

    def _progress(self, phase: str, done: int, total: int) -> None:
        now = time.monotonic()
        if now - self._last >= 0.06 or (total and done >= total):
            self._last = now
            try:
                self.signals.progress.emit(self.tid, phase, int(done), int(total))
            except RuntimeError:
                pass

    def run(self) -> None:
        try:
            res = self.fn(self._progress, self.cancel)
        except Exception:
            try:
                self.signals.failed.emit(self.tid, traceback.format_exc())
            except RuntimeError:  # la app se está cerrando
                pass
            return
        try:
            self.signals.done.emit(self.tid, res)
        except RuntimeError:
            pass


class Runner(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.pool = QThreadPool.globalInstance()
        self.signals = _Signals()
        self.signals.progress.connect(self._on_progress)
        self.signals.done.connect(self._on_done)
        self.signals.failed.connect(self._on_failed)
        self._ids = itertools.count(1)
        self._tasks: dict[int, tuple[Task, Any, Any, Any]] = {}

    def run(self, fn: Callable, on_done=None, on_error=None, on_progress=None) -> Task:
        tid = next(self._ids)
        t = Task(tid, fn, self.signals)
        self._tasks[tid] = (t, on_done, on_error, on_progress)
        self.pool.start(t)
        return t

    @property
    def busy(self) -> bool:
        return bool(self._tasks)

    @Slot(int, str, int, int)
    def _on_progress(self, tid, phase, done, total):
        e = self._tasks.get(tid)
        if e and e[3]:
            e[3](phase, done, total)

    @Slot(int, object)
    def _on_done(self, tid, res):
        e = self._tasks.pop(tid, None)
        if e and e[1]:
            e[1](res)

    @Slot(int, str)
    def _on_failed(self, tid, err):
        e = self._tasks.pop(tid, None)
        print(err)
        if e and e[2]:
            e[2](err)
