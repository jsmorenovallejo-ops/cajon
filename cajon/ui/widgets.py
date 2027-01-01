"""Componentes con aspecto Mac OS X 2005–2008: semáforo, barra unificada, LCD de iTunes, barras Aqua..."""
from __future__ import annotations

from PySide6.QtCore import (QEasingCurve, QEvent, QEventLoop, QPoint, QPointF, QPropertyAnimation, QRect,
                            QRectF, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QKeySequence, QLinearGradient, QPainter,
                           QPainterPath, QPen, QShortcut)
from PySide6.QtWidgets import (QAbstractButton, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import fonts, icons, theme


def primary(btn: QPushButton) -> QPushButton:
    btn.setProperty("primary", True)
    btn.setDefault(False)
    btn.setAutoDefault(False)
    return btn


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def _emboss_text(p: QPainter, rect: QRectF, flags, text: str, color: QColor, shadow=QColor(255, 255, 255, 170)):
    p.setPen(shadow)
    p.drawText(rect.translated(0, 1), flags, text)
    p.setPen(color)
    p.drawText(rect, flags, text)


# ---------------------------------------------------------------------------
# Semáforo
# ---------------------------------------------------------------------------
class TrafficLights(QWidget):
    closeClicked = Signal()
    minimizeClicked = Signal()
    zoomClicked = Signal()

    COLORS = {
        "close": ("#FFB3AA", "#F25A4B", "#C9281C", "#9E1F15"),
        "min": ("#FFF0A8", "#F7C43A", "#D79A0B", "#9C6E05"),
        "zoom": ("#D7F8B5", "#7ED957", "#3EA82B", "#2B7A1E"),
    }

    def __init__(self, parent=None, only_close: bool = False):
        super().__init__(parent)
        self.only_close = only_close
        self.setFixedSize(58, 16)
        self.setMouseTracking(True)
        self._hover = False
        self._pressed: str | None = None

    def _rects(self) -> dict[str, QRectF]:
        return {k: QRectF(1 + i * 20, 1.5, 13, 13) for i, k in enumerate(("close", "min", "zoom"))}

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        for k, r in self._rects().items():
            if r.adjusted(-3, -3, 3, 3).contains(e.position()):
                if self.only_close and k != "close":
                    return
                self._pressed = k
                self.update()
                return

    def mouseReleaseEvent(self, e):
        k = self._pressed
        self._pressed = None
        self.update()
        if k and self._rects()[k].adjusted(-3, -3, 3, 3).contains(e.position()):
            {"close": self.closeClicked, "min": self.minimizeClicked, "zoom": self.zoomClicked}[k].emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = self.window().isActiveWindow()
        for k, r in self._rects().items():
            disabled = self.only_close and k != "close"
            if active and not disabled:
                c = self.COLORS[k]
            else:
                c = ("#F3F3F3", "#D7D7D7", "#B7B7B7", "#8E8E8E")
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, QColor(c[1]))
            g.setColorAt(1, QColor(c[2]))
            if self._pressed == k:
                g.setColorAt(0, QColor(c[2]))
            path = QPainterPath()
            path.addEllipse(r)
            p.fillPath(path, QBrush(g))
            glow = QPainterPath()
            glow.addEllipse(r.adjusted(2.5, 5.5, -2.5, -0.5))
            p.fillPath(glow, QColor(255, 255, 255, 60))
            hl = QPainterPath()
            hl.addEllipse(QRectF(r.left() + 2.6, r.top() + 0.9, r.width() - 5.2, r.height() * 0.45))
            hg = QLinearGradient(hl.boundingRect().topLeft(), hl.boundingRect().bottomLeft())
            hg.setColorAt(0, QColor(255, 255, 255, 230))
            hg.setColorAt(1, QColor(255, 255, 255, 30))
            p.fillPath(hl, QBrush(hg))
            p.setPen(QPen(QColor(c[3]), 0.9))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r)
            if self._hover and active and not disabled:
                pen = QPen(QColor(0, 0, 0, 150), 1.4)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                cx, cy = r.center().x(), r.center().y()
                if k == "close":
                    p.drawLine(QPointF(cx - 2.6, cy - 2.6), QPointF(cx + 2.6, cy + 2.6))
                    p.drawLine(QPointF(cx - 2.6, cy + 2.6), QPointF(cx + 2.6, cy - 2.6))
                elif k == "min":
                    p.drawLine(QPointF(cx - 3, cy), QPointF(cx + 3, cy))
                else:
                    p.drawLine(QPointF(cx - 3, cy), QPointF(cx + 3, cy))
                    p.drawLine(QPointF(cx, cy - 3), QPointF(cx, cy + 3))


