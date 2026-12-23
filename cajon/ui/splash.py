"""Pantalla de carga: el logo en grande con un brillo de cromo, su reflejo y una barra Aqua con el porcentaje.

Mientras se ve, Cajón abre la interfaz, lee el índice, busca cambios en tus carpetas y prepara «Suena parecido».
Al acabar se aleja con un zoom suave y la ventana entra por capas (ver motion.enter_window).
"""
from __future__ import annotations

import math

from PySide6.QtCore import QElapsedTimer, QEasingCurve, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap)
from PySide6.QtWidgets import QWidget

from .. import APP_NAME
from . import fonts, icons, theme

PANEL_W, PANEL_H = 620, 400
SHADOW = 34          # margen para la sombra alrededor del panel
LOGO_W = 470
BAR_W, BAR_H = 380, 13
SKIP_AFTER_MS = 9000  # si tarda más (primer indexado de todo el PC), aparece «Entrar sin esperar»

_ease_out = QEasingCurve(QEasingCurve.Type.OutCubic)
_ease_quint = QEasingCurve(QEasingCurve.Type.OutQuint)
_ease_in = QEasingCurve(QEasingCurve.Type.InCubic)
_ease_io = QEasingCurve(QEasingCurve.Type.InOutSine)


def _seg(t: float, start: float, dur: float) -> float:
    """Progreso 0–1 de un tramo que empieza en `start` ms y dura `dur` ms."""
    return max(0.0, min(1.0, (t - start) / dur)) if dur > 0 else float(t >= start)


