"""Cajones de DJ: lista de cajones (inteligentes y manuales), pistas con BPM/tono/energía,
ayuda de mezcla armónica, creación automática, exportar y volcar a carpetas."""
from __future__ import annotations

import os
import shutil

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton,
                               QSpinBox, QSplitter, QStackedWidget, QStyledItemDelegate, QTableView, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from ... import crates as C
from ... import musicinfo as MI
from ... import quality as Q
from ...models import LOSSLESS_EXT, Track
from .. import dragout, fonts, icons, util
from ..widgets import ActionBar, AquaDialog, EmptyState, HeaderBar, SectionLabel, primary, tidy_view

CRATE_ROLE = Qt.ItemDataRole.UserRole + 30


# ---------------------------------------------------------------------------
# Modelo de pistas
# ---------------------------------------------------------------------------
class CrateModel(QAbstractTableModel):
    COLS = ["#", "Título", "Artista", "BPM", "Tono", "Energía", "Género", "Año", "Formato", "Calidad"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tracks: list[Track] = []
        self.rows: dict[str, dict] = {}
        self.compat: set[str] = set()
        self.ref_bpm = 0.0

    def set_tracks(self, tracks, rows) -> None:
        self.beginResetModel()
        self.tracks, self.rows = tracks, rows
        self.compat, self.ref_bpm = set(), 0.0
        self.endResetModel()

    def info(self, t: Track) -> dict:
        return self.rows.get(os.path.normcase(t.path)) or {}

    def set_reference(self, t: Track | None) -> None:
        if t is None:
            self.compat, self.ref_bpm = set(), 0.0
        else:
            i = self.info(t)
            self.compat = set(MI.compatible(i.get("camelot") or "")) if i.get("camelot") else set()
            self.ref_bpm = float(i.get("bpm") or 0)
        if self.tracks:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.tracks) - 1, len(self.COLS) - 1))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.tracks)

    def columnCount(self, parent=QModelIndex()):
        return len(self.COLS)

    def headerData(self, s, o, role=Qt.ItemDataRole.DisplayRole):
        if o == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.COLS[s]
        return None

    def compatible(self, t: Track) -> bool:
        i = self.info(t)
        if not self.compat or (i.get("camelot") or "") not in self.compat:
            return False
        b = float(i.get("bpm") or 0)
        return not self.ref_bpm or not b or abs(b - self.ref_bpm) / self.ref_bpm <= 0.06

    def data(self, idx, role=Qt.ItemDataRole.DisplayRole):
        if not idx.isValid():
            return None
        t = self.tracks[idx.row()]
        i = self.info(t)
        c = idx.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if c == 0:
                return str(idx.row() + 1)
            if c == 1:
                return t.title or t.stem
            if c == 2:
                return t.artist or "—"
            if c == 3:
                b = i.get("bpm")
                return (f"{b:.1f}".rstrip("0").rstrip(".") if b else "")
            if c == 4:
                cam = i.get("camelot")
                return f"{cam}  {i.get('keyname') or ''}" if cam else ""
            if c == 5:
                return ""  # lo pinta EnergyDelegate
            if c == 6:
                return t.genre
            if c == 7:
                return t.year
            if c == 8:
                return t.fmt + (f" {t.bitrate}" if t.bitrate and t.ext.lower() not in LOSSLESS_EXT else "")
            lv = i.get("level")
            return {"malo": "Falso", "dudoso": "Sospechoso", "bueno": "Bien"}.get(lv, "")
        if role == ENERGY_ROLE and c == 5:
            return i.get("energy") or 0
        if role == Qt.ItemDataRole.BackgroundRole and self.compat and self.compatible(t):
            return QBrush(QColor("#DDF2D3"))
        if role == Qt.ItemDataRole.ForegroundRole:
            if c == 9:
                return QBrush(QColor({"malo": "#B3261E", "dudoso": "#9A6400"}.get(i.get("level"), "#2F7A1F")))
            if c == 5:
                return QBrush(QColor(theme_color()))
        if role == Qt.ItemDataRole.TextAlignmentRole and c in (0, 3):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ToolTipRole:
            return t.path
        return None


def theme_color() -> str:
    from .. import theme
    return theme.current["acc_bot"]


ENERGY_ROLE = Qt.ItemDataRole.UserRole + 31


class EnergyDelegate(QStyledItemDelegate):
    """Energía 1–10 como 10 segmentos (verde → amarillo → rojo), estilo vúmetro."""

    def paint(self, p, opt, idx):
        super().paint(p, opt, idx)
        e = idx.data(ENERGY_ROLE)
        if not e:
            return
        p.save()
        r = opt.rect
        w, gap, h = 5, 2, 9
        x0 = r.x() + 6
        y = r.center().y() - h // 2
        for k in range(10):
            on = k < e
            col = "#4CAF50" if k < 5 else ("#E0B000" if k < 8 else "#D9443A")
            p.fillRect(x0 + k * (w + gap), y, w, h, QColor(col) if on else QColor(0, 0, 0, 28))
        p.restore()