# ---------------------------------------------------------------------------
# Barra de herramientas unificada (título + herramientas, como Leopard / iTunes)
# ---------------------------------------------------------------------------
class UnifiedToolbar(QWidget):
    def __init__(self, title: str, parent=None, frameless: bool = True):
        super().__init__(parent)
        self.title = title
        self.frameless = frameless
        self.setFixedHeight(84 if frameless else 64)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(9, 4 if frameless else 6, 12, 7)
        outer.setSpacing(2)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.lights = TrafficLights(self)
        top.addWidget(self.lights)
        top.addStretch(1)
        if frameless:
            outer.addLayout(top)
        else:
            self.lights.hide()
        self.row = QHBoxLayout()
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(4)
        outer.addLayout(self.row, 1)

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect()
        active = self.window().isActiveWindow()
        g = QLinearGradient(0, 0, 0, r.height())
        if active:
            g.setColorAt(0, QColor("#ECECEC"))
            g.setColorAt(1, QColor("#B9B9B9"))
        else:
            g.setColorAt(0, QColor("#F7F7F7"))
            g.setColorAt(1, QColor("#DCDCDC"))
        p.fillRect(r, QBrush(g))
        p.setPen(QColor(255, 255, 255, 200))
        p.drawLine(0, 0, r.width(), 0)
        p.setPen(QColor("#5E5E5E") if active else QColor("#9A9A9A"))
        p.drawLine(0, r.height() - 1, r.width(), r.height() - 1)
        if self.frameless:
            f = fonts.ui_font(13, QFont.Weight.DemiBold)
            p.setFont(f)
            tw = QFontMetrics(f).horizontalAdvance(self.title)
            _emboss_text(p, QRectF(0, 2, r.width(), 18), Qt.AlignmentFlag.AlignCenter, self.title,
                         QColor("#2B2B2B") if active else QColor("#8C8C8C"))
            sf = fonts.display_font(7, 1.5)
            sf.setCapitalization(QFont.Capitalization.MixedCase)
            p.setFont(sf)
            _emboss_text(p, QRectF(r.width() / 2 + tw / 2 + 7, 4, 120, 18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "by corsa",
                         QColor("#6E6E6E") if active else QColor("#A8A8A8"))

    def changeEvent(self, e):
        if e.type() == QEvent.Type.ActivationChange:
            self.update()
        super().changeEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.frameless:
            h = self.window().windowHandle()
            if h is not None:
                h.startSystemMove()

    def mouseDoubleClickEvent(self, e):
        if self.frameless:
            w = self.window()
            w.showNormal() if w.isMaximized() else w.showMaximized()


class ToolbarButton(QToolButton):
    def __init__(self, text: str, icon_name: str, parent=None):
        super().__init__(parent)
        self.setObjectName("TB")
        self.setText(text)
        self.setIcon(icons.icon(icon_name, 24))
        self.setIconSize(QSize(24, 24))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setFont(fonts.ui_font(11))
        self.setMinimumWidth(52)
        self.setCursor(Qt.CursorShape.ArrowCursor)


# ---------------------------------------------------------------------------
# Barra de progreso Aqua (barber pole)
# ---------------------------------------------------------------------------
def paint_progress(p: QPainter, rect: QRectF, fraction: float | None, phase: float) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rad = rect.height() / 2
    track = QPainterPath()
    track.addRoundedRect(rect, rad, rad)
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    g.setColorAt(0, QColor("#BDBDBD"))
    g.setColorAt(0.5, QColor("#E9E9E9"))
    g.setColorAt(1, QColor("#F7F7F7"))
    p.fillPath(track, QBrush(g))
    w = rect.width() if fraction is None else max(rect.height(), rect.width() * max(0.0, min(1.0, fraction)))
    fr = QRectF(rect.left(), rect.top(), w, rect.height())
    fill = QPainterPath()
    fill.addRoundedRect(fr, rad, rad)
    p.fillPath(fill, QBrush(theme.gel_gradient(fr)))
    p.setClipPath(fill)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 70))
    step = rect.height() * 1.6
    x = rect.left() - rect.height() * 2 + (phase % step)
    while x < fr.right() + step:
        para = QPainterPath()
        para.moveTo(x, rect.bottom())
        para.lineTo(x + rect.height(), rect.top())
        para.lineTo(x + rect.height() * 1.8, rect.top())
        para.lineTo(x + rect.height() * 0.8, rect.bottom())
        para.closeSubpath()
        p.drawPath(para)
        x += step
    p.setClipping(False)
    p.setPen(QPen(QColor(theme.current["gel_border"]), 0.9))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(fill)
    p.setPen(QPen(QColor("#7A7A7A"), 0.9))
    p.drawPath(track)
    p.restore()


class AquaProgress(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(12)
        self.fraction: float | None = None
        self.phase = 0.0
        self._t = QTimer(self)
        self._t.timeout.connect(self._tick)
        self._t.start(40)

    def set_fraction(self, f: float | None) -> None:
        self.fraction = f
        self.update()

    def _tick(self):
        self.phase += 0.9
        if self.isVisible():
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        paint_progress(p, QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), self.fraction, self.phase)


