"""Ordenar una carpeta elegida por ti: por artista, dentro de ella misma o en otra."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMenu, QPlainTextEdit, QPushButton, QRadioButton, QSplitter, QStackedWidget,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ... import organize as O
from .. import dragout, fonts, icons, util
from ..widgets import ActionBar, EmptyState, HeaderBar, SectionLabel, primary, tidy_view

GROUP_ROLE = Qt.ItemDataRole.UserRole + 40


class FolderView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.folder = ""
        self.groups: list[O.ArtistGroup] = []
        self.unassigned = []
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Ordenar una carpeta"))
        self.combo = QComboBox()
        self.combo.setMinimumWidth(360)
        self.combo.activated.connect(self._combo_chosen)
        hb.lay.addWidget(self.combo, 1)
        pick = primary(QPushButton("Elegir carpeta…"))
        pick.clicked.connect(self.choose)
        hb.lay.addWidget(pick)
        forget = QPushButton("Quitar de la lista")
        forget.setToolTip("Deja de mostrar esta carpeta aquí (no borra nada)")
        forget.clicked.connect(self.forget)
        hb.lay.addWidget(forget)
        self.sweep_btn = QPushButton("Barrer aquí…")
        self.sweep_btn.setToolTip("Busca un artista solo dentro de esta carpeta")
        self.sweep_btn.clicked.connect(self._sweep_here)
        hb.lay.addWidget(self.sweep_btn)
        lay.addWidget(hb)

        self.stack = QStackedWidget()
        self.empty = EmptyState("folder", "Ordena la carpeta que tú quieras",
                                "Elige una carpeta (Descargas, un disco externo, una carpeta de Soulseek…) y Cajón la "
                                "ordena por artista: cada uno a su carpeta, los álbumes enteros con sus carátulas y los "
                                "recopilatorios juntos. Antes te enseña qué va a hacer, y se puede deshacer.")
        b = self.empty.add_button("Elegir carpeta…", True)
        b.clicked.connect(self.choose)
        self.stack.addWidget(self.empty)

        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        info = QWidget()
        info.setObjectName("Pinstripe")
        info.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        il = QHBoxLayout(info)
        il.setContentsMargins(12, 6, 12, 6)
        self.title = QLabel("")
        self.title.setFont(fonts.ui_font(15, QFont.Weight.DemiBold))
        il.addWidget(self.title, 1)
        self.stats = QLabel("")
        self.stats.setObjectName("Muted")
        il.addWidget(self.stats)
        b_all = QPushButton("Marcar todo")
        b_all.clicked.connect(lambda: self._check_all(True))
        b_none = QPushButton("Desmarcar")
        b_none.clicked.connect(lambda: self._check_all(False))
        il.addWidget(b_all)
        il.addWidget(b_none)
        bl.addWidget(info)
        self.tree = QTreeWidget()
        dragout.enable(self.tree, dragout.item_paths(self.tree))
        self.tree.setHeaderLabels(["Artista", "Canciones", "Qué se mueve"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.header().resizeSection(0, 320)
        self.tree.header().resizeSection(1, 80)
        tidy_view(self.tree)
        self.tree.itemChanged.connect(self._changed)
        self.tree.itemDoubleClicked.connect(self._double)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        bl.addWidget(self.tree, 1)
        self.stack.addWidget(body)
        lay.addWidget(self.stack, 1)

        ab = ActionBar()
        ab.lay.addWidget(QLabel("Cada artista"))
        self.r_inside = QRadioButton("aquí mismo")
        self.r_inside.setToolTip("Crea una carpeta por artista dentro de esta misma carpeta")
        self.r_other = QRadioButton("en otra:")
        g = QButtonGroup(self)
        g.addButton(self.r_inside)
        g.addButton(self.r_other)
        self.r_inside.setChecked(True)
        ab.lay.addWidget(self.r_inside)
        ab.lay.addWidget(self.r_other)
        self.dest = QLineEdit()
        self.dest.setPlaceholderText("p. ej. D:\\Música")
        self.dest.setMinimumWidth(160)
        self.dest.textChanged.connect(lambda _t: self.r_other.setChecked(True) if _t else None)
        ab.lay.addWidget(self.dest, 1)
        pick2 = QPushButton("Elegir…")
        pick2.clicked.connect(self._pick_dest)
        ab.lay.addWidget(pick2)
        self.structure = QComboBox()
        self.structure.addItems(["Conservar carpetas", "Plantilla"])
        ab.lay.addWidget(self.structure)
        self.simulate = QCheckBox("Solo simular")
        self.simulate.setChecked(app.settings.simulate)
        self.simulate.toggled.connect(self._changed)
        ab.lay.addWidget(self.simulate)
        self.go_btn = primary(QPushButton("Ordenar"))
        self.go_btn.setMinimumWidth(170)
        self.go_btn.clicked.connect(self.organize)
        ab.lay.addWidget(self.go_btn)
        lay.addWidget(ab)

    # ------------------------------------------------------------------ carpetas
    def load(self) -> None:
        s = self.app.settings
        self.combo.blockSignals(True)
        self.combo.clear()
        for w in s.work_dirs:
            self.combo.addItem(icons.icon("folder", 16), w, w)
        self.combo.blockSignals(False)
        if not self.folder and s.work_dirs:
            self.folder = s.work_dirs[0]
        if self.folder:
            i = self.combo.findData(self.folder)
            if i >= 0:
                self.combo.setCurrentIndex(i)
            self.compute()
        else:
            self.stack.setCurrentIndex(0)

    def _combo_chosen(self, idx: int) -> None:
        p = self.combo.itemData(idx)
        if p:
            self.open_folder(p)

    def choose(self) -> None:
        start = self.folder or os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, "Carpeta que quieres ordenar", start)
        if d:
            self.open_folder(os.path.normpath(d))

    def open_folder(self, path: str) -> None:
        self.folder = path
        self.app.add_work_dir(path, then=self._after_index)

    def _after_index(self) -> None:
        self.load()

    def forget(self) -> None:
        s = self.app.settings
        if self.folder in s.work_dirs:
            s.work_dirs.remove(self.folder)
            s.save()
        self.folder = ""
        self.groups = []
        self.load()

    # ------------------------------------------------------------------ análisis
    def compute(self) -> None:
        cat = self.app.catalog
        if cat is None or not self.folder:
            return
        folder = self.folder
        self.title.setText(folder)
        self.stats.setText("Analizando…")
        self.stack.setCurrentIndex(1)

        def job(progress, cancel):
            return O.group_by_artist(cat, folder)

        def done(r):
            if folder != self.folder:
                return
            self.groups, self.unassigned = r
            self._fill()
        self.app.runner.run(job, done)

    def _what(self, g: O.ArtistGroup) -> str:
        from collections import Counter
        dirs = Counter(t.dir for t in g.tracks)
        albums = sum(1 for d, n in dirs.items() if n >= 2 and os.path.normcase(d) != os.path.normcase(self.folder))
        loose = sum(n for d, n in dirs.items() if n < 2 or os.path.normcase(d) == os.path.normcase(self.folder))
        parts = []
        if albums:
            parts.append(util.plural(albums, "álbum", "álbumes"))
        if loose:
            parts.append(util.plural(loose, "suelta", "sueltas"))
        return " · ".join(parts)

    def _fill(self) -> None:
        self._filling = True
        self.tree.clear()
        bold = fonts.ui_font(12, QFont.Weight.DemiBold)
        for k, g in enumerate(self.groups):
            it = QTreeWidgetItem([g.name, str(len(g.tracks)), self._what(g)])
            it.setIcon(0, icons.icon("folder", 16))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(0, Qt.CheckState.Checked if g.enabled else Qt.CheckState.Unchecked)
            it.setData(0, GROUP_ROLE, k)
            it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if g.name == O.VARIOUS:
                it.setToolTip(0, "Recopilatorios: cada disco se queda entero en «Varios artistas»")
            for t in sorted(g.tracks, key=lambda t: t.path.lower())[:300]:
                ch = QTreeWidgetItem([os.path.relpath(t.path, self.folder), "", t.artist or ""])
                ch.setIcon(0, icons.icon("note", 16))
                ch.setForeground(0, QBrush(QColor("#555555")))
                ch.setData(0, Qt.ItemDataRole.UserRole, t.path)
                it.addChild(ch)
            self.tree.addTopLevelItem(it)
        if self.unassigned:
            it = QTreeWidgetItem([f"Sin artista claro — se quedan donde están", str(len(self.unassigned)), ""])
            it.setFont(0, bold)
            it.setForeground(0, QBrush(QColor("#8A8A8A")))
            it.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for t in self.unassigned[:300]:
                ch = QTreeWidgetItem([os.path.relpath(t.path, self.folder), "", ""])
                ch.setIcon(0, icons.icon("note", 16))
                ch.setData(0, Qt.ItemDataRole.UserRole, t.path)
                it.addChild(ch)
            self.tree.addTopLevelItem(it)
        self._filling = False
        total = sum(len(g.tracks) for g in self.groups) + len(self.unassigned)
        self.stats.setText(f"{util.plural(total, 'canción', 'canciones')} · "
                           f"{util.plural(len(self.groups), 'artista', 'artistas')}"
                           + (f" · {len(self.unassigned)} sin artista claro" if self.unassigned else ""))
        if not total:
            self.stats.setText("No hay música en esta carpeta (o aún se está indexando)")
        self._changed()

    def _check_all(self, on: bool) -> None:
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.data(0, GROUP_ROLE) is not None:
                it.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)

    def _changed(self, *_):
        if self._filling:
            return
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            k = it.data(0, GROUP_ROLE)
            if k is not None:
                self.groups[k].enabled = it.checkState(0) == Qt.CheckState.Checked
        n = sum(len(g.tracks) for g in self.groups if g.enabled)
        verb = "Simular" if self.simulate.isChecked() else "Ordenar"
        self.go_btn.setText(f"{verb} {util.plural(n, 'canción', 'canciones')}" if n else verb)
        self.go_btn.setEnabled(bool(n))

    def _double(self, item, col) -> None:
        p = item.data(0, Qt.ItemDataRole.UserRole)
        if p:
            self.app.play(p)

    def _menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        if not item:
            return
        m = QMenu(self)
        p = item.data(0, Qt.ItemDataRole.UserRole)
        k = item.data(0, GROUP_ROLE)
        if p:
            m.addAction("Escuchar", lambda: self.app.play(p))
            m.addAction("Mostrar en el Explorador", lambda: util.reveal(p))
            self.app.crate_menu(m, [p])
        elif k is not None and self.groups[k].name != O.VARIOUS:
            name = self.groups[k].name
            m.addAction(f"Barrer «{name}» solo en esta carpeta", lambda: self.app.sweep_in(name, self.folder))
            m.addAction(f"Barrer «{name}» en toda la música", lambda: self.app.sweep(name))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _pick_dest(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Dónde dejar los artistas", self.dest.text() or self.folder)
        if d:
            self.dest.setText(os.path.normpath(d))
            self.r_other.setChecked(True)

    def _sweep_here(self) -> None:
        self.app.sweep_in("", self.folder)

    # ------------------------------------------------------------------ ordenar
    def organize(self) -> None:
        if not self.folder or not any(g.enabled for g in self.groups):
            return
        dest = self.folder if self.r_inside.isChecked() else self.dest.text().strip()
        if not dest or not os.path.isabs(dest):
            self.app.sheet("Elige dónde dejar los artistas", "Marca «dentro de esta carpeta» o elige otra.", ["Vale"],
                           "Vale")
            return
        s = self.app.settings
        structure = "template" if self.structure.currentIndex() == 1 else "keep"
        s.simulate = self.simulate.isChecked()
        s.save()
        cat, folder, groups = self.app.catalog, self.folder, self.groups
        protected = self.app.protected()

        def job(progress, cancel):
            return O.make_plan(cat, folder, dest, groups, "move", structure, s.template, s.stable_seconds, protected)

        self.app.lcd.set_message("Ordenar carpeta", "Preparando…")
        self.app.runner.run(job, lambda plan: self._after_plan(plan, dest),
                            lambda e: self.app.sheet("No se pudo preparar", e[-600:], ["Vale"], "Vale"))

    def _after_plan(self, plan, dest: str) -> None:
        self.app.lcd_idle()
        if not plan.ops:
            txt = "\n".join(f"• {os.path.basename(p)}: {r}" for p, r in plan.skipped[:12]) or "Ya está todo ordenado."
            self.app.sheet("No hay nada que mover", txt, ["Vale"], "Vale")
            return
        arts = sum(1 for g in self.groups if g.enabled and g.units)
        lines = [f"{util.plural(plan.audio_count, 'canción', 'canciones')} de {util.plural(arts, 'artista', 'artistas')} "
                 f"({util.size(plan.total_bytes)}) irán a «{dest}\\<Artista>\\».",
                 f"{util.plural(sum(1 for o in plan.ops if o.kind == 'dir'), 'álbum se mueve entero', 'álbumes se mueven enteros')}."]
        if self.unassigned:
            lines.append(f"{util.plural(len(self.unassigned), 'canción sin artista claro se queda', 'canciones sin artista claro se quedan')} donde está(n).")
        if plan.skipped:
            lines.append(f"Se saltan {len(plan.skipped)} (ya en su sitio o descargándose).")
        box = QPlainTextEdit()
        box.setReadOnly(True)
        box.setFixedHeight(120)
        rows = []
        for o in plan.ops[:300]:
            rel = os.path.relpath(o.dst, dest)
            rows.append(("▸ " if o.kind == "dir" else "") + f"{os.path.basename(o.src)}  →  {rel}")
        box.setPlainText("\n".join(rows))
        verb = "Ordenar"
        if self.simulate.isChecked():
            if self.app.sheet("Simulación: no se ha tocado nada", "\n".join(lines), ["Cerrar", "Ordenar ahora"],
                              "Ordenar ahora", "Cerrar", icon="folder", extra=box) != "Ordenar ahora":
                return
        elif self.app.sheet(f"¿Ordenar «{os.path.basename(self.folder) or self.folder}» por artista?", "\n".join(lines),
                            ["Cancelar", verb], verb, "Cancelar", icon="folder", extra=box) != verb:
            return
        policy = self.app.settings.conflict
        if policy == "ask":
            policy = "rename" if any(o.conflict == "differ" for o in plan.ops) else "skip"

        def after(_res):
            s = self.app.settings
            if not any(os.path.normcase(dest).startswith(os.path.normcase(r)) for r in s.scan_roots()):
                s.work_dirs.insert(0, dest)
                s.save()
            self.compute()
        self.app.execute_plan(plan, "Ordenar carpeta", policy, on_done=after, remember=False)
