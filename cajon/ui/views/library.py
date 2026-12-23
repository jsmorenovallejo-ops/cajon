"""Toda la música / Sin etiquetas: tabla rápida para 100.000+ pistas."""
from __future__ import annotations

import os

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QLabel, QMenu, QPushButton, QStyledItemDelegate,
                               QTableView, QVBoxLayout, QWidget)

from ... import crates as C
from ... import normalize as N
from ...models import Track
from .. import dragout, icons, util
from ..widgets import HeaderBar, SectionLabel, tidy_view

COLS = ["Nombre", "Artista", "Curada", "Cajones", "BPM", "Tono", "Álbum", "Año", "Formato", "kbps", "Duración",
        "Ubicación"]
NAME, ARTIST, CURATED, CRATES, BPM, KEY, ALBUM, YEAR, FORMAT, KBPS, LENGTH, FOLDER = range(len(COLS))


class TrackModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.all: list[Track] = []
        self.rows: list[Track] = []
        self._hay: list[str] | None = None
        self.info: dict[str, dict] = {}
        self.manual: dict[str, list[str]] = {}   # cajones y sets donde la pusiste tú → «curada»
        self.smart: dict[str, list[str]] = {}    # cajones inteligentes cuyas reglas cumple
        self.sort_col = ARTIST
        self.sort_order = Qt.SortOrder.AscendingOrder

    def set_tracks(self, tracks: list[Track]) -> None:
        self.beginResetModel()
        self.all = tracks
        self._hay = None
        self.rows = list(tracks)
        self._sort()
        self.endResetModel()

    def filter(self, text: str) -> None:
        self.beginResetModel()
        words = N.tokens(text)
        if not words:
            self.rows = list(self.all)
        else:
            if self._hay is None:
                self._hay = [" ".join(N.tokens(f"{t.title} {t.stem} {t.artist} {t.albumartist} {t.album} "
                                               f"{os.path.basename(t.dir)}")) for t in self.all]
            self.rows = [t for t, h in zip(self.all, self._hay) if all(w in h for w in words)]
        self._sort()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLS[section]
        return None

    def _i(self, t: Track) -> dict:
        return self.info.get(os.path.normcase(t.path)) or {}

    def curated(self, t: Track) -> bool:
        return os.path.normcase(t.path) in self.manual

    def crates_of(self, t: Track) -> tuple[list[str], list[str]]:
        """(donde la pusiste tú, donde entra por reglas)."""
        k = os.path.normcase(t.path)
        return self.manual.get(k, []), self.smart.get(k, [])

    def set_members(self, manual: dict | None = None, smart: dict | None = None) -> None:
        """Actualiza Curada y Cajones sin perder la selección ni la posición de la lista."""
        if manual is not None:
            self.manual = manual
        if smart is not None:
            self.smart = smart
        if self.rows:
            self.dataChanged.emit(self.index(0, CURATED), self.index(len(self.rows) - 1, CRATES))

    def _value(self, t: Track, col: int):
        if col == NAME:
            return t.title or t.stem
        if col == ARTIST:
            return t.artist or t.albumartist
        if col == CURATED:
            return ""  # va con icono
        if col == CRATES:
            mine, rules = self.crates_of(t)
            return ", ".join(x.rsplit(" › ", 1)[-1] for x in mine + rules)  # la carpeta, en el aviso al pasar el ratón
        if col == BPM:
            b = self._i(t).get("bpm")
            return f"{b:.1f}".rstrip("0").rstrip(".") if b else ""
        if col == KEY:
            i = self._i(t)
            return f"{i['camelot']}  {i.get('keyname') or ''}" if i.get("camelot") else ""
        if col == ALBUM:
            return t.album
        if col == YEAR:
            return t.year
        if col == FORMAT:
            return t.fmt
        if col == KBPS:
            return t.bitrate or ""
        if col == LENGTH:
            return util.duration(t.duration)
        return t.dir

    def _crates_tip(self, t: Track) -> str:
        mine, rules = self.crates_of(t)
        out = ["Curada: la has añadido tú a", *(f"  • {x}" for x in mine)] if mine else \
            ["Sin curar: no la has añadido a ningún cajón ni set"]
        if rules:
            out += ["Entra sola, por sus reglas, en", *(f"  • {x}" for x in rules)]
        return "\n".join(out)

    def data(self, idx, role=Qt.ItemDataRole.DisplayRole):
        if not idx.isValid():
            return None
        t = self.rows[idx.row()]
        c = idx.column()
        if role == Qt.ItemDataRole.DisplayRole:
            v = self._value(t, c)
            return str(v) if v != "" else ""
        if role == Qt.ItemDataRole.DecorationRole and c == CURATED and self.curated(t):
            return icons.icon("check", 16)
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._crates_tip(t) if c in (CURATED, CRATES) else t.path
        if role == Qt.ItemDataRole.TextAlignmentRole and c in (BPM, YEAR, KBPS, LENGTH):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole:
            if c == ARTIST and not (t.artist or t.albumartist):
                return QBrush(QColor("#A0A0A0"))
            if c == CRATES and not self.curated(t):
                return QBrush(QColor("#808080"))  # solo por reglas: más apagado que lo que añades tú
        return None

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        self.layoutAboutToBeChanged.emit()
        # la selección va con la canción, no con el número de fila
        old = self.persistentIndexList()
        tracks = [self.rows[i.row()] for i in old]
        self.sort_col, self.sort_order = column, order
        self._sort()
        if old:
            row_of = {id(t): r for r, t in enumerate(self.rows)}
            self.changePersistentIndexList(old, [self.index(row_of[id(t)], i.column()) for t, i in zip(tracks, old)])
        self.layoutChanged.emit()

    def _sort(self) -> None:
        c = self.sort_col

        def key(t: Track):
            if c == CURATED:
                return (not self.curated(t), (t.artist or t.albumartist or "").lower(), t.name.lower())
            if c == BPM:
                return (0, float(self._i(t).get("bpm") or 999))
            if c == KEY:
                cam = self._i(t).get("camelot") or "99Z"
                return (0, int(cam[:-1]) if cam[:-1].isdigit() else 99, cam[-1])
            if c == KBPS:
                return (0, t.bitrate)
            if c == LENGTH:
                return (0, t.duration)
            s = str(self._value(t, c)).lower()
            return (s == "", s, (t.album or "").lower(), t.track.zfill(3) if t.track else "", t.name.lower())

        self.rows.sort(key=key, reverse=self.sort_order == Qt.SortOrder.DescendingOrder)

    def track_at(self, row: int) -> Track | None:
        return self.rows[row] if 0 <= row < len(self.rows) else None


