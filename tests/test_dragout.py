"""Arrastrar fuera: los datos que se sueltan son archivos, siempre como copia, y la selección múltiple se respeta."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

PySide6 = pytest.importorskip("PySide6")
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QApplication, QTableWidget, QTableWidgetItem, QTreeWidget, \
    QTreeWidgetItem  # noqa: E402

from cajon.ui import dragout  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _files(tmp_path, n):
    out = []
    for k in range(n):
        p = tmp_path / f"tema {k} – ñ.flac"
        p.write_bytes(b"x")
        out.append(str(p))
    return out


def test_mime_son_archivos_locales(tmp_path):
    a, b = _files(tmp_path, 2)
    mime = dragout.mime_for([a, b, a, str(tmp_path / "no_existe.mp3")])
    assert [os.path.normcase(u.toLocalFile()) for u in mime.urls()] == [os.path.normcase(a), os.path.normcase(b)]
    assert all(u.isLocalFile() for u in mime.urls())
    assert dragout.mime_for([str(tmp_path / "nada.mp3")]) is None


def test_badge(app, tmp_path):
    a, b = _files(tmp_path, 2)
    assert not dragout.badge([a]).isNull()
    assert not dragout.badge([a, b]).isNull()
    assert not dragout.badge([str(tmp_path)]).isNull()


def _mouse(view, kind, pos, buttons=Qt.MouseButton.LeftButton, mods=Qt.KeyboardModifier.NoModifier):
    btn = Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
    ev = QMouseEvent(kind, QPointF(pos), view.viewport().mapToGlobal(pos).toPointF(), btn, buttons, mods)
    QApplication.sendEvent(view.viewport(), ev)


def test_arrastra_la_seleccion_entera_como_copia(app, tmp_path, monkeypatch):
    paths = _files(tmp_path, 4)
    t = QTableWidget(len(paths), 1)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    for r, p in enumerate(paths):
        it = QTableWidgetItem(os.path.basename(p))
        it.setData(Qt.ItemDataRole.UserRole, p)
        t.setItem(r, 0, it)
    t.resize(400, 300)
    t.show()
    dragout.enable(t, dragout.item_paths(t))
    got = []
    monkeypatch.setattr(dragout, "start_drag", lambda src, ps: got.append(ps) or Qt.DropAction.CopyAction)

    t.selectRow(1)
    t.selectionModel().select(t.model().index(2, 0), t.selectionModel().SelectionFlag.Select
                              | t.selectionModel().SelectionFlag.Rows)
    p1 = t.visualRect(t.model().index(1, 0)).center()
    _mouse(t, QEvent.Type.MouseButtonPress, p1)
    assert len(t.selectionModel().selectedRows()) == 2  # pulsar sobre la selección no la deshace
    _mouse(t, QEvent.Type.MouseMove, p1 + type(p1)(0, 40))
    assert got == [[paths[1], paths[2]]]
    _mouse(t, QEvent.Type.MouseButtonRelease, p1 + type(p1)(0, 40), Qt.MouseButton.NoButton)

    # clic simple (sin mover) sobre la selección: se queda solo esa fila, como siempre
    _mouse(t, QEvent.Type.MouseButtonPress, p1)
    _mouse(t, QEvent.Type.MouseButtonRelease, p1, Qt.MouseButton.NoButton)
    assert [i.row() for i in t.selectionModel().selectedRows()] == [1]

    # arrastrar una fila no seleccionada: solo esa
    got.clear()
    p3 = t.visualRect(t.model().index(3, 0)).center()
    _mouse(t, QEvent.Type.MouseButtonPress, p3)
    _mouse(t, QEvent.Type.MouseMove, p3 + type(p3)(30, 0))
    assert got == [[paths[3]]]


def test_grupo_de_arbol_arrastra_sus_hijos(app, tmp_path):
    paths = _files(tmp_path, 3)
    tree = QTreeWidget()
    top = QTreeWidgetItem(["Grupo"])
    tree.addTopLevelItem(top)
    for p in paths:
        ch = QTreeWidgetItem([os.path.basename(p)])
        ch.setData(0, Qt.ItemDataRole.UserRole, p)
        top.addChild(ch)
    f = dragout.item_paths(tree)
    assert f(tree.indexFromItem(top)) == paths
    assert f(tree.indexFromItem(top.child(1))) == [paths[1]]