# ---------------------------------------------------------------------------
# Diálogos
# ---------------------------------------------------------------------------
class SmartCrateDialog(AquaDialog):
    def __init__(self, parent, app, crate: dict | None = None, folder: str = "", smart: bool = True):
        title = ("Cajón inteligente" if smart else "Cajón") if crate is None else "Editar cajón"
        super().__init__(title, parent)
        self.app = app
        self.smart = smart if crate is None else bool(crate["smart"])
        r = C.Rules.from_json(crate["rules"]) if crate and crate["smart"] else C.Rules()
        self.setFixedWidth(560)
        f = QFormLayout(self.body)
        f.setContentsMargins(20, 16, 20, 14)
        f.setVerticalSpacing(8)
        f.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.name = QLineEdit(crate["name"] if crate else "")
        self.name.setPlaceholderText("Peak time, Warm up, Dubstep 140…")
        f.addRow("Nombre", self.name)
        self.folder = QComboBox()
        self.folder.setEditable(True)
        folders = sorted({c["folder"] for c in C.list_crates(app.db) if c["folder"]})
        self.folder.addItems(["", *folders])
        self.folder.setCurrentText(crate["folder"] if crate else folder)
        f.addRow("Carpeta", self.folder)
        self.count = QLabel("")
        self.count.setObjectName("Muted")
        if self.smart:
            def spin(lo, hi, val, suffix=""):
                s = QSpinBox()
                s.setRange(lo, hi)
                s.setValue(int(val))
                s.setSuffix(suffix)
                s.setFixedWidth(90)
                s.setSpecialValueText("—")
                s.valueChanged.connect(self._changed)
                return s
            row = QHBoxLayout()
            self.bmin, self.bmax = spin(0, 250, r.bpm_min), spin(0, 250, r.bpm_max)
            row.addWidget(self.bmin)
            row.addWidget(QLabel("a"))
            row.addWidget(self.bmax)
            row.addStretch(1)
            f.addRow("BPM", row)
            self.keys = QLineEdit(", ".join(r.keys))
            self.keys.setPlaceholderText("Camelot, p. ej. 8A, 9A (vacío = cualquiera)")
            self.keys.textChanged.connect(self._changed)
            f.addRow("Tono", self.keys)
            self.compat = QLineEdit(r.compatible_with)
            self.compat.setPlaceholderText("p. ej. 8A → mezcla con 8A, 7A, 9A y 8B")
            self.compat.textChanged.connect(self._changed)
            f.addRow("Compatible con", self.compat)
            self.genres = QLineEdit(", ".join(r.genres))
            self.genres.setPlaceholderText("house, techno… (contiene alguno)")
            self.genres.textChanged.connect(self._changed)
            f.addRow("Género", self.genres)
            self.artist = QLineEdit(r.artist)
            self.artist.textChanged.connect(self._changed)
            f.addRow("Artista contiene", self.artist)
            row2 = QHBoxLayout()
            self.ymin, self.ymax = spin(0, 2100, r.year_min), spin(0, 2100, r.year_max)
            row2.addWidget(self.ymin)
            row2.addWidget(QLabel("a"))
            row2.addWidget(self.ymax)
            row2.addStretch(1)
            f.addRow("Año", row2)
            row3 = QHBoxLayout()
            self.emin, self.emax = spin(0, 10, r.energy_min), spin(0, 10, r.energy_max)
            row3.addWidget(self.emin)
            row3.addWidget(QLabel("a"))
            row3.addWidget(self.emax)
            row3.addStretch(1)
            f.addRow("Energía (1–10)", row3)
            self.formats = QComboBox()
            self.formats.addItems(["Cualquier formato", "Solo sin pérdida (FLAC, WAV, AIFF)", "Solo MP3 / AAC"])
            self.formats.setCurrentIndex({"": 0, "lossless": 1, "lossy": 2}.get(r.formats, 0))
            self.formats.currentIndexChanged.connect(self._changed)
            f.addRow("Formato", self.formats)
            self.days = spin(0, 3650, r.added_days, " días")
            f.addRow("Llegados en los últimos", self.days)
            self.folder_rule = QLineEdit(r.folder)
            self.folder_rule.setPlaceholderText("parte de la ruta, p. ej. Soulseek")
            self.folder_rule.textChanged.connect(self._changed)
            f.addRow("La carpeta contiene", self.folder_rule)
            self.fakes = QCheckBox("Excluir FLAC/320 falsos")
            self.fakes.setChecked(r.exclude_fakes)
            self.fakes.toggled.connect(self._changed)
            f.addRow("", self.fakes)
            row4 = QHBoxLayout()
            self.sort = QComboBox()
            self.sort.addItems(["BPM", "Tono (Camelot)", "Energía", "Artista", "Recién llegados"])
            self.sort.setCurrentIndex(["bpm", "key", "energy", "artist", "added"].index(r.sort)
                                      if r.sort in ("bpm", "key", "energy", "artist", "added") else 0)
            self.limit = spin(0, 5000, r.limit, " pistas")
            row4.addWidget(self.sort)
            row4.addWidget(QLabel("máximo"))
            row4.addWidget(self.limit)
            row4.addStretch(1)
            f.addRow("Ordenar por", row4)
            f.addRow("", self.count)
        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        ok = primary(QPushButton("Guardar"))
        ok.clicked.connect(self._ok)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        f.addRow(btns)
        self._t = QTimer(self)
        self._t.setSingleShot(True)
        self._t.timeout.connect(self._update_count)
        if self.smart:
            self._update_count()

    def rules(self) -> C.Rules:
        def lst(s: str) -> list[str]:
            return [x.strip() for x in s.replace(";", ",").split(",") if x.strip()]
        return C.Rules(
            bpm_min=self.bmin.value(), bpm_max=self.bmax.value(), keys=[k.upper() for k in lst(self.keys.text())],
            compatible_with=self.compat.text().strip().upper(), genres=lst(self.genres.text()),
            artist=self.artist.text().strip(), year_min=self.ymin.value(), year_max=self.ymax.value(),
            energy_min=self.emin.value(), energy_max=self.emax.value(),
            formats=["", "lossless", "lossy"][self.formats.currentIndex()], exclude_fakes=self.fakes.isChecked(),
            added_days=self.days.value(), folder=self.folder_rule.text().strip(), limit=self.limit.value(),
            sort=["bpm", "key", "energy", "artist", "added"][self.sort.currentIndex()],
        )

    def _changed(self, *_):
        self._t.start(250)

    def _update_count(self):
        cat = self.app.catalog
        if cat is None:
            return
        rows = Q.load_rows(self.app.db, with_fp=False)
        n = len(C.evaluate(cat, rows, self.rules(), [self.app.settings.quarantine()]))
        self.count.setText(f"Ahora mismo coinciden {util.plural(n, 'canción', 'canciones')}. "
                           "El cajón se actualiza solo cuando llega música nueva.")

    def _ok(self):
        if self.name.text().strip():
            self.accept()


