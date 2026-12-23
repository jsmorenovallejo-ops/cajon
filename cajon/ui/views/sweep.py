"""Barrido por artista: escribir, Enter, revisar, mover."""
from __future__ import annotations

import os

from PySide6.QtCore import QStringListModel, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QShortcut, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QCompleter, QFileDialog,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton,
                               QRadioButton, QSlider, QSplitter, QStackedWidget, QTreeView, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from ... import normalize as N
from ...matcher import Query
from ...mover import Unit, build_units, execute, plan_units
from ...paths import is_within
from .. import dragout, fonts, icons, util
from ..widgets import (ActionBar, EmptyState, HeaderBar, RowDelegate, SCORE_ROLE, ScoreDelegate, SectionLabel,
                       primary, tidy_view)

UNIT_ROLE = Qt.ItemDataRole.UserRole + 20
PATH_ROLE = Qt.ItemDataRole.UserRole + 21
BUCKETS = (("seguro", "Seguro"), ("probable", "Probable"), ("dudoso", "Dudoso"))


class SweepView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.result = None
        self.units: list[Unit] = []
        self.unit_items: dict[int, QStandardItem] = {}
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # --- cabecera
        hb = HeaderBar()
        hb.lay.addWidget(QLabel("Artista"))
        self.artist = QLineEdit()
        self.artist.setPlaceholderText("Escribe un artista y pulsa Enter")
        self.artist.setMinimumWidth(220)
        self.artist.setMaximumWidth(340)
        self.artist.returnPressed.connect(lambda: self.run())
        self.completer_model = QStringListModel(self)
        comp = QCompleter(self.completer_model, self)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        comp.setMaxVisibleItems(12)
        comp.activated.connect(self._completed)
        self.artist.setCompleter(comp)
        hb.lay.addWidget(self.artist)
        self.go_btn = primary(QPushButton("Barrer"))
        self.go_btn.clicked.connect(lambda: self.run())
        hb.lay.addWidget(self.go_btn)
        hb.lay.addSpacing(6)
        hb.lay.addWidget(QLabel("en"))
        self.scope = QComboBox()
        self.scope.setMinimumWidth(170)
        self.scope.setMaximumWidth(280)
        self.scope.setToolTip("Dónde buscar: en toda tu música o solo dentro de una carpeta")
        self.scope.activated.connect(self._scope_chosen)
        hb.lay.addWidget(self.scope)
        self.scope_folder: str | None = None
        hb.lay.addStretch(1)
        hb.lay.addWidget(QLabel("Tolerancia"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(70, 100)
        self.slider.setFixedWidth(110)
        self.slider.setValue(100 - (app.settings.fuzzy_threshold - 70))
        self.slider.setToolTip("Más a la derecha = acepta más erratas (Burrial, Aphex Twinn...).")
        self.slider_lbl = QLabel()
        self.slider_lbl.setFixedWidth(30)
        self.slider.valueChanged.connect(self._slider_changed)
        self._slider_changed(self.slider.value())
        hb.lay.addWidget(self.slider)
        hb.lay.addWidget(self.slider_lbl)
        self.collabs = QCheckBox("Colaboraciones")
        self.collabs.setChecked(app.settings.include_collabs)
        self.collabs.setToolTip("Incluir temas donde el artista sale como invitado, en un «&» o como remixer.")
        hb.lay.addWidget(self.collabs)
        self.composer = QCheckBox("Compositor")
        self.composer.setChecked(app.settings.include_composer)
        hb.lay.addWidget(self.composer)
        lay.addWidget(hb)

        # --- cuerpo
        self.stack = QStackedWidget()
        self.empty = EmptyState("sweep", "Barrido por artista",
                                "Escribe el nombre de un artista y pulsa Enter. Cajón lo busca en etiquetas, "
                                "nombres de carpeta y nombres de archivo, y te enseña todas las formas en que "
                                "aparece en tu ordenador.")
        self.empty_all = self.empty.add_button("Indexar todo el ordenador", True)
        self.empty_all.clicked.connect(self.app.index_whole_pc)
        self.empty_add = self.empty.add_button("Elegir una carpeta…")
        self.empty_add.clicked.connect(self.app.add_root)
        self.empty_slsk = self.empty.add_button("Configurar Soulseek…")
        self.empty_slsk.clicked.connect(lambda: self.app.open_prefs("soulseek"))
        self.stack.addWidget(self.empty)

        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)

        vbox = QWidget()
        vl = QVBoxLayout(vbox)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)
        vh = QWidget()
        vh.setObjectName("Pinstripe")
        vh.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        vhl = QHBoxLayout(vh)
        vhl.setContentsMargins(10, 5, 10, 4)
        vhl.addWidget(SectionLabel("Variantes encontradas"))
        vhl.addStretch(1)
        self.var_hint = QLabel("Desmarca las que no sean del artista")
        self.var_hint.setObjectName("Muted")
        vhl.addWidget(self.var_hint)
        vl.addWidget(vh)
        self.variants = QTreeWidget()
        self.variants.setColumnCount(3)
        self.variants.setHeaderLabels(["Variante", "Archivos", "Tipo"])
        self.variants.setRootIsDecorated(False)
        self.variants.setAlternatingRowColors(True)
        self.variants.setUniformRowHeights(True)
        self.variants.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.variants.header().resizeSection(1, 80)
        self.variants.header().resizeSection(2, 140)
        self.variants.header().setStretchLastSection(False)
        self.variants.itemChanged.connect(self._variant_toggled)
        tidy_view(self.variants)
        vl.addWidget(self.variants)
        split.addWidget(vbox)

        rbox = QWidget()
        rl = QVBoxLayout(rbox)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rh = QWidget()
        rh.setObjectName("Pinstripe")
        rh.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        rhl = QHBoxLayout(rh)
        rhl.setContentsMargins(10, 4, 10, 4)
        rhl.addWidget(SectionLabel("Resultados"))
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        rhl.addSpacing(8)
        rhl.addWidget(self.summary)
        rhl.addStretch(1)
        b_all = QPushButton("Marcar todo")
        b_all.clicked.connect(lambda: self._check_all(True))
        b_none = QPushButton("Desmarcar")
        b_none.clicked.connect(lambda: self._check_all(False))
        rhl.addWidget(b_all)
        rhl.addWidget(b_none)
        rl.addWidget(rh)
        self.model = QStandardItemModel(0, 6, self)
        self.model.setHorizontalHeaderLabels(["Nombre", "Pistas", "Conf.", "Artista (etiqueta)", "Motivo", "Ubicación"])
        self.model.itemChanged.connect(self._item_changed)
        self.tree = QTreeView()
        self.tree.setModel(self.model)
        dragout.enable(self.tree, self._drag_paths)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setItemDelegate(RowDelegate(self.tree))
        self.tree.setItemDelegateForColumn(2, ScoreDelegate(self.tree))
        tidy_view(self.tree)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.doubleClicked.connect(self._double)
        self.tree.setIndentation(16)
        h = self.tree.header()
        h.setStretchLastSection(True)
        for col, w in ((0, 330), (1, 50), (2, 74), (3, 170), (4, 250)):
            h.resizeSection(col, w)
        rl.addWidget(self.tree)
        self.noresult = QLabel("")
        self.noresult.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.noresult.setStyleSheet("color:#6E6E6E; font-size:13px; background:#FFFFFF;")
        self.noresult.setWordWrap(True)
        self.noresult.hide()
        rl.addWidget(self.noresult, 1)
        split.addWidget(rbox)
        split.setSizes([150, 500])
        split.setStretchFactor(1, 1)
        cl.addWidget(split, 1)
        self.stack.addWidget(content)
        lay.addWidget(self.stack, 1)

        # --- barra inferior
        ab = ActionBar()
        ab.lay.addWidget(QLabel("Destino"))
        self.dest = QLineEdit()
        self.dest.setPlaceholderText("Carpeta donde dejar la música de este artista")
        self.dest.setMinimumWidth(160)
        self.dest.textChanged.connect(self._dest_changed)
        ab.lay.addWidget(self.dest, 1)
        pick = QPushButton("Elegir…")
        pick.clicked.connect(self.choose_dest)
        ab.lay.addWidget(pick)
        ab.lay.addSpacing(6)
        self.structure = QComboBox()
        self.structure.addItems(["Conservar carpetas", "Plantilla"])
        self.structure.setCurrentIndex(1 if app.settings.structure == "template" else 0)
        self.structure.setToolTip("Plantilla actual: " + app.settings.template + "\n(se cambia en Ajustes)")
        ab.lay.addWidget(self.structure)
        self.r_move = QRadioButton("Mover")
        self.r_copy = QRadioButton("Copiar")
        grp = QButtonGroup(self)
        grp.addButton(self.r_move)
        grp.addButton(self.r_copy)
        (self.r_copy if app.settings.mode == "copy" else self.r_move).setChecked(True)
        self.r_move.toggled.connect(self._update_button)
        ab.lay.addWidget(self.r_move)
        ab.lay.addWidget(self.r_copy)
        self.simulate = QCheckBox("Solo simular")
        self.simulate.setChecked(app.settings.simulate)
        self.simulate.setToolTip("Enseña lo que haría sin mover nada.")
        self.simulate.toggled.connect(self._update_button)
        ab.lay.addWidget(self.simulate)
        ab.lay.addSpacing(6)
        self.move_btn = primary(QPushButton("Mover"))
        self.move_btn.setMinimumWidth(170)
        self.move_btn.clicked.connect(self.do_move)
        ab.lay.addWidget(self.move_btn)
        lay.addWidget(ab)

        self._btn_timer = QTimer(self)
        self._btn_timer.setSingleShot(True)
        self._btn_timer.timeout.connect(self._update_button)
        QShortcut(QKeySequence(Qt.Key.Key_Space), self.tree, activated=self._play_current,
                  context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key.Key_Delete), self.tree, activated=self._remove_selected,
                  context=Qt.ShortcutContext.WidgetShortcut)
        self.refresh_state()
        self._update_button()

    # ------------------------------------------------------------------ estado
    def refresh_state(self) -> None:
        has_lib = bool(self.app.settings.scan_roots())
        if not has_lib:
            self.empty.set_texts("Primero, tu música",
                                 "Indexa todo el ordenador (todos los discos) o elige solo las carpetas donde "
                                 "tienes música. Cajón las lee una vez y luego solo lo que cambia. Indexar no "
                                 "mueve nada.")
            self.empty_add.show()
            self.empty_all.show()
            self.empty_slsk.show()
            self.stack.setCurrentIndex(0)
        elif self.result is None:
            self.empty.set_texts("Barrido por artista",
                                 "Escribe el nombre de un artista y pulsa Enter. Cajón lo busca en etiquetas, "
                                 "nombres de carpeta y nombres de archivo, y te enseña todas las formas en que "
                                 "aparece en tu ordenador.")
            self.empty_add.hide()
            self.empty_all.hide()
            self.empty_slsk.hide()
            self.stack.setCurrentIndex(0)
        else:
            self.stack.setCurrentIndex(1)
        cat = self.app.catalog
        if cat is not None:
            names = cat.artist_names()
            self.completer_model.setStringList([a for a, _ in names.most_common(5000)])
        self._fill_scope()

    # --- dónde buscar ------------------------------------------------------------
    def _fill_scope(self) -> None:
        self.scope.blockSignals(True)
        self.scope.clear()
        self.scope.addItem("Toda la música", None)
        for w in self.app.settings.work_dirs:
            self.scope.addItem(icons.icon("folder", 16), os.path.basename(w.rstrip("\\/")) or w, w)
            self.scope.setItemData(self.scope.count() - 1, w, Qt.ItemDataRole.ToolTipRole)
        self.scope.addItem("Elegir carpeta…", "__pick__")
        i = self.scope.findData(self.scope_folder) if self.scope_folder else 0
        self.scope.setCurrentIndex(max(0, i))
        self.scope.blockSignals(False)

    def set_scope(self, folder: str | None) -> None:
        self.scope_folder = folder
        self._fill_scope()

    def _scope_chosen(self, idx: int) -> None:
        data = self.scope.itemData(idx)
        if data == "__pick__":
            d = QFileDialog.getExistingDirectory(self, "Buscar solo en esta carpeta", self.scope_folder or "")
            if not d:
                self._fill_scope()
                return
            d = os.path.normpath(d)
            self.app.add_work_dir(d, then=lambda: (self.set_scope(d), self.run() if self.artist.text() else None))
            return
        self.scope_folder = data
        if self.artist.text().strip():
            self.run()

    def _completed(self, text: str) -> None:
        self.artist.setText(text)
        QTimer.singleShot(0, self.run)

    def _slider_changed(self, v: int) -> None:
        self.slider_lbl.setText(f"{v} %")

    def threshold(self) -> int:
        return 100 - (self.slider.value() - 70)

    def focus_artist(self) -> None:
        self.artist.setFocus()
        self.artist.selectAll()

    # ------------------------------------------------------------------ barrido
    def run(self, artist: str | None = None) -> None:
        a = N.clean_spaces(artist if artist is not None else self.artist.text())
        if not a:
            self.focus_artist()
            return
        self.artist.setText(a)
        cat = self.app.catalog
        if cat is None:
            self.app.lcd_flash("Cargando biblioteca", "El barrido empezará en cuanto termine")
            self.app.pending_sweep = a
            return
        q = Query(a, self.app.db.aliases_for(a), self.threshold(), self.composer.isChecked(),
                  self.collabs.isChecked())
        protected = self.app.protected()
        folder = self.scope_folder
        if folder:
            protected = protected | {os.path.normcase(os.path.normpath(folder))}
        self.app.lcd.set_message(a, f"Buscando en {os.path.basename(folder)}…" if folder else "Buscando…")

        def job(progress, cancel):
            restrict = {t.id for t in cat.audio if is_within(t.path, folder)} if folder else None
            res = cat.sweep(q, restrict=restrict)
            return res, build_units(cat, res, protected)

        self.app.runner.run(job, on_done=lambda r: self._show(a, *r))

    def _show(self, artist: str, res, units: list[Unit]) -> None:
        self.result = res
        self.units = units
        self.stack.setCurrentIndex(1)
        rule = self.app.db.rule_for(artist)
        if rule:
            self.dest.setText(rule["dest"])
            (self.r_copy if rule["mode"] == "copy" else self.r_move).setChecked(True)
        elif self.app.settings.dest_parent:
            self.dest.setText(os.path.join(self.app.settings.dest_parent, N.safe_filename(artist)))
        self._fill_variants(res)
        self._fill_results()
        from .. import motion
        motion.fade_in(self.tree, 220)
        motion.fade_in(self.variants, 220)
        files = len(res.matches)
        if files:
            c = res.counts()
            self.summary.setText(
                f"{util.plural(files, 'archivo', 'archivos')} en {util.plural(len(units), 'elemento', 'elementos')}"
                f"  ·  Seguro {c.get('seguro', 0)}  ·  Probable {c.get('probable', 0)}  ·  Dudoso {c.get('dudoso', 0)}")
            self.app.lcd.set_message(artist, f"{util.plural(files, 'archivo', 'archivos')} · "
                                             f"{util.plural(len(res.variants), 'variante', 'variantes')} · "
                                             f"{res.elapsed * 1000:.0f} ms")
            self.noresult.hide()
            self.tree.show()
        else:
            self.summary.setText("")
            sug = self.app.catalog.suggest(artist) if self.app.catalog else []
            extra = ""
            if sug:
                extra = "\n\n¿Quizás buscabas " + ", ".join(f"«{s}» ({n})" for s, n in sug) + "?"
            self.noresult.setText(f"No hay nada de «{artist}» en tu biblioteca." + extra)
            self.noresult.show()
            self.tree.hide()
            self.app.lcd.set_message(artist, "Sin resultados")
        self._update_button()

    def _fill_variants(self, res) -> None:
        self._filling = True
        self.variants.clear()
        for v in res.variants:
            it = QTreeWidgetItem([v.text, util.n(v.count), v.label])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Checked if v.default_on else Qt.CheckState.Unchecked)
            it.setData(0, Qt.ItemDataRole.UserRole, v.key)
            it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if v.label == "¿otro artista?":
                it.setForeground(2, QBrush(QColor("#B0461E")))
            self.variants.addTopLevelItem(it)
        self._filling = False

    def _variant_state(self) -> dict:
        out = {}
        for i in range(self.variants.topLevelItemCount()):
            it = self.variants.topLevelItem(i)
            out[it.data(0, Qt.ItemDataRole.UserRole)] = it.checkState(0) == Qt.CheckState.Checked
        return out

    def _fill_results(self) -> None:
        self._filling = True
        self.model.removeRows(0, self.model.rowCount())
        self.unit_items.clear()
        vstate = self._variant_state()
        dest = self.dest.text().strip()
        groups = {}
        bold = fonts.ui_font(11, QFont.Weight.Bold)
        for key, label in BUCKETS:
            us = [u for u in self.units if u.bucket == key]
            if not us:
                continue
            g = QStandardItem(f"{label.upper()}  ·  {util.plural(sum(len(u.matches) for u in us), 'archivo', 'archivos')}")
            g.setFont(bold)
            g.setCheckable(True)
            g.setAutoTristate(True)
            g.setEditable(False)
            row = [g] + [QStandardItem("") for _ in range(5)]
            for it in row:
                it.setBackground(QBrush(QColor("#E3E7ED")))
                it.setEditable(False)
            self.model.appendRow(row)
            groups[key] = g
            for u in us:
                in_dest = bool(dest) and is_within(u.path, dest)
                name = QStandardItem(icons.icon("folder" if u.kind != "file" else "file", 16), u.name)
                name.setCheckable(True)
                name.setEditable(False)
                on = (u.bucket in ("seguro", "probable") and vstate.get(u.variant_key, True)) and not in_dest
                name.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                name.setData(u.id, UNIT_ROLE)
                name.setData(u.path if u.kind == "file" else u.best.track.path, PATH_ROLE)
                name.setToolTip(u.path)
                tracks = QStandardItem(str(u.total_audio) if u.kind != "file" else "")
                tracks.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                score = QStandardItem("")
                score.setData(u.score, SCORE_ROLE)
                art = QStandardItem(u.best.track.artist or "—")
                reason = "ya está en la carpeta destino" if in_dest else u.reasons[0]
                why = QStandardItem(reason)
                why.setToolTip("\n".join(u.reasons))
                loc = QStandardItem(os.path.dirname(u.path.rstrip("\\/")))
                loc.setToolTip(u.path)
                cells = [name, tracks, score, art, why, loc]
                for c in cells:
                    c.setEditable(False)
                    if in_dest:
                        c.setForeground(QBrush(QColor("#9A9A9A")))
                if u.kind != "file":
                    for m in sorted(u.matches, key=lambda m: m.track.path.lower()):
                        ch_name = QStandardItem(icons.icon("note", 16), os.path.relpath(m.track.path, u.path))
                        ch_name.setData(m.track.path, PATH_ROLE)
                        ch_score = QStandardItem("")
                        ch_score.setData(m.score, SCORE_ROLE)
                        ch = [ch_name, QStandardItem(""), ch_score, QStandardItem(m.track.artist or "—"),
                              QStandardItem(m.reasons[0]), QStandardItem("")]
                        for c in ch:
                            c.setEditable(False)
                            c.setForeground(QBrush(QColor("#555555")))
                        ch[4].setToolTip("\n".join(m.reasons))
                        name.appendRow(ch)
                g.appendRow(cells)
                self.unit_items[u.id] = name
        for key, g in groups.items():
            self.tree.setExpanded(g.index(), True)
        self._filling = False
        self._sync_groups()

    def _sync_groups(self) -> None:
        self._filling = True
        for r in range(self.model.rowCount()):
            g = self.model.item(r, 0)
            states = {g.child(i, 0).checkState() for i in range(g.rowCount())}
            if states == {Qt.CheckState.Checked}:
                g.setCheckState(Qt.CheckState.Checked)
            elif states == {Qt.CheckState.Unchecked}:
                g.setCheckState(Qt.CheckState.Unchecked)
            else:
                g.setCheckState(Qt.CheckState.PartiallyChecked)
        self._filling = False

    def _variant_toggled(self, it: QTreeWidgetItem, col: int) -> None:
        if self._filling:
            return
        key = it.data(0, Qt.ItemDataRole.UserRole)
        on = it.checkState(0) == Qt.CheckState.Checked
        self._filling = True
        for u in self.units:
            if u.variant_key == key and u.id in self.unit_items:
                self.unit_items[u.id].setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self._filling = False
        self._sync_groups()
        self._btn_timer.start(0)

    def _item_changed(self, item: QStandardItem) -> None:
        if self._filling:
            return
        if item.parent() is not None and item.data(UNIT_ROLE) is not None:
            self._sync_groups()
        self._btn_timer.start(0)

    def _check_all(self, on: bool) -> None:
        self._filling = True
        for it in self.unit_items.values():
            it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self._filling = False
        self._sync_groups()
        self._update_button()

    def checked_units(self) -> list[Unit]:
        by_id = {u.id: u for u in self.units}
        return [by_id[uid] for uid, it in self.unit_items.items() if it.checkState() == Qt.CheckState.Checked]

    def _dest_changed(self, _t: str) -> None:
        self._btn_timer.start(150)

    def _update_button(self) -> None:
        units = self.checked_units() if self.units else []
        count = sum(u.total_audio for u in units)
        verb = "Simular" if self.simulate.isChecked() else ("Copiar" if self.r_copy.isChecked() else "Mover")
        self.move_btn.setText(f"{verb} {util.plural(count, 'canción', 'canciones')}" if count else verb)
        self.move_btn.setEnabled(bool(count))

    # ------------------------------------------------------------------ acciones
    def choose_dest(self) -> str:
        start = self.dest.text().strip() or self.app.settings.dest_parent or self.app.settings.last_dest or ""
        d = QFileDialog.getExistingDirectory(self, "Carpeta destino", start)
        if d:
            self.dest.setText(os.path.normpath(d))
            self._fill_results() if self.units else None
            self._update_button()
        return d

    def _drag_paths(self, idx) -> list[str]:
        """Arrastrar fuera: un disco arrastra su carpeta entera; un archivo suelto, el archivo;
        la cabecera de un grupo, todo lo del grupo."""
        it = self.model.itemFromIndex(idx.siblingAtColumn(0))
        if it is None:
            return []
        by_id = {u.id: u for u in self.units}
        uid = it.data(UNIT_ROLE)
        if uid is not None and uid in by_id:
            return [by_id[uid].path]
        p = it.data(PATH_ROLE)
        if p:
            return [p]
        out = []
        for k in range(it.rowCount()):
            ch = it.child(k, 0)
            if ch is not None and ch.data(UNIT_ROLE) in by_id:
                out.append(by_id[ch.data(UNIT_ROLE)].path)
        return out

    def _current_path(self) -> str:
        idx = self.tree.currentIndex()
        if not idx.isValid():
            return ""
        idx = idx.siblingAtColumn(0)
        return self.model.itemFromIndex(idx).data(PATH_ROLE) or ""

    def _play_current(self) -> None:
        p = self._current_path()
        if p:
            self.app.play(p)

    def _double(self, idx) -> None:
        item = self.model.itemFromIndex(idx.siblingAtColumn(0))
        if item is None:
            return
        p = item.data(PATH_ROLE)
        if p and (item.rowCount() == 0):
            self.app.play(p)

    def _remove_selected(self) -> None:
        for idx in self.tree.selectionModel().selectedRows(0):
            it = self.model.itemFromIndex(idx)
            if it is not None and it.data(UNIT_ROLE) is not None:
                it.setCheckState(Qt.CheckState.Unchecked)

    def _menu(self, pos) -> None:
        idx = self.tree.indexAt(pos)
        if not idx.isValid():
            return
        item = self.model.itemFromIndex(idx.siblingAtColumn(0))
        path = item.data(PATH_ROLE)
        unit_id = item.data(UNIT_ROLE)
        m = QMenu(self)
        if path:
            m.addAction("Escuchar", lambda: self.app.play(path))
            m.addAction("Analizar calidad (espectro)", lambda: self.app.analyze_quality(path))
        if unit_id is not None:
            u0 = next((u for u in self.units if u.id == unit_id), None)
            if u0:
                self.app.crate_menu(m, [x.track.path for x in u0.matches])
        elif path:
            self.app.crate_menu(m, [path])
        if unit_id is not None:
            u = next((u for u in self.units if u.id == unit_id), None)
            if u:
                m.addAction("Mostrar en el Explorador", lambda: util.reveal(u.path))
        elif path:
            m.addAction("Mostrar en el Explorador", lambda: util.reveal(path))
        targets = []
        if unit_id is not None:
            u1 = next((u for u in self.units if u.id == unit_id), None)
            if u1 is not None:
                targets = [x.track.path for x in u1.matches]
        elif path:
            targets = [path]
        if targets:
            m.addAction(f"Eliminar {util.plural(len(targets), 'canción', 'canciones')}… (a la papelera)",
                        lambda: self.app.delete_files(targets))
        m.addSeparator()
        m.addAction("Marcar todo", lambda: self._check_all(True))
        m.addAction("Desmarcar todo", lambda: self._check_all(False))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def do_move(self) -> None:
        units = self.checked_units()
        if not units or self.result is None:
            return
        artist = self.result.query.display
        dest = self.dest.text().strip()
        if not dest:
            dest = self.choose_dest()
            if not dest:
                return
        dest = os.path.normpath(dest)
        if not os.path.isabs(dest):
            self.app.sheet("La carpeta destino no es válida", "Escribe una ruta completa, por ejemplo D:\\Música\\"
                           + artist, ["Vale"], "Vale")
            return
        s = self.app.settings
        mode = "copy" if self.r_copy.isChecked() else "move"
        structure = "template" if self.structure.currentIndex() == 1 else "keep"
        simulate = self.simulate.isChecked()
        s.mode, s.structure, s.simulate = mode, structure, simulate
        s.include_collabs = self.collabs.isChecked()
        s.include_composer = self.composer.isChecked()
        s.fuzzy_threshold = self.threshold()
        s.save()
        cat = self.app.catalog
        self.app.lcd.set_message(artist, "Preparando…")

        def job(progress, cancel):
            return plan_units(cat, units, dest, mode, structure, s.template, artist, s.stable_seconds, s.shared_dirs)

        self.app.runner.run(job, on_done=lambda plan: self._after_plan(plan, artist, simulate),
                            on_error=lambda e: self.app.sheet("No se pudo preparar el movimiento", e[-600:],
                                                              ["Vale"], "Vale"))

    def _summary_text(self, plan) -> str:
        verb = "copiarían" if plan.mode == "copy" else "moverían"
        lines = [f"Se {verb} {util.plural(plan.audio_count, 'canción', 'canciones')} "
                 f"({util.plural(plan.file_count, 'archivo', 'archivos')}, {util.size(plan.total_bytes)}) a:",
                 plan.dest]
        dirs = sum(1 for o in plan.ops if o.kind == "dir")
        if dirs:
            lines.append(f"{util.plural(dirs, 'carpeta se mueve entera', 'carpetas se mueven enteras')} "
                         "(con carátulas, .cue, .log...).")
        same = sum(1 for o in plan.ops if o.conflict == "same")
        differ = sum(1 for o in plan.ops if o.conflict == "differ")
        if same:
            lines.append(f"{util.plural(same, 'archivo ya está', 'archivos ya están')} en el destino (idénticos): "
                         "se dejan donde están.")
        if differ:
            lines.append(f"{util.plural(differ, 'archivo choca', 'archivos chocan')} con otro distinto del mismo nombre.")
        if plan.skipped:
            reasons = {}
            for _p, r in plan.skipped:
                key = r.split(" (")[0]
                reasons[key] = reasons.get(key, 0) + 1
            lines.append("Se saltan: " + ", ".join(f"{k} ({v})" for k, v in reasons.items()) + ".")
        if plan.shared_exit:
            lines.append(f"Atención: {util.plural(plan.shared_exit, 'archivo sale', 'archivos salen')} de tus carpetas "
                         "compartidas de Soulseek. Lo que compartes cambiará.")
        return "\n".join(lines)

    def _details_widget(self, plan) -> QPlainTextEdit:
        box = QPlainTextEdit()
        box.setReadOnly(True)
        box.setFixedHeight(120)
        box.setStyleSheet("font-size: 11px;")
        rows = []
        base = os.path.basename(plan.dest.rstrip("\\/")) or plan.dest

        def short(p: str) -> str:
            parts = p.replace("/", "\\").split("\\")
            return ("…\\" if len(parts) > 3 else "") + "\\".join(parts[-3:])
        for o in plan.ops[:400]:
            flag = {"same": "  [duplicado]", "differ": "  [choque]"}.get(o.conflict, "")
            what = "▸ carpeta  " if o.kind == "dir" else ""
            rel = os.path.relpath(o.dst, plan.dest)
            rows.append(f"{what}{short(o.src)}\n      → {base}\\{rel}{flag}")
        if len(plan.ops) > 400:
            rows.append(f"… y {len(plan.ops) - 400} más")
        box.setPlainText("\n".join(rows))
        return box

    def _after_plan(self, plan, artist: str, simulate: bool) -> None:
        self.app.lcd.set_message(artist, "")
        if not plan.ops:
            txt = "\n".join(f"• {os.path.basename(p)}: {r}" for p, r in plan.skipped[:12]) or "Nada seleccionado."
            self.app.sheet("No hay nada que mover", txt, ["Vale"], "Vale")
            return
        summary = self._summary_text(plan)
        verb = "Copiar" if plan.mode == "copy" else "Mover"
        if simulate:
            ans = self.app.sheet("Simulación: no se ha tocado nada", summary,
                                 ["Cerrar", f"{verb} ahora"], f"{verb} ahora", "Cerrar",
                                 extra=self._details_widget(plan))
            if ans != f"{verb} ahora":
                return
        else:
            ans = self.app.sheet(f"¿{verb} {util.plural(plan.audio_count, 'canción', 'canciones')} a "
                                 f"«{os.path.basename(plan.dest) or plan.dest}»?", summary,
                                 ["Cancelar", verb], verb, "Cancelar", extra=self._details_widget(plan))
            if ans != verb:
                return
        policy = self.app.settings.conflict
        if any(o.conflict == "differ" for o in plan.ops) and policy == "ask":
            ans = self.app.sheet("Hay archivos distintos con el mismo nombre en el destino",
                                 "¿Qué hago con ellos? (se aplica a todos)\n\n"
                                 "Conservar el mejor: se queda el de más calidad (FLAC > WAV/AIFF > MP3 320 > V0...). "
                                 "El otro no se borra: va a la carpeta «_Reemplazados por Cajón».",
                                 ["Cancelar", "Saltar", "Renombrar (2)", "Conservar el mejor"],
                                 "Conservar el mejor", "Cancelar")
            if ans == "Cancelar":
                return
            policy = {"Saltar": "skip", "Renombrar (2)": "rename", "Conservar el mejor": "keep_best"}[ans]
        elif policy == "ask":
            policy = "skip"
        self.app.execute_plan(plan, artist, policy, include_collabs=self.collabs.isChecked(),
                              on_done=lambda res: self.run(artist))
