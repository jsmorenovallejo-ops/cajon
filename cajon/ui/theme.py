"""Tema Aqua / Graphite (Mac OS X 10.4–10.5, iTunes 7–8) hecho con QSS e imágenes generadas."""
from __future__ import annotations

import os
from string import Template

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap,
                           QRadialGradient)
from PySide6.QtWidgets import QApplication

from ..paths import data_dir
from . import fonts

THEMES = {
    "aqua": dict(
        gel=("#DCEEFF", "#A9D3FB", "#6AAEF4", "#4A98EC", "#7FBFFB"), gel_border="#2B64AA",
        gel_p=("#B5D9FF", "#7BB6F4", "#3A8BE6", "#2C76D3", "#5BA7F3"),
        acc_top="#6A9BD8", acc_bot="#3470C2", acc_line="#4A80C8",
        sel="#3875D7", sidebar="#D9E0E8", sidebar_head="#6F7B88",
        side_inact=("#A9B6C8", "#8C9BB1"), stripe="#EDF3FE", focus="#7DAEEB",
    ),
    "graphite": dict(
        gel=("#F4F6F8", "#D3D8DF", "#A9B1BC", "#97A0AC", "#BAC1CA"), gel_border="#5B6573",
        gel_p=("#DDE2E8", "#B6BEC8", "#8A94A1", "#7A8592", "#9EA7B2"),
        acc_top="#8D98A7", acc_bot="#5E6979", acc_line="#6F7A89",
        sel="#6F7D90", sidebar="#E1E3E6", sidebar_head="#7A7F87",
        side_inact=("#B9BEC6", "#A0A6AF"), stripe="#F1F3F6", focus="#9AA6B5",
    ),
}

GRAY = ("#FFFFFF", "#F3F3F3", "#E3E3E3", "#DADADA", "#F2F2F2")
GRAY_P = ("#D9D9D9", "#C9C9C9", "#B4B4B4", "#ABABAB", "#C6C6C6")

current: dict = dict(THEMES["aqua"])
current_name = "aqua"


def gel_gradient(rect: QRectF, colors=None) -> QLinearGradient:
    c = colors or current["gel"]
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    g.setColorAt(0.0, QColor(c[0]))
    g.setColorAt(0.48, QColor(c[1]))
    g.setColorAt(0.50, QColor(c[2]))
    g.setColorAt(0.85, QColor(c[3]))
    g.setColorAt(1.0, QColor(c[4]))
    return g


def _qgrad(c) -> str:
    return ("qlineargradient(x1:0, y1:0, x2:0, y2:1, "
            f"stop:0 {c[0]}, stop:0.48 {c[1]}, stop:0.5 {c[2]}, stop:0.85 {c[3]}, stop:1 {c[4]})")


def _hgrad(c) -> str:
    return ("qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            f"stop:0 {c[0]}, stop:0.48 {c[1]}, stop:0.5 {c[2]}, stop:0.85 {c[3]}, stop:1 {c[4]})")


# ---------------------------------------------------------------------------
# imágenes para QSS (casillas, radios, flechas) — @2x para pantallas HiDPI
# ---------------------------------------------------------------------------
def _img(name: str, w: int, h: int, paint) -> str:
    folder = os.path.join(data_dir(), "ui", current_name)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name + ".png")
    for scale, suffix in ((1, ""), (2, "@2x")):
        pm = QPixmap(w * scale, h * scale)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(scale, scale)
        paint(p, w, h)
        p.end()
        pm.save(os.path.join(folder, name + suffix + ".png"))
    return path.replace("\\", "/")


def _box(p: QPainter, w: int, h: int, colors, border: str, radius: float) -> None:
    r = QRectF(0.5, 0.5, w - 1, h - 1)
    path = QPainterPath()
    path.addRoundedRect(r, radius, radius)
    p.fillPath(path, QBrush(gel_gradient(r, colors)))
    p.setPen(QPen(QColor(border), 1))
    p.drawPath(path)
    hl = QPainterPath()
    hl.addRoundedRect(QRectF(2, 1.5, w - 4, h * 0.42), radius * 0.7, radius * 0.7)
    p.fillPath(hl, QColor(255, 255, 255, 90))


