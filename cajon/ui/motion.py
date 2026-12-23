"""Movimiento suave al estilo Mac OS X: curvas OutCubic, 180–450 ms, nada que estorbe.

Todo pasa por aquí para poder desactivarlo de golpe (Ajustes → Apariencia → Animaciones).
"""
from __future__ import annotations

from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QObject, QParallelAnimationGroup, QPoint,
                            QPropertyAnimation, Qt, QVariantAnimation)
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QLabel, QWidget

_enabled = True
EASE = QEasingCurve.Type.OutCubic
FAST, NORMAL, SLOW = 180, 260, 450


def set_enabled(on: bool) -> None:
    global _enabled
    _enabled = bool(on)


def enabled() -> bool:
    return _enabled


_running: set = set()


def _keep(owner: QObject, anim: QAbstractAnimation) -> QAbstractAnimation:
    """Guarda una referencia mientras corre (si no, Python podría recogerla y cortarla)."""
    _running.add(anim)
    anim.finished.connect(lambda: _running.discard(anim))
    owner.destroyed.connect(lambda *_: _running.discard(anim))
    return anim


def tween(owner: QObject, start: float, end: float, ms: int, on_value, on_done=None,
          easing: QEasingCurve.Type = EASE) -> QVariantAnimation | None:
    """Anima un número y llama a on_value(v) en cada fotograma."""
    if not _enabled or ms <= 0:
        on_value(end)
        if on_done:
            on_done()
        return None
    a = QVariantAnimation(owner)
    a.setStartValue(float(start))
    a.setEndValue(float(end))
    a.setDuration(ms)
    a.setEasingCurve(easing)
    a.valueChanged.connect(lambda v: on_value(float(v)))
    if on_done:
        a.finished.connect(on_done)
    _keep(owner, a)
    a.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
    return a


def fade_in(w: QWidget, ms: int = NORMAL, start: float = 0.0) -> None:
    """Aparece con un fundido. El efecto se quita al terminar (las tablas van más rápidas sin él)."""
    if not _enabled:
        return
    eff = QGraphicsOpacityEffect(w)
    eff.setOpacity(start)
    w.setGraphicsEffect(eff)

    def step(v):
        try:
            eff.setOpacity(v)
        except RuntimeError:  # otro fundido (u otro efecto) lo ha sustituido: este ya no pinta nada
            pass

    def done():
        try:
            if w.graphicsEffect() is eff:
                w.setGraphicsEffect(None)
        except RuntimeError:
            pass
    tween(w, start, 1.0, ms, step, done)


def crossfade(container: QWidget, switch, ms: int = NORMAL, slide: int = 14) -> None:
    """Cambio de pantalla: foto de la anterior encima, se cambia, y la foto se funde y se desliza."""
    if not _enabled or not container.isVisible() or container.width() < 10:
        switch()
        return
    shot = container.grab()
    switch()
    lab = QLabel(container)
    lab.setPixmap(shot)
    lab.setGeometry(container.rect())
    lab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    eff = QGraphicsOpacityEffect(lab)
    eff.setOpacity(1.0)
    lab.setGraphicsEffect(eff)
    lab.show()
    lab.raise_()
    grp = QParallelAnimationGroup(lab)
    op = QPropertyAnimation(eff, b"opacity", lab)
    op.setDuration(ms)
    op.setStartValue(1.0)
    op.setEndValue(0.0)
    op.setEasingCurve(EASE)
    mv = QPropertyAnimation(lab, b"pos", lab)
    mv.setDuration(ms)
    mv.setStartValue(QPoint(0, 0))
    mv.setEndValue(QPoint(-slide, 0))
    mv.setEasingCurve(EASE)
    grp.addAnimation(op)
    grp.addAnimation(mv)
    grp.finished.connect(lab.deleteLater)
    grp.start()


def glow(w: QWidget, color: str = "#4A98EC", radius: float = 14.0) -> QGraphicsDropShadowEffect:
    eff = QGraphicsDropShadowEffect(w)
    eff.setOffset(0, 0)
    eff.setBlurRadius(radius)
    c = QColor(color)
    c.setAlpha(0)
    eff.setColor(c)
    w.setGraphicsEffect(eff)
    return eff


def pulse(w: QWidget, color: str = "#3D8EE9") -> None:
    """El «latido» del botón por defecto de Aqua: un brillo azul que va y viene sin parar."""
    if not _enabled:
        return
    eff = glow(w, color, 16)
    base = QColor(color)
    a = QVariantAnimation(w)
    a.setStartValue(0.0)
    a.setKeyValueAt(0.5, 1.0)
    a.setEndValue(0.0)
    a.setDuration(1600)
    a.setLoopCount(-1)
    a.setEasingCurve(QEasingCurve.Type.InOutSine)

    def step(v):
        c = QColor(base)
        c.setAlpha(int(40 + 150 * float(v)))
        eff.setColor(c)
        eff.setBlurRadius(10 + 10 * float(v))
    a.valueChanged.connect(step)
    _keep(w, a)
    a.start()


