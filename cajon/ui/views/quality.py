"""Calidad (falsos FLAC / 320 de toda la biblioteca) y Duplicados (misma canción, quedarse con la mejor)."""
from __future__ import annotations

import os

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QMenu,
                               QPushButton, QSplitter, QStackedWidget, QTableView, QTableWidget, QTableWidgetItem,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ... import quality as Q
from ...analysis import khz
from ...models import Track
from .. import dragout, fonts, icons, util
from ..widgets import ActionBar, EmptyState, HeaderBar, SectionLabel, primary, tidy_view

LEVEL_COLOR = {"malo": "#B3261E", "dudoso": "#9A6400", "bueno": "#2F7A1F", "info": "#6E6E6E", "error": "#8A8A8A"}
LEVEL_ORDER = {"malo": 0, "dudoso": 1, "error": 2, "info": 3, "bueno": 4, None: 5}
FILTERS = [("bad", "Falsos y sospechosos"), ("fake", "Solo falsos"), ("all", "Todo lo analizado"),
           ("error", "Ilegibles"), ("todo", "Sin analizar")]


def level_of(row: dict | None) -> str | None:
    if row is None:
        return None
    return "error" if row.get("error") else row.get("level")


class QualityModel(QAbstractTableModel):
    COLS = ["Veredicto", "Archivo", "Artista", "Formato", "kbps", "Corte", "Origen", "Carpeta"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[tuple[Track, dict | None]] = []

    def set_rows(self, rows) -> None:
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.COLS)

    def headerData(self, s, o, role=Qt.ItemDataRole.DisplayRole):
        if o == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.COLS[s]
        return None

    def data(self, idx, role=Qt.ItemDataRole.DisplayRole):
        if not idx.isValid():
            return None
        t, r = self.rows[idx.row()]
        c = idx.column()
        lv = level_of(r)
        if role == Qt.ItemDataRole.DisplayRole:
            if c == 0:
                if r is None:
                    return "Sin analizar"
                return "Ilegible" if r.get("error") else (r.get("title") or "")
            if c == 1:
                return t.name
            if c == 2:
                return t.artist or "—"
            if c == 3:
                return t.fmt
            if c == 4:
                return str(t.bitrate) if t.bitrate else ""
            if c == 5:
                if not r or r.get("error") or not r.get("cutoff"):
                    return ""
                return khz(r["cutoff"]) + (" ▼" if r.get("cliff") else "")
            if c == 6:
                return t.origin or ""
            return t.dir
        if role == Qt.ItemDataRole.ForegroundRole and c == 0:
            return QBrush(QColor(LEVEL_COLOR.get(lv or "", "#8A8A8A")))
        if role == Qt.ItemDataRole.FontRole and c == 0 and lv in ("malo", "dudoso"):
            return fonts.ui_font(12, QFont.Weight.DemiBold)
        if role == Qt.ItemDataRole.ToolTipRole:
            if c == 0 and r:
                return r.get("error") or r.get("detail") or ""
            return t.path
        if role == Qt.ItemDataRole.TextAlignmentRole and c == 4:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None


