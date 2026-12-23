"""Panel de vista previa: forma de onda con cabezal (clic para saltar) y espectrograma para ver la calidad."""
from __future__ import annotations

import os

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPolygonF)
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolTip,
                               QVBoxLayout, QWidget)

from ..analysis import Analysis, Verdict, khz
from . import fonts, theme, util


def _spek_palette() -> list[int]:
    stops = [(0.0, (0, 0, 0)), (0.18, (0, 0, 92)), (0.36, (96, 0, 150)), (0.55, (210, 24, 70)),
             (0.72, (255, 118, 0)), (0.88, (255, 222, 40)), (1.0, (255, 255, 255))]
    out = []
    for i in range(256):
        t = i / 255
        for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
            if t0 <= t <= t1:
                k = (t - t0) / (t1 - t0)
                r, g, b = (int(c0[j] + (c1[j] - c0[j]) * k) for j in range(3))
                out.append((255 << 24) | (r << 16) | (g << 8) | b)
                break
    return out


PALETTE = _spek_palette()


class PlayButton(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.playing = False
        self.setFixedSize(26, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_playing(self, on: bool) -> None:
        self.playing = on
        self.update()

    def sizeHint(self):
        return QSize(26, 26)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        path = QPainterPath()
        path.addEllipse(r)
        colors = theme.current["gel_p"] if self.isDown() else theme.current["gel"]
        p.fillPath(path, QBrush(theme.gel_gradient(r, colors)))
        p.setPen(QPen(QColor(theme.current["gel_border"]), 1))
        p.drawPath(path)
        hl = QPainterPath()
        hl.addEllipse(QRectF(r.left() + 4, r.top() + 1.5, r.width() - 8, r.height() * 0.42))
        p.fillPath(hl, QColor(255, 255, 255, 110))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#1C1C1C"))
        c = r.center()
        if self.playing:
            p.drawRect(QRectF(c.x() - 4.5, c.y() - 5, 3.2, 10))
            p.drawRect(QRectF(c.x() + 1.3, c.y() - 5, 3.2, 10))
        else:
            tri = QPolygonF([QPointF(c.x() - 3.2, c.y() - 5.5), QPointF(c.x() + 5.5, c.y()),
                             QPointF(c.x() - 3.2, c.y() + 5.5)])
            p.drawPolygon(tri)


class WaveformView(QWidget):
    seekRequested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(70)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pmin: np.ndarray | None = None
        self.pmax: np.ndarray | None = None
        self.pos = 0.0
        self.loading: float | None = None
        self.message = ""
        self._cache_w = -1
        self._env: tuple[np.ndarray, np.ndarray] | None = None

    def clear(self, message: str = "") -> None:
        self.pmin = self.pmax = None
        self._env = None
        self.pos = 0.0
        self.message = message
        self.loading = None
        self.update()

    def set_loading(self, frac: float) -> None:
        self.loading = frac
        self.update()

    def set_peaks(self, pmin: np.ndarray, pmax: np.ndarray) -> None:
        from . import motion
        self.pmin, self.pmax = pmin, pmax
        self.loading = None
        self.message = ""
        self._cache_w = -1
        self._grow = 0.0

        def step(v):
            self._grow = v
            self.update()
        motion.tween(self, 0.0, 1.0, 450, step)  # la onda crece desde el centro
        self.update()

    def set_position(self, frac: float) -> None:
        self.pos = max(0.0, min(1.0, frac))
        self.update()

    def _envelope(self, w: int):
        if self._cache_w == w and self._env is not None:
            return self._env
        n = self.pmax.size
        edges = np.linspace(0, n, w + 1).astype(int)
        edges[-1] = n
        starts = np.minimum(edges[:-1], n - 1)
        hi = np.maximum.reduceat(self.pmax, starts)
        lo = np.minimum.reduceat(self.pmin, starts)
        peak = max(float(np.max(np.abs(self.pmax))), float(np.max(np.abs(self.pmin))), 1e-6)
        self._env = (hi / peak, lo / peak)
        self._cache_w = w
        return self._env

    def paintEvent(self, e):
        p = QPainter(self)
        r = QRectF(self.rect())
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor("#FFFFFF"))
        g.setColorAt(1, QColor("#ECF0F6"))
        p.fillRect(r, QBrush(g))
        cy = r.height() / 2
        p.setPen(QColor("#D5DCE6"))
        p.drawLine(QPointF(0, cy), QPointF(r.width(), cy))
        if self.pmax is None or self.pmax.size == 0:
            p.setPen(QColor("#8A8A8A"))
            p.setFont(fonts.ui_font(12))
            txt = self.message or (f"Analizando… {int(self.loading * 100)} %" if self.loading is not None else "")
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, txt)
            if self.loading is not None:
                p.fillRect(QRectF(0, r.height() - 3, r.width() * self.loading, 3), QColor(theme.current["acc_top"]))
            return
        w = max(1, int(r.width()))
        hi, lo = self._envelope(w)
        amp = cy * 0.9 * getattr(self, "_grow", 1.0)
        top = [QPointF(x + 0.5, cy - float(hi[x]) * amp) for x in range(w)]
        bot = [QPointF(x + 0.5, cy - float(lo[x]) * amp) for x in reversed(range(w))]
        poly = QPolygonF(top + bot)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        un = QLinearGradient(0, 0, 0, r.height())
        un.setColorAt(0, QColor("#A9C6EC"))
        un.setColorAt(0.5, QColor("#7FA5D8"))
        un.setColorAt(1, QColor("#A9C6EC"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(un))
        p.drawPolygon(poly)
        px = self.pos * r.width()
        if px > 0:
            p.save()
            p.setClipRect(QRectF(0, 0, px, r.height()))
            pl = QLinearGradient(0, 0, 0, r.height())
            pl.setColorAt(0, QColor(theme.current["acc_top"]))
            pl.setColorAt(0.5, QColor(theme.current["acc_bot"]).darker(115))
            pl.setColorAt(1, QColor(theme.current["acc_top"]))
            p.setBrush(QBrush(pl))
            p.drawPolygon(poly)
            p.restore()
        p.setPen(QPen(QColor("#1E1E1E"), 1))
        p.drawLine(QPointF(px, 0), QPointF(px, r.height()))
        p.setBrush(QColor("#1E1E1E"))
        p.drawPolygon(QPolygonF([QPointF(px - 4, 0), QPointF(px + 4, 0), QPointF(px, 5)]))
        p.drawPolygon(QPolygonF([QPointF(px - 4, r.height()), QPointF(px + 4, r.height()), QPointF(px, r.height() - 5)]))

    def mousePressEvent(self, e):
        if self.pmax is not None and e.button() == Qt.MouseButton.LeftButton:
            self.seekRequested.emit(max(0.0, min(1.0, e.position().x() / max(1, self.width()))))

    def mouseMoveEvent(self, e):
        if self.pmax is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.seekRequested.emit(max(0.0, min(1.0, e.position().x() / max(1, self.width()))))


class SpectrogramView(QWidget):
    seekRequested = Signal(float)
    AXIS = 44

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(180)
        self.setMouseTracking(True)
        self.img: QImage | None = None
        self._arr = None
        self.a: Analysis | None = None
        self.pos = 0.0
        self.message = ""

    def clear(self, message: str = "") -> None:
        self.img = None
        self.a = None
        self.message = message
        self.update()

    def set_analysis(self, a: Analysis) -> None:
        self.a = a
        arr = np.ascontiguousarray(a.spec.T[::-1])  # filas = frecuencia (agudos arriba), columnas = tiempo
        self._arr = arr
        h, w = arr.shape
        img = QImage(arr.data, w, h, w, QImage.Format.Format_Indexed8)
        img.setColorTable(PALETTE)
        self.img = img
        self.message = ""
        from . import motion
        self._alpha = 0.0

        def step(v):
            self._alpha = v
            self.update()
        motion.tween(self, 0.0, 1.0, 320, step)
        self.update()

    def set_position(self, frac: float) -> None:
        self.pos = frac
        self.update()

    def _plot(self) -> QRectF:
        return QRectF(self.AXIS, 6, self.width() - self.AXIS - 8, self.height() - 12)

    def paintEvent(self, e):
        p = QPainter(self)
        r = QRectF(self.rect())
        bg = QLinearGradient(r.topLeft(), r.bottomLeft())
        bg.setColorAt(0, QColor("#2B2B2B"))
        bg.setColorAt(1, QColor("#1A1A1A"))
        p.fillRect(r, QBrush(bg))
        plot = self._plot()
        p.fillRect(plot, QColor("#000000"))
        if self.img is None or self.a is None:
            p.setPen(QColor("#9A9A9A"))
            p.setFont(fonts.ui_font(12))
            p.drawText(plot, Qt.AlignmentFlag.AlignCenter, self.message or "Espectrograma")
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(getattr(self, "_alpha", 1.0))
        p.drawImage(plot, self.img)
        p.setOpacity(1.0)
        nyq = self.a.nyquist
        p.setFont(fonts.ui_font(10))
        step = 2000 if plot.height() > 160 and nyq <= 24000 else 5000
        f = 0
        while f <= nyq:
            y = plot.bottom() - plot.height() * f / nyq
            p.setPen(QColor(255, 255, 255, 40))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QColor("#BDBDBD"))
            p.drawText(QRectF(0, y - 7, self.AXIS - 6, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{f // 1000}k")
            f += step
        if self.a.cutoff_hz and self.a.cutoff_hz < nyq - 700:
            y = plot.bottom() - plot.height() * self.a.cutoff_hz / nyq
            pen = QPen(QColor("#7CF0FF"), 1, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            label = f"corte {khz(self.a.cutoff_hz)}"
            fm = QFontMetrics(p.font())
            lw = fm.horizontalAdvance(label) + 10
            box = QRectF(plot.right() - lw - 4, y - 16, lw, 14)
            p.fillRect(box, QColor(0, 0, 0, 170))
            p.setPen(QColor("#7CF0FF"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
        if self.pos > 0:
            x = plot.left() + plot.width() * self.pos
            p.setPen(QPen(QColor(255, 255, 255, 200), 1))
            p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        p.setPen(QColor("#5A5A5A"))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(plot)

    def mousePressEvent(self, e):
        plot = self._plot()
        if self.a is not None and plot.contains(e.position()):
            self.seekRequested.emit((e.position().x() - plot.left()) / plot.width())

    def mouseMoveEvent(self, e):
        plot = self._plot()
        if self.a is None or not plot.contains(e.position()):
            return
        fy = (plot.bottom() - e.position().y()) / plot.height() * self.a.nyquist
        tx = (e.position().x() - plot.left()) / plot.width() * self.a.duration
        QToolTip.showText(e.globalPosition().toPoint(), f"{khz(fy)} · {util.duration(tx) or '0:00'}", self)


class _Pill(QLabel):
    COLORS = {"bueno": ("#DDF2D3", "#2F7A1F", "#9CCB8A"), "dudoso": ("#FFF0C7", "#8A5A00", "#E3C060"),
              "malo": ("#FBD9D5", "#A3231B", "#E39B93"), "info": ("#ECECEC", "#555555", "#C4C4C4")}

    def set_verdict(self, v: Verdict | None) -> None:
        if v is None:
            self.hide()
            return
        bg, fg, bd = self.COLORS.get(v.level, self.COLORS["info"])
        self.setText(v.title)
        self.setToolTip(v.detail)
        self.setStyleSheet(f"QLabel {{ background: {bg}; color: {fg}; border: 1px solid {bd}; border-radius: 9px;"
                           f" padding: 1px 9px; font-weight: 600; }}")
        self.show()


class _Elided(QLabel):
    """Etiqueta que recorta con «…» en vez de empujar a los botones de al lado."""

    def minimumSizeHint(self) -> QSize:
        return QSize(24, super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:
        return QSize(min(super().sizeHint().width(), 420), super().sizeHint().height())

    def paintEvent(self, e):
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().color(self.foregroundRole()))
        txt = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)
        p.end()


class PreviewPanel(QWidget):
    seek = Signal(float)
    playPause = Signal()
    closed = Signal()
    spectrumToggled = Signal(bool)
    coverClicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = ""
        self.duration = 0.0
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QWidget()
        head.setObjectName("PreviewHead")
        head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        head.setStyleSheet("#PreviewHead { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #F4F4F4,"
                           " stop:1 #DEDEDE); border-top: 1px solid #8E8E8E; border-bottom: 1px solid #A8A8A8; }")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(10, 5, 8, 5)
        hl.setSpacing(8)
        self.play_btn = PlayButton()
        self.play_btn.clicked.connect(self.playPause.emit)
        hl.addWidget(self.play_btn)
        from .info import CoverWell
        self.cover = CoverWell(34, accept_drops=False)
        self.cover.setToolTip("Carátula · clic para cambiarla")
        self.cover.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cover.clicked.connect(self.coverClicked.emit)
        hl.addWidget(self.cover)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.title = _Elided("")
        self.title.setFont(fonts.ui_font(13, QFont.Weight.DemiBold))
        self.info = _Elided("")
        self.info.setObjectName("Muted")
        col.addWidget(self.title)
        col.addWidget(self.info)
        hl.addLayout(col, 1)
        self.time = QLabel("")
        self.time.setFont(fonts.ui_font(12))
        self.time.setMinimumWidth(self.time.fontMetrics().horizontalAdvance("00:00 / 00:00") + 8)
        self.time.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        hl.addWidget(self.time)
        self.pill = _Pill()
        self.pill.hide()
        hl.addWidget(self.pill)
        self.b_wave = QPushButton("Onda")
        self.b_spec = QPushButton("Espectro")
        for b, side in ((self.b_wave, "left"), (self.b_spec, "right")):
            b.setCheckable(True)
            b.setProperty("seg", side)
            b.setMinimumWidth(max(70, b.fontMetrics().horizontalAdvance(b.text()) + 26))
        self.b_wave.setChecked(True)
        grp = QButtonGroup(self)
        grp.setExclusive(True)
        grp.addButton(self.b_wave)
        grp.addButton(self.b_spec)
        self.b_spec.toggled.connect(self._toggle_spec)
        self.b_wave.setToolTip("Solo la forma de onda")
        self.b_spec.setToolTip("Onda + espectrograma para ver la calidad real (detecta FLAC y 320 falsos)")
        seg = QHBoxLayout()
        seg.setSpacing(0)
        seg.addWidget(self.b_wave)
        seg.addWidget(self.b_spec)
        hl.addLayout(seg)
        close = QPushButton("×")
        close.setProperty("square", True)
        close.setToolTip("Cerrar vista previa")
        close.clicked.connect(self._close)
        hl.addWidget(close)
        lay.addWidget(head)
        self.detail = QLabel("")
        self.detail.setObjectName("Muted")
        self.detail.setContentsMargins(12, 2, 12, 2)
        self.detail.setStyleSheet("background: #F7F7F7; border-bottom: 1px solid #DADADA;")
        self.detail.hide()
        lay.addWidget(self.detail)
        self.wave = WaveformView()
        self.wave.seekRequested.connect(self.seek.emit)
        lay.addWidget(self.wave)
        self.spec = SpectrogramView()
        self.spec.seekRequested.connect(self.seek.emit)
        self.spec.hide()
        lay.addWidget(self.spec)

    def _toggle_spec(self, on: bool) -> None:
        from . import motion
        if self.isVisible():
            motion.slide_height(self.spec, on)
        else:
            self.spec.setVisible(on)
        self.spectrumToggled.emit(on)

    def show_spectrum(self, on: bool) -> None:
        (self.b_spec if on else self.b_wave).setChecked(True)
        self.spec.setVisible(on)

    def _close(self) -> None:
        from . import motion
        self.closed.emit()
        motion.slide_height(self, False)

    def open(self, path: str, title: str, info: str, duration: float) -> None:
        self.path = path
        self.duration = duration
        self.title.setText(title)
        self.title.setToolTip(path)
        self.info.setText(info)
        self._load_cover()
        self.pill.set_verdict(None)
        self.detail.hide()
        self.wave.clear()
        self.wave.set_loading(0.0)
        self.spec.clear("Analizando…")
        self.set_position(0, duration * 1000)
        if not self.isVisible():
            from . import motion
            motion.slide_height(self, True)

    def _load_cover(self) -> None:
        from .. import songinfo as SI
        self.cover.set_image(SI.cover_of(self.path) if self.path else None)

    def refresh_meta(self) -> None:
        """Tras editar las propiedades: título y carátula nuevos."""
        if not self.path:
            return
        from ..tags import read_tags
        t = read_tags(self.path)
        title = t["title"] or os.path.splitext(os.path.basename(self.path))[0]
        self.title.setText(f"{title} — {t['artist']}" if t["artist"] else title)
        self._load_cover()

    def set_loading(self, frac: float) -> None:
        self.wave.set_loading(frac)
        self.spec.message = f"Analizando… {int(frac * 100)} %"
        self.spec.update()

    def set_analysis(self, a: Analysis, v: Verdict) -> None:
        self.wave.set_peaks(a.peaks_min, a.peaks_max)
        self.spec.set_analysis(a)
        self.pill.set_verdict(v)
        extra = []
        if a.clipped > 0.001:
            extra.append(f"saturación en el {a.clipped * 100:.1f} % de las muestras".replace(".", ","))
        extra.append(f"pico {a.peak_db:.1f} dBFS · RMS {a.rms_db:.1f} dB".replace(".", ","))
        self.detail.setText(v.detail + "   ·   " + " · ".join(extra))
        self.detail.show()
        if not self.duration:
            self.duration = a.duration

    def set_failed(self, msg: str) -> None:
        self.wave.clear(f"No se puede analizar: {msg}")
        self.spec.clear(msg)

    def set_position(self, ms: float, dur_ms: float) -> None:
        dur = dur_ms / 1000 if dur_ms > 0 else self.duration
        frac = (ms / 1000) / dur if dur else 0.0
        self.wave.set_position(frac)
        self.spec.set_position(frac)
        self.time.setText(f"{util.duration(ms / 1000) or '0:00'} / {util.duration(dur) or '—'}")

    def set_playing(self, on: bool) -> None:
        self.play_btn.set_playing(on)


def describe(path: str, info: dict) -> str:
    parts = [os.path.splitext(path)[1].lstrip(".").upper()]
    if info.get("sr"):
        parts.append(f"{info['sr'] / 1000:g} kHz".replace(".", ","))
    if info.get("bits"):
        parts.append(f"{info['bits']} bit")
    if info.get("channels"):
        parts.append({1: "mono", 2: "estéreo"}.get(info["channels"], f"{info['channels']} canales"))
    if info.get("bitrate"):
        parts.append(f"{util.n(info['bitrate'])} kbps" + (" VBR" if info.get("vbr") else ""))
    if info.get("length"):
        parts.append(util.duration(info["length"]))
    try:
        parts.append(util.size(os.path.getsize(path)))
    except OSError:
        pass
    return " · ".join(parts)
