"""Etiquetas automáticas: buscar cada disco en Discogs/MusicBrainz, revisar los cambios y aplicarlos."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QSplitter,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from ... import normalize as N
from ... import tagger as TG
from .. import dragout, fonts, icons, util
from ..widgets import ActionBar, EmptyState, HeaderBar, SectionLabel, primary, tidy_view

STATUS_COLOR = {"encontrado": "#2F7A1F", "dudoso": "#9A6400", "sin resultados": "#8A8A8A", "error": "#B3261E",
                "aplicado": "#3470C2", "pendiente": "#8A8A8A", "buscando…": "#3470C2"}
COLS = ["title", "artist", "track", "album", "year", "label", "catalog", "genre"]


class TaggingView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.groups: list[TG.Group] = []
        self.current: TG.Group | None = None
        self._task = None
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Etiquetas automáticas"))
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        hb.lay.addSpacing(8)
        hb.lay.addWidget(self.summary)
        hb.lay.addStretch(1)
        load = QPushButton("Cargar incompletas")
        load.setToolTip("Carga las canciones a las que les falta artista, título o álbum")
        load.clicked.connect(self.load_incomplete)
        hb.lay.addWidget(load)
        hb.lay.addWidget(QLabel("Fuente"))
        self.source = QComboBox()
        self.source.addItem("Discogs", "discogs")
        self.source.addItem("MusicBrainz", "musicbrainz")
        i = self.source.findData(app.settings.tag_source)
        self.source.setCurrentIndex(i if i >= 0 else 0)
        hb.lay.addWidget(self.source)
        self.stop_btn = QPushButton("Detener")
        self.stop_btn.hide()
        self.stop_btn.clicked.connect(lambda: self._task and self._task.cancel.set())
        hb.lay.addWidget(self.stop_btn)
        self.find_btn = primary(QPushButton("Buscar"))
        self.find_btn.clicked.connect(self.search)
        hb.lay.addWidget(self.find_btn)
        lay.addWidget(hb)

        self.stack = QStackedWidget()
        self.empty = EmptyState("tag", "Etiquetas perfectas, sin teclear",
                                "Cajón busca cada disco en Discogs (o MusicBrainz) y rellena título, artista, pista, "
                                "año, sello, número de catálogo, estilo y carátula. Antes de escribir nada te enseña "
                                "los cambios, y todo se puede deshacer.\n\nElige canciones con clic derecho → «Buscar "
                                "etiquetas» en cualquier lista, o carga las que tienen etiquetas incompletas.")
        b = self.empty.add_button("Cargar las que tienen etiquetas incompletas", True)
        b.clicked.connect(self.load_incomplete)
        self.stack.addWidget(self.empty)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        dragout.enable(self.tree, lambda i: [t.path for t in self.groups[self.tree.itemFromIndex(i).data(0, Qt.ItemDataRole.UserRole)].tracks])
        self.tree.setHeaderLabels(["Disco / canción", "Estado"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.header().resizeSection(0, 260)
        tidy_view(self.tree)
        self.tree.itemSelectionChanged.connect(self._group_selected)
        split.addWidget(self.tree)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        top = QWidget()
        top.setObjectName("Pinstripe")
        top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        tl = QVBoxLayout(top)
        tl.setContentsMargins(12, 6, 12, 6)
        row = QHBoxLayout()
        self.title = QLabel("")
        self.title.setFont(fonts.ui_font(15, QFont.Weight.DemiBold))
        row.addWidget(self.title, 1)
        self.conf = QLabel("")
        row.addWidget(self.conf)
        tl.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Disco encontrado"))
        self.cand = QComboBox()
        self.cand.setMinimumWidth(420)
        self.cand.currentIndexChanged.connect(self._candidate_changed)
        row2.addWidget(self.cand, 1)
        tl.addLayout(row2)
        self.note = QLabel("")
        self.note.setObjectName("Muted")
        self.note.setWordWrap(True)
        tl.addWidget(self.note)
        rl.addWidget(top)
        self.table = QTableWidget(0, 1 + len(COLS))
        dragout.enable(self.table, lambda i: self.current.tracks[i.row()].path)
        self.table.setHorizontalHeaderLabels(["Archivo"] + [TG.FIELD_LABEL[c if c != "catalog" else "catalog"]
                                                            for c in COLS])
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(20)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        for i, w in enumerate((190, 160, 120, 44, 130, 52, 110, 104)):
            self.table.setColumnWidth(i, w)
        tidy_view(self.table)
        self.table.itemChanged.connect(self._count)
        self.table.doubleClicked.connect(self._play)
        rl.addWidget(self.table, 1)
        ab = ActionBar()
        self.cover = QCheckBox("Añadir carátula (si no tiene)")
        self.cover.setChecked(app.settings.tag_cover)
        ab.lay.addWidget(self.cover)
        self.sel = QLabel("")
        self.sel.setObjectName("Muted")
        ab.lay.addWidget(self.sel, 1)
        all_btn = QPushButton("Aplicar a todos los encontrados")
        all_btn.setToolTip("Aplica los discos con «encontrado» (75 % o más de confianza). Los dudosos, revísalos tú.")
        all_btn.clicked.connect(self.apply_all)
        ab.lay.addWidget(all_btn)
        self.apply_btn = primary(QPushButton("Aplicar a este disco"))
        self.apply_btn.clicked.connect(self.apply_current)
        ab.lay.addWidget(self.apply_btn)
        rl.addWidget(ab)
        split.addWidget(right)
        split.setSizes([330, 900])
        split.setStretchFactor(1, 1)
        self.stack.addWidget(split)
        lay.addWidget(self.stack, 1)

    # ------------------------------------------------------------------ cargar
    def set_tracks(self, tracks) -> None:
        self.groups = TG.make_groups(tracks)
        self.current = None
        self._fill_tree()

    def load_incomplete(self) -> None:
        cat = self.app.catalog
        if cat is None:
            return
        tracks = [t for t in cat.audio if not (N.clean_tag(t.artist) and t.title and t.album)]
        self.set_tracks(tracks)
        if not tracks:
            self.app.lcd_flash("Etiquetas", "Todas tus canciones tienen artista, título y álbum", 4000)

    def _fill_tree(self) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        for k, g in enumerate(self.groups):
            it = QTreeWidgetItem([g.label(), self._status(g)])
            it.setIcon(0, icons.icon("file" if g.single else "folder", 16))
            it.setData(0, Qt.ItemDataRole.UserRole, k)
            it.setForeground(1, QBrush(QColor(STATUS_COLOR.get(g.status, "#555555"))))
            it.setToolTip(0, g.folder if not g.single else g.tracks[0].path)
            if g.error:
                it.setToolTip(1, g.error)
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        self.stack.setCurrentIndex(1 if self.groups else 0)
        found = sum(1 for g in self.groups if g.status == "encontrado")
        dub = sum(1 for g in self.groups if g.status == "dudoso")
        self.summary.setText(f"{util.plural(len(self.groups), 'disco o canción', 'discos o canciones')}"
                             + (f" · {found} encontrados · {dub} dudosos" if found or dub else ""))
        if self.groups and self.tree.currentItem() is None:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    @staticmethod
    def _status(g: TG.Group) -> str:
        if g.status in ("encontrado", "dudoso"):
            return f"{g.status} · {g.confidence} %"
        return g.status

    def _client(self):
        web = TG.Web(self.app.db, self.app.settings.discogs_token)
        return (TG.Discogs(web) if self.source.currentData() == "discogs" else TG.MusicBrainz(web)), web

    # ------------------------------------------------------------------ buscar
    def search(self) -> None:
        if not self.groups:
            self.load_incomplete()
            if not self.groups:
                return
        src = self.source.currentData()
        if src == "discogs" and not self.app.settings.discogs_token.strip():
            ans = self.app.sheet("Discogs necesita tu token personal",
                                 "Es gratis y tarda un minuto: en discogs.com entra en Ajustes → Desarrolladores → "
                                 "«Generar nuevo token», cópialo y pégalo en Cajón (Ajustes → General).\n\n"
                                 "Mientras tanto puedes usar MusicBrainz, que no pide cuenta.",
                                 ["Cancelar", "Usar MusicBrainz", "Abrir Ajustes"], "Abrir Ajustes", "Cancelar",
                                 icon="tag")
            if ans == "Abrir Ajustes":
                self.app.open_prefs("general")
                return
            if ans != "Usar MusicBrainz":
                return
            self.source.setCurrentIndex(self.source.findData("musicbrainz"))
        self.app.settings.tag_source = self.source.currentData()
        self.app.settings.save()
        todo = [g for g in self.groups if g.status in ("pendiente", "error", "sin resultados")]
        if not todo:
            todo = list(self.groups)
        client, _web = self._client()
        self.find_btn.setEnabled(False)
        self.stop_btn.show()

        def job(progress, cancel):
            for n, g in enumerate(todo, 1):
                if cancel.is_set():
                    break
                progress(f"Buscando {g.label()}", n - 1, len(todo))
                TG.lookup(g, client)
            return len(todo)

        def prog(phase, done, total):
            self.app.lcd.set_progress(done, total)
            self.app.lcd.set_message("Etiquetas", f"{phase} · {done}/{total}")
            self._fill_tree_keep()

        def done(_n):
            self.app.lcd.clear_progress()
            self.find_btn.setEnabled(True)
            self.stop_btn.hide()
            self._task = None
            self._fill_tree_keep()
            found = sum(1 for g in self.groups if g.status == "encontrado")
            self.app.lcd_flash("Etiquetas", f"{found} de {len(self.groups)} encontrados", 6000)
            errs = [g.error for g in self.groups if g.error]
            if errs and all("token" in e for e in errs):
                self.app.sheet("Discogs no acepta el token", errs[0], ["Vale"], "Vale", icon="tag")

        def fail(err):
            self.app.lcd.clear_progress()
            self.find_btn.setEnabled(True)
            self.stop_btn.hide()
            self.app.sheet("No se pudo buscar", err[-600:], ["Vale"], "Vale")
        self._task = self.app.runner.run(job, done, fail, prog)

    def _fill_tree_keep(self) -> None:
        cur = self.tree.currentItem()
        k = cur.data(0, Qt.ItemDataRole.UserRole) if cur else 0
        self._fill_tree()
        item = self.tree.topLevelItem(k) if k is not None and k < self.tree.topLevelItemCount() else None
        if item:
            self.tree.setCurrentItem(item)

    # ------------------------------------------------------------------ revisar
    def _group_selected(self) -> None:
        it = self.tree.currentItem()
        k = it.data(0, Qt.ItemDataRole.UserRole) if it else None
        self.current = self.groups[k] if k is not None and k < len(self.groups) else None
        self._show_group()

    def _show_group(self) -> None:
        g = self.current
        self._filling = True
        self.cand.clear()
        self.table.setRowCount(0)
        if g is None:
            self.title.setText("")
            self._filling = False
            return
        self.title.setText(g.label())
        for c in g.candidates:
            self.cand.addItem(("Discogs · " if c.source == "discogs" else "MusicBrainz · ") + c.describe())
        self.cand.setCurrentIndex(g.chosen if g.candidates else -1)
        self.cand.setEnabled(bool(g.candidates))
        col = STATUS_COLOR.get(g.status, "#555555")
        self.conf.setText(self._status(g))
        self.conf.setStyleSheet(f"color: {col}; font-weight: 600;")
        if g.status == "pendiente":
            self.note.setText("Pulsa «Buscar» para encontrar este disco.")
        elif g.status == "sin resultados":
            self.note.setText(f"No encontré «{g.artist} – {g.album}». Prueba con la otra fuente, o corrige el nombre "
                              "de la carpeta y vuelve a buscar.")
        elif g.status == "error":
            self.note.setText(g.error)
        elif g.candidate is not None:
            c = g.candidate
            n_map = len(g.mapping)
            self.note.setText(f"{n_map} de {len(g.tracks)} archivos emparejados con las {len(c.tracks)} pistas del disco"
                              + (" · con carátula" if c.cover_url else "")
                              + ". Si no es este disco, elige otro en la lista.")
        bold = fonts.ui_font(12, QFont.Weight.DemiBold)
        self.table.setRowCount(len(g.tracks))
        for r, t in enumerate(g.tracks):
            ch = {k: (o, v) for k, o, v in TG.changes(g, t)}
            prop = TG.proposal(g, t)
            name = QTableWidgetItem(icons.icon("note", 16), t.name)
            name.setFlags(name.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            name.setCheckState(Qt.CheckState.Checked if ch else Qt.CheckState.Unchecked)
            name.setData(Qt.ItemDataRole.UserRole, t.id)
            name.setToolTip(t.path)
            self.table.setItem(r, 0, name)
            cur = TG.current(t)
            for c_i, f in enumerate(COLS, 1):
                if f in ch:
                    old, new = ch[f]
                    it = QTableWidgetItem(new)
                    it.setFont(bold)
                    it.setForeground(QBrush(QColor("#2B5FB3")))
                    it.setToolTip(f"Antes: {old or '—'}")
                else:
                    it = QTableWidgetItem(prop.get(f) or cur.get(f) or "")
                    it.setForeground(QBrush(QColor("#7A7A7A")))
                self.table.setItem(r, c_i, it)
        self._filling = False
        self._count()

    def _candidate_changed(self, idx: int) -> None:
        g = self.current
        if self._filling or g is None or idx < 0 or idx == g.chosen:
            return
        client, _web = self._client()

        def job(progress, cancel):
            return TG.choose(g, idx, client)

        self.app.runner.run(job, lambda _g: (self._fill_tree_keep(), self._show_group()),
                            lambda e: self.app.sheet("No se pudo cargar ese disco", e[-500:], ["Vale"], "Vale"))

    def _checked_ids(self) -> set[int]:
        out = set()
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.checkState() == Qt.CheckState.Checked:
                out.add(it.data(Qt.ItemDataRole.UserRole))
        return out

    def _count(self, *_):
        if self._filling:
            return
        n = len(self._checked_ids())
        self.sel.setText(f"{util.plural(n, 'archivo', 'archivos')} con cambios marcados")
        self.apply_btn.setEnabled(n > 0)

    def _play(self, idx) -> None:
        g = self.current
        if g and 0 <= idx.row() < len(g.tracks):
            self.app.play(g.tracks[idx.row()].path)

    # ------------------------------------------------------------------ aplicar
    def apply_current(self) -> None:
        g = self.current
        if g is None:
            return
        self.app.apply_tags([g], self._checked_ids(), self.cover.isChecked(), self._after_apply)

    def apply_all(self) -> None:
        ready = [g for g in self.groups if g.status == "encontrado"]
        if not ready:
            self.app.sheet("No hay discos «encontrados»", "Busca primero, o revisa los dudosos uno a uno.", ["Vale"],
                           "Vale", icon="tag")
            return
        files = sum(len([t for t in g.tracks if TG.changes(g, t)]) for g in ready)
        if self.app.sheet(f"¿Aplicar {util.plural(len(ready), 'disco', 'discos')}?",
                          f"Se reescriben las etiquetas de {util.plural(files, 'archivo', 'archivos')}. Los dudosos "
                          "no se tocan. Se puede deshacer con Ctrl+Z.", ["Cancelar", "Aplicar"], "Aplicar", "Cancelar",
                          icon="tag") != "Aplicar":
            return
        self.app.apply_tags(ready, None, self.cover.isChecked(), self._after_apply)

    def _after_apply(self) -> None:
        self.app.settings.tag_cover = self.cover.isChecked()
        self.app.settings.save()
        # refrescar las pistas con sus etiquetas nuevas
        cat = self.app.catalog
        if cat is not None:
            for g in self.groups:
                g.tracks = [cat.by_path.get(os.path.normcase(t.path), t) for t in g.tracks]
        self._fill_tree_keep()
        self._show_group()
