"""Reglas (artista → carpeta) y alias (MF DOOM = Viktor Vaughn = ...)."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QPushButton, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .. import util
from ..widgets import AquaDialog, HeaderBar, SectionLabel, primary, tidy_view


class RuleDialog(AquaDialog):
    def __init__(self, parent, rule: dict | None = None, artist: str = ""):
        super().__init__("Regla" if rule else "Nueva regla", parent)
        self.setFixedWidth(520)
        f = QFormLayout(self.body)
        f.setContentsMargins(20, 18, 20, 16)
        f.setHorizontalSpacing(10)
        f.setVerticalSpacing(10)
        self.artist = QLineEdit(rule["artist"] if rule else artist)
        f.addRow("Artista", self.artist)
        row = QHBoxLayout()
        self.dest = QLineEdit(rule["dest"] if rule else "")
        pick = QPushButton("Elegir…")
        pick.clicked.connect(self._pick)
        row.addWidget(self.dest, 1)
        row.addWidget(pick)
        f.addRow("Carpeta", row)
        self.mode = QComboBox()
        self.mode.addItems(["Mover", "Copiar"])
        self.mode.setCurrentIndex(1 if rule and rule["mode"] == "copy" else 0)
        f.addRow("Acción", self.mode)
        self.collabs = QCheckBox("Incluir colaboraciones y remixes")
        self.collabs.setChecked(bool(rule["include_collabs"]) if rule else True)
        f.addRow("", self.collabs)
        self.auto = QCheckBox("Aplicar a lo que llegue a la bandeja de Soulseek")
        self.auto.setChecked(bool(rule["auto_inbox"]) if rule else True)
        f.addRow("", self.auto)
        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        ok = primary(QPushButton("Guardar"))
        ok.clicked.connect(self._ok)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        f.addRow(btns)

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta destino", self.dest.text())
        if d:
            self.dest.setText(os.path.normpath(d))

    def _ok(self):
        if self.artist.text().strip() and self.dest.text().strip():
            self.accept()

    def values(self) -> dict:
        return dict(artist=self.artist.text().strip(), dest=os.path.normpath(self.dest.text().strip()),
                    mode="copy" if self.mode.currentIndex() == 1 else "move",
                    include_collabs=self.collabs.isChecked(), auto_inbox=self.auto.isChecked())


class RulesView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        split = QSplitter(Qt.Orientation.Vertical)

        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Reglas"))
        info = QLabel("Cada vez que mueves un artista se guarda aquí su carpeta. Las reglas también ordenan la "
                      "bandeja de Soulseek.")
        info.setObjectName("Muted")
        hb.lay.addSpacing(8)
        hb.lay.addWidget(info, 1)
        add = QPushButton("Nueva regla…")
        # lambda: clicked() manda un bool que acababa como nombre de artista y la ventana fallaba al crearse
        add.clicked.connect(lambda: self.new_rule())
        hb.lay.addWidget(add)
        tl.addWidget(hb)
        self.rules = QTableWidget(0, 6)
        self.rules.setHorizontalHeaderLabels(["Artista", "Carpeta destino", "Acción", "Colaboraciones",
                                              "Bandeja", "Última vez"])
        self._table(self.rules, (200, 360, 70, 100, 70))
        self.rules.doubleClicked.connect(lambda _i: self.edit_rule())
        tl.addWidget(self.rules, 1)
        bar = QHBoxLayout()
        bar.setContentsMargins(10, 6, 10, 6)
        for label, fn in (("Barrer ahora", self.sweep_rule), ("Editar…", self.edit_rule),
                          ("Eliminar", self.delete_rule)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        wrap = QWidget()
        wrap.setObjectName("Pinstripe")
        wrap.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        wrap.setLayout(bar)
        tl.addWidget(wrap)
        split.addWidget(top)

        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        hb2 = HeaderBar()
        hb2.lay.addWidget(SectionLabel("Alias"))
        info2 = QLabel("Nombres que son el mismo artista. Separa con «=». Ej.: MF DOOM = Viktor Vaughn = King Geedorah")
        info2.setObjectName("Muted")
        hb2.lay.addSpacing(8)
        hb2.lay.addWidget(info2, 1)
        add2 = QPushButton("Nuevo alias")
        add2.clicked.connect(self.new_alias)
        hb2.lay.addWidget(add2)
        bl.addWidget(hb2)
        self.aliases = QTableWidget(0, 1)
        self.aliases.setHorizontalHeaderLabels(["Nombres (doble clic para editar)"])
        self._table(self.aliases, ())
        self.aliases.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked |
                                     QAbstractItemView.EditTrigger.EditKeyPressed)
        self.aliases.itemChanged.connect(self._alias_edited)
        bl.addWidget(self.aliases, 1)
        bar2 = QHBoxLayout()
        bar2.setContentsMargins(10, 6, 10, 6)
        rm = QPushButton("Eliminar alias")
        rm.clicked.connect(self.delete_alias)
        bar2.addWidget(rm)
        bar2.addStretch(1)
        wrap2 = QWidget()
        wrap2.setObjectName("Pinstripe")
        wrap2.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        wrap2.setLayout(bar2)
        bl.addWidget(wrap2)
        split.addWidget(bottom)
        split.setSizes([380, 220])
        lay.addWidget(split)
        self._loading = False

    @staticmethod
    def _table(t: QTableWidget, widths) -> None:
        t.setAlternatingRowColors(True)
        t.setShowGrid(False)
        t.verticalHeader().hide()
        t.verticalHeader().setDefaultSectionSize(20)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.horizontalHeader().setStretchLastSection(True)
        t.horizontalHeader().setHighlightSections(False)
        for i, w in enumerate(widths):
            t.setColumnWidth(i, w)
        tidy_view(t)

    def load(self) -> None:
        self._loading = True
        rules = self.app.db.list_rules()
        self.rules.setRowCount(len(rules))
        for r, rule in enumerate(rules):
            vals = [rule["artist"], rule["dest"], "Copiar" if rule["mode"] == "copy" else "Mover",
                    "Sí" if rule["include_collabs"] else "No", "Sí" if rule["auto_inbox"] else "No",
                    util.ago(rule["last_run"]) if rule["last_run"] else "—"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setData(Qt.ItemDataRole.UserRole, rule["id"])
                self.rules.setItem(r, c, it)
        al = self.app.db.list_aliases()
        self.aliases.setRowCount(len(al))
        for r, a in enumerate(al):
            it = QTableWidgetItem(" = ".join(a["names"]))
            it.setData(Qt.ItemDataRole.UserRole, a["id"])
            self.aliases.setItem(r, 0, it)
        self._loading = False

    def _rule_id(self) -> int | None:
        r = self.rules.currentRow()
        it = self.rules.item(r, 0) if r >= 0 else None
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def new_rule(self, artist: str = "") -> None:
        dlg = RuleDialog(self.window(), artist=artist)
        if dlg.exec():
            v = dlg.values()
            self.app.db.save_rule(**v)
            self.app.rules_changed()

    def edit_rule(self) -> None:
        rid = self._rule_id()
        rule = next((r for r in self.app.db.list_rules() if r["id"] == rid), None)
        if not rule:
            return
        dlg = RuleDialog(self.window(), rule)
        if dlg.exec():
            self.app.db.save_rule(**dlg.values(), rule_id=rid)
            self.app.rules_changed()

    def delete_rule(self) -> None:
        rid = self._rule_id()
        if rid is None:
            return
        rule = next((r for r in self.app.db.list_rules() if r["id"] == rid), None)
        if rule and self.app.sheet(f"¿Eliminar la regla de «{rule['artist']}»?",
                                   "Solo se borra la regla. Tus archivos no se tocan.",
                                   ["Cancelar", "Eliminar"], "Eliminar", "Cancelar") == "Eliminar":
            self.app.db.delete_rule(rid)
            self.app.rules_changed()

    def sweep_rule(self) -> None:
        rid = self._rule_id()
        rule = next((r for r in self.app.db.list_rules() if r["id"] == rid), None)
        if rule:
            self.app.sweep(rule["artist"])

    def new_alias(self) -> None:
        self.app.db.save_alias(["Nombre principal", "Alias"])
        self.load()
        r = self.aliases.rowCount() - 1
        self.aliases.setCurrentCell(r, 0)
        self.aliases.editItem(self.aliases.item(r, 0))

    def _alias_edited(self, it: QTableWidgetItem) -> None:
        if self._loading:
            return
        names = [n.strip() for n in it.text().split("=") if n.strip()]
        aid = it.data(Qt.ItemDataRole.UserRole)
        if len(names) >= 2:
            self.app.db.save_alias(names, aid)
        elif aid:
            self.app.db.delete_alias(aid)
            self.load()

    def delete_alias(self) -> None:
        r = self.aliases.currentRow()
        it = self.aliases.item(r, 0) if r >= 0 else None
        if it:
            self.app.db.delete_alias(it.data(Qt.ItemDataRole.UserRole))
            self.load()
