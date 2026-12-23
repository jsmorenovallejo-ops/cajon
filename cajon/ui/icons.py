"""Iconos dibujados a mano con QPainter, con brillo y degradados al estilo Aqua (sin librerías de iconos)."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient)

from . import theme


def _canvas(size: int, scale: int = 2):
    pm = QPixmap(size * scale, size * scale)
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    return pm, p


def _lin(r: QRectF, *stops, horizontal=False) -> QLinearGradient:
    g = QLinearGradient(r.topLeft(), r.topRight() if horizontal else r.bottomLeft())
    n = len(stops)
    for i, c in enumerate(stops):
        g.setColorAt(i / (n - 1) if n > 1 else 0, QColor(c))
    return g


def _gloss(p: QPainter, path: QPainterPath, r: QRectF, alpha: int = 110) -> None:
    p.save()
    p.setClipPath(path)
    hl = QPainterPath()
    hl.addEllipse(QRectF(r.left() - r.width() * 0.2, r.top() - r.height() * 0.65, r.width() * 1.4, r.height() * 1.1))
    g = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + r.height() * 0.45))
    g.setColorAt(0, QColor(255, 255, 255, alpha))
    g.setColorAt(1, QColor(255, 255, 255, 10))
    p.fillPath(hl, QBrush(g))
    p.restore()


def _icon(fn, size: int) -> QIcon:
    icon = QIcon()
    for s in (size, size * 2):
        pm, p = _canvas(s, 1)
        p.scale(s / 32.0, s / 32.0)
        fn(p)
        p.end()
        icon.addPixmap(pm)
    return icon


# ---------------------------------------------------------------------------
# dibujos en una caja de 32x32
# ---------------------------------------------------------------------------
def _folder(p: QPainter, blue=True) -> None:
    top, bot = ("#9CCBF8", "#4F8FE0") if blue else ("#E2E2E2", "#A9A9A9")
    border = QColor("#2E64A8") if blue else QColor("#7A7A7A")
    tab = QPainterPath()
    tab.addRoundedRect(QRectF(3, 6, 11, 6), 2, 2)
    p.fillPath(tab, QColor("#7DB3EE") if blue else QColor("#C8C8C8"))
    p.setPen(QPen(border, 0.9))
    p.drawPath(tab)
    back = QPainterPath()
    back.addRoundedRect(QRectF(3, 9, 26, 18), 2.5, 2.5)
    p.fillPath(back, QBrush(_lin(QRectF(3, 9, 26, 18), "#8CC0F5", "#5B9BE6") if blue else
                            _lin(QRectF(3, 9, 26, 18), "#D9D9D9", "#B3B3B3")))
    p.drawPath(back)
    p.fillRect(QRectF(5, 11, 22, 3), QColor(255, 255, 255, 230))
    front = QPainterPath()
    front.addRoundedRect(QRectF(3, 13, 26, 15), 2.5, 2.5)
    r = QRectF(3, 13, 26, 15)
    p.fillPath(front, QBrush(_lin(r, top, bot)))
    p.drawPath(front)
    _gloss(p, front, r, 90)


def _note(p: QPainter, color_top="#7DB7F7", color_bot="#1F5FC0") -> None:
    path = QPainterPath()
    path.addEllipse(QRectF(4, 21, 9, 7))
    path.addEllipse(QRectF(17, 18, 9, 7))
    path.addRect(QRectF(11, 6, 2.4, 18))
    path.addRect(QRectF(24, 3, 2.4, 18))
    beam = QPainterPath()
    beam.moveTo(11, 6)
    beam.lineTo(26.4, 3)
    beam.lineTo(26.4, 8)
    beam.lineTo(11, 11)
    beam.closeSubpath()
    path = path.united(beam)
    r = QRectF(4, 3, 23, 25)
    p.fillPath(path, QBrush(_lin(r, color_top, color_bot)))
    p.setPen(QPen(QColor("#163F80"), 0.8))
    p.drawPath(path)
    _gloss(p, path, r, 120)


def _magnifier(p: QPainter) -> None:
    handle = QPainterPath()
    handle.moveTo(19, 21)
    handle.lineTo(27.5, 29.5)
    pen = QPen(QColor("#3A3A3A"), 5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.strokePath(handle, pen)
    pen2 = QPen(QColor("#8A8A8A"), 2)
    pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.strokePath(handle, pen2)
    ring = QPainterPath()
    ring.addEllipse(QRectF(3, 3, 19, 19))
    p.fillPath(ring, QBrush(_lin(QRectF(3, 3, 19, 19), "#E8E8E8", "#8C8C8C")))
    glass = QPainterPath()
    glass.addEllipse(QRectF(5.5, 5.5, 14, 14))
    g = QRadialGradient(QPointF(11, 9), 10)
    g.setColorAt(0, QColor("#E6F3FF"))
    g.setColorAt(0.6, QColor("#8EC3F6"))
    g.setColorAt(1, QColor("#3D82D8"))
    p.fillPath(glass, QBrush(g))
    p.setPen(QPen(QColor("#4D4D4D"), 0.8))
    p.drawPath(ring)
    _gloss(p, glass, QRectF(5.5, 5.5, 14, 14), 160)


def _tag(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(4, 9)
    path.lineTo(15, 4)
    path.lineTo(28, 17)
    path.lineTo(17, 28)
    path.lineTo(4, 15)
    path.closeSubpath()
    r = QRectF(4, 4, 24, 24)
    p.fillPath(path, QBrush(_lin(r, "#FFE68A", "#F2B227")))
    p.setPen(QPen(QColor("#A8740D"), 0.9))
    p.drawPath(path)
    p.setBrush(QColor("#FFFFFF"))
    p.drawEllipse(QPointF(10, 10), 2.3, 2.3)
    _gloss(p, path, r, 120)
    p.setPen(QPen(QColor("#8A5B00"), 1.6))
    f = p.font()
    f.setPixelSize(11)
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(11, 11, 12, 12), Qt.AlignmentFlag.AlignCenter, "?")


def _inbox(p: QPainter) -> None:
    tray = QPainterPath()
    tray.moveTo(3, 18)
    tray.lineTo(8, 11)
    tray.lineTo(24, 11)
    tray.lineTo(29, 18)
    tray.lineTo(29, 27)
    tray.lineTo(3, 27)
    tray.closeSubpath()
    r = QRectF(3, 11, 26, 16)
    p.fillPath(tray, QBrush(_lin(r, "#F2F2F2", "#A9A9A9")))
    p.setPen(QPen(QColor("#666666"), 0.9))
    p.drawPath(tray)
    slot = QPainterPath()
    slot.moveTo(3, 18)
    slot.lineTo(11, 18)
    slot.lineTo(12.5, 21)
    slot.lineTo(19.5, 21)
    slot.lineTo(21, 18)
    slot.lineTo(29, 18)
    p.drawPath(slot)
    arrow = QPainterPath()
    arrow.moveTo(13, 2)
    arrow.lineTo(19, 2)
    arrow.lineTo(19, 9)
    arrow.lineTo(23, 9)
    arrow.lineTo(16, 17)
    arrow.lineTo(9, 9)
    arrow.lineTo(13, 9)
    arrow.closeSubpath()
    ar = QRectF(9, 2, 14, 15)
    p.fillPath(arrow, QBrush(_lin(ar, "#9ED0FF", "#2F74D0")))
    p.setPen(QPen(QColor("#1D4F98"), 0.8))
    p.drawPath(arrow)
    _gloss(p, arrow, ar, 120)


def _rules(p: QPainter) -> None:
    _folder(p)
    arrow = QPainterPath()
    arrow.moveTo(10, 18)
    arrow.lineTo(17, 18)
    arrow.lineTo(17, 15)
    arrow.lineTo(23, 20.5)
    arrow.lineTo(17, 26)
    arrow.lineTo(17, 23)
    arrow.lineTo(10, 23)
    arrow.closeSubpath()
    p.fillPath(arrow, QColor("#FFFFFF"))
    p.setPen(QPen(QColor("#2E64A8"), 0.8))
    p.drawPath(arrow)


def _clock(p: QPainter) -> None:
    face = QPainterPath()
    face.addEllipse(QRectF(3, 3, 26, 26))
    p.fillPath(face, QBrush(_lin(QRectF(3, 3, 26, 26), "#9CCBF8", "#2E6FCB")))
    p.setPen(QPen(QColor("#1D4F98"), 0.9))
    p.drawPath(face)
    inner = QPainterPath()
    inner.addEllipse(QRectF(6, 6, 20, 20))
    p.fillPath(inner, QBrush(_lin(QRectF(6, 6, 20, 20), "#FFFFFF", "#E3E3E3")))
    p.setPen(QPen(QColor("#333333"), 2.0))
    p.drawLine(QPointF(16, 16), QPointF(16, 9))
    p.setPen(QPen(QColor("#333333"), 1.6))
    p.drawLine(QPointF(16, 16), QPointF(21, 18))
    p.setPen(QPen(QColor("#C62B1E"), 0.9))
    p.drawLine(QPointF(16, 16), QPointF(11.5, 21.5))
    _gloss(p, face, QRectF(3, 3, 26, 26), 120)


def _refresh(p: QPainter) -> None:
    for start, color in ((40, ("#A7D7FF", "#2D74D0")), (220, ("#A7D7FF", "#2D74D0"))):
        path = QPainterPath()
        path.arcMoveTo(QRectF(5, 5, 22, 22), start)
        path.arcTo(QRectF(5, 5, 22, 22), start, 140)
        pen = QPen(QColor("#1D4F98"), 5.2)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.strokePath(path, pen)
        pen2 = QPen(QBrush(_lin(QRectF(5, 5, 22, 22), *color)), 3.4)
        pen2.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.strokePath(path, pen2)
    for (x, y, dx, dy) in ((27.5, 13.5, -1, 1), (4.5, 18.5, 1, -1)):
        head = QPainterPath()
        head.moveTo(x - 5 * dx * 0 + 0, y)
        head.moveTo(x + 4.5, y - 3.5 * dy)
        head.lineTo(x - 4.5, y - 3.5 * dy)
        head.lineTo(x, y + 4 * dy)
        head.closeSubpath()
        p.fillPath(head, QColor("#2D74D0"))
        p.setPen(QPen(QColor("#1D4F98"), 0.8))
        p.drawPath(head)


def _undo(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(10, 12)
    path.cubicTo(19, 8, 28, 12, 27, 21)
    path.cubicTo(26.5, 25, 24, 27, 21, 28)
    pen = QPen(QColor("#1D4F98"), 5.4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.strokePath(path, pen)
    pen2 = QPen(QBrush(_lin(QRectF(10, 8, 18, 20), "#A7D7FF", "#2D74D0")), 3.4)
    pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.strokePath(path, pen2)
    head = QPainterPath()
    head.moveTo(3, 13)
    head.lineTo(12, 5)
    head.lineTo(13, 19)
    head.closeSubpath()
    p.fillPath(head, QBrush(_lin(QRectF(3, 5, 10, 14), "#A7D7FF", "#2D74D0")))
    p.setPen(QPen(QColor("#1D4F98"), 0.9))
    p.drawPath(head)


def _gear(p: QPainter) -> None:
    import math
    path = QPainterPath()
    cx, cy = 16, 16
    teeth = 10
    for i in range(teeth * 2):
        a = math.pi * 2 * i / (teeth * 2)
        r = 13 if i % 2 == 0 else 10.2
        a2 = a + math.pi * 2 / (teeth * 2)
        p1 = QPointF(cx + r * math.cos(a), cy + r * math.sin(a))
        p2 = QPointF(cx + r * math.cos(a2), cy + r * math.sin(a2))
        if i == 0:
            path.moveTo(p1)
        else:
            path.lineTo(p1)
        path.lineTo(p2)
    path.closeSubpath()
    hole = QPainterPath()
    hole.addEllipse(QPointF(cx, cy), 4.2, 4.2)
    path = path.subtracted(hole)
    r = QRectF(3, 3, 26, 26)
    p.fillPath(path, QBrush(_lin(r, "#F4F4F4", "#9B9B9B")))
    p.setPen(QPen(QColor("#555555"), 0.9))
    p.drawPath(path)
    _gloss(p, path, r, 120)


def _doc_note(p: QPainter) -> None:
    doc = QPainterPath()
    doc.moveTo(7, 3)
    doc.lineTo(20, 3)
    doc.lineTo(26, 9)
    doc.lineTo(26, 29)
    doc.lineTo(7, 29)
    doc.closeSubpath()
    p.fillPath(doc, QBrush(_lin(QRectF(7, 3, 19, 26), "#FFFFFF", "#E9E9E9")))
    p.setPen(QPen(QColor("#8A8A8A"), 0.9))
    p.drawPath(doc)
    fold = QPainterPath()
    fold.moveTo(20, 3)
    fold.lineTo(20, 9)
    fold.lineTo(26, 9)
    p.drawPath(fold)
    p.save()
    p.translate(8.5, 9)
    p.scale(0.55, 0.6)
    _note(p)
    p.restore()


def _crate(p: QPainter) -> None:
    """Icono de la app: un cajón de discos con vinilos asomando."""
    for i, (x, hue) in enumerate(((7, "#D8432F"), (12.5, "#F2B227"), (18, "#3D8EE9"))):
        disc = QPainterPath()
        disc.addEllipse(QRectF(x - 2, 2.5 + i * 0.6, 15, 15))
        p.fillPath(disc, QBrush(_lin(QRectF(x, 2, 15, 15), "#3A3A3A", "#0E0E0E")))
        p.setPen(QPen(QColor("#000000"), 0.6))
        p.drawPath(disc)
        p.setPen(QPen(QColor(255, 255, 255, 40), 0.5))
        p.drawEllipse(QRectF(x + 0.5, 5 + i * 0.6, 10, 10))
        p.setBrush(QColor(hue))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(x + 5.5, 10 + i * 0.6), 2.6, 2.6)
    body = QPainterPath()
    body.addRoundedRect(QRectF(2, 12, 28, 18), 3, 3)
    r = QRectF(2, 12, 28, 18)
    p.fillPath(body, QBrush(_lin(r, "#B7DAFF", "#3E86E0")))
    p.setPen(QPen(QColor("#1D4F98"), 1))
    p.drawPath(body)
    handle = QPainterPath()
    handle.addRoundedRect(QRectF(11, 16, 10, 3.6), 1.8, 1.8)
    p.fillPath(handle, QColor("#1E4D92"))
    _gloss(p, body, r, 150)


def _quality(p: QPainter) -> None:
    """Barras de espectro con brillo."""
    colors = (("#9DE07A", "#3E9A2B"), ("#9DE07A", "#3E9A2B"), ("#FFE27A", "#E0A100"), ("#FFB27A", "#E06A00"),
              ("#FF9A8F", "#C62B1E"))
    heights = (22, 18, 25, 14, 9)
    for i, (h, (top, bot)) in enumerate(zip(heights, colors)):
        r = QRectF(3 + i * 5.4, 29 - h, 4.4, h)
        path = QPainterPath()
        path.addRoundedRect(r, 1.2, 1.2)
        p.fillPath(path, QBrush(_lin(r, top, bot)))
        p.setPen(QPen(QColor(0, 0, 0, 110), 0.6))
        p.drawPath(path)
        _gloss(p, path, r, 120)
    p.setPen(QPen(QColor("#555555"), 1))
    p.drawLine(QPointF(2, 29.5), QPointF(30, 29.5))


def _cue(p: QPainter) -> None:
    """Pantallita de deck: onda azul, grid con el «1» en rojo y un cue naranja."""
    r = QRectF(2.5, 5.5, 27, 21)
    path = QPainterPath()
    path.addRoundedRect(r, 3, 3)
    p.fillPath(path, QBrush(_lin(r, "#40464F", "#101215")))
    p.setPen(QPen(QColor("#0A0B0D"), 0.8))
    p.drawPath(path)
    p.save()
    p.setClipPath(path)
    hs = (3, 5, 8, 6, 9, 7, 4, 6, 9, 8, 5, 7, 9, 6, 4, 7, 8, 5, 3, 5)
    for i, h in enumerate(hs):
        x = 4.0 + i * 1.25
        p.setPen(QPen(QColor("#3B7BFF"), 0.9))
        p.drawLine(QPointF(x, 16 - h * 0.85), QPointF(x, 16 + h * 0.85))
        p.setPen(QPen(QColor("#F5A33A"), 0.9))
        p.drawLine(QPointF(x, 16 - h * 0.35), QPointF(x, 16 + h * 0.35))
    for x, col in ((8, QColor(255, 255, 255, 90)), (14, QColor(255, 255, 255, 90)), (20, QColor("#FF3B30")),
                   (26, QColor(255, 255, 255, 90))):
        p.setPen(QPen(col, 0.9))
        p.drawLine(QPointF(x, 6), QPointF(x, 26))
    tri = QPainterPath()
    tri.moveTo(11.5, 6)
    tri.lineTo(16.5, 6)
    tri.lineTo(14, 9.5)
    tri.closeSubpath()
    p.fillPath(tri, QColor("#FF8A1F"))
    p.restore()
    _gloss(p, path, r, 70)


def _dupes(p: QPainter) -> None:
    p.save()
    p.translate(-3, -2)
    p.scale(0.85, 0.85)
    _doc_note(p)
    p.restore()
    p.save()
    p.translate(7, 6)
    p.scale(0.85, 0.85)
    _doc_note(p)
    p.restore()


def _check(p: QPainter) -> None:
    """Visto verde sobre bola Aqua (canción curada)."""
    r = QRectF(3, 3, 26, 26)
    path = QPainterPath()
    path.addEllipse(r)
    p.fillPath(path, QBrush(_lin(r, "#A8E58A", "#3E9A2B")))
    p.setPen(QPen(QColor("#2C6E1E"), 1))
    p.drawPath(path)
    _gloss(p, path, r, 110)
    v = QPainterPath()
    v.moveTo(9.5, 16.5)
    v.lineTo(14, 21.5)
    v.lineTo(22.5, 10.5)
    pen = QPen(QColor("#FFFFFF"), 3.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.strokePath(v, pen)


_PAINTERS = {
    "quality": _quality, "dupes": _dupes, "crates": _crate,
    "folder": _folder, "note": _note, "sweep": _magnifier, "tag": _tag, "inbox": _inbox, "rules": _rules,
    "history": _clock, "refresh": _refresh, "undo": _undo, "gear": _gear, "file": _doc_note, "app": _crate,
    "rule": _folder, "cue": _cue, "check": _check,
}


@lru_cache(maxsize=1)
def logo() -> QPixmap | None:
    """El logo del autor (assets/logo.png, sin fondo). None si no está."""
    import os
    from ..paths import assets_dir
    path = os.path.join(assets_dir(), "logo.png")
    if not os.path.exists(path):
        return None
    pm = QPixmap(path)
    return None if pm.isNull() else pm


@lru_cache(maxsize=1)
def icon_tile() -> QPixmap | None:
    """Icono cuadrado de la app (assets/icon.png: el logo sobre baldosa oscura)."""
    import os
    from ..paths import assets_dir
    path = os.path.join(assets_dir(), "icon.png")
    pm = QPixmap(path) if os.path.exists(path) else QPixmap()
    return None if pm.isNull() else pm


def logo_square(size: int, scale: int = 1, margin: float = 0.04) -> QPixmap:
    """Icono cuadrado de la app (baldosa con el logo; si no existe, el logo centrado)."""
    tile = icon_tile()
    lg = logo()
    pm, p = _canvas(size, scale)
    if tile is not None:
        p.drawPixmap(QRectF(0, 0, size, size), tile, QRectF(tile.rect()))
    elif lg is not None:
        w = size * (1 - 2 * margin)
        h = w * lg.height() / lg.width()
        if h > size * (1 - 2 * margin):
            h = size * (1 - 2 * margin)
            w = h * lg.width() / lg.height()
        p.drawPixmap(QRectF((size - w) / 2, (size - h) / 2, w, h), lg, QRectF(lg.rect()))
    else:
        p.scale(size / 32.0, size / 32.0)
        _crate(p)
    p.end()
    return pm


@lru_cache(maxsize=None)
def icon(name: str, size: int = 16) -> QIcon:
    if name == "app" and logo() is not None:
        ic = QIcon()
        for s in (16, 24, 32, 48, 64, 128, 256):
            ic.addPixmap(logo_square(s))
        return ic
    return _icon(_PAINTERS[name], size)


def pixmap(name: str, size: int, scale: int = 2) -> QPixmap:
    if name == "app" and logo() is not None:
        return logo_square(size, scale)
    pm, p = _canvas(size, scale)
    p.scale(size / 32.0, size / 32.0)
    _PAINTERS[name](p)
    p.end()
    return pm


def search_glyph(size: int = 14) -> QIcon:
    def paint(p: QPainter):
        pen = QPen(QColor("#6B6B6B"), 3.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(5, 5, 15, 15))
        p.drawLine(QPointF(18, 18), QPointF(26, 26))
    return _icon(paint, size)


def save_app_icon(path: str) -> None:
    """Guarda el icono de la app (256 px) para el .exe."""
    pixmap("app", 256, 1).save(path)