# ---------------------------------------------------------------------------
# Pantalla LCD (iTunes)
# ---------------------------------------------------------------------------
class LCD(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(330)
        self.setMaximumWidth(560)
        self.setFixedHeight(52)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.title = ""
        self.text = ""
        self.fraction: float | None = None
        self.busy = False
        self.playing = False
        self.phase = 0.0
        self._t = QTimer(self)
        self._t.timeout.connect(self._tick)

    def set_message(self, title: str, text: str = "") -> None:
        if (title, text) == (self.title, self.text):
            return
        from . import motion
        if title != self.title and motion.enabled() and self.isVisible() and self.title:
            # fundido entre el mensaje anterior y el nuevo (si solo cambia la línea de abajo, es instantáneo)
            self._prev = (self.title, self.text)
            self._mix = 0.0

            def step(v):
                self._mix = v
                self.update()
            motion.tween(self, 0.0, 1.0, 240, step, lambda: setattr(self, "_prev", None))
        self.title, self.text = title, text
        self._marquee = 0.0
        self._marquee_wait = 40
        self._check_marquee()
        self.update()

    def _check_marquee(self) -> None:
        """Títulos más largos que la pantalla: se desplazan despacio, como en el LCD de iTunes."""
        fm = QFontMetrics(fonts.display_font(10, 1.6))
        room = self.width() - 40
        self._overflow = max(0, fm.horizontalAdvance((self.title or "").upper()) - room)
        if not hasattr(self, "_mt"):
            self._mt = QTimer(self)
            self._mt.timeout.connect(self._marquee_tick)
        if self._overflow > 0:
            if not self._mt.isActive():
                self._mt.start(40)
        else:
            self._mt.stop()
            self._marquee = 0.0

    def _marquee_tick(self) -> None:
        if getattr(self, "_marquee_wait", 0) > 0:
            self._marquee_wait -= 1
            return
        self._marquee += 1.2
        if self._marquee > self._overflow + 30:
            self._marquee = 0.0
            self._marquee_wait = 50
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "title"):
            self._check_marquee()

    def set_progress(self, done: int, total: int) -> None:
        self.busy = True
        self.fraction = (done / total) if total else None
        if not self._t.isActive():
            self._t.start(40)
        self.update()

    def clear_progress(self) -> None:
        self.busy = False
        self.fraction = None
        self._t.stop()
        self.update()

    def set_playing(self, on: bool) -> None:
        self.playing = on
        self.update()

    def set_track(self, frac: float | None) -> None:
        self.track = frac
        self.update()

    def _tick(self):
        self.phase += 0.9
        self.update()

    def mousePressEvent(self, e):
        self.clicked.emit()

    def _draw_texts(self, p: QPainter, inner: QRectF, title: str, text: str, alpha: float, dy: float,
                    scroll: float, playing: bool) -> None:
        if alpha <= 0.01:
            return
        p.setOpacity(alpha)
        ink = QColor("#2A2E22")
        title_rect = QRectF(inner.left() + 10, inner.top() + 5 + dy, inner.width() - 20, 14)
        tf = fonts.display_font(10, 1.6)
        p.setFont(tf)
        fm = QFontMetrics(tf)
        up = (title or "").upper()
        tw = fm.horizontalAdvance(up)
        if tw > title_rect.width() - 16:
            # desplazamiento tipo iTunes: el texto entero, moviéndose
            x = title_rect.left() + 8 - scroll
            p.setPen(ink)
            p.drawText(QRectF(x, title_rect.top(), tw + 4, title_rect.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, up)
        else:
            if playing:
                x0 = title_rect.center().x() - tw / 2 - 12
                tri = QPainterPath()
                tri.moveTo(x0, title_rect.top() + 2.5)
                tri.lineTo(x0 + 7, title_rect.top() + 7)
                tri.lineTo(x0, title_rect.top() + 11.5)
                tri.closeSubpath()
                p.fillPath(tri, ink)
            p.setPen(ink)
            p.drawText(title_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, up)
        p.setFont(fonts.ui_font(12))
        p.setPen(QColor("#3A3F30"))
        text_rect = QRectF(inner.left() + 10, inner.top() + 19 + dy, inner.width() - 20, 15)
        txt = QFontMetrics(p.font()).elidedText(text or "", Qt.TextElideMode.ElideMiddle, int(text_rect.width()))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, txt)
        p.setOpacity(1.0)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        bezel = QPainterPath()
        bezel.addRoundedRect(r, 7, 7)
        bg = QLinearGradient(r.topLeft(), r.bottomLeft())
        bg.setColorAt(0, QColor("#A9A9A9"))
        bg.setColorAt(1, QColor("#F2F2F2"))
        p.fillPath(bezel, QBrush(bg))
        inner = r.adjusted(1.5, 1.5, -1.5, -1.5)
        ip = QPainterPath()
        ip.addRoundedRect(inner, 5.5, 5.5)
        lg = QLinearGradient(inner.topLeft(), inner.bottomLeft())
        lg.setColorAt(0, QColor("#F1F4E2"))
        lg.setColorAt(0.5, QColor("#E5EAD2"))
        lg.setColorAt(1, QColor("#D3DABE"))
        p.fillPath(ip, QBrush(lg))
        p.save()
        p.setClipPath(ip)
        sh = QLinearGradient(inner.topLeft(), QPointF(inner.left(), inner.top() + 5))
        sh.setColorAt(0, QColor(0, 0, 0, 55))
        sh.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(inner.left(), inner.top(), inner.width(), 5), QBrush(sh))
        glare = QPainterPath()
        glare.addEllipse(QRectF(inner.left() - inner.width() * 0.1, inner.top() - inner.height() * 0.9,
                                inner.width() * 1.2, inner.height() * 1.25))
        p.fillPath(glare, QColor(255, 255, 255, 38))
        p.restore()
        p.setPen(QPen(QColor("#7D876A"), 1))
        p.drawPath(ip)

        prev = getattr(self, "_prev", None)
        mix = getattr(self, "_mix", 1.0) if prev else 1.0
        p.save()
        p.setClipPath(ip)
        if prev:
            self._draw_texts(p, inner, prev[0], prev[1], 1.0 - mix, -5 * mix, 0.0, False)
        self._draw_texts(p, inner, self.title, self.text, mix, 5 * (1 - mix), getattr(self, "_marquee", 0.0),
                         self.playing)
        p.restore()
        if self.busy:
            bw = min(260.0, inner.width() * 0.62)
            br = QRectF(inner.center().x() - bw / 2, inner.bottom() - 13, bw, 8)
            paint_progress(p, br, self.fraction, self.phase)
        elif getattr(self, "track", None) is not None:
            # barra de posición como la LCD de iTunes, con rombo
            bw = min(300.0, inner.width() * 0.66)
            br = QRectF(inner.center().x() - bw / 2, inner.bottom() - 11, bw, 6)
            path = QPainterPath()
            path.addRoundedRect(br, 3, 3)
            p.fillPath(path, QColor(255, 255, 255, 90))
            p.setPen(QPen(QColor("#5D664C"), 0.9))
            p.drawPath(path)
            fill = QRectF(br.left(), br.top(), br.width() * max(0.0, min(1.0, self.track)), br.height())
            fp = QPainterPath()
            fp.addRoundedRect(fill, 3, 3)
            p.fillPath(fp, QColor("#3F4636"))
            x = fill.right()
            cy = br.center().y()
            diamond = QPainterPath()
            diamond.moveTo(x, cy - 5)
            diamond.lineTo(x + 5, cy)
            diamond.lineTo(x, cy + 5)
            diamond.lineTo(x - 5, cy)
            diamond.closeSubpath()
            p.fillPath(diamond, QColor("#2A2E22"))


