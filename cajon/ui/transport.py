"""Controles de reproducción al estilo iTunes 7: anterior / reproducir-pausa / siguiente en botones redondos
de metal y, debajo, la barra de volumen con sus dos altavoces."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QVBoxLayout, QWidget

from . import theme


def _metal(p: QPainter, r: QRectF, down: bool, enabled: bool = True) -> None:
    """Botón redondo de metal cepillado con brillo arriba (como los de iTunes 7)."""
    p.setPen(Qt.PenStyle.NoPen)
    # sombra blanca debajo (relieve)
    p.setBrush(QColor(255, 255, 255, 150))
    p.drawEllipse(r.translated(0, 1))
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    if down:
        g.setColorAt(0, QColor("#9C9C9C"))
        g.setColorAt(1, QColor("#D2D2D2"))
    else:
        g.setColorAt(0, QColor("#FBFBFB"))
        g.setColorAt(0.5, QColor("#DADADA"))
        g.setColorAt(1, QColor("#B4B4B4"))
    p.setBrush(QBrush(g))
    p.setPen(QPen(QColor("#5F5F5F") if enabled else QColor("#9A9A9A"), 1))
    p.drawEllipse(r)
    if not down:
        hl = QRectF(r.left() + r.width() * 0.18, r.top() + 1.5, r.width() * 0.64, r.height() * 0.42)
        hg = QLinearGradient(hl.topLeft(), hl.bottomLeft())
        hg.setColorAt(0, QColor(255, 255, 255, 230))
        hg.setColorAt(1, QColor(255, 255, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(hg))
        p.drawEllipse(hl)


def _tri(x: float, cy: float, w: float, h: float, left: bool = False) -> QPainterPath:
    path = QPainterPath()
    if left:
        path.moveTo(x + w, cy - h / 2)
        path.lineTo(x, cy)
        path.lineTo(x + w, cy + h / 2)
    else:
        path.moveTo(x, cy - h / 2)
        path.lineTo(x + w, cy)
        path.lineTo(x, cy + h / 2)
    path.closeSubpath()
    return path


class TransportButton(QAbstractButton):
    """kind: prev | play | next."""

    def __init__(self, kind: str, diameter: int, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.playing = False
        self.d = diameter
        self.setFixedSize(diameter + 2, diameter + 3)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_playing(self, on: bool) -> None:
        if self.playing != on:
            self.playing = on
            self.update()

    def sizeHint(self) -> QSize:
        return QSize(self.d + 2, self.d + 3)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 0.5, self.d, self.d)
        _metal(p, r, self.isDown(), self.isEnabled())
        c = r.center()
        ink = QColor("#2A2A2A") if self.isEnabled() else QColor("#9A9A9A")
        p.setPen(Qt.PenStyle.NoPen)
        # relieve blanco + glifo
        for dy, col in ((1, QColor(255, 255, 255, 170)), (0, ink)):
            p.setBrush(col)
            cy = c.y() + dy
            s = self.d / 30.0
            if self.kind == "play":
                if self.playing:
                    w, h, gap = 3.6 * s, 11 * s, 3 * s
                    p.drawRoundedRect(QRectF(c.x() - gap / 2 - w, cy - h / 2, w, h), 0.8, 0.8)
                    p.drawRoundedRect(QRectF(c.x() + gap / 2, cy - h / 2, w, h), 0.8, 0.8)
                else:
                    w, h = 10 * s, 12 * s
                    p.drawPath(_tri(c.x() - w * 0.38, cy, w, h))
            else:
                w, h, bw = 6.0 * s, 9 * s, 1.8 * s
                tw = w * 1.75 + 0.5 * s + bw
                x = c.x() - tw / 2
                if self.kind == "next":   # ▶▶|
                    p.drawPath(_tri(x, cy, w, h))
                    p.drawPath(_tri(x + w * 0.75, cy, w, h))
                    p.drawRect(QRectF(x + w * 1.75 + 0.5 * s, cy - h / 2, bw, h))
                else:                     # |◀◀
                    p.drawRect(QRectF(x, cy - h / 2, bw, h))
                    p.drawPath(_tri(x + bw + 0.5 * s, cy, w, h, left=True))
                    p.drawPath(_tri(x + bw + 0.5 * s + w * 0.75, cy, w, h, left=True))
        p.end()


class VolumeSlider(QWidget):
    """Barra de volumen 0–100 con altavoz pequeño (clic = silenciar) y altavoz grande (clic = al máximo)."""
    valueChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._v = 80
        self._before_mute = 80
        self._drag = False
        self.setFixedHeight(16)
        self.setMinimumWidth(96)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip("Volumen (Ctrl+↑ / Ctrl+↓). Clic en el altavoz pequeño para silenciar.")

    def value(self) -> int:
        return self._v

    def setValue(self, v: int, emit: bool = True) -> None:
        v = max(0, min(100, int(round(v))))
        if v != self._v:
            self._v = v
            self.update()
            if emit:
                self.valueChanged.emit(v)

    def toggle_mute(self) -> None:
        if self._v > 0:
            self._before_mute = self._v
            self.setValue(0)
        else:
            self.setValue(self._before_mute or 60)

    def _groove(self) -> QRectF:
        return QRectF(17, self.height() / 2 - 2.5, self.width() - 36, 5)

    def _v_at(self, x: float) -> int:
        g = self._groove()
        return int(round(100 * (x - g.left()) / max(1.0, g.width())))

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        x = e.position().x()
        g = self._groove()
        if x < g.left() - 3:
            self.toggle_mute()
        elif x > g.right() + 3:
            self.setValue(100)
        else:
            self._drag = True
            self.setValue(self._v_at(x))

    def mouseMoveEvent(self, e):
        if self._drag:
            self.setValue(self._v_at(e.position().x()))

    def mouseReleaseEvent(self, e):
        self._drag = False

    def wheelEvent(self, e):
        step = 5 if e.angleDelta().y() > 0 else -5
        self.setValue(self._v + step)

    def _speaker(self, p: QPainter, x: float, cy: float, waves: int, muted: bool = False) -> None:
        ink = QColor("#4A4A4A")
        for dy, col in ((1, QColor(255, 255, 255, 160)), (0, ink)):
            y = cy + dy
            body = QPainterPath()
            body.moveTo(x, y - 2)
            body.lineTo(x + 2.5, y - 2)
            body.lineTo(x + 6, y - 5)
            body.lineTo(x + 6, y + 5)
            body.lineTo(x + 2.5, y + 2)
            body.lineTo(x, y + 2)
            body.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawPath(body)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(col, 1.1))
            if muted:
                p.drawLine(QPointF(x + 8, y - 2.5), QPointF(x + 12, y + 2.5))
                p.drawLine(QPointF(x + 8, y + 2.5), QPointF(x + 12, y - 2.5))
            else:
                for k in range(waves):
                    rr = 3 + 2.6 * k
                    p.drawArc(QRectF(x + 6 - rr, y - rr, 2 * rr, 2 * rr), -45 * 16, 90 * 16)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cy = self.height() / 2
        self._speaker(p, 1, cy, 0, muted=self._v == 0)
        self._speaker(p, self.width() - 16, cy, 3)
        g = self._groove()
        # carril hundido
        p.setPen(QPen(QColor(255, 255, 255, 170), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(g.translated(0, 1), 2.5, 2.5)
        gg = QLinearGradient(g.topLeft(), g.bottomLeft())
        gg.setColorAt(0, QColor("#9A9A9A"))
        gg.setColorAt(1, QColor("#E2E2E2"))
        p.setPen(QPen(QColor("#6E6E6E"), 1))
        p.setBrush(QBrush(gg))
        p.drawRoundedRect(g, 2.5, 2.5)
        # parte llena en azul Aqua
        fill = QRectF(g.left(), g.top(), g.width() * self._v / 100, g.height())
        if fill.width() > 1:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(theme.gel_gradient(fill)))
            p.drawRoundedRect(fill, 2.5, 2.5)
        # pomo
        kx = g.left() + g.width() * self._v / 100
        kr = QRectF(kx - 6.5, cy - 6.5, 13, 13)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(kr.translated(0, 1))
        rg = QRadialGradient(QPointF(kr.center().x(), kr.top() + 4), 9)
        rg.setColorAt(0, QColor("#FFFFFF"))
        rg.setColorAt(0.6, QColor("#E6E6E6"))
        rg.setColorAt(1, QColor("#B5B5B5"))
        p.setBrush(QBrush(rg))
        p.setPen(QPen(QColor("#666666"), 1))
        p.drawEllipse(kr)
        p.end()


class Transport(QWidget):
    prevClicked = Signal()
    playClicked = Signal()
    nextClicked = Signal()
    volumeChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self.prev = TransportButton("prev", 28)
        self.play = TransportButton("play", 34)
        self.next = TransportButton("next", 28)
        self.prev.setToolTip("Tema anterior (Ctrl+←)")
        self.play.setToolTip("Reproducir / pausa")
        self.next.setToolTip("Siguiente tema (Ctrl+→)")
        row.addStretch(1)
        for b in (self.prev, self.play, self.next):
            row.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        lay.addLayout(row)
        self.volume = VolumeSlider()
        lay.addWidget(self.volume)
        self.prev.clicked.connect(self.prevClicked)
        self.play.clicked.connect(self.playClicked)
        self.next.clicked.connect(self.nextClicked)
        self.volume.valueChanged.connect(self.volumeChanged)
        self.setFixedWidth(112)

    def set_playing(self, on: bool) -> None:
        self.play.set_playing(on)