class AutoDialog(AquaDialog):
    def __init__(self, parent):
        super().__init__("Cajones automáticos", parent)
        self.setFixedWidth(500)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(8)
        info = QLabel("Cajón crea cajones inteligentes con tu biblioteca analizada. Se actualizan solos cuando "
                      "llega música nueva.")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.bpm = QCheckBox("Por BPM (70–94, 95–114, 115–121, 122–125, 126–129, 130–134, 135–141, 142–159, 160–180)")
        self.key = QCheckBox("Por tono, en notación Camelot (1A … 12B) para mezclar en armonía")
        self.genre = QCheckBox("Por género (según las etiquetas)")
        self.special = QCheckBox("Especiales: recién llegados, sin pérdida, energía alta y para calentar")
        for c in (self.bpm, self.key, self.genre, self.special):
            c.setChecked(True)
            lay.addWidget(c)
        row = QHBoxLayout()
        row.addWidget(QLabel("Solo cajones con al menos"))
        self.min = QSpinBox()
        self.min.setRange(1, 100)
        self.min.setValue(3)
        self.min.setSuffix(" canciones")
        self.min.setFixedWidth(130)
        row.addWidget(self.min)
        row.addStretch(1)
        lay.addLayout(row)
        self.replace = QCheckBox("Sustituir los cajones automáticos anteriores (los tuyos no se tocan)")
        self.replace.setChecked(True)
        lay.addWidget(self.replace)
        btns = QHBoxLayout()
        btns.addStretch(1)
        c = QPushButton("Cancelar")
        c.clicked.connect(self.reject)
        ok = primary(QPushButton("Crear cajones"))
        ok.clicked.connect(self.accept)
        btns.addWidget(c)
        btns.addWidget(ok)
        lay.addLayout(btns)

    def options(self) -> C.AutoOptions:
        return C.AutoOptions(self.bpm.isChecked(), self.key.isChecked(), self.genre.isChecked(),
                             self.special.isChecked(), self.min.value(), self.replace.isChecked())