# ---------------------------------------------------------------------------
# Campo de búsqueda en cápsula
# ---------------------------------------------------------------------------
class SearchField(QLineEdit):
    def __init__(self, placeholder: str = "Buscar", parent=None):
        super().__init__(parent)
        self.setObjectName("Search")
        self.setPlaceholderText(placeholder)
        self.addAction(icons.search_glyph(14), QLineEdit.ActionPosition.LeadingPosition)
        self.setClearButtonEnabled(True)
        self.setFixedWidth(210)


# ---------------------------------------------------------------------------
# Barras de cabecera / acción / estado
# ---------------------------------------------------------------------------
class HeaderBar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(10, 6, 10, 6)
        self.lay.setSpacing(8)

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect()
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, QColor("#F7F7F7"))
        g.setColorAt(1, QColor("#E0E0E0"))
        p.fillRect(r, QBrush(g))
        p.setPen(QColor("#A8A8A8"))
        p.drawLine(0, r.height() - 1, r.width(), r.height() - 1)


class ActionBar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(10, 7, 10, 7)
        self.lay.setSpacing(8)

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect()
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, QColor("#ECECEC"))
        g.setColorAt(1, QColor("#CFCFCF"))
        p.fillRect(r, QBrush(g))
        p.setPen(QColor("#8E8E8E"))
        p.drawLine(0, 0, r.width(), 0)
        p.setPen(QColor(255, 255, 255, 180))
        p.drawLine(0, 1, r.width(), 1)


class StatusBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(22)
        self.text = ""

    def set_text(self, t: str) -> None:
        self.text = t
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect()
        active = self.window().isActiveWindow()
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, QColor("#DADADA") if active else QColor("#EFEFEF"))
        g.setColorAt(1, QColor("#B6B6B6") if active else QColor("#DEDEDE"))
        p.fillRect(r, QBrush(g))
        p.setPen(QColor("#7C7C7C"))
        p.drawLine(0, 0, r.width(), 0)
        p.setFont(fonts.ui_font(11))
        _emboss_text(p, QRectF(r), Qt.AlignmentFlag.AlignCenter, self.text,
                     QColor("#2E2E2E") if active else QColor("#8A8A8A"))


