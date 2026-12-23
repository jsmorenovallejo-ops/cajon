"""La pantalla del deck: onda de 3 bandas (graves azules, medios naranjas, agudos blancos, como en los CDJ),
el grid con el «1» en rojo, los cues, la vista general de la canción y los pads de hot cues.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QWidget

from .. import cues as CU
from . import fonts

SECTION_COLOR = {"intro": QColor(40, 226, 20, 150), "main": QColor(230, 40, 40, 150),
                 "break": QColor(48, 90, 255, 170), "outro": QColor(144, 50, 255, 160)}
SECTION_NAME = {"intro": "Intro", "main": "Tema", "break": "Break", "outro": "Outro"}
RGB = {"low": (47, 107, 255), "mid": (242, 154, 46), "high": (238, 238, 238)}
DOWNBEAT = QColor("#FF3B30")


def _screen(p: QPainter, r: QRectF, radius: float = 6) -> QPainterPath:
    """Fondo de pantalla de CDJ: negro azulado con un poco de profundidad."""
    path = QPainterPath()
    path.addRoundedRect(r, radius, radius)
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor("#15181D"))
    g.setColorAt(0.5, QColor("#0C0E11"))
    g.setColorAt(1, QColor("#14171C"))
    p.fillPath(path, g)
    return path


def _columns(bands: np.ndarray, fps: float, t0: float, span: float, w: int) -> np.ndarray:
    """Máximo de cada banda por columna de píxeles → (3, w) en 0–1."""
    n = bands.shape[1]
    edges = (t0 + np.arange(w + 1) * (span / w)) * fps
    a = np.floor(edges[:-1]).astype(np.int64)
    b = np.maximum(a + 1, np.floor(edges[1:]).astype(np.int64))
    valid = (b > 0) & (a < n)
    a = np.clip(a, 0, n - 1)
    b = np.clip(b, 1, n)
    out = np.zeros((3, w), np.float32)
    if not valid.any():
        return out
    # máximo por tramo con una tabla dispersa (rápido incluso muy alejado)
    lens = b - a
    if lens.max() <= 4:
        for k in range(int(lens.max())):
            idx = np.minimum(a + k, b - 1)
            out = np.maximum(out, bands[:, idx].astype(np.float32))
    else:
        cut = np.unique(np.concatenate([a[valid], [n]]))
        red = np.maximum.reduceat(bands, cut[:-1], axis=1).astype(np.float32)
        pos = np.searchsorted(cut[:-1], a, side="right") - 1
        out = red[:, np.clip(pos, 0, red.shape[1] - 1)]
    out[:, ~valid] = 0
    return out / 255.0


def _wave_image(cols: np.ndarray, h: int, scale=(1.0, 0.78, 0.52)) -> QImage:
    """Onda simétrica en RGBA: graves detrás, medios encima y agudos delante."""
    w = cols.shape[1]
    mid = (h - 1) / 2.0
    y = np.abs(np.arange(h, dtype=np.float32)[:, None] - mid)
    img = np.zeros((h, w, 4), np.uint8)
    for (name, rgb), k, row in zip(RGB.items(), scale, cols):
        hh = (np.power(row, 0.8) * mid * k)[None, :]
        m = y <= hh
        img[m] = (*rgb, 255)
    # un poco de sombra en los bordes para que no parezca plana
    qi = QImage(img.data, w, h, 4 * w, QImage.Format.Format_RGBA8888)
    return qi.copy()


# ---------------------------------------------------------------------------
class ZoomWave(QWidget):
    """La onda grande que pasa por debajo del cabezal (fijo en el centro)."""
    seekRequested = Signal(float)   # segundos
    gridMoved = Signal(float)       # arrastrar con Alt (o botón derecho) mueve el grid estos segundos
    scrubbing = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bands: np.ndarray | None = None
        self.fps = CU.FPS
        self.duration = 0.0
        self.grid: CU.Grid | None = None
        self.cues: list[CU.Cue] = []
        self.sections: list[CU.Section] = []
        self.pos = 0.0
        self.span = 8.0
        self.message = "Elige una canción de la lista de abajo"
        self._drag = None
        self._img_key = None
        self._img = None
        self.setMinimumHeight(150)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def set_track(self, bands, duration, grid, cues, sections) -> None:
        self.bands, self.duration, self.grid, self.cues, self.sections = bands, duration, grid, cues, sections
        self._img_key = None
        self.update()

    def set_pos(self, t: float) -> None:
        self.pos = float(t)
        self.update()

    def zoom(self, factor: float) -> None:
        self.span = float(np.clip(self.span * factor, 2.0, 96.0))
        self._img_key = None
        self.update()

    def _plot(self) -> QRectF:
        return QRectF(1, 16, self.width() - 2, self.height() - 26)

    def x_of(self, t: float) -> float:
        w = self.width()
        return w / 2 + (t - self.pos) / self.span * w

    def t_of(self, x: float) -> float:
        w = max(1, self.width())
        return self.pos + (x - w / 2) / w * self.span

    # -- ratón: arrastrar = mover la canción (como el jog); Alt o botón derecho = mover el grid
    def mousePressEvent(self, e):
        grid = e.button() == Qt.MouseButton.RightButton or bool(e.modifiers() & Qt.KeyboardModifier.AltModifier)
        self._drag = ("grid" if grid else "scrub", e.position().x(), self.pos, e.position().x())
        self.setCursor(Qt.CursorShape.SizeHorCursor if grid else Qt.CursorShape.ClosedHandCursor)
        self.scrubbing.emit(True)

    def mouseMoveEvent(self, e):
        if not self._drag:
            return
        kind, x0, p0, xl = self._drag
        x = e.position().x()
        if kind == "scrub":
            self.seekRequested.emit(max(0.0, min(self.duration, p0 - (x - x0) / max(1, self.width()) * self.span)))
        else:
            self.gridMoved.emit((x - xl) / max(1, self.width()) * self.span)
            self._drag = (kind, x0, p0, x)

    def mouseReleaseEvent(self, e):
        if self._drag and self._drag[0] == "scrub" and abs(e.position().x() - self._drag[1]) < 3:
            self.seekRequested.emit(max(0.0, min(self.duration, self.t_of(e.position().x()))))  # clic = ir ahí
        self._drag = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.scrubbing.emit(False)

    def wheelEvent(self, e):
        self.zoom(1 / 1.25 if e.angleDelta().y() > 0 else 1.25)

    # -- dibujo
    def paintEvent(self, e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = _screen(p, r)
        p.setClipPath(clip)
        w, h = self.width(), self.height()
        if self.bands is None or not self.duration:
            p.setPen(QColor("#8A93A0"))
            p.setFont(fonts.ui_font(13))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.message)
            p.end()
            return
        t0 = self.pos - self.span / 2
        plot = self._plot()
        # secciones (franja de arriba)
        for s in self.sections:
            x1, x2 = self.x_of(s.start), self.x_of(s.end)
            if x2 < 0 or x1 > w:
                continue
            p.fillRect(QRectF(x1, 0, x2 - x1, 4), SECTION_COLOR.get(s.kind, QColor(90, 90, 90)))
        # onda (en el centro de la zona de dibujo)
        key = (round(t0 * self.fps), w, int(plot.height()), self.span)
        if key != self._img_key:
            cols = _columns(self.bands, self.fps, t0, self.span, w)
            self._img = _wave_image(cols, int(plot.height()))
            self._img_key = key
        p.drawImage(QPointF(0, plot.top()), self._img)
        # lo que ya ha sonado, un poco más apagado (como en los CDJ)
        p.fillRect(QRectF(0, plot.top(), w / 2, plot.height()), QColor(0, 0, 0, 70))
        # grid
        g = self.grid
        if g is not None and g.bpm > 0:
            i0 = int(np.floor(g.index(t0))) - 1
            i1 = int(np.ceil(g.index(t0 + self.span))) + 1
            only_bars = self.span / g.beat > 64
            p.setFont(fonts.ui_font(10, QFont.Weight.DemiBold))
            for i in range(i0, i1 + 1):
                down = i % g.beats_per_bar == 0
                if only_bars and not down:
                    continue
                x = self.x_of(g.time(i))
                if down:
                    bar = i // g.beats_per_bar + 1
                    phrase = (bar - 1) % 16 == 0
                    p.setPen(QPen(DOWNBEAT if not phrase else QColor("#FF6A3D"), 2 if phrase else 1.4))
                    p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
                    if bar >= 1 and (self.span < 40 or (bar - 1) % 4 == 0):
                        p.setPen(QColor("#FFFFFF") if phrase else QColor("#C9CED6"))
                        p.drawText(QRectF(x + 3, 3, 60, 13), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                                   str(bar))
                else:
                    p.setPen(QPen(QColor(255, 255, 255, 70), 1))
                    p.drawLine(QPointF(x, plot.top() + plot.height() * 0.2),
                               QPointF(x, plot.bottom() - plot.height() * 0.2))
        # cues
        for c in self.cues:
            x = self.x_of(c.pos)
            if x < -40 or x > w + 40:
                continue
            col = QColor(c.color or "#E62828")
            if c.is_hot:
                p.setPen(QPen(col, 1.6))
                p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
                tag = QRectF(x, plot.top(), 15, 14)
                p.fillRect(tag, col)
                p.setPen(QColor("#FFFFFF"))
                p.setFont(fonts.ui_font(10, QFont.Weight.Bold))
                p.drawText(tag, Qt.AlignmentFlag.AlignCenter, c.letter)
            else:
                tri = QPolygonF([QPointF(x - 6, h - 1), QPointF(x + 6, h - 1), QPointF(x, h - 9)])
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#E62828"))
                p.drawPolygon(tri)
                p.setPen(QPen(QColor(230, 40, 40, 150), 1, Qt.PenStyle.DashLine))
                p.drawLine(QPointF(x, plot.top()), QPointF(x, h - 9))
        # cabezal fijo en el centro
        cx = w / 2
        p.setPen(QPen(QColor("#FFFFFF"), 2))
        p.drawLine(QPointF(cx, 0), QPointF(cx, h))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(DOWNBEAT)
        p.drawPolygon(QPolygonF([QPointF(cx - 6, 0), QPointF(cx + 6, 0), QPointF(cx, 7)]))
        p.drawPolygon(QPolygonF([QPointF(cx - 6, h), QPointF(cx + 6, h), QPointF(cx, h - 7)]))
        p.setClipping(False)
        p.setPen(QPen(QColor(0, 0, 0, 160), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(clip)
        p.end()


# ---------------------------------------------------------------------------
class Overview(QWidget):
    """Toda la canción en pequeño: secciones, cues, dónde estás y la ventana que se ve arriba."""
    seekRequested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bands = None
        self.fps = CU.FPS
        self.duration = 0.0
        self.cues: list[CU.Cue] = []
        self.sections: list[CU.Section] = []
        self.pos = 0.0
        self.span = 8.0
        self._img = None
        self._img_key = None
        self.setFixedHeight(38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_track(self, bands, duration, cues, sections) -> None:
        self.bands, self.duration, self.cues, self.sections = bands, duration, cues, sections
        self._img_key = None
        self.update()

    def set_pos(self, t: float, span: float) -> None:
        self.pos, self.span = t, span
        self.update()

    def _seek(self, x: float) -> None:
        if self.duration:
            self.seekRequested.emit(max(0.0, min(self.duration, x / max(1, self.width()) * self.duration)))

    def mousePressEvent(self, e):
        self._seek(e.position().x())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._seek(e.position().x())

    def paintEvent(self, e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = _screen(p, r, 4)
        p.setClipPath(clip)
        w, h = self.width(), self.height()
        if self.bands is not None and self.duration:
            sx = w / self.duration
            for s in self.sections:
                p.fillRect(QRectF(s.start * sx, h - 4, (s.end - s.start) * sx, 4),
                           SECTION_COLOR.get(s.kind, QColor(90, 90, 90)))
            key = (w, h)
            if key != self._img_key:
                cols = _columns(self.bands, self.fps, 0.0, self.duration, w)
                self._img = _wave_image(cols, h - 12)
                self._img_key = key
            p.drawImage(QPointF(0, 4), self._img)
            p.fillRect(QRectF(0, 0, self.pos * sx, h), QColor(0, 0, 0, 110))   # lo ya sonado
            win = QRectF((self.pos - self.span / 2) * sx, 1, self.span * sx, h - 2)
            p.setPen(QPen(QColor(255, 255, 255, 150), 1))
            p.setBrush(QColor(255, 255, 255, 25))
            p.drawRect(win)
            for c in self.cues:
                x = c.pos * sx
                if c.is_hot:
                    p.fillRect(QRectF(x - 1, 0, 3, 7), QColor(c.color or "#E62828"))
                else:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor("#E62828"))
                    p.drawPolygon(QPolygonF([QPointF(x - 4, h - 4), QPointF(x + 4, h - 4), QPointF(x, h - 10)]))
            p.setPen(QPen(QColor("#FFFFFF"), 1.5))
            p.drawLine(QPointF(self.pos * sx, 0), QPointF(self.pos * sx, h))
        p.setClipping(False)
        p.setPen(QPen(QColor(0, 0, 0, 160), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(clip)
        p.end()


# ---------------------------------------------------------------------------
class HotPad(QAbstractButton):
    """Pad de hot cue (A–H): de su color si está puesto, gris oscuro si está libre."""

    def __init__(self, slot: int, parent=None):
        super().__init__(parent)
        self.slot = slot
        self.cue: CU.Cue | None = None
        self.time_text = ""
        self.setFixedHeight(40)
        self.setMinimumWidth(62)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_cue(self, cue: CU.Cue | None, time_text: str = "") -> None:
        self.cue, self.time_text = cue, time_text
        self.setToolTip(f"Hot cue {CU.HOT[self.slot]}: {cue.name or 'sin nombre'} · {time_text}\n"
                        f"Clic: saltar · Mayús+{self.slot + 1}: ponerlo aquí · clic derecho: más"
                        if cue else f"Hot cue {CU.HOT[self.slot]} libre: clic (o Mayús+{self.slot + 1}) para "
                                    "ponerlo donde estás")
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(92, 44)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -2)
        path = QPainterPath()
        path.addRoundedRect(r, 6, 6)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 150))
        p.drawRoundedRect(r.translated(0, 1), 6, 6)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        if self.cue is not None:
            c = QColor(self.cue.color or "#E62828")
            if self.isDown():
                c = c.darker(130)
            g.setColorAt(0, c.lighter(135))
            g.setColorAt(0.5, c)
            g.setColorAt(1, c.darker(125))
        else:
            g.setColorAt(0, QColor("#3A3E46" if not self.isDown() else "#2A2D33"))
            g.setColorAt(1, QColor("#1D2025"))
        p.fillPath(path, g)
        gl = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + r.height() * 0.5))
        gl.setColorAt(0, QColor(255, 255, 255, 90))
        gl.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillPath(path, gl)
        p.setPen(QPen(QColor(0, 0, 0, 150), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setFont(fonts.ui_font(15, QFont.Weight.Bold))
        p.setPen(QColor("#FFFFFF") if self.cue else QColor("#8A919C"))
        p.drawText(r.adjusted(8, 2, 0, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, CU.HOT[self.slot])
        if self.cue is not None:
            p.setFont(fonts.ui_font(11, QFont.Weight.DemiBold))
            name = p.fontMetrics().elidedText(self.cue.name or "", Qt.TextElideMode.ElideRight, int(r.width() - 30))
            p.drawText(r.adjusted(26, 4, -6, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, name)
            p.setFont(fonts.ui_font(10))
            p.setPen(QColor(255, 255, 255, 210))
            p.drawText(r.adjusted(8, 0, -6, -4), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom,
                       self.time_text)
        p.end()