class QualityView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.all_rows: dict[str, dict] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Calidad"))
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        hb.lay.addSpacing(8)
        hb.lay.addWidget(self.summary)
        hb.lay.addStretch(1)
        self.filter = QComboBox()
        self.filter.addItems([l for _, l in FILTERS])
        self.filter.currentIndexChanged.connect(lambda _i: self.refresh())
        hb.lay.addWidget(self.filter)
        self.stop_btn = QPushButton("Detener")
        self.stop_btn.clicked.connect(self.app.stop_quality)
        self.stop_btn.hide()
        hb.lay.addWidget(self.stop_btn)
        self.run_btn = primary(QPushButton("Analizar biblioteca"))
        self.run_btn.clicked.connect(lambda: self.app.run_quality())
        hb.lay.addWidget(self.run_btn)
        lay.addWidget(hb)

        self.stack = QStackedWidget()
        self.empty = EmptyState("quality", "Detector de falsos",
                                "Cajón escucha cada canción por dentro y te dice cuáles son FLAC o 320 falsos "
                                "(convertidos desde MP3 de peor calidad), cuáles están saturadas y qué usuarios de "
                                "Soulseek te los pasaron. Solo lee: no toca nada.")
        b = self.empty.add_button("Analizar mi biblioteca", True)
        b.clicked.connect(lambda: self.app.run_quality())
        self.stack.addWidget(self.empty)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.model = QualityModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        dragout.enable(self.table, lambda i: self.model.rows[i.row()][0].path)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(19)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setHighlightSections(False)
        for i, w in enumerate((235, 220, 120, 56, 42, 84, 90)):
            self.table.setColumnWidth(i, w)
        tidy_view(self.table)
        self.table.doubleClicked.connect(lambda idx: self._spectrum(idx.row()))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_button())
        QShortcut(QKeySequence(Qt.Key.Key_Space), self.table, activated=self._play_current,
                  context=Qt.ShortcutContext.WidgetShortcut)
        split.addWidget(self.table)
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        sh = QWidget()
        sh.setObjectName("Pinstripe")
        sh.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        shl = QHBoxLayout(sh)
        shl.setContentsMargins(10, 5, 10, 4)
        shl.addWidget(SectionLabel("Usuarios de Soulseek"))
        sl.addWidget(sh)
        self.users = QTableWidget(0, 4)
        self.users.setHorizontalHeaderLabels(["Usuario", "Falsos", "Sosp.", "Total"])
        self.users.setAlternatingRowColors(True)
        self.users.setShowGrid(False)
        self.users.verticalHeader().hide()
        self.users.verticalHeader().setDefaultSectionSize(19)
        self.users.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.users.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.users.horizontalHeader().setStretchLastSection(True)
        for i, w in enumerate((130, 50, 46)):
            self.users.setColumnWidth(i, w)
        tidy_view(self.users)
        self.users.setToolTip("De quién vino cada archivo, según la carpeta de usuario de tu cliente de Soulseek.")
        sl.addWidget(self.users, 1)
        self.side = side
        split.addWidget(side)
        split.setStretchFactor(0, 1)
        split.setSizes([900, 270])
        self.stack.addWidget(split)
        lay.addWidget(self.stack, 1)

        ab = ActionBar()
        spec = QPushButton("Ver espectro")
        spec.clicked.connect(lambda: self._spectrum(self.table.currentIndex().row()))
        ab.lay.addWidget(spec)
        ab.lay.addStretch(1)
        self.q_label = QLabel("")
        self.q_label.setObjectName("Muted")
        ab.lay.addWidget(self.q_label)
        self.trash_btn = QPushButton("Eliminar…")
        self.trash_btn.setToolTip("Envía las seleccionadas (o todas las falsas de la lista) a la Papelera de reciclaje")
        self.trash_btn.clicked.connect(lambda: self.app.delete_files([t.path for t in self._targets()]))
        ab.lay.addWidget(self.trash_btn)
        self.move_btn = primary(QPushButton("Mover a cuarentena"))
        self.move_btn.setMinimumWidth(200)
        self.move_btn.clicked.connect(self._quarantine)
        ab.lay.addWidget(self.move_btn)
        lay.addWidget(ab)

    # ------------------------------------------------------------------
    def load(self) -> None:
        self.all_rows = Q.load_rows(self.app.db, with_fp=False)
        self.refresh()

    def refresh(self) -> None:
        cat = self.app.catalog
        tracks = list(cat.audio) if cat else []
        rows = self.all_rows
        qdir = os.path.normcase(self.app.settings.quarantine())
        pairs = [(t, rows.get(os.path.normcase(t.path))) for t in tracks]
        analyzed = [p for p in pairs if p[1] is not None]
        fakes = sum(1 for _, r in analyzed if level_of(r) == "malo")
        sus = sum(1 for _, r in analyzed if level_of(r) == "dudoso")
        pend = len(pairs) - len(analyzed)
        self.summary.setText(f"{util.n(len(analyzed))} de {util.n(len(pairs))} analizadas  ·  "
                             f"{util.plural(fakes, 'falsa', 'falsas')}  ·  {util.plural(sus, 'sospechosa', 'sospechosas')}")
        self.app.sidebar.set_badge("quality", fakes)
        if not self.app.quality_running:
            self.run_btn.setText(f"Analizar biblioteca ({util.n(pend)})" if pend else "Todo analizado")
            self.run_btn.setEnabled(pend > 0)
        key = FILTERS[self.filter.currentIndex()][0]
        if key == "bad":
            shown = [p for p in analyzed if level_of(p[1]) in ("malo", "dudoso")]
        elif key == "fake":
            shown = [p for p in analyzed if level_of(p[1]) == "malo"]
        elif key == "error":
            shown = [p for p in analyzed if level_of(p[1]) == "error"]
        elif key == "todo":
            shown = [p for p in pairs if p[1] is None]
        else:
            shown = analyzed
        shown = [p for p in shown if not os.path.normcase(p[0].path).startswith(qdir)]
        shown.sort(key=lambda p: (LEVEL_ORDER.get(level_of(p[1]), 9), p[0].path.lower()))
        self.model.set_rows(shown)
        self.stack.setCurrentIndex(1 if analyzed or self.app.quality_running else 0)
        users = Q.soulseek_users(cat, rows) if cat else []
        self.side.setVisible(bool(users))
        self.users.setRowCount(len(users))
        for i, (u, f, s, n) in enumerate(users):
            for c, v in enumerate((u, str(f), str(s), str(n))):
                it = QTableWidgetItem(v)
                if c == 1 and f:
                    it.setForeground(QBrush(QColor(LEVEL_COLOR["malo"])))
                self.users.setItem(i, c, it)
        self.q_label.setText(f"Cuarentena: {self.app.settings.quarantine()}")
        self._update_button()

    def set_running(self, on: bool) -> None:
        self.stop_btn.setVisible(on)
        self.run_btn.setEnabled(not on)
        if on:
            self.run_btn.setText("Analizando…")
            self.stack.setCurrentIndex(1)

    def _targets(self) -> list[Track]:
        sel = self.table.selectionModel().selectedRows()
        if sel:
            return [self.model.rows[i.row()][0] for i in sel]
        return [t for t, r in self.model.rows if level_of(r) == "malo"]

    def _update_button(self) -> None:
        sel = self.table.selectionModel().selectedRows()
        n = len(self._targets())
        what = "seleccionadas" if sel else "falsas"
        self.move_btn.setText(f"Mover {util.n(n)} {what} a cuarentena" if n else "Mover a cuarentena")
        self.move_btn.setEnabled(n > 0)

    def _quarantine(self) -> None:
        tracks = self._targets()
        if tracks:
            self.app.move_to_quarantine([t.path for t in tracks], "falsas")

    def _spectrum(self, row: int) -> None:
        if 0 <= row < len(self.model.rows):
            self.app.analyze_quality(self.model.rows[row][0].path)

    def _play_current(self) -> None:
        row = self.table.currentIndex().row()
        if 0 <= row < len(self.model.rows):
            self.app.play(self.model.rows[row][0].path)

    def _menu(self, pos) -> None:
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        t = self.model.rows[idx.row()][0]
        m = QMenu(self)
        m.addAction("Ver espectro", lambda: self.app.analyze_quality(t.path))
        m.addAction("Escuchar", lambda: self.app.play(t.path))
        m.addAction("Mostrar en el Explorador", lambda: util.reveal(t.path))
        sel = [self.model.rows[i.row()][0].path for i in self.table.selectionModel().selectedRows()] or [t.path]
        self.app.info_action(m, sel)
        m.addSeparator()
        m.addAction("Eliminar… (a la papelera)", lambda: self.app.delete_files(sel))
        m.exec(self.table.viewport().mapToGlobal(pos))