def shadow(w: QWidget, blur: float = 28, alpha: int = 110, dy: float = 6) -> None:
    eff = QGraphicsDropShadowEffect(w)
    eff.setOffset(0, dy)
    eff.setBlurRadius(blur)
    eff.setColor(QColor(0, 0, 0, alpha))
    w.setGraphicsEffect(eff)


def slide_height(w: QWidget, show: bool, ms: int = NORMAL, on_done=None) -> None:
    """Sube o baja un panel animando su altura máxima (como los cajones de Mac)."""
    target = w.sizeHint().height()
    if not _enabled:
        w.setVisible(show)
        w.setMaximumHeight(16777215)
        if on_done:
            on_done()
        return
    if show:
        w.setMaximumHeight(0)
        w.show()

        def done():
            w.setMaximumHeight(16777215)
            if on_done:
                on_done()
        tween(w, 0, target, ms, lambda v: w.setMaximumHeight(int(v)), done)
    else:
        start = w.height()

        def done():
            w.hide()
            w.setMaximumHeight(16777215)
            if on_done:
                on_done()
        tween(w, start, 0, ms, lambda v: w.setMaximumHeight(int(v)), done, QEasingCurve.Type.InCubic)


def window_fade_in(win: QWidget, ms: int = 260) -> None:
    if not _enabled:
        return
    win.setWindowOpacity(0.0)
    tween(win, 0.0, 1.0, ms, win.setWindowOpacity)


class _EnterOverlay(QWidget):
    """Entrada de la ventana por capas: encima va una foto de la ventana ya montada y cada zona (lista lateral,
    contenido) aparece con su propio retardo y desplazamiento. Al acabar se quita y queda la ventana real."""

    def __init__(self, win: QWidget, pieces: list[tuple], ms: int):
        super().__init__(win)
        from PySide6.QtCore import QElapsedTimer, QTimer
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.shot = win.grab()
        self.pieces = []
        for rect, dx, dy, delay in pieces:
            if rect.width() < 2 or rect.height() < 2:
                continue
            sub = self.shot.copy(rect)
            img = sub.toImage().scaled(1, 1, Qt.AspectRatioMode.IgnoreAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
            self.pieces.append((rect, sub, QColor(img.pixel(0, 0)), dx, dy, delay))
        self.ms = ms
        self.total = ms + max((pc[5] for pc in self.pieces), default=0)
        self.setGeometry(win.rect())
        self.clock = QElapsedTimer()
        self.clock.start()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(16)
        self.show()
        self.raise_()

    def _tick(self):
        if self.clock.elapsed() >= self.total:
            self.timer.stop()
            self.deleteLater()
            return
        self.update()

    def paintEvent(self, e):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter
        t = float(self.clock.elapsed())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(0, 0, self.shot)
        out_c = QEasingCurve(QEasingCurve.Type.OutCubic)
        out_q = QEasingCurve(QEasingCurve.Type.OutQuint)
        for rect, sub, avg, dx, dy, delay in self.pieces:
            k = max(0.0, min(1.0, (t - delay) / self.ms))
            p.save()
            p.setClipRect(rect)
            p.fillRect(rect, avg)  # mientras entra, la zona es de su color medio (sin huecos raros)
            m = 1.0 - out_q.valueForProgress(k)
            p.setOpacity(out_c.valueForProgress(k))
            p.drawPixmap(QRectF(rect.x() + dx * m, rect.y() + dy * m, rect.width(), rect.height()), sub,
                         QRectF(sub.rect()))
            p.restore()
        p.end()


def enter_window(win: QWidget, pieces=None, ms: int = 560) -> None:
    """Muestra la ventana principal con estilo: fundido, sube un poco y su contenido entra por capas.

    pieces: [(QRect en coordenadas de la ventana, dx, dy, retardo_ms)] de las zonas que entran por separado
    (o una función que la devuelva, para medirlas ya con la ventana colocada)."""
    if not _enabled:
        win.show()
        return
    from PySide6.QtWidgets import QApplication
    win.setWindowOpacity(0.0)
    win.show()
    QApplication.processEvents()  # que se coloque todo antes de hacer la foto
    if callable(pieces):
        pieces = pieces()
    if pieces:
        _EnterOverlay(win, pieces, ms)
    tween(win, 0.0, 1.0, 320, win.setWindowOpacity)
    if not (win.isMaximized() or win.isFullScreen()):
        end = win.pos()
        tween(win, 18, 0, 520, lambda v: win.move(end.x(), end.y() + int(round(v))),
              easing=QEasingCurve.Type.OutQuint)