def _check(p: QPainter, w: int, h: int) -> None:
    pen = QPen(QColor("#111111"), 1.9)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    path = QPainterPath(QPointF(w * 0.24, h * 0.52))
    path.lineTo(w * 0.44, h * 0.74)
    path.lineTo(w * 0.80, h * 0.20)
    p.drawPath(path)


def _make_images() -> dict:
    t = current
    imgs = {}
    imgs["chk_off"] = _img("chk_off", 14, 14, lambda p, w, h: _box(p, w, h, GRAY, "#8A8A8A", 3))
    imgs["chk_off_p"] = _img("chk_off_p", 14, 14, lambda p, w, h: _box(p, w, h, GRAY_P, "#6E6E6E", 3))
    imgs["chk_on"] = _img("chk_on", 14, 14,
                          lambda p, w, h: (_box(p, w, h, t["gel"], t["gel_border"], 3), _check(p, w, h)))
    imgs["chk_on_p"] = _img("chk_on_p", 14, 14,
                            lambda p, w, h: (_box(p, w, h, t["gel_p"], t["gel_border"], 3), _check(p, w, h)))

    def mixed(p, w, h):
        _box(p, w, h, t["gel"], t["gel_border"], 3)
        pen = QPen(QColor("#111111"), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(w * 0.28, h / 2), QPointF(w * 0.72, h / 2))
    imgs["chk_mix"] = _img("chk_mix", 14, 14, mixed)
    imgs["chk_dis"] = _img("chk_dis", 14, 14, lambda p, w, h: _box(p, w, h, ("#F7F7F7",) * 5, "#C2C2C2", 3))

    def radio(colors, border, dot):
        def paint(p, w, h):
            r = QRectF(0.5, 0.5, w - 1, h - 1)
            path = QPainterPath()
            path.addEllipse(r)
            p.fillPath(path, QBrush(gel_gradient(r, colors)))
            p.setPen(QPen(QColor(border), 1))
            p.drawPath(path)
            hl = QPainterPath()
            hl.addEllipse(QRectF(2.5, 1.5, w - 5, h * 0.45))
            p.fillPath(hl, QColor(255, 255, 255, 90))
            if dot:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#111111"))
                p.drawEllipse(QPointF(w / 2, h / 2), 2.4, 2.4)
        return paint
    imgs["rad_off"] = _img("rad_off", 14, 14, radio(GRAY, "#8A8A8A", False))
    imgs["rad_on"] = _img("rad_on", 14, 14, radio(t["gel"], t["gel_border"], True))

    def tri(direction, color):
        def paint(p, w, h):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            path = QPainterPath()
            if direction == "right":
                path.moveTo(2.5, 1.5)
                path.lineTo(w - 1.5, h / 2)
                path.lineTo(2.5, h - 1.5)
            elif direction == "down":
                path.moveTo(1.5, 2.5)
                path.lineTo(w - 1.5, 2.5)
                path.lineTo(w / 2, h - 1.5)
            else:  # up
                path.moveTo(1.5, h - 2.5)
                path.lineTo(w - 1.5, h - 2.5)
                path.lineTo(w / 2, 1.5)
            path.closeSubpath()
            p.drawPath(path)
        return paint
    imgs["tri_r"] = _img("tri_r", 10, 10, tri("right", "#6B6B6B"))
    imgs["tri_d"] = _img("tri_d", 10, 10, tri("down", "#6B6B6B"))
    imgs["tri_r_sel"] = _img("tri_r_sel", 10, 10, tri("right", "#FFFFFF"))
    imgs["tri_d_sel"] = _img("tri_d_sel", 10, 10, tri("down", "#FFFFFF"))
    imgs["sort_up"] = _img("sort_up", 9, 7, tri("up", "#555555"))
    imgs["sort_down"] = _img("sort_down", 9, 7, tri("down", "#555555"))

    def arrows(p, w, h):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        up = QPainterPath()
        up.moveTo(w / 2, 0.5)
        up.lineTo(w - 0.5, h * 0.4)
        up.lineTo(0.5, h * 0.4)
        up.closeSubpath()
        dn = QPainterPath()
        dn.moveTo(0.5, h * 0.6)
        dn.lineTo(w - 0.5, h * 0.6)
        dn.lineTo(w / 2, h - 0.5)
        dn.closeSubpath()
        p.drawPath(up)
        p.drawPath(dn)
    imgs["combo"] = _img("combo", 7, 11, arrows)

    def stripes(p, w, h):
        p.fillRect(0, 0, w, h, QColor("#ECECEC"))
        p.fillRect(0, 2, w, 2, QColor("#E5E5E5"))
    imgs["pin"] = _img("pin", 4, 4, stripes)
    return imgs