# ---------------------------------------------------------------------------
# Duplicados
# ---------------------------------------------------------------------------
class DuplicatesView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.groups: list[Q.DupGroup] = []
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Duplicados"))
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        hb.lay.addSpacing(8)
        hb.lay.addWidget(self.summary)
        hb.lay.addStretch(1)
        self.tags = QCheckBox("También por etiquetas")
        self.tags.setChecked(True)
        self.tags.setToolTip("Además del sonido, junta los que tienen el mismo artista y título y duran lo mismo.")
        hb.lay.addWidget(self.tags)
        self.find_btn = primary(QPushButton("Buscar duplicados"))
        self.find_btn.clicked.connect(self.search)
        hb.lay.addWidget(self.find_btn)
        lay.addWidget(hb)

        self.stack = QStackedWidget()
        self.empty = EmptyState("dupes", "La misma canción, varias veces",
                                "Cajón reconoce la misma grabación por cómo suena, aunque tenga otro nombre, otras "
                                "etiquetas u otro formato. En cada grupo marca la mejor versión (un FLAC auténtico "
                                "gana a un 320, y un 320 real gana a un FLAC falso) y el resto puede ir a cuarentena.")
        b = self.empty.add_button("Buscar duplicados", True)
        b.clicked.connect(self.search)
        self.stack.addWidget(self.empty)
        self.tree = QTreeWidget()
        dragout.enable(self.tree, dragout.item_paths(self.tree))
        self.tree.setColumnCount(7)
        self.tree.setHeaderLabels(["Archivo", "Formato", "kbps", "Calidad", "Duración", "Tamaño", "Carpeta"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        h = self.tree.header()
        for i, w in enumerate((300, 60, 46, 300, 60, 70)):
            h.resizeSection(i, w)
        h.setStretchLastSection(True)
        tidy_view(self.tree)
        self.tree.itemChanged.connect(self._changed)
        self.tree.itemDoubleClicked.connect(self._double)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.stack.addWidget(self.tree)
        lay.addWidget(self.stack, 1)
        ab = ActionBar()
        self.sel_label = QLabel("")
        self.sel_label.setObjectName("Muted")
        ab.lay.addWidget(self.sel_label)
        ab.lay.addStretch(1)
        self.trash_btn = QPushButton("Eliminar las marcadas…")
        self.trash_btn.setToolTip("Envía las copias marcadas a la Papelera de reciclaje")
        self.trash_btn.clicked.connect(lambda: self.app.delete_files(self._checked()))
        self.trash_btn.setEnabled(False)
        ab.lay.addWidget(self.trash_btn)
        self.move_btn = primary(QPushButton("Mover las marcadas a cuarentena"))
        self.move_btn.clicked.connect(self._quarantine)
        self.move_btn.setEnabled(False)
        ab.lay.addWidget(self.move_btn)
        lay.addWidget(ab)

    def search(self) -> None:
        self.app.find_duplicates(self.tags.isChecked())

    def show_groups(self, groups: list[Q.DupGroup]) -> None:
        self.groups = groups
        self._filling = True
        self.tree.clear()
        bold = fonts.ui_font(12, QFont.Weight.DemiBold)
        for g in groups:
            top = QTreeWidgetItem([f"{g.title}", "", "", f"{len(g.items)} copias · por {g.how}", "", "", ""])
            top.setFont(0, bold)
            top.setIcon(0, icons.icon("dupes", 16))
            top.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for col in range(7):
                top.setBackground(col, QBrush(QColor("#E6EAF0")))
            for it in g.items:
                t, r = it.track, it.row
                qual = "Sin analizar" if r is None else ("Ilegible" if r.get("error") else (r.get("title") or ""))
                if it.best:
                    qual = "★ Mejor · " + qual
                ch = QTreeWidgetItem([t.name, t.fmt, str(t.bitrate or ""), qual, util.duration(t.duration),
                                      util.size(t.size), t.dir])
                ch.setFlags(ch.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                ch.setCheckState(0, Qt.CheckState.Unchecked if it.best else Qt.CheckState.Checked)
                ch.setData(0, Qt.ItemDataRole.UserRole, t.path)
                ch.setIcon(0, icons.icon("note", 16))
                lv = level_of(r)
                ch.setForeground(3, QBrush(QColor("#2F7A1F" if it.best else LEVEL_COLOR.get(lv or "", "#555555"))))
                if it.best:
                    ch.setFont(3, bold)
                    ch.setToolTip(3, "Mejor versión del grupo: se queda donde está")
                elif r and r.get("detail"):
                    ch.setToolTip(3, r["detail"])
                ch.setToolTip(0, t.path)
                top.addChild(ch)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)
        self._filling = False
        spare = sum(g.spare_bytes for g in groups)
        copies = sum(len(g.items) - 1 for g in groups)
        self.summary.setText(f"{util.plural(len(groups), 'grupo', 'grupos')}  ·  "
                             f"{util.plural(copies, 'copia sobrante', 'copias sobrantes')}  ·  {util.size(spare)}")
        self.app.sidebar.set_badge("dupes", copies)
        self.stack.setCurrentIndex(1 if groups else 0)
        if not groups:
            self.empty.set_texts("Sin duplicados", "No he encontrado la misma canción repetida. ¡Biblioteca limpia!")
        self._changed()

    def _checked(self) -> list[str]:
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                ch = top.child(j)
                if ch.checkState(0) == Qt.CheckState.Checked:
                    out.append(ch.data(0, Qt.ItemDataRole.UserRole))
        return out

    def _changed(self, *_):
        if self._filling:
            return
        paths = self._checked()
        total = 0
        for p in paths:
            try:
                total += os.path.getsize(p)
            except OSError:
                pass
        self.sel_label.setText(f"{util.plural(len(paths), 'copia marcada', 'copias marcadas')} · {util.size(total)}")
        self.move_btn.setEnabled(bool(paths))
        self.trash_btn.setEnabled(bool(paths))

    def _quarantine(self) -> None:
        paths = self._checked()
        if paths:
            self.app.move_to_quarantine(paths, "duplicadas")

    def _double(self, item, col) -> None:
        p = item.data(0, Qt.ItemDataRole.UserRole)
        if p:
            self.app.play(p)

    def _menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        p = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if not p:
            return
        m = QMenu(self)
        m.addAction("Escuchar", lambda: self.app.play(p))
        m.addAction("Ver espectro", lambda: self.app.analyze_quality(p))
        m.addAction("Mostrar en el Explorador", lambda: util.reveal(p))
        self.app.info_action(m, [p])
        m.exec(self.tree.viewport().mapToGlobal(pos))
