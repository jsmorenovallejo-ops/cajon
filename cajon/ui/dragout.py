"""Arrastrar canciones fuera de Cajón: al escritorio, al Explorador, a tu DAW o a tu programa de DJ.

Siempre como COPIA (Qt.CopyAction): aunque sueltes en el mismo disco, Windows copia y tu original se queda
donde está. Pulsa sobre una fila (o sobre una selección de varias) y arrastra: no hace falta nada más.
"""
from __future__ import annotations

import os
from typing import Callable, Iterable

from PySide6.QtCore import QEvent, QItemSelectionModel, QMimeData, QObject, QPoint, QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QDrag, QFont, QFontMetrics, QMouseEvent, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QApplication, QTreeWidget

from . import fonts, icons, theme

PathsFor = Callable[[object], "str | Iterable[str] | None"]
ROLE = Qt.ItemDataRole.UserRole


def mime_for(paths: Iterable[str]) -> QMimeData | None:
    """Lo que recibe quien suelta: una lista de archivos (lo que entienden el Explorador, los DAW y las apps de DJ)."""
    paths = [os.path.abspath(p) for p in dict.fromkeys(paths) if p and os.path.exists(p)]
    if not paths:
        return None
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
    mime.setText("\n".join(paths))
    return mime


def badge(paths: list[str]) -> QPixmap:
    """Píldora Aqua que acompaña al cursor: icono + nombre (o «3 canciones»)."""
    n = len(paths)
    one_dir = n == 1 and os.path.isdir(paths[0])
    text = os.path.basename(paths[0].rstrip("\\/")) if n == 1 else f"{n} canciones"
    f = fonts.ui_font(12, QFont.Weight.DemiBold)
    fm = QFontMetrics(f)
    tw = min(320, fm.horizontalAdvance(text) + 2)
    w, h = tw + 42, 26
    pm = QPixmap(w * 2, h * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = QRectF(0.5, 0.5, w - 1, h - 1)
    path = QPainterPath()
    path.addRoundedRect(r, h / 2, h / 2)
    p.setOpacity(0.92)
    p.fillPath(path, QBrush(theme.gel_gradient(r)))
    p.setPen(QColor(theme.current["gel_border"]))
    p.drawPath(path)
    p.setOpacity(1.0)
    icons.icon("folder" if one_dir else "note", 16).paint(p, 9, 5, 16, 16)
    p.setFont(f)
    p.setPen(QColor("#0E1A2B"))
    p.drawText(QRectF(30, 0, tw + 4, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
               fm.elidedText(text, Qt.TextElideMode.ElideMiddle, tw))
    p.end()
    return pm


def start_drag(source, paths: list[str]) -> Qt.DropAction:
    mime = mime_for(paths)
    if mime is None:
        return Qt.DropAction.IgnoreAction
    drag = QDrag(source)
    drag.setMimeData(mime)
    drag.setPixmap(badge([u.toLocalFile() for u in mime.urls()]))
    drag.setHotSpot(QPoint(-14, -10))
    return drag.exec(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)


class _DragFilter(QObject):
    """Vigila el ratón sobre la lista. Si pulsas sobre una selección de varias filas no la deshace
    (como en el Finder): así puedes arrastrarlas todas juntas."""

    press = None
    index = None
    deferred = False
    releasing = True  # hasta acabar __init__ (y al destruirse) no tocamos nada

    def __init__(self, view: QAbstractItemView, paths_for: PathsFor):
        super().__init__(view)
        self.view = view
        self.paths_for = paths_for
        self.press: QPointF | None = None
        self.index = None
        self.rows: list = []
        self.deferred = False
        self.releasing = False

    def _selected_rows(self) -> list:
        sm = self.view.selectionModel()
        if sm is None:
            return []
        seen, out = set(), []
        for i in sm.selectedIndexes():
            i0 = i.siblingAtColumn(0)
            if i0 not in seen:
                seen.add(i0)
                out.append(i0)
        return out

    def eventFilter(self, obj, e):
        if self.releasing:
            return False
        t = e.type()
        if t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            idx = self.view.indexAt(e.position().toPoint())
            self.press, self.index, self.rows, self.deferred = None, None, [], False
            if not idx.isValid():
                return False
            self.press, self.index = e.position(), idx.siblingAtColumn(0)
            sm = self.view.selectionModel()
            sel = self._selected_rows()
            if sm is not None and sm.isSelected(idx) and len(sel) > 1:
                self.rows = sel
                if not (e.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)):
                    self.deferred = True  # no deshagas la selección: puede que vaya a arrastrarla
                    return True
            return False
        if t == QEvent.Type.MouseMove and self.press is not None and e.buttons() & Qt.MouseButton.LeftButton:
            if (e.position() - self.press).manhattanLength() < QApplication.startDragDistance():
                return self.deferred
            rows = self.rows or [self.index]
            deferred = self.deferred
            self.press, self.deferred = None, False
            paths = self.paths(rows)
            if not paths:
                return deferred
            start_drag(self.view, paths)
            if not deferred:
                self._fake_release()
            return True
        if t == QEvent.Type.MouseButtonRelease and e.button() == Qt.MouseButton.LeftButton:
            if self.deferred and self.index is not None:
                # era un clic normal sobre la selección: ahora sí, selecciona solo esa fila
                self.view.selectionModel().setCurrentIndex(
                    self.index, QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
                self.press, self.deferred = None, False
                return True
            self.press = None
        return False

    def _fake_release(self) -> None:
        """El sistema se come el «soltar» del ratón al acabar el arrastre: se lo devolvemos a la lista
        (fuera de cualquier fila, para que no cuente como clic)."""
        ev = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(-50, -50), QPointF(-50, -50),
                         Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        self.releasing = True
        try:
            QApplication.sendEvent(self.view.viewport(), ev)
        finally:
            self.releasing = False

    def paths(self, rows) -> list[str]:
        out: list[str] = []
        for i in rows:
            try:
                got = self.paths_for(i)
            except Exception:
                got = None
            if isinstance(got, str):
                out.append(got)
            elif got:
                out.extend(p for p in got if p)
        return list(dict.fromkeys(out))


def enable(view: QAbstractItemView, paths_for: PathsFor) -> None:
    """Activa «arrastrar fuera» en una lista. paths_for(índice de la columna 0) → ruta, lista de rutas o None."""
    f = _DragFilter(view, paths_for)
    view.viewport().installEventFilter(f)
    view._dragout = f


def item_paths(view, role=ROLE) -> PathsFor:
    """Para QTreeWidget/QListWidget/QTableWidget que guardan la ruta en un rol de sus items.
    Si la fila no tiene ruta (un grupo), arrastra todo lo que cuelga de ella."""
    tree = isinstance(view, QTreeWidget)

    def collect(it) -> list[str]:
        p = it.data(0, role) if tree else it.data(role)
        if isinstance(p, str) and p:
            return [p]
        out = []
        if tree:
            for k in range(it.childCount()):
                out += collect(it.child(k))
        return out

    def f(idx):
        it = view.itemFromIndex(idx)
        return collect(it) if it is not None else None
    return f