QSS = Template(r"""
* { font-family: "$font"; font-size: 12px; }
QWidget { color: #1C1C1C; }
QDialog, #Window { background: #E8E8E8; }
#Pinstripe, QDialog[pin="true"] { background-color: #ECECEC; $pinimg }
QToolTip { background: #FFFFC7; color: #000000; border: 1px solid #8C8C8C; padding: 2px 4px; }

QLabel#Muted { color: #6B6B6B; }
QLabel#Big { font-size: 15px; font-weight: 600; }
QLabel#Section { color: #6E6E6E; }

/* ---- botones Aqua ---- */
QPushButton {
  min-height: 20px; max-height: 20px; padding: 0px 14px; border: 1px solid #8C8C8C;
  border-radius: 10px; background: $gray; color: #000000;
}
QPushButton:hover { border-color: #6A6A6A; }
QPushButton:pressed { background: $gray_p; }
QPushButton:disabled { color: #9C9C9C; border-color: #BDBDBD; background: #F3F3F3; }
QPushButton[primary="true"] { border: 1px solid $gel_border; background: $gel; font-weight: 600; }
QPushButton[primary="true"]:pressed { background: $gel_p; }
QPushButton[primary="true"]:disabled { border-color: #BDBDBD; background: #EEEEEE; color: #9C9C9C; font-weight: normal; }
QPushButton[square="true"] { border-radius: 3px; padding: 0px 5px; min-width: 14px; }
QPushButton[seg="left"] { border-top-right-radius: 0px; border-bottom-right-radius: 0px; padding: 0px 10px; }
QPushButton[seg="right"] { border-top-left-radius: 0px; border-bottom-left-radius: 0px; border-left: none; padding: 0px 10px; }
QPushButton[seg="left"]:checked, QPushButton[seg="right"]:checked { background: $gel; border-color: $gel_border; font-weight: 600; }
QPushButton[flat="true"] { border: none; background: transparent; padding: 0px 4px; color: #2B5FB3; }

QToolButton#TB { background: transparent; border: none; padding: 2px 5px 1px 5px; font-size: 11px; color: #1F1F1F; }
QToolButton#TB:pressed { background: rgba(0,0,0,30); border-radius: 5px; }
QToolButton#TB:disabled { color: #8E8E8E; }
QToolButton#Mini {
  border: 1px solid #9A9A9A; border-radius: 0px; background: $gray; min-width: 26px; max-width: 26px;
  min-height: 21px; max-height: 21px; padding: 0px;
}
QToolButton#Mini:pressed { background: $gray_p; }
QToolButton#Mini::menu-indicator { image: none; }

/* ---- campos ---- */
QLineEdit, QSpinBox, QPlainTextEdit {
  background: #FFFFFF; border: 1px solid #8E8E8E; border-top-color: #6F6F6F; padding: 2px 4px;
  selection-background-color: #B5D5FF; selection-color: #000000; min-height: 16px;
}
QLineEdit:focus, QSpinBox:focus, QPlainTextEdit:focus { border: 2px solid $focus; padding: 1px 3px; }
QLineEdit:disabled { background: #F2F2F2; color: #8A8A8A; }
QLineEdit#Search { border-radius: 11px; padding: 1px 8px 1px 2px; min-height: 18px; }
QLineEdit#Search:focus { padding: 0px 7px 0px 1px; }

QSpinBox { padding-right: 18px; }
QSpinBox::up-button, QSpinBox::down-button {
  subcontrol-origin: border; width: 16px; border-left: 1px solid #9A9A9A; background: $gray;
}
QSpinBox::up-button { subcontrol-position: top right; border-bottom: 1px solid #B5B5B5; }
QSpinBox::down-button { subcontrol-position: bottom right; }
QSpinBox::up-button:pressed, QSpinBox::down-button:pressed { background: $gray_p; }
QSpinBox::up-arrow { image: url($sort_up); width: 9px; height: 7px; }
QSpinBox::down-arrow { image: url($sort_down); width: 9px; height: 7px; }

QComboBox {
  border: 1px solid #8C8C8C; border-radius: 4px; padding: 1px 26px 1px 8px; background: $gray;
  min-height: 18px; max-height: 18px;
}
QComboBox::drop-down {
  subcontrol-origin: border; subcontrol-position: right center; width: 18px; border-left: 1px solid $gel_border;
  border-top-right-radius: 4px; border-bottom-right-radius: 4px; background: $gel;
}
QComboBox::down-arrow { image: url($combo); width: 7px; height: 11px; }
QComboBox QAbstractItemView {
  background: #FFFFFF; border: 1px solid #9A9A9A; selection-background-color: $sel; selection-color: #FFFFFF; outline: 0;
}

QCheckBox, QRadioButton { spacing: 5px; background: transparent; }
QCheckBox::indicator, QRadioButton::indicator { width: 14px; height: 14px; }
QCheckBox::indicator:unchecked { image: url($chk_off); }
QCheckBox::indicator:unchecked:pressed { image: url($chk_off_p); }
QCheckBox::indicator:checked { image: url($chk_on); }
QCheckBox::indicator:checked:pressed { image: url($chk_on_p); }
QCheckBox::indicator:indeterminate { image: url($chk_mix); }
QCheckBox::indicator:disabled { image: url($chk_dis); }
QRadioButton::indicator:unchecked { image: url($rad_off); }
QRadioButton::indicator:checked { image: url($rad_on); }

/* ---- listas y tablas (rayas tipo iTunes) ---- */
QTreeView, QTableView, QListView, QTreeWidget, QTableWidget {
  background: #FFFFFF; alternate-background-color: $stripe; border: none; outline: 0;
  selection-background-color: $sel; selection-color: #FFFFFF; show-decoration-selected: 1;
}
QTreeView::item, QTableView::item { padding: 0px 3px; border: none; min-height: 19px; }
QTreeView::item:selected, QTableView::item:selected { background: $sel; color: #FFFFFF; }
QTreeView::item:selected:!active, QTableView::item:selected:!active { background: #D0D0D0; color: #000000; }
QTreeView::indicator, QTableView::indicator { width: 14px; height: 14px; }
QTreeView::indicator:unchecked, QTableView::indicator:unchecked { image: url($chk_off); }
QTreeView::indicator:checked, QTableView::indicator:checked { image: url($chk_on); }
QTreeView::indicator:indeterminate { image: url($chk_mix); }
QTreeView::branch { background: transparent; }
QTreeView::branch:selected { background: $sel; }
QTreeView::branch:selected:!active { background: #D0D0D0; }
QTreeView::branch:has-children:closed { image: url($tri_r); }
QTreeView::branch:has-children:open { image: url($tri_d); }
QTreeView::branch:has-children:closed:selected:active { image: url($tri_r_sel); }
QTreeView::branch:has-children:open:selected:active { image: url($tri_d_sel); }
QTableView { gridline-color: #E0E0E0; }

QHeaderView { background: #F4F4F4; border: none; }
QHeaderView::section {
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FDFDFD, stop:0.5 #F1F1F1, stop:0.51 #E7E7E7, stop:1 #F0F0F0);
  border: none; border-right: 1px solid #C4C4C4; border-bottom: 1px solid #A6A6A6;
  padding: 0px 6px; min-height: 17px; font-size: 11px; color: #000000;
}
QHeaderView::section:pressed {
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 $acc_top, stop:1 $acc_bot); color: #FFFFFF;
}
QHeaderView::up-arrow { image: url($sort_up); width: 9px; height: 7px; subcontrol-position: center right; padding-right: 4px; }
QHeaderView::down-arrow { image: url($sort_down); width: 9px; height: 7px; subcontrol-position: center right; padding-right: 4px; }

/* ---- barras de desplazamiento Aqua ---- */
QScrollBar:vertical {
  width: 15px; margin: 0px; border-left: 1px solid #C9C9C9;
  background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #DCDCDC, stop:0.4 #F3F3F3, stop:1 #FFFFFF);
}
QScrollBar:horizontal {
  height: 15px; margin: 0px; border-top: 1px solid #C9C9C9;
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #DCDCDC, stop:0.4 #F3F3F3, stop:1 #FFFFFF);
}
QScrollBar::handle:vertical {
  min-height: 34px; margin: 1px 1px 1px 1px; border: 1px solid $gel_border; border-radius: 6px; background: $hgel;
}
QScrollBar::handle:horizontal {
  min-width: 34px; margin: 1px 1px 1px 1px; border: 1px solid $gel_border; border-radius: 6px; background: $gel;
}
QScrollBar::add-line, QScrollBar::sub-line { width: 0px; height: 0px; border: none; background: none; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }

QSlider::groove:horizontal {
  height: 5px; border: 1px solid #7E7E7E; border-radius: 3px;
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #A9A9A9, stop:1 #E6E6E6);
}
QSlider::handle:horizontal {
  width: 15px; height: 15px; margin: -6px 0px; border: 1px solid #6F6F6F; border-radius: 8px;
  background: qradialgradient(cx:0.5, cy:0.35, radius:0.7, fx:0.5, fy:0.2, stop:0 #FFFFFF, stop:0.6 #E9E9E9, stop:1 #BDBDBD);
}

QMenu { background: rgba(255,255,255,246); border: 1px solid #A8A8A8; padding: 4px 0px; }
QMenu::item { padding: 3px 22px 3px 18px; color: #000000; }
QMenu::item:selected { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 $acc_top, stop:1 $acc_bot); color: #FFFFFF; }
QMenu::item:disabled { color: #9A9A9A; }
QMenu::separator { height: 1px; background: #E0E0E0; margin: 4px 0px; }

QSplitter::handle { background: #8E8E8E; }
QSplitter::handle:horizontal { width: 1px; }
QSplitter::handle:vertical { height: 1px; }
QTabWidget::pane { border: 1px solid #A5A5A5; top: -1px; background: #ECECEC; }
QGroupBox { border: 1px solid #C2C2C2; border-radius: 5px; margin-top: 16px; padding: 10px 8px 8px 8px; background: rgba(255,255,255,70); }
QGroupBox::title { subcontrol-origin: margin; left: 8px; top: 0px; padding: 0px 3px; color: #3A3A3A; font-weight: 600; }
""")