class CratesDelegate(QStyledItemDelegate):
    """Recorta por el final: los cajones que has puesto tú van primero y se tienen que leer enteros."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.textElideMode = Qt.TextElideMode.ElideRight


class LibraryView(QWidget):
    def __init__(self, app, untagged: bool = False):
        super().__init__()
        self.app = app
        self.untagged = untagged
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Sin etiquetas" if untagged else "Toda la música"))
        self.count = QLabel("")
        self.count.setObjectName("Muted")
        hb.lay.addSpacing(8)
        hb.lay.addWidget(self.count)
        hb.lay.addStretch(1)
        hint = QLabel("Archivos sin artista en las etiquetas: Cajón los encuentra igualmente por carpeta y nombre."
                      if untagged else "Usa el buscador de arriba para filtrar · Clic derecho para barrer un artista")
        hint.setObjectName("Muted")
        hb.lay.addWidget(hint)
        self.del_btn = QPushButton("Eliminar")
        self.del_btn.setToolTip("Envía las canciones seleccionadas a la Papelera de reciclaje (tecla Supr)")
        self.del_btn.clicked.connect(self._delete_selected)
        hb.lay.addWidget(self.del_btn)
        lay.addWidget(hb)
        self.model = TrackModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        dragout.enable(self.table, lambda i: getattr(self.model.track_at(i.row()), 'path', None))
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(ARTIST, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(19)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        for col, w in enumerate((210, 140, 68, 180, 54, 74, 120, 46, 58, 46, 60)):
            self.table.setColumnWidth(col, w)
        tidy_view(self.table)
        self.table.setItemDelegateForColumn(CRATES, CratesDelegate(self.table))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.doubleClicked.connect(lambda idx: self._play(idx.row()))
        QShortcut(QKeySequence(Qt.Key.Key_Space), self.table, activated=lambda: self._play(self.table.currentIndex().row()),
                  context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key.Key_Delete), self.table, activated=self._delete_selected,
                  context=Qt.ShortcutContext.WidgetShortcut)
        lay.addWidget(self.table, 1)
        self._ft = QTimer(self)
        self._ft.setSingleShot(True)
        self._ft.timeout.connect(self._apply_filter)
        self._text = ""
        self._members_job = None

    def load(self) -> None:
        cat = self.app.catalog
        tracks = cat.audio if cat else []
        if self.untagged:
            tracks = [t for t in tracks if not (N.clean_tag(t.artist) or N.clean_tag(t.albumartist))]
        from ... import quality as Q
        self.model.info = Q.load_rows(self.app.db, with_fp=False)
        self.model.manual = C.manual_members(self.app.db)
        self.model.set_tracks(tracks)
        if self._text:
            self.model.filter(self._text)
        self._update_count()
        self._load_smart()

    def load_crates(self) -> None:
        """Has añadido canciones a un cajón o set desde aquí: solo cambian Curada y Cajones."""
        self.model.set_members(manual=C.manual_members(self.app.db))
        self._update_count()

    def _load_smart(self) -> None:
        """Los cajones inteligentes se evalúan aparte: con muchas canciones tarda y la lista no puede esperar."""
        cat, rows, db = self.app.catalog, self.model.info, self.app.db
        if cat is None:
            return
        if self._members_job is not None:
            self._members_job.cancel.set()  # había otra a medias: ya no vale
        excl = [self.app.settings.quarantine()]

        def job(progress, cancel):
            return C.smart_members(db, cat, rows, excl, cancel)

        def done(smart):
            if self._members_job is not task:
                return
            self._members_job = None
            self.model.set_members(smart=smart)
            if self.model.sort_col == CRATES:
                self.model.sort(self.model.sort_col, self.model.sort_order)
        task = self._members_job = self.app.runner.run(job, done)

    def set_filter(self, text: str) -> None:
        self._text = text
        self._ft.start(160)

    def _apply_filter(self) -> None:
        self.model.filter(self._text)
        self._update_count()

    def _update_count(self) -> None:
        total, shown = len(self.model.all), len(self.model.rows)
        done = sum(1 for t in self.model.rows if self.model.curated(t))
        self.count.setText((util.plural(total, "pista", "pistas") if shown == total
                            else f"{util.n(shown)} de {util.n(total)}")
                           + f" · {util.plural(done, 'curada', 'curadas')}")

    def _delete_selected(self) -> None:
        sel = [self.model.track_at(i.row()) for i in self.table.selectionModel().selectedRows()]
        paths = [t.path for t in sel if t]
        if paths:
            self.app.delete_files(paths)
        else:
            self.app.lcd_flash("Eliminar", "Selecciona primero las canciones", 3000)

    def _play(self, row: int) -> None:
        t = self.model.track_at(row)
        if t:
            self.app.play(t.path)

    def _menu(self, pos) -> None:
        idx = self.table.indexAt(pos)
        t = self.model.track_at(idx.row()) if idx.isValid() else None
        if not t:
            return
        m = QMenu(self)
        artist = N.clean_tag(t.artist) or N.clean_tag(t.albumartist) or (N.parse_artist_title(t.stem)[0] or "")
        if artist:
            m.addAction(f"Barrer «{artist}»", lambda: self.app.sweep(artist))
        m.addAction("Escuchar", lambda: self.app.play(t.path))
        m.addAction("Analizar calidad (espectro)", lambda: self.app.analyze_quality(t.path))
        sel = [self.model.track_at(i.row()) for i in self.table.selectionModel().selectedRows()]
        self.app.crate_menu(m, [x.path for x in sel if x] or [t.path])
        m.addAction("Mostrar en el Explorador", lambda: util.reveal(t.path))
        m.addSeparator()
        m.addAction("Eliminar… (a la papelera)", lambda: self.app.delete_files([x.path for x in sel if x] or [t.path]))
        m.exec(self.table.viewport().mapToGlobal(pos))
