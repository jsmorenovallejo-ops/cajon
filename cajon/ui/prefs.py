"""Ventana de Ajustes con paneles (General, Biblioteca, Soulseek, Apariencia), como las de Mac OS X."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QPushButton, QSlider, QSpinBox, QStackedWidget, QVBoxLayout,
                               QWidget)

from ..settings import DEFAULT_TEMPLATE, Settings
from ..soulseek import detect
from . import fonts
from .widgets import AquaDialog, ToolbarButton, primary

CONFLICTS = [("ask", "Preguntar cada vez"), ("keep_best", "Conservar el de mejor calidad"),
             ("rename", "Renombrar con (2)"), ("skip", "Saltar el archivo")]


def _folder_row(edit: QLineEdit, parent) -> QHBoxLayout:
    row = QHBoxLayout()
    row.addWidget(edit, 1)
    b = QPushButton("Elegir…")

    def pick():
        d = QFileDialog.getExistingDirectory(parent, "Elegir carpeta", edit.text())
        if d:
            edit.setText(os.path.normpath(d))
    b.clicked.connect(pick)
    row.addWidget(b)
    return row


class FolderList(QWidget):
    def __init__(self, items: list[str], parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.setAlternatingRowColors(True)
        self.list.addItems(items)
        self.list.setMinimumHeight(110)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        add = QPushButton("+")
        add.setProperty("square", True)
        rm = QPushButton("−")
        rm.setProperty("square", True)
        add.clicked.connect(self._add)
        rm.clicked.connect(lambda: [self.list.takeItem(self.list.row(i)) for i in self.list.selectedItems()])
        row.addWidget(add)
        row.addWidget(rm)
        row.addStretch(1)
        lay.addLayout(row)

    def _add(self):
        d = QFileDialog.getExistingDirectory(self, "Añadir carpeta")
        if d:
            d = os.path.normpath(d)
            if d not in self.items():
                self.list.addItem(d)

    def items(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]


class PrefsDialog(AquaDialog):
    def __init__(self, parent, settings: Settings, pane: str = "general"):
        super().__init__("Ajustes", parent)
        self.s = settings
        self.setFixedWidth(640)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 12)
        lay.setSpacing(0)
        bar = QWidget()
        bar.setAutoFillBackground(False)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 4, 10, 4)
        bl.addStretch(1)
        self.stack = QStackedWidget()
        group = QButtonGroup(self)
        group.setExclusive(True)
        self.panes: dict[str, int] = {}
        for key, label, icon_name, build in (
            ("general", "General", "gear", self._general),
            ("library", "Biblioteca", "note", self._library),
            ("soulseek", "Soulseek", "inbox", self._soulseek),
            ("look", "Apariencia", "app", self._look),
        ):
            b = ToolbarButton(label, icon_name)
            b.setCheckable(True)
            b.setStyleSheet("QToolButton#TB:checked { background: rgba(0,0,0,26); border-radius: 5px; }")
            group.addButton(b)
            bl.addWidget(b)
            w = QWidget()
            build(w)
            self.panes[key] = self.stack.addWidget(w)
            b.clicked.connect(lambda _=False, i=self.panes[key]: self.stack.setCurrentIndex(i))
            if key == pane:
                b.setChecked(True)
        bl.addStretch(1)
        lay.addWidget(bar)
        line = QWidget()
        line.setFixedHeight(1)
        line.setStyleSheet("background: #A8A8A8;")
        lay.addWidget(line)
        lay.addWidget(self.stack, 1)
        self.stack.setCurrentIndex(self.panes.get(pane, 0))
        row = QHBoxLayout()
        row.setContentsMargins(16, 8, 16, 0)
        row.addStretch(1)
        c = QPushButton("Cancelar")
        c.clicked.connect(self.reject)
        ok = primary(QPushButton("Guardar"))
        ok.clicked.connect(self._save)
        row.addWidget(c)
        row.addWidget(ok)
        lay.addLayout(row)

    @staticmethod
    def _form(w: QWidget) -> QFormLayout:
        f = QFormLayout(w)
        f.setContentsMargins(26, 18, 26, 10)
        f.setHorizontalSpacing(12)
        f.setVerticalSpacing(10)
        f.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return f

    def _general(self, w: QWidget) -> None:
        f = self._form(w)
        self.mode = QComboBox()
        self.mode.addItems(["Mover", "Copiar"])
        self.mode.setCurrentIndex(1 if self.s.mode == "copy" else 0)
        f.addRow("Acción por defecto", self.mode)
        self.conflict = QComboBox()
        self.conflict.addItems([l for _, l in CONFLICTS])
        self.conflict.setCurrentIndex([k for k, _ in CONFLICTS].index(self.s.conflict) if self.s.conflict in
                                      [k for k, _ in CONFLICTS] else 0)
        f.addRow("Si ya existe en el destino", self.conflict)
        self.simulate = QCheckBox("Activar «Solo simular» por defecto")
        self.simulate.setChecked(self.s.simulate)
        f.addRow("", self.simulate)
        self.clean = QCheckBox("Quitar las carpetas de origen que queden vacías")
        self.clean.setChecked(self.s.clean_empty)
        f.addRow("", self.clean)
        self.updates = QCheckBox("Avisar al abrir si hay una versión nueva de Cajón")
        self.updates.setChecked(self.s.check_updates)
        f.addRow("", self.updates)
        self.template = QLineEdit(self.s.template or DEFAULT_TEMPLATE)
        f.addRow("Plantilla", self.template)
        help_ = QLabel("Variables: {artista} (el que barres), {artista_etiqueta}, {álbum}, {año}, {pista}, {título}, "
                       "{género}. Usa / para crear subcarpetas.")
        help_.setWordWrap(True)
        help_.setObjectName("Muted")
        f.addRow("", help_)
        self.token = QLineEdit(self.s.discogs_token)
        self.token.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.token.setPlaceholderText("Pega aquí tu token de Discogs")
        f.addRow("Token de Discogs", self.token)
        th = QLabel("Gratis: en discogs.com → Ajustes → Desarrolladores → «Generar nuevo token». Solo se guarda en "
                    "este ordenador y solo se envía a Discogs.")
        th.setWordWrap(True)
        th.setObjectName("Muted")
        f.addRow("", th)

    def _library(self, w: QWidget) -> None:
        f = self._form(w)
        from ..index import list_drives
        drives = ", ".join(d.rstrip("\\") for d in list_drives())
        self.whole = QCheckBox(f"Indexar todo el ordenador ({drives})")
        self.whole.setChecked(self.s.whole_pc)
        self.whole.setToolTip("Salta Windows, Archivos de programa, AppData y carpetas de juegos.")
        f.addRow("", self.whole)
        self.roots = FolderList(self.s.roots)
        f.addRow("Carpetas de música", self.roots)
        self.min_kb = QSpinBox()
        self.min_kb.setRange(0, 5000)
        self.min_kb.setSuffix(" KB")
        self.min_kb.setValue(int(self.s.min_audio_kb))
        self.min_kb.setFixedWidth(110)
        self.min_kb.setToolTip("Para no llenar la biblioteca de sonidos de sistema y samples cortos.")
        f.addRow("Ignorar audios de menos de", self.min_kb)
        self.min_sec = QSpinBox()
        self.min_sec.setRange(0, 600)
        self.min_sec.setSuffix(" s")
        self.min_sec.setValue(int(self.s.min_song_seconds))
        self.min_sec.setFixedWidth(110)
        self.min_sec.setToolTip("Los audios más cortos (samples de FL Studio, one-shots, loops) no se indexan.\n"
                                "0 = indexar todo.")
        f.addRow("Solo canciones de más de", self.min_sec)
        self.add_dest = QCheckBox("Añadir las carpetas destino a la biblioteca")
        self.add_dest.setChecked(self.s.add_dest_to_library)
        f.addRow("", self.add_dest)
        self.rescan = QCheckBox("Buscar cambios al abrir Cajón")
        self.rescan.setChecked(self.s.rescan_on_start)
        f.addRow("", self.rescan)

    def _soulseek(self, w: QWidget) -> None:
        f = self._form(w)
        self.inbox = QLineEdit(self.s.inbox_dir)
        self.inbox.setPlaceholderText("…\\Soulseek Downloads\\complete")
        f.addRow("Descargas completas", _folder_row(self.inbox, self))
        self.incomplete = QLineEdit(self.s.incomplete_dir)
        self.incomplete.setPlaceholderText("…\\Soulseek Downloads\\incomplete")
        f.addRow("Incompletos (nunca se tocan)", _folder_row(self.incomplete, self))
        self.shared = FolderList(self.s.shared_dirs)
        f.addRow("Carpetas compartidas", self.shared)
        self.stable = QSpinBox()
        self.stable.setRange(10, 3600)
        self.stable.setSuffix(" s")
        self.stable.setValue(int(self.s.stable_seconds))
        self.stable.setFixedWidth(110)
        f.addRow("No tocar archivos más recientes que", self.stable)
        self.auto = QCheckBox("Aplicar reglas automáticamente a lo que llegue")
        self.auto.setChecked(self.s.auto_apply_rules)
        f.addRow("", self.auto)
        self.check_q = QCheckBox("Analizar la calidad de lo que llegue")
        self.check_q.setChecked(self.s.check_inbox_quality)
        f.addRow("", self.check_q)
        self.block = QCheckBox("No mover con las reglas los archivos falsos (FLAC/320 inflados)")
        self.block.setChecked(self.s.block_fakes)
        f.addRow("", self.block)
        self.quar = QLineEdit(self.s.quarantine())
        f.addRow("Carpeta de cuarentena", _folder_row(self.quar, self))
        row = QHBoxLayout()
        det = QPushButton("Detectar automáticamente")
        self.det_lbl = QLabel("")
        self.det_lbl.setObjectName("Muted")
        det.clicked.connect(self._detect)
        row.addWidget(det)
        row.addWidget(self.det_lbl, 1)
        f.addRow("", row)

    def _detect(self) -> None:
        d = detect()
        if not d["client"]:
            self.det_lbl.setText("No encontré SoulseekQt ni Nicotine+. Elige las carpetas a mano.")
            return
        self.inbox.setText(d["inbox"])
        if d["incomplete"]:
            self.incomplete.setText(d["incomplete"])
        for s in d["shared"]:
            if s not in self.shared.items():
                self.shared.list.addItem(s)
        self.det_lbl.setText(f"Encontrado: {d['client']}")

    def _look(self, w: QWidget) -> None:
        f = self._form(w)
        self.theme = QComboBox()
        self.theme.addItems(["Aqua (azul)", "Graphite (gris)"])
        self.theme.setCurrentIndex(1 if self.s.theme == "graphite" else 0)
        f.addRow("Tema", self.theme)
        self.pin = QCheckBox("Fondo con rayas finas (pinstripe)")
        self.pin.setChecked(self.s.pinstripes)
        f.addRow("", self.pin)
        row = QHBoxLayout()
        self.logo_op = QSlider(Qt.Orientation.Horizontal)
        self.logo_op.setRange(0, 30)
        self.logo_op.setValue(int(self.s.logo_opacity))
        self.logo_op.setFixedWidth(180)
        lbl = QLabel(f"{self.logo_op.value()} %")
        lbl.setFixedWidth(40)
        self.logo_op.valueChanged.connect(lambda v: lbl.setText(f"{v} %" if v else "sin logo"))
        row.addWidget(self.logo_op)
        row.addWidget(lbl)
        row.addStretch(1)
        f.addRow("Logo de fondo", row)
        self.anim = QCheckBox("Animaciones suaves (barra lateral, cambios de pantalla, LCD, paneles…)")
        self.anim.setChecked(self.s.animations)
        f.addRow("", self.anim)
        self.font = QComboBox()
        options = [fonts.DEFAULT_UI] + fonts.eurostile_families()
        self.font.addItems(options)
        if self.s.font_family in options:
            self.font.setCurrentText(self.s.font_family)
        f.addRow("Tipografía", self.font)
        note = QLabel("Si tienes Eurostile o Eurostile Next instalada en Windows, aparece en esta lista.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        f.addRow("", note)
        self.native = QCheckBox("Usar el marco de ventana de Windows (al reiniciar)")
        self.native.setChecked(self.s.native_frame)
        f.addRow("", self.native)

    def _save(self) -> None:
        s = self.s
        s.mode = "copy" if self.mode.currentIndex() == 1 else "move"
        s.conflict = CONFLICTS[self.conflict.currentIndex()][0]
        s.simulate = self.simulate.isChecked()
        s.clean_empty = self.clean.isChecked()
        s.check_updates = self.updates.isChecked()
        s.template = self.template.text().strip() or DEFAULT_TEMPLATE
        s.discogs_token = self.token.text().strip()
        if s.discogs_token:
            s.tag_source = "discogs"
        s.roots = self.roots.items()
        s.whole_pc = self.whole.isChecked()
        s.min_audio_kb = self.min_kb.value()
        s.min_song_seconds = self.min_sec.value()
        s.add_dest_to_library = self.add_dest.isChecked()
        s.rescan_on_start = self.rescan.isChecked()
        s.inbox_dir = os.path.normpath(self.inbox.text().strip()) if self.inbox.text().strip() else ""
        s.incomplete_dir = os.path.normpath(self.incomplete.text().strip()) if self.incomplete.text().strip() else ""
        s.shared_dirs = self.shared.items()
        s.stable_seconds = self.stable.value()
        s.auto_apply_rules = self.auto.isChecked()
        s.check_inbox_quality = self.check_q.isChecked()
        s.block_fakes = self.block.isChecked()
        q = self.quar.text().strip()
        s.quarantine_dir = os.path.normpath(q) if q and os.path.normpath(q) != os.path.normpath(
            Settings().quarantine()) else ""
        s.theme = "graphite" if self.theme.currentIndex() == 1 else "aqua"
        s.pinstripes = self.pin.isChecked()
        s.logo_opacity = self.logo_op.value()
        s.animations = self.anim.isChecked()
        from . import motion
        motion.set_enabled(s.animations)
        s.font_family = self.font.currentText()
        s.native_frame = self.native.isChecked()
        s.save()
        self.accept()