class DumpDialog(AquaDialog):
    """Volcar cajones a carpetas reales (USB para los CDJ, disco externo...)."""

    def __init__(self, parent, crates: list[dict], counts: dict[int, int], preselect: set[int], last_dest: str):
        super().__init__("Volcar cajones a carpetas", parent)
        self.setFixedWidth(560)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(8)
        info = QLabel("Se copia cada cajón a su carpeta (Carpeta\\Cajón\\). Tus originales no se tocan y se "
                      "puede deshacer desde el Historial.")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.list = QListWidget()
        self.list.setAlternatingRowColors(True)
        self.list.setMinimumHeight(200)
        for c in crates:
            it = QListWidgetItem(f"{c['folder'] + ' › ' if c['folder'] else ''}{c['name']}  ({counts.get(c['id'], 0)})")
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if c["id"] in preselect else Qt.CheckState.Unchecked)
            it.setData(Qt.ItemDataRole.UserRole, c["id"])
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Destino"))
        self.dest = QLineEdit(last_dest)
        self.dest.setPlaceholderText("p. ej. E:\\ (tu USB) o D:\\Sets")
        pick = QPushButton("Elegir…")
        pick.clicked.connect(self._pick)
        row.addWidget(self.dest, 1)
        row.addWidget(pick)
        lay.addLayout(row)
        self.prefix = QCheckBox("Poner BPM y tono delante del nombre («124 8A - Artista - Título»)")
        self.prefix.setChecked(True)
        lay.addWidget(self.prefix)
        self.playlist = QCheckBox("Crear una lista .m3u8 dentro de cada carpeta (no se deshace con Ctrl+Z)")
        lay.addWidget(self.playlist)
        btns = QHBoxLayout()
        btns.addStretch(1)
        c = QPushButton("Cancelar")
        c.clicked.connect(self.reject)
        ok = primary(QPushButton("Volcar"))
        ok.clicked.connect(self._ok)
        btns.addWidget(c)
        btns.addWidget(ok)
        lay.addLayout(btns)

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, "Destino (USB, disco…)", self.dest.text())
        if d:
            self.dest.setText(os.path.normpath(d))

    def _ok(self):
        if self.dest.text().strip() and self.selected():
            self.accept()

    def selected(self) -> list[int]:
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked]


class USBDialog(AquaDialog):
    """Preparar un USB para los CDJ: equipo, cajones, conversión y sincronización."""

    def __init__(self, parent, app, crates: list[dict], counts: dict[int, int], preselect: set[int]):
        from ... import usb as U
        super().__init__("Preparar USB para CDJ", parent)
        self.app = app
        self.U = U
        s = app.settings
        self.setFixedWidth(600)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(8)
        f = QFormLayout()
        f.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row = QHBoxLayout()
        self.drive = QComboBox()
        self.drive.setMinimumWidth(320)
        self._drives = U.external_drives()
        for d in self._drives:
            label = f"{d['root']}  {d['label'] or 'USB'}  ·  {d['fs'] or '?'}  ·  {util.size(d['free'])} libres"
            self.drive.addItem(label, d["root"])
        if s.usb_dest and s.usb_dest not in [d["root"] for d in self._drives]:
            self.drive.addItem(s.usb_dest, s.usb_dest)
        if s.usb_dest:
            i = self.drive.findData(s.usb_dest)
            if i >= 0:
                self.drive.setCurrentIndex(i)
        other = QPushButton("Otra carpeta…")
        other.clicked.connect(self._pick)
        row.addWidget(self.drive, 1)
        row.addWidget(other)
        f.addRow("USB", row)
        self.profile = QComboBox()
        for p in U.PROFILES:
            self.profile.addItem(p.name, p.key)
        i = self.profile.findData(s.usb_profile)
        self.profile.setCurrentIndex(i if i >= 0 else 1)
        f.addRow("Tu equipo", self.profile)
        self.target = QComboBox()
        self.target.addItem("AIFF (sin pérdida, con etiquetas y carátula)", "aiff")
        self.target.addItem("WAV (sin pérdida)", "wav")
        self.target.addItem("MP3 320 (ocupa menos)", "mp3")
        i = self.target.findData(s.usb_target)
        self.target.setCurrentIndex(i if i >= 0 else 0)
        f.addRow("Lo que no lea, en", self.target)
        lay.addLayout(f)
        self.list = QListWidget()
        self.list.setAlternatingRowColors(True)
        self.list.setMinimumHeight(170)
        for c in crates:
            it = QListWidgetItem(f"{c['folder'] + ' › ' if c['folder'] else ''}{c['name']}  ({counts.get(c['id'], 0)})")
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            on = c["id"] in preselect or (not preselect and c["id"] in s.usb_crates)
            it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            it.setData(Qt.ItemDataRole.UserRole, c["id"])
            self.list.addItem(it)
        lay.addWidget(SectionLabel("Cajones que van al USB"))
        lay.addWidget(self.list, 1)
        self.prefix = QCheckBox("BPM y tono delante del nombre («124 8A - Artista - Título»)")
        self.prefix.setChecked(s.usb_prefix)
        self.tags = QCheckBox("Escribir BPM y tono dentro de las copias (los CDJ y rekordbox los leen)")
        self.tags.setChecked(True)
        self.remove = QCheckBox("Quitar del USB lo que ya no esté en estos cajones (solo lo que puso Cajón)")
        self.remove.setChecked(True)
        self.extras = QCheckBox("Crear listas .m3u8 y un rekordbox.xml con las rutas del USB")
        self.extras.setChecked(True)
        for w in (self.prefix, self.tags, self.remove, self.extras):
            lay.addWidget(w)
        note = QLabel("Tus originales no se tocan. La primera vez se copia todo; las siguientes, solo lo nuevo.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        btns = QHBoxLayout()
        btns.addStretch(1)
        c = QPushButton("Cancelar")
        c.clicked.connect(self.reject)
        ok = primary(QPushButton("Preparar USB"))
        ok.clicked.connect(self._ok)
        btns.addWidget(c)
        btns.addWidget(ok)
        lay.addLayout(btns)

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, "USB o carpeta", self.drive.currentData() or "")
        if d:
            d = os.path.normpath(d)
            self.drive.addItem(d, d)
            self.drive.setCurrentIndex(self.drive.count() - 1)

    def _ok(self):
        if self.drive.currentData() and self.selected():
            self.accept()

    def selected(self) -> list[int]:
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked]

    def options(self):
        return self.U.Options(profile=self.profile.currentData(), target=self.target.currentData(),
                              prefix=self.prefix.isChecked(), write_tags=self.tags.isChecked(),
                              remove_old=self.remove.isChecked(), playlists=self.extras.isChecked(),
                              rekordbox=self.extras.isChecked())