class SectionLabel(QLabel):
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName("Section")
        self.setFont(fonts.display_font(8, 1.3))


class ElidedLabel(QLabel):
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


class MiniBar(QWidget):
    """Barra inferior de la lista lateral, con botones cuadrados (+ y engranaje)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(23)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect()
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, QColor("#F3F3F3"))
        g.setColorAt(1, QColor("#D2D2D2"))
        p.fillRect(r, QBrush(g))
        p.setPen(QColor("#9A9A9A"))
        p.drawLine(0, 0, r.width(), 0)


# ---------------------------------------------------------------------------
# Lista lateral (source list) con cabeceras y globos de recuento
# ---------------------------------------------------------------------------
KEY_ROLE = Qt.ItemDataRole.UserRole + 1
BADGE_ROLE = Qt.ItemDataRole.UserRole + 2
ICON_ROLE = Qt.ItemDataRole.UserRole + 3


class SourceDelegate(QStyledItemDelegate):
    def sizeHint(self, opt, idx):
        return QSize(100, 26 if not idx.parent().isValid() else 22)

    def paint(self, p: QPainter, opt: QStyleOptionViewItem, idx):
        view = self.parent()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = opt.rect
        text = idx.data(Qt.ItemDataRole.DisplayRole) or ""
        if not idx.parent().isValid():
            f = fonts.display_font(8, 1.2)
            p.setFont(f)
            _emboss_text(p, QRectF(10, r.y() + 9, r.width() + r.x(), r.height() - 9),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text,
                         QColor(theme.current["sidebar_head"]))
            p.restore()
            return
        full = QRectF(0, r.y(), view.viewport().width(), r.height())
        # la barra azul la pinta la lista (se desliza); aquí solo decidimos si el texto va en blanco
        selected = view.is_lit(r) if hasattr(view, "is_lit") else bool(opt.state & QStyle.StateFlag.State_Selected)
        icon_name = idx.data(ICON_ROLE)
        x = 22
        if icon_name:
            icons.icon(icon_name, 16).paint(p, QRect(x, r.y() + 3, 16, 16))
        f = fonts.ui_font(12, QFont.Weight.DemiBold if selected else QFont.Weight.Normal)
        p.setFont(f)
        badge = idx.data(BADGE_ROLE)
        right = int(full.width()) - 8
        if badge:
            bt = f"{badge:,}".replace(",", ".")
            bf = fonts.ui_font(11, QFont.Weight.Bold)
            bw = QFontMetrics(bf).horizontalAdvance(bt) + 12
            br = QRectF(right - bw, r.y() + 4, bw, r.height() - 8)
            path = QPainterPath()
            path.addRoundedRect(br, br.height() / 2, br.height() / 2)
            p.fillPath(path, QColor("#FFFFFF") if selected else QColor("#8C9BB3"))
            p.setFont(bf)
            p.setPen(QColor(theme.current["acc_bot"]) if selected else QColor("#FFFFFF"))
            p.drawText(br, Qt.AlignmentFlag.AlignCenter, bt)
            right = int(br.left()) - 4
            p.setFont(f)
        tr = QRectF(x + 22, r.y(), right - x - 22, r.height())
        txt = QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight, int(tr.width()))
        if selected:
            p.setPen(QColor(0, 0, 0, 60))
            p.drawText(tr.translated(0, 1), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
            p.setPen(QColor("#FFFFFF"))
        else:
            p.setPen(QColor("#111111"))
        p.drawText(tr, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
        p.restore()


class SourceList(QTreeWidget):
    selected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SourceList")
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setItemsExpandable(False)
        self.setIndentation(0)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setItemDelegate(SourceDelegate(self))
        self.setStyleSheet(f"QTreeWidget#SourceList {{ background: {theme.current['sidebar']}; border: none; }}")
        self.setMinimumWidth(170)
        self._items: dict[str, QTreeWidgetItem] = {}
        self._sections: dict[str, QTreeWidgetItem] = {}
        self._bar_y: float | None = None     # posición animada de la barra de selección
        self._anim = None
        self.itemSelectionChanged.connect(self._sel)
        self.setVerticalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)

    # --- barra de selección que se desliza ------------------------------------
    def _target_rect(self):
        it = self.currentItem()
        if it is None or not it.isSelected():
            return None
        return self.visualItemRect(it)

    def is_lit(self, r) -> bool:
        if self._anim is not None and self._bar_y is not None:
            return abs(r.y() - self._bar_y) < r.height() / 2
        t = self._target_rect()
        return t is not None and t.y() == r.y()

    def _animate_bar(self) -> None:
        from . import motion
        t = self._target_rect()
        if t is None:
            self._bar_y = None
            self.viewport().update()
            return
        start = self._bar_y
        if start is None or not motion.enabled() or not self.isVisible():
            self._bar_y = float(t.y())
            self.viewport().update()
            return

        def step(v):
            self._bar_y = v
            self.viewport().update()

        def done():
            self._anim = None
            self._bar_y = float(self._target_rect().y()) if self._target_rect() is not None else None
            self.viewport().update()
        self._anim = motion.tween(self, start, float(t.y()), 220, step, done)

    def paintEvent(self, e):
        t = self._target_rect()
        if t is not None:
            y = self._bar_y if (self._anim is not None and self._bar_y is not None) else float(t.y())
            if self._anim is None:
                self._bar_y = y
            p = QPainter(self.viewport())
            full = QRectF(0, y, self.viewport().width(), t.height())
            th = theme.current
            active = self.window().isActiveWindow()
            g = QLinearGradient(full.topLeft(), full.bottomLeft())
            top, bot = (th["acc_top"], th["acc_bot"]) if active else th["side_inact"]
            g.setColorAt(0, QColor(top))
            g.setColorAt(1, QColor(bot))
            p.fillRect(full, QBrush(g))
            p.setPen(QColor(th["acc_line"]) if active else QColor(th["side_inact"][1]))
            p.drawLine(full.topLeft(), full.topRight())
            p.end()
        super().paintEvent(e)

    def restyle(self) -> None:
        self.setStyleSheet(f"QTreeWidget#SourceList {{ background: {theme.current['sidebar']}; border: none; }}")

    def section(self, title: str) -> QTreeWidgetItem:
        it = QTreeWidgetItem([title])
        it.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.addTopLevelItem(it)
        it.setExpanded(True)
        self._sections[title] = it
        return it

    def add(self, section: QTreeWidgetItem, key: str, text: str, icon_name: str) -> QTreeWidgetItem:
        it = QTreeWidgetItem([text])
        it.setData(0, KEY_ROLE, key)
        it.setData(0, ICON_ROLE, icon_name)
        it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        section.addChild(it)
        section.setExpanded(True)
        self._items[key] = it
        return it

    def remove_children(self, section: QTreeWidgetItem, prefix: str) -> None:
        for i in reversed(range(section.childCount())):
            ch = section.child(i)
            k = ch.data(0, KEY_ROLE) or ""
            if k.startswith(prefix):
                self._items.pop(k, None)
                section.removeChild(ch)

    def set_badge(self, key: str, n: int) -> None:
        it = self._items.get(key)
        if it:
            it.setData(0, BADGE_ROLE, n or None)

    def select_key(self, key: str) -> None:
        it = self._items.get(key)
        if it and not it.isSelected():
            self.setCurrentItem(it)

    def current_key(self) -> str:
        it = self.currentItem()
        return (it.data(0, KEY_ROLE) or "") if it else ""

    def _sel(self):
        self._animate_bar()
        k = self.current_key()
        if k:
            self.selected.emit(k)


def tidy_view(view) -> None:
    """Rutas sin cortar en «C:…», cabeceras a la izquierda como en el Finder."""
    view.setWordWrap(False)
    view.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    h = view.horizontalHeader() if hasattr(view, "horizontalHeader") else view.header()
    h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)


# ---------------------------------------------------------------------------
# Delegados: filas de grupo con banda gris y confianza (minibarra Aqua + número)
# ---------------------------------------------------------------------------
SCORE_ROLE = Qt.ItemDataRole.UserRole + 10


class RowDelegate(QStyledItemDelegate):
    """Pinta una banda gris-azulada en las filas de primer nivel (SEGURO / PROBABLE / DUDOSO)."""

    def paint(self, p: QPainter, opt: QStyleOptionViewItem, idx):
        if not idx.parent().isValid() and not (opt.state & QStyle.StateFlag.State_Selected):
            r = QRectF(opt.rect)
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, QColor("#F1F3F6"))
            g.setColorAt(1, QColor("#DDE2E9"))
            p.fillRect(r, QBrush(g))
            p.setPen(QColor("#C3C9D2"))
            p.drawLine(r.bottomLeft(), r.bottomRight())
            if idx.column() == 0:
                p.fillRect(QRectF(0, r.top(), r.left(), r.height()), QBrush(g))
                p.drawLine(QPointF(0, r.bottom()), r.bottomLeft())
        super().paint(p, opt, idx)


class ScoreDelegate(RowDelegate):
    def paint(self, p: QPainter, opt: QStyleOptionViewItem, idx):
        score = idx.data(SCORE_ROLE)
        if score is None:
            return super().paint(p, opt, idx)
        o = QStyleOptionViewItem(opt)
        self.initStyleOption(o, idx)
        o.text = ""
        o.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, o, p, o.widget)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = opt.rect
        bar = QRectF(r.x() + 6, r.center().y() - 3.5, 30, 7)
        track = QPainterPath()
        track.addRoundedRect(bar, 3.5, 3.5)
        p.fillPath(track, QColor("#E2E2E2"))
        fw = max(7.0, bar.width() * score / 100)
        fr = QRectF(bar.left(), bar.top(), fw, bar.height())
        fill = QPainterPath()
        fill.addRoundedRect(fr, 3.5, 3.5)
        if score >= 90:
            p.fillPath(fill, QBrush(theme.gel_gradient(fr)))
        elif score >= 70:
            p.fillPath(fill, QBrush(theme.gel_gradient(fr, ("#E6F2FF", "#C6E0FB", "#9DC8F5", "#8ABCF1", "#B5D8FB"))))
        else:
            p.fillPath(fill, QBrush(theme.gel_gradient(fr, ("#F6F6F6", "#E2E2E2", "#C6C6C6", "#BBBBBB", "#D8D8D8"))))
        p.setPen(QPen(QColor("#7F7F7F"), 0.7))
        p.drawPath(track)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected) and opt.state & QStyle.StateFlag.State_Active
        p.setPen(QColor("#FFFFFF") if selected else QColor("#333333"))
        p.setFont(fonts.ui_font(11))
        p.drawText(QRectF(bar.right() + 5, r.y(), 26, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, str(score))
        p.restore()

    def sizeHint(self, opt, idx):
        return QSize(70, 19)


# ---------------------------------------------------------------------------
# Estado vacío
# ---------------------------------------------------------------------------
class EmptyState(QWidget):
    def __init__(self, icon_name: str, title: str, text: str, parent=None):
        super().__init__(parent)
        self.setObjectName("Pinstripe")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        lay.addStretch(2)
        self.icon = QLabel()
        self.icon.setPixmap(icons.pixmap(icon_name, 64))
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.icon)
        lay.addSpacing(6)
        self.title = QLabel(title)
        self.title.setFont(fonts.ui_font(17, QFont.Weight.DemiBold))
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.setStyleSheet("color: #3C3C3C; background: transparent;")
        lay.addWidget(self.title)
        self.text = QLabel(text)
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setStyleSheet("color: #6E6E6E; font-size: 13px; background: transparent;")
        self.text.setMaximumWidth(460)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.text)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addSpacing(10)
        self.buttons = QHBoxLayout()
        self.buttons.addStretch(1)
        self._end = QWidget()
        self.buttons.addStretch(1)
        lay.addLayout(self.buttons)
        lay.addStretch(3)

    def add_button(self, text: str, is_primary: bool = False) -> QPushButton:
        b = QPushButton(text)
        if is_primary:
            primary(b)
        self.buttons.insertWidget(self.buttons.count() - 1, b)
        return b

    def set_texts(self, title: str, text: str) -> None:
        self.title.setText(title)
        self.text.setText(text)


# ---------------------------------------------------------------------------
# Hoja (sheet) que baja desde la barra de herramientas
# ---------------------------------------------------------------------------
class Sheet(QFrame):
    def __init__(self, host: QWidget, top: int, title: str, text: str, buttons: list[str], default: str,
                 cancel: str | None = None, icon_name: str = "app", extra: QWidget | None = None):
        super().__init__(host)
        self.host = host
        self.top = top
        self.result = cancel or (buttons[0] if buttons else "")
        self.setObjectName("Sheet")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("#Sheet { border: 1px solid #7A7A7A; border-top: none; background-color: #ECECEC; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(16)
        ic = QLabel()
        ic.setPixmap(icons.pixmap(icon_name, 64))
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        lay.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(8)
        t = QLabel(title)
        t.setFont(fonts.ui_font(14, QFont.Weight.Bold))
        t.setWordWrap(True)
        col.addWidget(t)
        if text:
            tx = QLabel(text)
            tx.setWordWrap(True)
            tx.setTextFormat(Qt.TextFormat.PlainText)
            tx.setStyleSheet("color: #333333; font-size: 12px;")
            col.addWidget(tx)
        if extra is not None:
            col.addWidget(extra)
        col.addSpacing(6)
        row = QHBoxLayout()
        row.addStretch(1)
        self._buttons: dict[str, QPushButton] = {}
        for label in buttons:
            b = QPushButton(label)
            b.setMinimumWidth(90)
            if label == default:
                primary(b)
            b.clicked.connect(lambda _=False, l=label: self._finish(l))
            row.addWidget(b)
            self._buttons[label] = b
        col.addLayout(row)
        lay.addLayout(col, 1)
        self._loop: QEventLoop | None = None
        self._default = default
        self._cancel = cancel
        QShortcut(QKeySequence(Qt.Key.Key_Return), self, activated=lambda: self._finish(self._default))
        QShortcut(QKeySequence(Qt.Key.Key_Enter), self, activated=lambda: self._finish(self._default))
        if cancel:
            QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=lambda: self._finish(cancel))

    def _finish(self, label: str) -> None:
        self.result = label
        if self._loop is not None:
            self._loop.quit()

    def exec(self) -> str:
        from . import motion
        host = self.host
        blocker = QWidget(host)
        blocker.setGeometry(0, self.top, host.width(), host.height() - self.top)
        blocker.setStyleSheet("background: rgba(0,0,0,26);")
        blocker.show()
        motion.fade_in(blocker, 200)
        motion.shadow(self, 30, 120, 8)
        b0 = self._buttons.get(self._default)
        if b0 is not None and b0.property("primary"):
            motion.pulse(b0)  # el latido del botón por defecto de Aqua
        w = min(560, host.width() - 40)
        self.setFixedWidth(w)
        self.adjustSize()
        h = self.sizeHint().height()
        lay = self.layout()
        if lay is not None and lay.hasHeightForWidth():
            h = max(h, lay.totalHeightForWidth(w))  # textos largos que hacen salto de línea
        h = min(h, host.height() - self.top - 20)
        x = (host.width() - w) // 2
        self.setGeometry(x, self.top - h, w, h)
        self.show()
        self.raise_()
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(240 if motion.enabled() else 0)
        anim.setStartValue(QPoint(x, self.top - h))
        anim.setEndValue(QPoint(x, self.top))
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.start()
        b = self._buttons.get(self._default)
        if b:
            b.setFocus()
        self._loop = QEventLoop()
        self._loop.exec()
        self._loop = None
        anim2 = QPropertyAnimation(self, b"pos", self)
        anim2.setDuration(170 if motion.enabled() else 0)
        anim2.setEasingCurve(QEasingCurve.Type.InCubic)
        anim2.setStartValue(self.pos())
        anim2.setEndValue(QPoint(x, self.top - h))
        loop = QEventLoop()
        anim2.finished.connect(loop.quit)
        anim2.start()
        loop.exec()
        blocker.deleteLater()
        self.hide()
        self.deleteLater()
        return self.result


# ---------------------------------------------------------------------------
# Logo de fondo (marca de agua) — no captura el ratón, solo se pinta encima con poca opacidad
# ---------------------------------------------------------------------------
class LogoWatermark(QWidget):
    def __init__(self, parent=None, opacity: float = 0.07):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.opacity = opacity
        self._cache: tuple[int, object] | None = None

    def set_opacity(self, value: float) -> None:
        self.opacity = max(0.0, min(1.0, value))
        self.setVisible(self.opacity > 0.001)
        self.update()

    def _scaled(self, w: int):
        lg = icons.logo()
        if lg is None:
            return None
        if self._cache is None or self._cache[0] != w:
            dpr = self.devicePixelRatioF()
            pm = lg.scaledToWidth(int(w * dpr), Qt.TransformationMode.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            self._cache = (w, pm)
        return self._cache[1]

    def paintEvent(self, e):
        if self.opacity <= 0.001:
            return
        w = int(min(self.width() * 0.62, 760))
        pm = self._scaled(max(40, w))
        if pm is None:
            return
        p = QPainter(self)
        p.setOpacity(self.opacity)
        lw = pm.width() / pm.devicePixelRatio()
        lh = pm.height() / pm.devicePixelRatio()
        x = (self.width() - lw) / 2
        y = (self.height() - lh) / 2 + self.height() * 0.06
        p.drawPixmap(QPointF(x, y), pm)


class Signature(QLabel):
    """Firma del autor: «by corsa»."""

    def __init__(self, parent=None, size: int = 7, color: str = "#8A8A8A"):
        super().__init__("by corsa", parent)
        f = fonts.display_font(size, 1.6)
        f.setCapitalization(QFont.Capitalization.MixedCase)
        self.setFont(f)
        self.setStyleSheet(f"color: {color}; background: transparent;")
        self.setToolTip("Cajón · by corsa")


# ---------------------------------------------------------------------------
# Ventana secundaria sin marco (Preferencias, editores...)
# ---------------------------------------------------------------------------
class TitleStrip(QWidget):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.title = title
        self.setFixedHeight(24)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        self.lights = TrafficLights(self, only_close=True)
        lay.addWidget(self.lights)
        lay.addStretch(1)

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect()
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, QColor("#EDEDED"))
        g.setColorAt(1, QColor("#C9C9C9"))
        p.fillRect(r, QBrush(g))
        p.setPen(QColor("#7C7C7C"))
        p.drawLine(0, r.height() - 1, r.width(), r.height() - 1)
        p.setFont(fonts.ui_font(13, QFont.Weight.DemiBold))
        _emboss_text(p, QRectF(r), Qt.AlignmentFlag.AlignCenter, self.title, QColor("#2B2B2B"))

    def mousePressEvent(self, e):
        h = self.window().windowHandle()
        if h is not None and e.button() == Qt.MouseButton.LeftButton:
            h.startSystemMove()


class AquaDialog(QDialog):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setProperty("pin", True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        outer.setSpacing(0)
        self.strip = TitleStrip(title, self)
        self.strip.lights.closeClicked.connect(self.reject)
        outer.addWidget(self.strip)
        self.body = QWidget(self)
        self.body.setObjectName("Pinstripe")
        self.body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(self.body, 1)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setPen(QColor("#6E6E6E"))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
