"""Historial de lotes, con deshacer."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .. import util
from ..widgets import AquaDialog, HeaderBar, SectionLabel, primary, tidy_view

KIND = {"move_dir": "carpeta", "move_file": "archivo", "xmove_file": "archivo (otro disco)",
        "copy_file": "copia", "mkdir": "crear carpeta", "rmdir": "quitar carpeta vacía",
        "displace": "reemplazado", "retag": "etiquetas"}


class HistoryView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Historial"))
        info = QLabel("Todo lo que Cajón ha movido o copiado. Cualquier lote se puede deshacer, aunque cierres la app.")
        info.setObjectName("Muted")
        hb.lay.addSpacing(8)
        hb.lay.addWidget(info, 1)
        lay.addWidget(hb)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Fecha", "Artista", "Destino", "Archivos", "Tamaño", "Acción", "Estado"])
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(20)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setHighlightSections(False)
        for i, w in enumerate((120, 170, 330, 70, 80, 70)):
            self.table.setColumnWidth(i, w)
        tidy_view(self.table)
        self.table.doubleClicked.connect(lambda _i: self.details())
        lay.addWidget(self.table, 1)
        bar = QHBoxLayout()
        bar.setContentsMargins(10, 6, 10, 6)
        self.undo_btn = primary(QPushButton("Deshacer lote"))
        self.undo_btn.clicked.connect(self.undo)
        det = QPushButton("Ver detalles…")
        det.clicked.connect(self.details)
        show = QPushButton("Mostrar destino")
        show.clicked.connect(self.show_dest)
        bar.addWidget(self.undo_btn)
        bar.addWidget(det)
        bar.addWidget(show)
        bar.addStretch(1)
        wrap = QWidget()
        wrap.setObjectName("Pinstripe")
        wrap.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        wrap.setLayout(bar)
        lay.addWidget(wrap)
        self.batches: list[dict] = []

    def load(self) -> None:
        self.batches = self.app.db.list_batches()
        self.table.setRowCount(len(self.batches))
        for r, b in enumerate(self.batches):
            vals = [util.when(b["ts"]), b["artist"] or "", b["dest"] or "", util.n(b["files"] or 0),
                    util.size(b["bytes"] or 0), "Copiar" if b["mode"] == "copy" else "Mover", b["status"] or ""]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (3, 4):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if b["status"] and b["status"].startswith("deshecho"):
                    it.setForeground(QBrush(QColor("#9A9A9A")))
                self.table.setItem(r, c, it)

    def _current(self) -> dict | None:
        r = self.table.currentRow()
        return self.batches[r] if 0 <= r < len(self.batches) else None

    def undo(self) -> None:
        b = self._current()
        if b:
            self.app.undo_batch(b)

    def show_dest(self) -> None:
        b = self._current()
        if b and b["dest"] and os.path.isdir(b["dest"]):
            util.reveal(b["dest"])

    def details(self) -> None:
        b = self._current()
        if not b:
            return
        ops = self.app.db.batch_ops(b["id"])
        dlg = AquaDialog(f"Lote del {util.when(b['ts'])} — {b['artist']}", self.window())
        dlg.resize(820, 460)
        lay = QVBoxLayout(dlg.body)
        lay.setContentsMargins(14, 12, 14, 12)
        box = QPlainTextEdit()
        box.setReadOnly(True)
        lines = []
        for o in ops:
            k = KIND.get(o["kind"], o["kind"])
            mark = "  (deshecho)" if o["undone"] else ""
            if o["dst"]:
                lines.append(f"[{k}] {o['src']}\n      → {o['dst']}{mark}")
            else:
                lines.append(f"[{k}] {o['src']}{mark}")
        box.setPlainText("\n".join(lines) or "Sin operaciones.")
        lay.addWidget(box, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        ok = primary(QPushButton("Cerrar"))
        ok.clicked.connect(dlg.accept)
        row.addWidget(ok)
        lay.addLayout(row)
        dlg.exec()