# ---------------------------------------------------------------------------
# Vista
# ---------------------------------------------------------------------------
class CratesView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.crates: list[dict] = []
        self.contents: dict[int, list[Track]] = {}
        self.rows: dict[str, dict] = {}
        self.current: dict | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Cajones"))
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        hb.lay.addSpacing(8)
        hb.lay.addWidget(self.summary)
        hb.lay.addStretch(1)
        new = QPushButton("Nuevo cajón")
        m = QMenu(new)
        m.addAction("Cajón inteligente (por reglas)…", lambda: self.new_crate(True))
        m.addAction("Cajón normal (eliges tú las canciones)…", lambda: self.new_crate(False))
        new.setMenu(m)
        hb.lay.addWidget(new)
        auto = primary(QPushButton("Crear automáticos…"))
        auto.clicked.connect(self.auto)
        hb.lay.addWidget(auto)
        exp = QPushButton("Exportar")
        em = QMenu(exp)
        em.addAction("A Rekordbox (XML)…", lambda: self.app.export_crates("rekordbox", self._export_ids()))
        em.addAction("A Traktor (NML)…", lambda: self.app.export_crates("traktor", self._export_ids()))
        em.addAction("A Serato (crates)", lambda: self.app.export_crates("serato", self._export_ids()))
        em.addAction("Listas M3U8 (VirtualDJ, Engine DJ, djay…)…",
                     lambda: self.app.export_crates("m3u", self._export_ids()))
        exp.setMenu(em)
        hb.lay.addWidget(exp)
        usb = primary(QPushButton("Preparar USB…"))
        usb.setToolTip("Lleva los cajones a un USB listo para tus CDJ: convierte lo que no lean, escribe BPM y tono, "
                       "y la próxima vez solo copia lo nuevo.")
        usb.clicked.connect(self.prepare_usb)
        hb.lay.addWidget(usb)
        dump = QPushButton("Volcar a carpetas…")
        dump.setToolTip("Copia los cajones a carpetas reales: un USB para los CDJ, un disco externo…")
        dump.clicked.connect(self.dump)
        hb.lay.addWidget(dump)
        lay.addWidget(hb)

        self.stack = QStackedWidget()
        self.empty = EmptyState("crates", "Tus cajones de DJ",
                                "Agrupa tu música por BPM, tono (Camelot), género o energía con cajones inteligentes "
                                "que se actualizan solos. Luego expórtalos a Rekordbox, Traktor o Serato, o vuélcalos "
                                "a un USB en carpetas.")
        b = self.empty.add_button("Crear cajones automáticos", True)
        b.clicked.connect(self.auto)
        b2 = self.empty.add_button("Nuevo cajón inteligente…")
        b2.clicked.connect(lambda: self.new_crate(True))
        self.stack.addWidget(self.empty)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Cajón", ""])
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().resizeSection(1, 48)
        self.tree.setAlternatingRowColors(True)
        tidy_view(self.tree)
        self.tree.itemSelectionChanged.connect(self._crate_selected)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.itemDoubleClicked.connect(lambda it, c: self.edit())
        split.addWidget(self.tree)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        ih = QWidget()
        ih.setObjectName("Pinstripe")
        ih.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        il = QHBoxLayout(ih)
        il.setContentsMargins(12, 6, 10, 6)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.title = QLabel("")
        self.title.setFont(fonts.ui_font(15, QFont.Weight.DemiBold))
        self.rules_lbl = QLabel("")
        self.rules_lbl.setObjectName("Muted")
        col.addWidget(self.title)
        col.addWidget(self.rules_lbl)
        il.addLayout(col, 1)
        self.edit_btn = QPushButton("Editar…")
        self.edit_btn.clicked.connect(self.edit)
        self.del_btn = QPushButton("Eliminar")
        self.del_btn.clicked.connect(self.delete)
        il.addWidget(self.edit_btn)
        il.addWidget(self.del_btn)
        rl.addWidget(ih)
        self.model = CrateModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        dragout.enable(self.table, lambda i: self.model.tracks[i.row()].path)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(19)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setHighlightSections(False)
        for i, w in enumerate((34, 220, 160, 54, 74, 76, 100, 48, 74)):
            self.table.setColumnWidth(i, w)
        tidy_view(self.table)
        self.table.setItemDelegateForColumn(5, EnergyDelegate(self.table))
        self.table.selectionModel().currentRowChanged.connect(self._track_selected)
        self.table.doubleClicked.connect(lambda idx: self._play(idx.row()))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        QShortcut(QKeySequence(Qt.Key.Key_Space), self.table, activated=lambda: self._play(self.table.currentIndex().row()),
                  context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key.Key_Delete), self.table, activated=self._remove_selected,
                  context=Qt.ShortcutContext.WidgetShortcut)
        rl.addWidget(self.table, 1)
        ab = ActionBar()
        self.hint = QLabel("Selecciona una canción y se marcan en verde las que mezclan en armonía (tono compatible "
                           "y ±6 % de BPM).")
        self.hint.setObjectName("Muted")
        ab.lay.addWidget(self.hint, 1)
        lay_add = QPushButton("Añadir canciones…")
        lay_add.setToolTip("Ve a «Toda la música» o a un barrido y usa clic derecho → Añadir a cajón.")
        lay_add.clicked.connect(lambda: self.app.go("library"))
        self.add_btn = lay_add
        ab.lay.addWidget(lay_add)
        rl.addWidget(ab)
        split.addWidget(right)
        split.setSizes([260, 900])
        split.setStretchFactor(1, 1)
        self.stack.addWidget(split)
        lay.addWidget(self.stack, 1)

    # ------------------------------------------------------------------
    def load(self, select_id: int | None = None) -> None:
        cat = self.app.catalog
        db = self.app.db
        if cat is None:
            return
        crates = C.list_crates(db)
        excl = [self.app.settings.quarantine()]
        keep = select_id if select_id is not None else (self.current["id"] if self.current else None)

        def job(progress, cancel):
            rows = Q.load_rows(db, with_fp=False)
            return rows, {c["id"]: C.crate_tracks(db, cat, rows, c, excl) for c in crates}

        def done(r):
            self.rows, self.contents = r
            self.crates = crates
            self._fill_tree(keep)
        self.app.runner.run(job, done)

    def _fill_tree(self, keep: int | None) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        folders: dict[str, QTreeWidgetItem] = {}
        target = None
        bold = fonts.ui_font(12, QFont.Weight.DemiBold)
        for c in self.crates:
            parent = None
            if c["folder"]:
                parent = folders.get(c["folder"])
                if parent is None:
                    parent = QTreeWidgetItem([c["folder"], ""])
                    parent.setIcon(0, icons.icon("folder", 16))
                    parent.setFont(0, bold)
                    parent.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    self.tree.addTopLevelItem(parent)
                    folders[c["folder"]] = parent
            n = len(self.contents.get(c["id"], []))
            it = QTreeWidgetItem([c["name"], str(n)])
            it.setIcon(0, icons.icon("rules" if c["smart"] else "crates", 16))
            it.setData(0, CRATE_ROLE, c["id"])
            it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it.setForeground(1, QBrush(QColor("#7A7A7A")))
            it.setToolTip(0, C.Rules.from_json(c["rules"]).summary() if c["smart"] else "Cajón normal")
            (parent.addChild(it) if parent else self.tree.addTopLevelItem(it))
            if keep == c["id"]:
                target = it
        self.tree.expandAll()
        self.tree.blockSignals(False)
        self.stack.setCurrentIndex(1 if self.crates else 0)
        total = sum(len(v) for v in self.contents.values())
        self.summary.setText(f"{util.plural(len(self.crates), 'cajón', 'cajones')}")
        self.app.sidebar.set_badge("crates", len(self.crates))
        if target is None and self.crates:
            target = self._first_item()
        if target is not None:
            self.tree.setCurrentItem(target)
        else:
            self._show_crate(None)

    def _first_item(self):
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.data(0, CRATE_ROLE) is not None:
                return top
            if top.childCount():
                return top.child(0)
        return None

    def _crate_selected(self) -> None:
        it = self.tree.currentItem()
        cid = it.data(0, CRATE_ROLE) if it else None
        self._show_crate(next((c for c in self.crates if c["id"] == cid), None))

    def _show_crate(self, c: dict | None) -> None:
        self.current = c
        if c is None:
            self.title.setText("")
            self.rules_lbl.setText("")
            self.model.set_tracks([], self.rows)
            self.edit_btn.setEnabled(False)
            self.del_btn.setEnabled(False)
            return
        tracks = self.contents.get(c["id"], [])
        self.title.setText(c["name"])
        rules = C.Rules.from_json(c["rules"]).summary() if c["smart"] else "Cajón normal · añade canciones con clic derecho → Añadir a cajón"
        bpms = [float(self.rows.get(os.path.normcase(t.path), {}).get("bpm") or 0) for t in tracks]
        bpms = [b for b in bpms if b]
        extra = f"   ·   {util.plural(len(tracks), 'canción', 'canciones')}"
        if bpms:
            extra += f" · {min(bpms):.0f}–{max(bpms):.0f} BPM"
        self.rules_lbl.setText(("Inteligente: " if c["smart"] else "") + rules + extra)
        self.model.set_tracks(tracks, self.rows)
        self.edit_btn.setEnabled(True)
        self.del_btn.setEnabled(True)
        self.add_btn.setVisible(not c["smart"])

    def _track_selected(self, cur, _prev) -> None:
        t = self.model.tracks[cur.row()] if cur.isValid() and cur.row() < len(self.model.tracks) else None
        self.model.set_reference(t)
        if t is not None:
            i = self.model.info(t)
            cam = i.get("camelot")
            if cam:
                self.hint.setText(f"«{t.title or t.stem}» está en {cam} ({i.get('keyname')}), "
                                  f"{(i.get('bpm') or 0):.0f} BPM · mezcla en armonía con {', '.join(MI.compatible(cam))} "
                                  "(en verde)")
            else:
                self.hint.setText("Esta canción aún no está analizada: ve a Herramientas → Calidad → Analizar.")

    def _play(self, row: int) -> None:
        if 0 <= row < len(self.model.tracks):
            self.app.play(self.model.tracks[row].path)

    def _selected_tracks(self) -> list[Track]:
        return [self.model.tracks[i.row()] for i in self.table.selectionModel().selectedRows()]

    def _remove_selected(self) -> None:
        c = self.current
        if c and not c["smart"]:
            C.remove_from_crate(self.app.db, c["id"], [t.path for t in self._selected_tracks()])
            self.load()

    def _table_menu(self, pos) -> None:
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        t = self.model.tracks[idx.row()]
        m = QMenu(self)
        m.addAction("Escuchar", lambda: self.app.play(t.path))
        m.addAction("Ver espectro", lambda: self.app.analyze_quality(t.path))
        i = self.model.info(t)
        if i.get("camelot"):
            cam, bpm = i["camelot"], float(i.get("bpm") or 0)
            m.addAction(f"Nuevo cajón: compatibles con {cam}",
                        lambda: self._new_compatible(cam, bpm, t))
        self.app.crate_menu(m, [x.path for x in (self._selected_tracks() or [t])])
        if self.current and not self.current["smart"]:
            m.addAction("Quitar del cajón", self._remove_selected)
        m.addAction("Mostrar en el Explorador", lambda: util.reveal(t.path))
        m.addSeparator()
        sel = [x.path for x in (self._selected_tracks() or [t])]
        m.addAction("Eliminar archivo… (a la papelera)", lambda: self.app.delete_files(sel))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _new_compatible(self, cam: str, bpm: float, t: Track) -> None:
        r = C.Rules(compatible_with=cam, sort="bpm")
        if bpm:
            r.bpm_min, r.bpm_max = int(bpm * 0.94), int(bpm * 1.06 + 0.5)
        cid = C.save_crate(self.app.db, f"Mezcla con {t.title or t.stem}"[:60], "Mezclas", True, r)
        self.load(cid)

    def _tree_menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        m = QMenu(self)
        if it is not None and it.data(0, CRATE_ROLE) is not None:
            m.addAction("Editar…", self.edit)
            m.addAction("Duplicar", self.duplicate)
            m.addAction("Eliminar", self.delete)
            m.addSeparator()
            m.addAction("Volcar a carpeta…", self.dump)
        m.addAction("Nuevo cajón inteligente…", lambda: self.new_crate(True))
        m.addAction("Nuevo cajón normal…", lambda: self.new_crate(False))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _export_ids(self) -> list[int] | None:
        return [self.current["id"]] if self.current else None

    # ------------------------------------------------------------------ acciones
    def new_crate(self, smart: bool, paths: list[str] | None = None) -> int | None:
        folder = self.current["folder"] if self.current and not self.current.get("auto") else ""
        dlg = SmartCrateDialog(self.window(), self.app, None, folder, smart)
        if not dlg.exec():
            return None
        cid = C.save_crate(self.app.db, dlg.name.text().strip(), dlg.folder.currentText().strip(), smart,
                           dlg.rules() if smart else None)
        if paths:
            C.add_to_crate(self.app.db, cid, paths)
        self.load(cid)
        return cid

    def edit(self) -> None:
        c = self.current
        if not c:
            return
        dlg = SmartCrateDialog(self.window(), self.app, c)
        if dlg.exec():
            C.save_crate(self.app.db, dlg.name.text().strip(), dlg.folder.currentText().strip(), bool(c["smart"]),
                         dlg.rules() if c["smart"] else None, auto=False, crate_id=c["id"])
            self.load(c["id"])

    def duplicate(self) -> None:
        c = self.current
        if not c:
            return
        cid = C.save_crate(self.app.db, c["name"] + " (copia)", c["folder"] if not c["auto"] else "",
                           bool(c["smart"]), C.Rules.from_json(c["rules"]) if c["smart"] else None)
        if not c["smart"]:
            C.add_to_crate(self.app.db, cid, C.crate_paths(self.app.db, c["id"]))
        self.load(cid)

    def delete(self) -> None:
        c = self.current
        if c and self.app.sheet(f"¿Eliminar el cajón «{c['name']}»?", "Solo se borra el cajón: tus canciones no se tocan.",
                                ["Cancelar", "Eliminar"], "Eliminar", "Cancelar", icon="crates") == "Eliminar":
            C.delete_crate(self.app.db, c["id"])
            self.current = None
            self.load()

    def auto(self) -> None:
        cat = self.app.catalog
        if cat is None:
            return
        pend = Q.pending(cat.audio, Q.load_rows(self.app.db, with_fp=False))
        if pend and Q.available():
            ans = self.app.sheet(f"Hay {util.plural(len(pend), 'canción', 'canciones')} sin BPM ni tono",
                                 "Para hacer cajones por BPM, tono y energía, Cajón tiene que analizar cada canción "
                                 "una vez (puedes seguir usando la app mientras tanto).",
                                 ["Cancelar", "Crear con lo que hay", "Analizar y crear"], "Analizar y crear",
                                 "Cancelar", icon="crates")
            if ans == "Cancelar":
                return
            if ans == "Analizar y crear":
                self.app.run_quality(then=self.auto)
                return
        dlg = AutoDialog(self.window())
        if not dlg.exec():
            return
        opt = dlg.options()
        rows = Q.load_rows(self.app.db, with_fp=False)
        n = C.create_auto(self.app.db, cat, rows, opt)
        self.app.lcd_flash("Cajones", f"{util.plural(n, 'cajón creado', 'cajones creados')}", 6000)
        self.current = None
        self.load()

    def prepare_usb(self) -> None:
        if not self.crates:
            self.app.sheet("Primero crea algún cajón", "Pulsa «Crear automáticos…» o «Nuevo cajón».", ["Vale"], "Vale",
                           icon="crates")
            return
        pre = {self.current["id"]} if self.current else set()
        counts = {k: len(v) for k, v in self.contents.items()}
        dlg = USBDialog(self.window(), self.app, self.crates, counts, pre)
        if not dlg.exec():
            return
        s = self.app.settings
        s.usb_dest = dlg.drive.currentData()
        s.usb_profile = dlg.profile.currentData()
        s.usb_target = dlg.target.currentData()
        s.usb_prefix = dlg.prefix.isChecked()
        s.usb_crates = dlg.selected()
        s.save()
        self.app.sync_usb(dlg.selected(), s.usb_dest, dlg.options())

    def dump(self) -> None:
        if not self.crates:
            return
        pre = {self.current["id"]} if self.current else set()
        counts = {k: len(v) for k, v in self.contents.items()}
        dlg = DumpDialog(self.window(), self.crates, counts, pre, self.app.settings.dump_dest)
        if not dlg.exec():
            return
        ids = dlg.selected()
        self.app.settings.dump_dest = dlg.dest.text().strip()
        self.app.settings.save()
        self.app.dump_crates(ids, dlg.dest.text().strip(), dlg.prefix.isChecked(), dlg.playlist.isChecked())