class Splash(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle(APP_NAME)
        self.setFixedSize(PANEL_W + 2 * SHADOW, PANEL_H + 2 * SHADOW)
        scr = QGuiApplication.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            self.move(g.center().x() - self.width() // 2, g.center().y() - self.height() // 2)
        self.dpr = scr.devicePixelRatio() if scr is not None else 1.0
        self._logo, self._reflection = self._prepare_logo()
        self._shadow = self._prepare_shadow()
        self.target = 0.0      # a dónde va la barra
        self.ceiling = 0.0     # hasta dónde puede avanzar sola mientras espera (para que nunca parezca parada)
        self.shown = 0.0       # lo que se dibuja (persigue a target con suavidad)
        self.status = "Arrancando…"
        self.on_skip = None
        self._done_cb = None
        self._finishing = False
        self._exit_t = -1.0
        self._hold_t = -1.0
        self.clock = QElapsedTimer()
        self.clock.start()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.timer.start(16)
        self.setCursor(Qt.CursorShape.BusyCursor)

    # ------------------------------------------------------------------ preparar imágenes (una vez)
    def _prepare_logo(self):
        lg = icons.logo()
        if lg is None:
            return None, None
        w = LOGO_W
        h = round(lg.height() * w / lg.width())
        pm = lg.scaled(round(w * self.dpr), round(h * self.dpr), Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(self.dpr)
        # reflejo: el logo dado la vuelta y desvanecido hacia abajo (como en iTunes)
        img = pm.toImage().mirrored(False, True).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(self.dpr)
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        g = QLinearGradient(0, 0, 0, h * 0.4)
        g.setColorAt(0, QColor(0, 0, 0, 84))
        g.setColorAt(0.5, QColor(0, 0, 0, 26))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), g)
        p.end()
        return pm, QPixmap.fromImage(img)

    def _prepare_shadow(self) -> QPixmap:
        pm = QPixmap(round(self.width() * self.dpr), round(self.height() * self.dpr))
        pm.setDevicePixelRatio(self.dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        base = QRectF(SHADOW, SHADOW + 8, PANEL_W, PANEL_H)
        steps = 18
        for i in range(steps):
            k = i / steps
            grow = (1 - k) * SHADOW * 0.9
            p.setBrush(QColor(0, 0, 0, int(7 + 4 * k)))
            p.drawRoundedRect(base.adjusted(-grow, -grow, grow, grow), 14 + grow, 14 + grow)
        p.end()
        return pm

    # ------------------------------------------------------------------ API
    def set_progress(self, pct: float, text: str | None = None, ceiling: float | None = None) -> None:
        if self._finishing:
            return
        pct = max(0.0, min(100.0, float(pct)))
        self.target = max(self.target, pct)
        self.ceiling = max(self.target, float(ceiling) if ceiling is not None else self.target)
        if text:
            self.status = text

    def finish(self, on_done=None) -> None:
        """Llena la barra, espera un instante y se aleja; on_done() se llama justo cuando empieza a irse."""
        if self._finishing:
            return
        self.set_progress(100, "Listo")
        self._finishing = True
        self._done_cb = on_done

    # ------------------------------------------------------------------ animación
    def _tick(self) -> None:
        t = float(self.clock.elapsed())
        # la barra persigue su objetivo con suavidad y, si está esperando, avanza muy despacio hacia el techo
        if self.shown < self.target:
            self.shown = min(self.target, self.shown + (self.target - self.shown) * 0.12 + 0.08)
        elif self.shown < self.ceiling:
            self.shown = min(self.ceiling, self.shown + (self.ceiling - self.shown) * 0.006)
        if self._finishing and self._exit_t < 0:
            if self.shown >= 99.5:
                if self._hold_t < 0:
                    self._hold_t = t
                elif t - self._hold_t > 220 and t > 1100:   # que la entrada del logo llegue a verse entera
                    self._exit_t = t
                    cb, self._done_cb = self._done_cb, None
                    if cb:
                        cb()
                    self.raise_()
        if self._exit_t >= 0 and t - self._exit_t > 460:
            self.timer.stop()
            self.close()
            return
        self.update()

    def mousePressEvent(self, e):
        if self._skip_rect().contains(e.position()) and self._skip_visible() and self.on_skip:
            cb, self.on_skip = self.on_skip, None
            cb()

    def _skip_visible(self) -> bool:
        return not self._finishing and self.clock.elapsed() > SKIP_AFTER_MS and self.on_skip is not None

    def _panel(self) -> QRectF:
        return QRectF(SHADOW, SHADOW, PANEL_W, PANEL_H)

    def _skip_rect(self) -> QRectF:
        r = self._panel()
        return QRectF(r.center().x() - 80, r.bottom() - 34, 160, 20)

    # ------------------------------------------------------------------ dibujo
    def paintEvent(self, e):
        t = float(self.clock.elapsed())
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform |
                         QPainter.RenderHint.TextAntialiasing)
        # salida: se desvanece y se acerca un poco (zoom hacia ti, como al abrir algo en Mac OS X)
        if self._exit_t >= 0:
            k = _seg(t, self._exit_t, 440)
            p.setOpacity(1.0 - _ease_in.valueForProgress(k))
            s = 1.0 + 0.07 * _ease_out.valueForProgress(k)
            c = self.rect().center()
            p.translate(c.x(), c.y())
            p.scale(s, s)
            p.translate(-c.x(), -c.y())
        # entrada del panel: aparece y crece un poquito
        k_in = _ease_out.valueForProgress(_seg(t, 0, 380))
        base_op = p.opacity()
        p.setOpacity(base_op * k_in)
        if k_in < 1:
            c = self.rect().center()
            s = 0.965 + 0.035 * k_in
            p.translate(c.x(), c.y())
            p.scale(s, s)
            p.translate(-c.x(), -c.y())
        p.drawPixmap(0, 0, self._shadow)
        self._paint_panel(p)
        p.setOpacity(base_op)
        self._paint_logo(p, t, base_op)
        self._paint_texts(p, t, base_op)
        self._paint_bar(p, t, base_op)
        p.end()

    def _paint_panel(self, p: QPainter) -> None:
        r = self._panel()
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0.0, QColor("#FDFDFD"))
        g.setColorAt(0.55, QColor("#EBEBEB"))
        g.setColorAt(1.0, QColor("#D5D5D5"))
        p.fillPath(path, g)
        # rayas finas de aluminio (pinstripes)
        p.save()
        p.setClipPath(path)
        p.setPen(QPen(QColor(255, 255, 255, 70), 1))
        y = r.top() + 1
        while y < r.bottom():
            p.drawLine(QPointF(r.left(), y + 0.5), QPointF(r.right(), y + 0.5))
            y += 3
        # brillo superior
        hl = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + r.height() * 0.45))
        hl.setColorAt(0, QColor(255, 255, 255, 150))
        hl.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillRect(QRectF(r.left(), r.top(), r.width(), r.height() * 0.45), hl)
        p.restore()
        p.setPen(QPen(QColor(0, 0, 0, 95), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)
        p.setPen(QPen(QColor(255, 255, 255, 200), 1))
        p.drawRoundedRect(r.adjusted(1.5, 1.5, -1.5, -1.5), 13, 13)

    def _logo_rect(self) -> QRectF:
        r = self._panel()
        if self._logo is None:
            return QRectF(r.center().x() - 60, r.top() + 60, 120, 120)
        w = self._logo.width() / self._logo.devicePixelRatio()
        h = self._logo.height() / self._logo.devicePixelRatio()
        return QRectF(r.center().x() - w / 2, r.top() + 34, w, h)

    def _paint_logo(self, p: QPainter, t: float, op: float) -> None:
        lr = self._logo_rect()
        k_op = _ease_out.valueForProgress(_seg(t, 120, 650))
        k_mv = _ease_quint.valueForProgress(_seg(t, 120, 900))
        s = 0.84 + 0.16 * k_mv
        dy = 16 * (1 - k_mv)
        # «respira» muy poco mientras carga
        breathe = 1.0 + 0.006 * math.sin(max(0.0, t - 1000) / 900.0) if t > 1000 else 1.0
        s *= breathe
        p.save()
        c = lr.center()
        p.translate(c.x(), c.y() + dy)
        p.scale(s, s)
        p.translate(-c.x(), -c.y())
        if self._logo is None:
            p.setOpacity(op * k_op)
            p.drawPixmap(lr.toRect(), icons.pixmap("app", 128, 2))
            p.restore()
            return
        p.setOpacity(op * k_op)
        p.drawPixmap(QRectF(lr.left(), lr.bottom() - 10, lr.width(), lr.height()), self._reflection,
                     QRectF(self._reflection.rect()))
        p.drawPixmap(lr, self._logo, QRectF(self._logo.rect()))
        # destello de cromo que cruza el logo (la primera vez al aparecer y luego cada pocos segundos)
        period = 3200.0
        first = 650.0
        if t > first:
            ph = ((t - first) % period) / 1100.0
            if ph <= 1.0:
                self._paint_shine(p, lr, _ease_io.valueForProgress(ph))
        p.restore()

    def _paint_shine(self, p: QPainter, lr: QRectF, k: float) -> None:
        w, h = round(lr.width() * self.dpr), round(lr.height() * self.dpr)
        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        q = QPainter(img)
        band = w * 0.22
        x = -band + (w + 2 * band) * k
        g = QLinearGradient(QPointF(x - band, 0), QPointF(x + band, h * 0.6))
        g.setColorAt(0.0, QColor(255, 255, 255, 0))
        g.setColorAt(0.5, QColor(255, 255, 255, 190))
        g.setColorAt(1.0, QColor(255, 255, 255, 0))
        q.fillRect(0, 0, w, h, g)
        q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        q.drawPixmap(0, 0, w, h, self._logo)
        q.end()
        img.setDevicePixelRatio(self.dpr)
        p.drawImage(lr, img)

    def _paint_texts(self, p: QPainter, t: float, op: float) -> None:
        r = self._panel()
        lr = self._logo_rect()
        k = _ease_out.valueForProgress(_seg(t, 420, 600))
        p.setOpacity(op * k)
        f = fonts.display_font(15, 9.0)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 220))
        name_r = QRectF(r.left(), r.top() + 266 + 6 * (1 - k), r.width(), 24)
        p.drawText(name_r.translated(0, 1), Qt.AlignmentFlag.AlignCenter, APP_NAME)
        p.setPen(QColor("#4E4E4E"))
        p.drawText(name_r, Qt.AlignmentFlag.AlignCenter, APP_NAME)
        f2 = fonts.ui_font(12)
        p.setFont(f2)
        p.setPen(QColor("#7A7A7A"))
        p.drawText(QRectF(r.left(), name_r.bottom() + 1, r.width(), 18), Qt.AlignmentFlag.AlignCenter,
                   "Tu música, ordenada")
        # firma
        sig = fonts.display_font(8, 1.8)
        sig.setCapitalization(QFont.Capitalization.MixedCase)
        p.setFont(sig)
        p.setPen(QColor("#9A9A9A"))
        p.drawText(QRectF(r.left(), r.bottom() - 24, r.width() - 18, 16),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "by corsa")
        if self._skip_visible():
            ks = _ease_out.valueForProgress(_seg(t, SKIP_AFTER_MS, 400))
            p.setOpacity(op * ks)
            p.setFont(fonts.ui_font(11))
            p.setPen(QColor(theme.current["sel"]))
            p.drawText(self._skip_rect(), Qt.AlignmentFlag.AlignCenter, "Entrar sin esperar")
        p.setOpacity(op)

    def _paint_bar(self, p: QPainter, t: float, op: float) -> None:
        r = self._panel()
        k = _ease_out.valueForProgress(_seg(t, 520, 500))
        p.setOpacity(op * k)
        bar = QRectF(r.center().x() - BAR_W / 2, r.top() + 324, BAR_W, BAR_H)
        rad = BAR_H / 2
        # carril hundido
        p.setPen(QPen(QColor(255, 255, 255, 190), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(bar.translated(0, 1), rad, rad)
        tg = QLinearGradient(bar.topLeft(), bar.bottomLeft())
        tg.setColorAt(0, QColor("#A9A9A9"))
        tg.setColorAt(0.25, QColor("#CFCFCF"))
        tg.setColorAt(1, QColor("#F4F4F4"))
        p.setPen(QPen(QColor("#7C7C7C"), 1))
        p.setBrush(tg)
        p.drawRoundedRect(bar, rad, rad)
        # relleno Aqua con rayas que se mueven (la barra de progreso de Mac OS X)
        fw = max(BAR_H, BAR_W * self.shown / 100.0)
        fill = QRectF(bar.left(), bar.top(), fw, BAR_H)
        path = QPainterPath()
        path.addRoundedRect(fill, rad, rad)
        p.save()
        p.setClipPath(path)
        p.fillRect(fill, theme.gel_gradient(fill))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 46))
        step = 16.0
        off = (t * 0.035) % step
        x = fill.left() - step * 2 + off
        while x < fill.right() + step:
            stripe = QPainterPath()
            stripe.moveTo(x, fill.bottom())
            stripe.lineTo(x + step / 2, fill.bottom())
            stripe.lineTo(x + step / 2 + BAR_H, fill.top())
            stripe.lineTo(x + BAR_H, fill.top())
            stripe.closeSubpath()
            p.drawPath(stripe)
            x += step
        gl = QLinearGradient(fill.topLeft(), QPointF(fill.left(), fill.top() + BAR_H * 0.5))
        gl.setColorAt(0, QColor(255, 255, 255, 170))
        gl.setColorAt(1, QColor(255, 255, 255, 25))
        p.fillRect(QRectF(fill.left(), fill.top(), fill.width(), BAR_H * 0.5), gl)
        p.restore()
        p.setPen(QPen(QColor(theme.current["gel_border"]), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(fill.adjusted(0.5, 0.5, -0.5, -0.5), rad - 0.5, rad - 0.5)
        # porcentaje y lo que está haciendo
        line = QRectF(bar.left() + 2, bar.bottom() + 7, BAR_W - 4, 18)
        p.setFont(fonts.ui_font(12, QFont.Weight.DemiBold))
        p.setPen(QColor("#3C3C3C"))
        p.drawText(line, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{int(round(self.shown))} %")
        p.setFont(fonts.ui_font(11))
        p.setPen(QColor("#6E6E6E"))
        txt = p.fontMetrics().elidedText(self.status, Qt.TextElideMode.ElideMiddle, int(BAR_W - 56))
        p.drawText(line, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)
        p.setOpacity(op)
