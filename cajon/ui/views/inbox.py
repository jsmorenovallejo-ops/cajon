"""Bandeja de entrada de Soulseek: lo nuevo, con su regla y estado."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QMenu, QPushButton, QStackedWidget, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from ...soulseek import InboxItem, inbox_items
from .. import dragout, icons, util
from ..widgets import ElidedLabel, EmptyState, HeaderBar, SectionLabel, primary, tidy_view


class InboxView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.items: list[InboxItem] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Bandeja de entrada"))
        self.where = ElidedLabel("")
        self.where.setObjectName("Muted")
        hb.lay.addSpacing(8)
        hb.lay.addWidget(self.where, 1)
        self.auto = QCheckBox("Reglas automáticas")
        self.auto.setChecked(app.settings.auto_apply_rules)
        self.auto.setToolTip("Aplicar las reglas automáticamente: cuando termine una descarga, si hay una regla para ese artista, se mueve sola.")
        self.auto.toggled.connect(self._auto_toggled)
        hb.lay.addWidget(self.auto)
        self.add_btn = QPushButton("Añadir a cajón")
        self.add_btn.setToolTip("Selecciona canciones o carpetas (Ctrl o Mayús para varias) y mételas en un cajón o un set")
        self.add_btn.setEnabled(False)
        add_menu = QMenu(self.add_btn)
        add_menu.aboutToShow.connect(lambda: self._fill_add_menu(add_menu))
        self.add_btn.setMenu(add_menu)
        hb.lay.addWidget(self.add_btn)
        refresh = QPushButton("Actualizar")
        refresh.clicked.connect(lambda: self.app.refresh_inbox(force=True))
        hb.lay.addWidget(refresh)
        self.apply_btn = primary(QPushButton("Aplicar reglas"))
        self.apply_btn.clicked.connect(lambda: self.app.apply_rules(ask=True))
        hb.lay.addWidget(self.apply_btn)
        lay.addWidget(hb)

        self.stack = QStackedWidget()
        self.empty = EmptyState("inbox", "Configura tu carpeta de descargas",
                                "Indica la carpeta donde Soulseek (SoulseekQt, Nicotine+ o slskd) deja lo que "
                                "descargas. Cajón nunca toca la carpeta de incompletos ni lo que aún se está "
                                "descargando.")
        b = self.empty.add_button("Configurar Soulseek…", True)
        b.clicked.connect(lambda: self.app.open_prefs("soulseek"))
        self.stack.addWidget(self.empty)
        self.tree = QTreeWidget()
        dragout.enable(self.tree, dragout.item_paths(self.tree))
        self.tree.setColumnCount(5)
        self.tree.setHeaderLabels(["Elemento", "Pistas", "Artista detectado", "Regla → destino", "Estado"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        h = self.tree.header()
        for col, w in ((0, 360), (1, 50), (2, 180), (3, 300)):
            h.resizeSection(col, w)
        h.setStretchLastSection(True)
        tidy_view(self.tree)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemDoubleClicked.connect(self._double)
        self.tree.itemSelectionChanged.connect(lambda: self.add_btn.setEnabled(bool(self.tree.selectedItems())))
        self.stack.addWidget(self.tree)
        lay.addWidget(self.stack, 1)

    def _auto_toggled(self, on: bool) -> None:
        self.app.settings.auto_apply_rules = on
        self.app.settings.save()
        if on:
            self.app.apply_rules(ask=False)

    def compute(self) -> None:
        s = self.app.settings
        cat = self.app.catalog
        if not s.inbox_dir:
            self.where.setText("")
            self.stack.setCurrentIndex(0)
            self.app.sidebar.set_badge("inbox", 0)
            return
        self.where.setText(s.inbox_dir)
        self.stack.setCurrentIndex(1)
        if cat is None:
            return
        rules = self.app.db.list_rules()
        aliases = self.app.db.aliases_for
        inbox, stable, fuzzy = s.inbox_dir, s.stable_seconds, s.fuzzy_threshold
        db = self.app.db

        def job(progress, cancel):
            from ... import quality as Q
            levels = {p: r.get("level") for p, r in Q.load_rows(db, with_fp=False).items() if not r.get("error")}
            return inbox_items(cat, inbox, rules, aliases, stable, fuzzy), levels

        self.app.runner.run(job, on_done=lambda r: self._show(*r))

    def _show(self, items: list[InboxItem], levels: dict | None = None) -> None:
        levels = levels or {}
        self.items = items
        # mientras bajan cosas la lista se rehace sola: no perder lo que tenías seleccionado y desplegado
        role = Qt.ItemDataRole.UserRole
        was_sel = {i.data(0, role) for i in self.tree.selectedItems()}
        was_open = {i.data(0, role) for i in self._all_items() if i.isExpanded()}
        scroll = self.tree.verticalScrollBar().value()
        self.tree.clear()
        ready = 0
        for it in items:
            rule_txt = f"{it.rule['artist']}  →  {it.rule['dest']}" if it.rule else "—"
            fakes = sum(1 for t in it.tracks if levels.get(os.path.normcase(t.path)) == "malo")
            if it.recent:
                state, color = "Descargando…", "#9A6A00"
            elif fakes:
                state, color = (f"Falso ({fakes} de {len(it.tracks)}) · no se moverá" if self.app.settings.block_fakes
                                else f"Falso ({fakes} de {len(it.tracks)})"), "#B3261E"
            elif it.rule:
                state, color = "Listo para mover", "#2F7A1F"
                ready += sum(1 for _ in it.tracks)
            else:
                state, color = "Sin regla", "#7A7A7A"
            row = QTreeWidgetItem([it.rel, str(len(it.tracks)), it.artist or "—", rule_txt, state])
            row.setIcon(0, icons.icon("folder" if it.is_folder else "file", 16))
            row.setForeground(4, QBrush(QColor(color)))
            row.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.setData(0, Qt.ItemDataRole.UserRole, it.path)
            row.setToolTip(0, it.path)
            if it.is_folder:
                for t in sorted(it.tracks, key=lambda t: t.path.lower()):
                    ch = QTreeWidgetItem([os.path.relpath(t.path, it.path), "", t.artist or "", "", ""])
                    ch.setIcon(0, icons.icon("note", 16))
                    ch.setData(0, Qt.ItemDataRole.UserRole, t.path)
                    ch.setForeground(0, QBrush(QColor("#555555")))
                    row.addChild(ch)
            self.tree.addTopLevelItem(row)
        for i in self._all_items():
            i.setExpanded(i.data(0, role) in was_open)
            i.setSelected(i.data(0, role) in was_sel)
        self.tree.verticalScrollBar().setValue(scroll)
        n_items = len(items)
        self.app.sidebar.set_badge("inbox", n_items)
        self.apply_btn.setEnabled(ready > 0)
        self.apply_btn.setText(f"Aplicar reglas ({util.n(ready)})" if ready else "Aplicar reglas")
        if not items:
            self.where.setText(self.app.settings.inbox_dir + "  ·  vacía")

    def _double(self, item, col) -> None:
        p = item.data(0, Qt.ItemDataRole.UserRole)
        if p and os.path.isfile(p):
            self.app.play(p)
        elif p:
            item.setExpanded(not item.isExpanded())

    def _all_items(self) -> list[QTreeWidgetItem]:
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            out += [top] + [top.child(k) for k in range(top.childCount())]
        return out

    def _paths_of(self, items: list[QTreeWidgetItem]) -> list[str]:
        """Las canciones de esas filas (una carpeta cuenta como todas las suyas), sin repetir."""
        folders = {os.path.normcase(it.path): it.tracks for it in self.items if it.is_folder}
        out: dict[str, str] = {}
        for item in items:
            p = item.data(0, Qt.ItemDataRole.UserRole) or ""
            tracks = folders.get(os.path.normcase(p)) if item.parent() is None else None
            for path in ([t.path for t in sorted(tracks, key=lambda t: t.path.lower())] if tracks else [p]):
                if os.path.isfile(path):
                    out.setdefault(os.path.normcase(path), path)
        return list(out.values())

    def _fill_add_menu(self, m: QMenu) -> None:
        """El botón «Añadir a cajón»: tus cajones a la vista y los sets en un submenú, para lo seleccionado."""
        m.clear()
        paths = self._paths_of(self.tree.selectedItems())
        if not paths:
            m.addAction("Esas canciones ya no están en la Bandeja").setEnabled(False)
            return
        m.addSection(util.plural(len(paths), "canción", "canciones"))
        self.app.add_to_menu(m, paths)
        m.addSeparator()
        self.app.add_to_menu(m.addMenu("Añadir a un set"), paths, sets=True)

    def _menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        if item:
            self.build_menu(item).exec(self.tree.viewport().mapToGlobal(pos))

    def build_menu(self, item: QTreeWidgetItem) -> QMenu:
        p = item.data(0, Qt.ItemDataRole.UserRole)
        # si haces clic derecho dentro de la selección, vale para todo lo seleccionado
        sel = self.tree.selectedItems()
        paths = self._paths_of(sel if item.isSelected() else [item])
        artist = item.text(2)
        m = QMenu(self)
        if artist and artist != "—":
            m.addAction(f"Barrer «{artist}»", lambda: self.app.sweep(artist))
        if p and os.path.isfile(p):
            m.addAction("Escuchar", lambda: self.app.play(p))
            m.addAction("Analizar calidad (espectro)", lambda: self.app.analyze_quality(p))
        if paths:
            self.app.crate_menu(m, paths)
        if p:
            m.addAction("Mostrar en el Explorador", lambda: util.reveal(p))
        if paths:
            m.addSeparator()
            m.addAction(f"Eliminar {util.plural(len(paths), 'canción', 'canciones')}… (a la papelera)",
                        lambda: self.app.delete_files(paths))
        return m