def build_qss(theme: str, pinstripes: bool) -> str:
    global current, current_name
    current_name = theme if theme in THEMES else "aqua"
    current = dict(THEMES[current_name])
    imgs = _make_images()
    t = current
    return QSS.substitute(
        font=fonts.ui_family(), gray=_qgrad(GRAY), gray_p=_qgrad(GRAY_P), gel=_qgrad(t["gel"]),
        gel_p=_qgrad(t["gel_p"]), hgel=_hgrad(t["gel"]), gel_border=t["gel_border"], acc_top=t["acc_top"],
        acc_bot=t["acc_bot"], sel=t["sel"], stripe=t["stripe"], focus=t["focus"],
        pinimg=f'background-image: url({imgs["pin"]});' if pinstripes else "",
        **{k: v for k, v in imgs.items() if k != "pin"},
    )


def apply_theme(app: QApplication, theme: str = "aqua", pinstripes: bool = True) -> None:
    qss = build_qss(theme, pinstripes)
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#E8E8E8"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(current["stripe"]))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(current["sel"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#111111"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#1C1C1C"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#EDEDED"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#000000"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#FFFFC7"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#000000"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#9A9A9A"))
    app.setPalette(pal)
    app.setFont(fonts.ui_font(12))
    app.setStyleSheet(qss)


def radial_highlight(rect: QRectF) -> QRadialGradient:
    g = QRadialGradient(rect.center().x(), rect.top(), rect.width() * 0.6)
    g.setColorAt(0, QColor(255, 255, 255, 140))
    g.setColorAt(1, QColor(255, 255, 255, 0))
    return g
