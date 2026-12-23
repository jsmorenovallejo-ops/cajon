"""«Grid y cues»: ajustar el grid y preparar los cues de cada canción, todo en una pantalla y con teclado.

Arriba el deck (onda de 3 bandas con el grid, vista general, CUE/Play, pads A–H, memory cues y ajuste del
grid); abajo la lista de canciones. Se guarda solo, se deshace con Ctrl+Z y sale en las exportaciones a
rekordbox y Traktor.
"""
from __future__ import annotations

import copy
import os

from PySide6.QtCore import QAbstractTableModel, QElapsedTimer, QModelIndex, Qt, QTimer, QUrl
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMenu, QPushButton,
                               QSplitter, QTableView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ... import crates as C
from ... import cues as CU
from ... import normalize as N
from ... import quality as Q
from .. import dragout, fonts, util
from ..deck import HotPad, Overview, ZoomWave
from ..transport import TransportButton
from ..widgets import HeaderBar, SectionLabel, primary, tidy_view

HELP = ("Espacio: play/pausa · Enter: CUE · ←/→: 1 tiempo (Mayús: 1 compás) · Re Pág/Av Pág: 8 compases · "
        "1–8: hot cues (Mayús+1–8: ponerlo) · M: memory cue · G: poner el 1 aquí · [ ]: mover el grid 5 ms "
        "(Mayús: 1 ms) · Q: cuantizar · T: metrónomo · +/−: zoom · ↑/↓: otra canción · Alt+arrastrar: mover el grid")


def fmt_time(t: float) -> str:
    t = max(0.0, t)
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:06.3f}".replace(".", ",")


class TrackModel(QAbstractTableModel):
    COLS = ["Título", "Artista", "BPM", "Tono", "Grid", "Cues"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.all: list = []
        self.rows: list = []
        self.info: dict = {}
        self.marks: dict = {}

    def set_data(self, tracks, info, marks, text="") -> None:
        self.beginResetModel()
        self.all, self.info, self.marks = tracks, info, marks
        self._apply(text)
        self.endResetModel()

    def filter(self, text: str) -> None:
        self.beginResetModel()
        self._apply(text)
        self.endResetModel()

    def _apply(self, text: str) -> None:
        q = N.tokens(text)
        if not q:
            self.rows = list(self.all)
            return
        self.rows = [t for t in self.all if all(w in " ".join(N.tokens(f"{t.title} {t.artist} {t.name}")) for w in q)]

    def refresh_path(self, path: str, marks: tuple) -> None:
        k = os.path.normcase(path)
        self.marks[k] = marks
        for i, t in enumerate(self.rows):
            if os.path.normcase(t.path) == k:
                self.dataChanged.emit(self.index(i, 0), self.index(i, len(self.COLS) - 1))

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
        t = self.rows[idx.row()]
        k = os.path.normcase(t.path)
        i = self.info.get(k) or {}
        has_grid, n_cues = self.marks.get(k, (False, 0))
        c = idx.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return [t.title or t.stem, t.artist or "—",
                    f"{i['bpm']:.2f}".rstrip("0").rstrip(".") if i.get("bpm") else "",
                    i.get("camelot") or "", "✓" if has_grid else "—", str(n_cues) if n_cues else "—"][c]
        if role == Qt.ItemDataRole.TextAlignmentRole and c >= 2:
            return int(Qt.AlignmentFlag.AlignCenter)
        if role == Qt.ItemDataRole.ForegroundRole and c in (4, 5):
            return QBrush(QColor("#2E8B2E" if (has_grid if c == 4 else n_cues) else "#9A9A9A"))
        if role == Qt.ItemDataRole.ToolTipRole:
            return t.path
        return None


class _Deck(QWidget):
    """El panel del deck: recibe el teclado (los atajos solo valen con el foco aquí, no al escribir en el filtro)."""

    def __init__(self, on_key):
        super().__init__()
        self.on_key = on_key

    def keyPressEvent(self, e):
        if not self.on_key(e):
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        self.setFocus()
        super().mousePressEvent(e)


class CuesView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.path = ""
        self.analysis: CU.Analysis | None = None
        self.grid: CU.Grid | None = None
        self.cues: list[CU.Cue] = []
        self.pos = 0.0
        self.cue_point = 0.0
        self.undo_stack: list[tuple] = []
        self._loading = None
        self._last_beat = None
        self._clock = QElapsedTimer()
        self._anchor = (0.0, 0)          # (posición del reproductor, ms del reloj) para mover la onda suave
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Grid y cues"))
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        hb.lay.addSpacing(8)
        hb.lay.addWidget(self.summary)
        hb.lay.addStretch(1)
        self.b_batch = QPushButton("Preparar toda la lista")
        self.b_batch.setToolTip("Grid y cues automáticos para todas las canciones de la lista de abajo que aún no "
                                "tengan (no toca lo que ya hayas ajustado)")
        self.b_batch.clicked.connect(self.prepare_list)
        hb.lay.addWidget(self.b_batch)
        lay.addWidget(hb)

        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        split.addWidget(self._deck())
        split.addWidget(self._browser())
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([440, 300])
        lay.addWidget(split, 1)

        self._tick = QTimer(self)
        self._tick.setTimerType(Qt.TimerType.PreciseTimer)
        self._tick.timeout.connect(self._animate)
        self._save_grid = QTimer(self)
        self._save_grid.setSingleShot(True)
        self._save_grid.timeout.connect(self._persist_grid)
        self._clicks = None
        p = self.app.player
        p.position.connect(self._player_pos)
        p.started.connect(lambda _p: self._sync_play())
        p.stopped.connect(self._sync_play)
        p.paused.connect(lambda _b: self._sync_play())
        self._show_track_info()

    # ------------------------------------------------------------------ construcción
    def _deck(self) -> QWidget:
        deck = _Deck(self._key)
        deck.setObjectName("Pinstripe")
        deck.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        deck.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.deck = deck
        v = QVBoxLayout(deck)
        v.setContentsMargins(12, 6, 12, 6)
        v.setSpacing(5)
        top = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(0)
        self.t_title = QLabel("")
        self.t_title.setFont(fonts.ui_font(15, QFont.Weight.DemiBold))
        self.t_meta = QLabel("")
        self.t_meta.setObjectName("Muted")
        col.addWidget(self.t_title)
        col.addWidget(self.t_meta)
        top.addLayout(col, 1)
        self.readout = QLabel("")
        self.readout.setFont(fonts.ui_font(13, QFont.Weight.DemiBold))
        self.readout.setStyleSheet("QLabel { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #E9F1DA, "
                                   "stop:1 #C9D7AF); border: 1px solid #7E8A6A; border-radius: 4px; padding: 3px 10px;"
                                   " color: #26301A; }")
        self.readout.setMinimumWidth(300)
        self.readout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.readout)
        v.addLayout(top)

        self.wave = ZoomWave()
        self.wave.setMinimumHeight(130)
        self.wave.seekRequested.connect(self.seek)
        self.wave.gridMoved.connect(lambda d: self._grid_edit(lambda g: setattr(g, "offset", g.offset + d),
                                                              merge=True))
        self.wave.setFocusProxy(deck)
        v.addWidget(self.wave)
        self.over = Overview()
        self.over.seekRequested.connect(self.seek)
        self.over.setFocusProxy(deck)
        v.addWidget(self.over)

        ctl = QHBoxLayout()
        ctl.setSpacing(6)
        self.b_cue = QPushButton("CUE")
        self.b_cue.setFixedWidth(64)
        self.b_cue.setToolTip("CUE (Enter): en pausa marca aquí el punto de cue; sonando, vuelve a él y para")
        self.b_cue.clicked.connect(self.cue_button)
        self.b_play = TransportButton("play", 34)
        self.b_play.setToolTip("Reproducir / pausa (Espacio)")
        self.b_play.clicked.connect(self.play_pause)
        b_back = QPushButton("‹ Compás")
        b_back.clicked.connect(lambda: self.jump_beats(-4))
        b_fwd = QPushButton("Compás ›")
        b_fwd.clicked.connect(lambda: self.jump_beats(4))
        for w in (self.b_cue, self.b_play, b_back, b_fwd):
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            ctl.addWidget(w)
        ctl.addSpacing(10)
        zo = QPushButton("−")
        zi = QPushButton("+")
        for b, f, tip in ((zo, 1.25, "Alejar (−)"), (zi, 1 / 1.25, "Acercar (+)")):
            b.setProperty("square", True)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, f=f: self._zoom(f))
            ctl.addWidget(b)
        ctl.addSpacing(10)
        self.c_quant = QCheckBox("Cuantizar (Q)")
        self.c_quant.setChecked(True)
        self.c_quant.setToolTip("Los cues nuevos caen justo en el tiempo más cercano del grid")
        self.c_metro = QCheckBox("Metrónomo (T)")
        self.c_metro.setToolTip("Un clic en cada tiempo (más agudo en el 1) para comprobar el grid de oído")
        self.c_metro.toggled.connect(self._metro_toggled)
        for c in (self.c_quant, self.c_metro):
            c.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            ctl.addWidget(c)
        ctl.addStretch(1)
        again = QPushButton("Recalcular")
        again.setToolTip("Vuelve a escuchar la canción y rehace el grid y los cues automáticos (los tuyos se quedan)")
        again.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        again.clicked.connect(self.reanalyze)
        ctl.addWidget(again)
        ctl.addSpacing(8)
        help_ = QLabel("Atajos")
        help_.setObjectName("Muted")
        help_.setToolTip(HELP.replace(" · ", "\n"))
        help_.setCursor(Qt.CursorShape.WhatsThisCursor)
        ctl.addWidget(help_)
        v.addLayout(ctl)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        bottom.addWidget(self._grid_box())
        bottom.addWidget(self._pads_box(), 1)
        bottom.addWidget(self._memory_box(), 1)
        v.addLayout(bottom)
        return deck

    @staticmethod
    def _compact(box: QGroupBox) -> QGroupBox:
        box.setStyleSheet("QGroupBox { margin-top: 14px; padding: 4px 6px 4px 6px; }")
        return box

    def _grid_box(self) -> QGroupBox:
        box = self._compact(QGroupBox("Grid"))
        g = QGridLayout(box)
        g.setContentsMargins(4, 6, 4, 2)
        g.setHorizontalSpacing(4)
        g.setVerticalSpacing(4)
        self.s_bpm = QDoubleSpinBox()
        self.s_bpm.setRange(40.0, 250.0)
        self.s_bpm.setDecimals(2)
        self.s_bpm.setSingleStep(0.01)
        self.s_bpm.setSuffix(" BPM")
        self.s_bpm.setKeyboardTracking(False)
        self.s_bpm.setToolTip("BPM del grid (flechas: ±0,01). El grid se queda clavado en el compás que miras")
        self.s_bpm.valueChanged.connect(self._bpm_changed)
        g.addWidget(self.s_bpm, 0, 0, 1, 2)

        def btn(txt, tip, fn, row, col, span=1, prim=False):
            b = primary(QPushButton(txt)) if prim else QPushButton(txt)
            b.setMinimumWidth(QFontMetrics(fonts.ui_font(13)).horizontalAdvance(txt) + 28)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            g.addWidget(b, row, col, 1, span)
            return b
        btn("×2", "Doble tempo", lambda: self._set_bpm(self.grid.bpm * 2) if self.grid else None, 0, 2)
        btn("÷2", "Mitad de tempo", lambda: self._set_bpm(self.grid.bpm / 2) if self.grid else None, 0, 3)
        btn("Poner el 1 aquí (G)", "El tiempo 1 del compás pasa a estar justo en el cabezal", self.downbeat_here,
            1, 0, 2, True)
        btn("½ tiempo", "Si el grid cae en el contratiempo", lambda: self.shift_grid(self.grid.beat / 2)
            if self.grid else None, 1, 2)
        for i, (txt, d) in enumerate((("« 10 ms", -0.010), ("‹ 1 ms", -0.001), ("1 ms ›", 0.001),
                                      ("10 ms »", 0.010))):
            btn(txt, "Mover todo el grid ([ y ]: 5 ms, con Mayús 1 ms; o Alt+arrastrar en la onda)",
                lambda _=False, d=d: self.shift_grid(d), 2, i)
        btn("‹ El 1 antes", "El 1 pasa al tiempo anterior", lambda: self.shift_grid(-self.grid.beat)
            if self.grid else None, 3, 0, 2)
        btn("El 1 después ›", "El 1 pasa al tiempo siguiente", lambda: self.shift_grid(self.grid.beat)
            if self.grid else None, 3, 2, 2)
        self.c_lock = QCheckBox("Bloquear")
        self.c_lock.setToolTip("Un grid bloqueado no lo cambian «Preparar» ni «Recalcular»")
        self.c_lock.toggled.connect(self._lock_toggled)
        g.addWidget(self.c_lock, 1, 3)
        for w in box.findChildren(QPushButton) + [self.c_lock]:
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.s_bpm.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        return box

    def _pads_box(self) -> QGroupBox:
        box = self._compact(QGroupBox("Hot cues"))
        g = QGridLayout(box)
        g.setContentsMargins(4, 6, 4, 2)
        g.setSpacing(5)
        self.pads: list[HotPad] = []
        for s in range(8):
            pad = HotPad(s)
            pad.clicked.connect(lambda _=False, s=s: self.hot(s))
            pad.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            pad.customContextMenuRequested.connect(lambda _pos, s=s: self._pad_menu(s))
            g.addWidget(pad, s // 4, s % 4)
            self.pads.append(pad)
        return box

    def _memory_box(self) -> QGroupBox:
        box = self._compact(QGroupBox("Memory cues"))
        v = QVBoxLayout(box)
        v.setContentsMargins(4, 6, 4, 2)
        v.setSpacing(4)
        self.mem = QTableWidget(0, 3)
        self.mem.setHorizontalHeaderLabels(["Compás", "Tiempo", "Nombre"])
        self.mem.verticalHeader().hide()
        self.mem.verticalHeader().setDefaultSectionSize(19)
        self.mem.horizontalHeader().setStretchLastSection(True)
        self.mem.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.mem.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.mem.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked |
                                 QAbstractItemView.EditTrigger.EditKeyPressed)
        self.mem.setMinimumHeight(64)
        self.mem.itemChanged.connect(self._mem_renamed)
        self.mem.cellClicked.connect(lambda r, _c: self._mem_jump(r))
        tidy_view(self.mem)
        v.addWidget(self.mem, 1)
        row = QHBoxLayout()
        add = QPushButton("+ Cue (M)")
        add.clicked.connect(self.add_memory)
        rm = QPushButton("Borrar")
        rm.clicked.connect(self.delete_memory)
        auto = QPushButton("Auto")
        auto.setToolTip("Inicio, breaks, drops, outro y mix out según la estructura (no borra los tuyos)")
        auto.clicked.connect(self.auto_cues)
        for b in (add, rm, auto):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(b)
        v.addLayout(row)
        return box

    def _browser(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        bar = QWidget()
        bar.setObjectName("Pinstripe")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 4, 10, 4)
        bl.addWidget(QLabel("Canciones de"))
        self.source = QComboBox()
        self.source.setMinimumWidth(200)
        self.source.currentIndexChanged.connect(lambda _i: self.load_list())
        bl.addWidget(self.source)
        bl.addStretch(1)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filtrar")
        self.filter.setFixedWidth(220)
        self.filter.textChanged.connect(lambda t: self.model.filter(t))
        bl.addWidget(self.filter)
        v.addWidget(bar)
        self.model = TrackModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(19)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setHighlightSections(False)
        for i, wd in enumerate((300, 200, 64, 50, 46, 46)):
            self.table.setColumnWidth(i, wd)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        tidy_view(self.table)
        dragout.enable(self.table, lambda i: self.model.rows[i.row()].path)
        self.table.selectionModel().currentRowChanged.connect(self._row_changed)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        v.addWidget(self.table, 1)
        return w

    # ------------------------------------------------------------------ lista
    def load(self) -> None:
        cur = self.source.currentData()
        self.source.blockSignals(True)
        self.source.clear()
        self.source.addItem("Toda la música", None)
        for c in C.list_crates(self.app.db):
            self.source.addItem(f"{c['folder'] + ' › ' if c['folder'] else ''}{c['name']}", c["id"])
        i = self.source.findData(cur)
        self.source.setCurrentIndex(i if i >= 0 else 0)
        self.source.blockSignals(False)
        self.load_list()

    def load_list(self) -> None:
        cat = self.app.catalog
        if cat is None:
            return
        rows = Q.load_rows(self.app.db, with_fp=False)
        cid = self.source.currentData()
        qdir = os.path.normcase(self.app.settings.quarantine())
        if cid is None:
            tracks = [t for t in cat.audio if not os.path.normcase(t.path).startswith(qdir)]
            tracks.sort(key=lambda t: (N.fold(t.artist or "~"), N.fold(t.title or t.stem)))
        else:
            crate = next((c for c in C.list_crates(self.app.db) if c["id"] == cid), None)
            tracks = C.crate_tracks(self.app.db, cat, rows, crate, [qdir]) if crate else []
        marks = CU.summary(self.app.db)
        self.model.set_data(tracks, rows, marks, self.filter.text())
        done = sum(1 for t in tracks if marks.get(os.path.normcase(t.path), (False, 0))[0])
        self.summary.setText(f"{util.n(done)} de {util.plural(len(tracks), 'canción', 'canciones')} con grid")
        if self.path:
            self._select_row(self.path)

    def _select_row(self, path: str) -> None:
        k = os.path.normcase(path)
        for i, t in enumerate(self.model.rows):
            if os.path.normcase(t.path) == k:
                sm = self.table.selectionModel()
                sm.blockSignals(True)
                self.table.selectRow(i)
                sm.blockSignals(False)
                self.table.scrollTo(self.model.index(i, 0))
                return

    def _row_changed(self, cur, _prev) -> None:
        if cur.isValid() and 0 <= cur.row() < len(self.model.rows):
            self.load_track(self.model.rows[cur.row()].path)

    def _table_menu(self, pos) -> None:
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        sel = [self.model.rows[i.row()].path for i in self.table.selectionModel().selectedRows()] or \
            [self.model.rows[idx.row()].path]
        m = QMenu(self)
        m.addAction("Abrir en el deck", lambda: self.load_track(sel[0]))
        m.addAction(f"Preparar grid y cues ({len(sel)})", lambda: self.app.prepare_cues(sel, overwrite=True))
        m.addAction("Borrar grid y cues", lambda: self._forget(sel))
        self.app.info_action(m, sel)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _forget(self, paths: list[str]) -> None:
        if self.app.sheet(f"¿Borrar el grid y los cues de {util.plural(len(paths), 'canción', 'canciones')}?",
                          "Los archivos no se tocan; solo se borra lo que guardó Cajón.", ["Cancelar", "Borrar"],
                          "Borrar", "Cancelar", icon="cue") != "Borrar":
            return
        for p in paths:
            CU.save_grid(self.app.db, p, None)
            CU.save_cues(self.app.db, p, [])
        if self.path in paths:
            self.grid, self.cues = (self.analysis.grid if self.analysis else None), []
            self._refresh()
        self.load_list()

    def step_track(self, d: int) -> None:
        rows = self.model.rows
        if not rows:
            return
        k = os.path.normcase(self.path)
        i = next((j for j, t in enumerate(rows) if os.path.normcase(t.path) == k), -1)
        j = max(0, min(len(rows) - 1, i + d))
        if j != i:
            self.table.selectRow(j)
            self.table.scrollTo(self.model.index(j, 0))

    # ------------------------------------------------------------------ cargar una canción
    def load_track(self, path: str) -> None:
        if not path or (os.path.normcase(path) == os.path.normcase(self.path) and self.analysis is not None):
            return
        if self.app.player.is_active() and os.path.normcase(self.app.player.path or "") != os.path.normcase(path):
            self.app.player.stop()
        self.path = path
        self.analysis = None
        self.grid, self.cues = None, []
        self.undo_stack.clear()
        self.pos = self.cue_point = 0.0
        self.wave.message = "Analizando la canción…"
        self.wave.set_track(None, 0, None, [], [])
        self.over.set_track(None, 0, [], [])
        self._show_track_info()
        self._select_row(path)
        token = object()
        self._loading = token
        bpm = 0.0
        with self.app.db.connect() as con:
            r = con.execute("SELECT bpm FROM quality WHERE path=?", (path,)).fetchone()
            bpm = float(r["bpm"] or 0) if r else 0.0

        def job(progress, cancel):
            return CU.get_analysis(path, bpm, cancel=cancel)

        def done(a):
            if self._loading is not token:
                return
            self._loaded(a)

        def fail(err):
            if self._loading is token:
                self.wave.message = "No se pudo analizar: " + err.strip().splitlines()[-1][:120]
                self.wave.update()
        self.app.runner.run(job, done, fail)

    def _loaded(self, a: CU.Analysis) -> None:
        self.analysis = a
        g, cues = CU.load(self.app.db, self.path)
        if g is None and a.grid is not None:  # primera vez: se guarda lo automático
            g = copy.deepcopy(a.grid)
            cues = CU.merge_auto(cues, a.cues)
            CU.save_grid(self.app.db, self.path, g, "auto")
            CU.save_cues(self.app.db, self.path, cues)
            self.model.refresh_path(self.path, (True, len(cues)))
        if g is None:
            self.wave.message = "Esta canción no tiene un ritmo claro: no se puede hacer un grid"
        self.grid, self.cues = g, cues
        first = next((c.pos for c in cues if c.name == "Inicio"), g.first_downbeat(a.start) if g else 0.0)
        self.pos = self.cue_point = first
        self._refresh()
        self.deck.setFocus()

    def _show_track_info(self) -> None:
        if not self.path:
            self.t_title.setText("Grid y cues")
            self.t_meta.setText("Elige una canción abajo. Cajón calcula el grid y los cues; tú solo los retocas.")
            self.readout.setText("—")
            return
        t = self.app.catalog.by_path.get(os.path.normcase(self.path)) if self.app.catalog else None
        title = (t.title or t.stem) if t else os.path.splitext(os.path.basename(self.path))[0]
        self.t_title.setText(" — ".join(x for x in (title, t.artist if t else "") if x))
        meta = []
        if self.grid is not None:
            meta.append(f"{self.grid.bpm:.2f} BPM".replace(".", ","))
        with self.app.db.connect() as con:
            r = con.execute("SELECT camelot, keyname FROM quality WHERE path=?", (self.path,)).fetchone()
        if r and r["camelot"]:
            meta.append(f"{r['camelot']} ({r['keyname']})")
        if self.analysis is not None:
            meta.append(util.duration(self.analysis.duration))
            if self.grid is not None and self.analysis.confidence < 0.25:
                meta.append("⚠ grid dudoso: compruébalo con el metrónomo")
        if self.grid is not None and self.grid.locked:
            meta.append("grid bloqueado")
        self.t_meta.setText("   ·   ".join(meta))

    # ------------------------------------------------------------------ pintar el estado
    def _refresh(self) -> None:
        a = self.analysis
        if a is None:
            return
        self.wave.set_track(a.bands, a.duration, self.grid, self.cues, a.sections)
        self.over.set_track(a.bands, a.duration, self.cues, a.sections)
        if self.grid is not None:
            self.s_bpm.blockSignals(True)
            self.s_bpm.setValue(self.grid.bpm)
            self.s_bpm.blockSignals(False)
            self.c_lock.blockSignals(True)
            self.c_lock.setChecked(self.grid.locked)
            self.c_lock.blockSignals(False)
        hot = {c.slot: c for c in self.cues if c.is_hot}
        for s, pad in enumerate(self.pads):
            c = hot.get(s)
            pad.set_cue(c, self._where(c.pos) if c else "")
        self.mem.blockSignals(True)
        mem = [c for c in self.cues if not c.is_hot]
        self.mem.setRowCount(len(mem))
        for r, c in enumerate(mem):
            for col, txt in enumerate((self.grid.label(c.pos) if self.grid else "", fmt_time(c.pos), c.name)):
                it = QTableWidgetItem(txt)
                if col < 2:
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                it.setData(Qt.ItemDataRole.UserRole, c.pos)
                if col == 0:
                    it.setForeground(QBrush(QColor(c.color or "#E62828")))
                self.mem.setItem(r, col, it)
        self.mem.blockSignals(False)
        self._show_track_info()
        self._show_pos()

    def _where(self, t: float) -> str:
        return (f"{self.grid.label(t)} · " if self.grid else "") + fmt_time(t)[:-2]

    def _show_pos(self) -> None:
        a = self.analysis
        self.wave.set_pos(self.pos)
        self.over.set_pos(self.pos, self.wave.span)
        if a is None:
            return
        bar = self.grid.label(self.pos) if self.grid else "—"
        bpm = f"{self.grid.bpm:.2f}".replace(".", ",") if self.grid else "—"
        self.readout.setText(f"COMPÁS {bar}    {fmt_time(self.pos)} / {util.duration(a.duration)}    {bpm} BPM")

    # ------------------------------------------------------------------ reproducir y moverse
    def _playing_here(self) -> bool:
        p = self.app.player
        return bool(self.path) and p.is_playing() and os.path.normcase(p.path or "") == os.path.normcase(self.path)

    def play_pause(self) -> None:
        if not self.path or self.analysis is None:
            return
        p = self.app.player
        here = os.path.normcase(p.path or "") == os.path.normcase(self.path) and p.is_active()
        if not here:
            p.play(self.path, at=self.pos / max(1e-6, self.analysis.duration))
        else:
            if not p.is_playing():
                p.set_position(self.pos)
            p.pause_resume()
        self._anchor = (self.pos, self._clock.elapsed() if self._clock.isValid() else 0)
        self._sync_play()

    def _sync_play(self) -> None:
        playing = self._playing_here()
        self.b_play.set_playing(playing)
        if playing and not self._tick.isActive():
            self._clock.start()
            self._anchor = (self.pos, 0)
            self._last_beat = None
            self._tick.start(15)
        elif not playing and self._tick.isActive():
            self._tick.stop()
            if self.path and os.path.normcase(self.app.player.path or "") == os.path.normcase(self.path):
                pos = self.app.player.position_sec()
                if pos > 0:
                    self.pos = pos
                    self._show_pos()

    def _player_pos(self, ms: int, _dur: int) -> None:
        if not self._playing_here():
            return
        t = ms / 1000.0
        self._anchor = (t, self._clock.elapsed())

    def _animate(self) -> None:
        if not self._playing_here():
            self._sync_play()
            return
        base, at = self._anchor
        self.pos = base + (self._clock.elapsed() - at) / 1000.0
        if self.c_metro.isChecked() and self.grid is not None:
            ahead = self.grid.index(self.pos + 0.025)  # un pelín antes: el sonido tarda en salir
            b = int(ahead // 1)
            if self._last_beat is not None and b != self._last_beat:
                self._click(b % self.grid.beats_per_bar == 0)
            self._last_beat = b
        self._show_pos()

    def seek(self, t: float) -> None:
        if self.analysis is None:
            return
        self.pos = max(0.0, min(self.analysis.duration, t))
        if self._playing_here():
            self.app.player.set_position(self.pos)
            self._anchor = (self.pos, self._clock.elapsed())
            self._last_beat = None
        self._show_pos()

    def jump_beats(self, n: float) -> None:
        if self.grid is None:
            self.seek(self.pos + n * 0.5)
            return
        base = self.grid.snap(self.pos)
        if abs(base - self.pos) > 0.03 and n:  # si estás entre dos tiempos, el primer salto va al de al lado
            base = self.grid.time(int(self.grid.index(self.pos) // 1) + (1 if n > 0 else 0))
            n -= 1 if n > 0 else -1
        self.seek(base + n * self.grid.beat)

    def cue_button(self) -> None:
        """Como en un CDJ: en pausa marca el cue aquí; sonando, vuelve al cue y para."""
        if self.analysis is None:
            return
        if self._playing_here():
            self.app.player.pause_resume()
            self.seek(self.cue_point)
            self.app.player.set_position(self.cue_point)
        else:
            self.cue_point = self._q(self.pos)
            self.seek(self.cue_point)
            self.app.lcd_flash("CUE", f"Punto de cue en {self._where(self.cue_point)}", 1500)

    def _zoom(self, f: float) -> None:
        self.wave.zoom(f)
        self._show_pos()

    # ------------------------------------------------------------------ metrónomo
    def _metro_toggled(self, on: bool) -> None:
        if on and self._clicks is None:
            self._clicks = self._make_clicks()
        self._last_beat = None

    def _make_clicks(self):
        try:
            from PySide6.QtMultimedia import QSoundEffect
        except ImportError:
            return None
        import wave

        import numpy as np
        from ...paths import data_dir
        out = []
        for name, freq in (("clic_1.wav", 1760.0), ("clic.wav", 1100.0)):
            f = os.path.join(data_dir(), name)
            if not os.path.exists(f):
                t = np.arange(int(0.03 * 44100)) / 44100
                x = (np.sin(2 * np.pi * freq * t) * np.exp(-t * 160) * 0.8 * 32767).astype(np.int16)
                with wave.open(f, "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(44100)
                    w.writeframes(x.tobytes())
            s = QSoundEffect(self)
            s.setSource(QUrl.fromLocalFile(f))
            s.setVolume(0.6)
            out.append(s)
        return out

    def _click(self, downbeat: bool) -> None:
        if self._clicks:
            self._clicks[0 if downbeat else 1].play()

    # ------------------------------------------------------------------ editar el grid
    def _snapshot(self) -> None:
        self.undo_stack.append((copy.deepcopy(self.grid), copy.deepcopy(self.cues)))
        del self.undo_stack[:-40]

    def undo(self) -> bool:
        """Ctrl+Z dentro de esta pantalla: deshace el último cambio de grid o cues."""
        if not self.undo_stack or not self.path:
            return False
        self.grid, self.cues = self.undo_stack.pop()
        self._persist_grid()
        CU.save_cues(self.app.db, self.path, self.cues)
        self._refresh()
        self.app.lcd_flash("Deshecho", "Grid y cues como estaban", 1500)
        return True

    def _grid_edit(self, fn, merge: bool = False) -> None:
        """Aplica un cambio al grid (los cues automáticos se reajustan al grid nuevo; los tuyos no se mueven)."""
        if self.grid is None or self.analysis is None:
            return
        if self.grid.locked:
            self.app.lcd_flash("Grid bloqueado", "Desbloquéalo para cambiarlo", 2000)
            return
        if not merge or not self._save_grid.isActive():
            self._snapshot()
        fn(self.grid)
        self.grid = self.grid.normalized()
        for c in self.cues:
            if c.auto:
                c.pos = self.grid.snap(c.pos)
        self._save_grid.start(400)
        self._refresh()

    def _persist_grid(self) -> None:
        if self.path:
            CU.save_grid(self.app.db, self.path, self.grid, "manual")
            CU.save_cues(self.app.db, self.path, self.cues)
            self.model.refresh_path(self.path, (self.grid is not None, len(self.cues)))

    def _set_bpm(self, bpm: float) -> None:
        if self.grid is None:
            return
        anchor = self.grid.snap(self.pos, self.grid.beats_per_bar)  # el compás que estás mirando no se mueve

        def fn(g):
            g.bpm = round(max(40.0, min(250.0, bpm)), 3)
            g.offset = anchor
        self._grid_edit(fn)

    def _bpm_changed(self, v: float) -> None:
        if self.grid is not None and abs(v - self.grid.bpm) > 1e-6:
            self._set_bpm(v)

    def shift_grid(self, d: float) -> None:
        self._grid_edit(lambda g: setattr(g, "offset", g.offset + d), merge=abs(d) < 0.02)

    def downbeat_here(self) -> None:
        self._grid_edit(lambda g: setattr(g, "offset", self.pos))
        self.app.lcd_flash("Grid", "El 1 está ahora en el cabezal", 1500)

    def _lock_toggled(self, on: bool) -> None:
        if self.grid is not None:
            self.grid.locked = on
            self._persist_grid()
            self._show_track_info()

    def reanalyze(self) -> None:
        if not self.path:
            return
        try:
            os.remove(CU._cache_file(self.path))
        except OSError:
            pass
        keep = self.grid if (self.grid is not None and self.grid.locked) else None
        manual = [c for c in self.cues if not c.auto]
        path = self.path
        self._snapshot()

        def job(progress, cancel):
            return CU.get_analysis(path, 0.0, cancel=cancel)

        def done(a):
            if path != self.path:
                return
            self.analysis = a
            self.grid = keep or (copy.deepcopy(a.grid) if a.grid else None)
            auto = a.cues if keep is None else CU.auto_cues(keep, a.sections, a.start, a.end)
            self.cues = CU.merge_auto(manual, auto)
            self._persist_grid()
            self._refresh()
            self.app.lcd_flash("Grid y cues", "Calculados de nuevo" + (" (el grid bloqueado se queda)" if keep else ""))
        self.app.runner.run(job, done)

    # ------------------------------------------------------------------ cues
    def _q(self, t: float) -> float:
        return self.grid.snap(t) if (self.grid is not None and self.c_quant.isChecked()) else t

    def _save_cues(self) -> None:
        CU.save_cues(self.app.db, self.path, self.cues)
        self.model.refresh_path(self.path, (self.grid is not None, len(self.cues)))
        self._refresh()

    def hot(self, slot: int, set_here: bool = False) -> None:
        if self.analysis is None:
            return
        c = next((x for x in self.cues if x.slot == slot), None)
        if c is None or set_here:
            self._snapshot()
            t = self._q(self.pos)
            self.cues = [x for x in self.cues if x.slot != slot]
            name = c.name if (c is not None and set_here) else ""
            color = c.color if c is not None else list(CU.PALETTE.values())[(slot + 5) % 8]
            self.cues.append(CU.Cue(t, name, color, slot, False))
            self.cues.sort(key=lambda x: (x.pos, x.slot))
            self._save_cues()
            self.app.lcd_flash("Hot cue", f"{CU.HOT[slot]} en {self._where(t)}", 1500)
            return
        self.seek(c.pos)
        self.cue_point = c.pos
        if not self._playing_here():
            self.play_pause()

    def _pad_menu(self, slot: int) -> None:
        c = next((x for x in self.cues if x.slot == slot), None)
        m = QMenu(self)
        m.addAction(f"Poner {CU.HOT[slot]} aquí (Mayús+{slot + 1})", lambda: self.hot(slot, True))
        if c is not None:
            m.addAction("Renombrar…", lambda: self._rename(c))
            cm = m.addMenu("Color")
            for name, hexc in CU.PALETTE.items():
                act = cm.addAction(name, lambda h=hexc: self._recolor(c, h))
                from PySide6.QtGui import QPixmap
                pm = QPixmap(12, 12)
                pm.fill(QColor(hexc))
                act.setIcon(pm)
            m.addAction("Convertir también en memory cue", lambda: self._to_memory(c))
            m.addSeparator()
            m.addAction("Borrar", lambda: self._delete(c))
        m.exec(self.cursor().pos())

    def _rename(self, c: CU.Cue) -> None:
        name, ok = QInputDialog.getText(self, "Nombre del cue", "Nombre:", text=c.name)
        if ok:
            self._snapshot()
            c.name, c.auto = name.strip()[:40], False
            self._save_cues()

    def _recolor(self, c: CU.Cue, hexc: str) -> None:
        self._snapshot()
        c.color, c.auto = hexc, False
        self._save_cues()

    def _to_memory(self, c: CU.Cue) -> None:
        if not any(not x.is_hot and abs(x.pos - c.pos) < 0.01 for x in self.cues):
            self._snapshot()
            self.cues.append(CU.Cue(c.pos, c.name, "#E62828", -1, False))
            self.cues.sort(key=lambda x: (x.pos, x.slot))
            self._save_cues()

    def _delete(self, c: CU.Cue) -> None:
        self._snapshot()
        self.cues = [x for x in self.cues if x is not c]
        self._save_cues()

    def add_memory(self) -> None:
        if self.analysis is None:
            return
        t = self._q(self.pos)
        if any(not x.is_hot and abs(x.pos - t) < 0.01 for x in self.cues):
            return
        self._snapshot()
        self.cues.append(CU.Cue(t, "", "#E62828", -1, False))
        self.cues.sort(key=lambda x: (x.pos, x.slot))
        self._save_cues()
        self.app.lcd_flash("Memory cue", f"En {self._where(t)}", 1500)

    def _selected_memory(self) -> CU.Cue | None:
        r = self.mem.currentRow()
        mem = [c for c in self.cues if not c.is_hot]
        return mem[r] if 0 <= r < len(mem) else None

    def delete_memory(self) -> None:
        c = self._selected_memory()
        if c is not None:
            self._delete(c)

    def _mem_jump(self, r: int) -> None:
        mem = [c for c in self.cues if not c.is_hot]
        if 0 <= r < len(mem):
            self.seek(mem[r].pos)
            self.cue_point = mem[r].pos

    def _mem_renamed(self, it: QTableWidgetItem) -> None:
        if it.column() != 2:
            return
        mem = [c for c in self.cues if not c.is_hot]
        if 0 <= it.row() < len(mem):
            self._snapshot()
            mem[it.row()].name, mem[it.row()].auto = it.text().strip()[:40], False
            CU.save_cues(self.app.db, self.path, self.cues)
            QTimer.singleShot(0, self._refresh)

    def auto_cues(self) -> None:
        a = self.analysis
        if a is None or self.grid is None:
            return
        self._snapshot()
        self.cues = CU.merge_auto([c for c in self.cues if not c.auto],
                                  CU.auto_cues(self.grid, a.sections, a.start, a.end))
        self._save_cues()
        self.app.lcd_flash("Cues automáticos", f"{sum(1 for c in self.cues if c.auto and not c.is_hot)} puntos · "
                           "los tuyos se quedan", 2500)

    # ------------------------------------------------------------------ lote
    def prepare_list(self) -> None:
        paths = [t.path for t in self.model.rows]
        if not paths:
            return
        marks = self.model.marks
        todo = [p for p in paths if not marks.get(os.path.normcase(p), (False, 0))[0]]
        if not todo:
            self.app.sheet("Toda la lista tiene ya su grid", "Para recalcular alguna, ábrela y pulsa «Volver a "
                           "calcular», o clic derecho → «Preparar grid y cues».", ["Vale"], "Vale", icon="cue")
            return
        mins = max(1, round(len(todo) * 1.2 / 60))
        if self.app.sheet(f"¿Preparar {util.plural(len(todo), 'canción', 'canciones')}?",
                          f"Cajón escucha cada una entera y le pone grid y cues automáticos (inicio, breaks, drops, "
                          f"outro y mix out). Tardará unos {mins} min y puedes seguir usando la app. No toca los archivos "
                          "ni lo que ya hayas ajustado.", ["Cancelar", "Preparar"], "Preparar", "Cancelar",
                          icon="cue") != "Preparar":
            return
        self.app.prepare_cues(todo)

    # ------------------------------------------------------------------ teclado
    def _key(self, e) -> bool:
        k, mod = e.key(), e.modifiers()
        shift = bool(mod & Qt.KeyboardModifier.ShiftModifier)
        K = Qt.Key
        vk = e.nativeVirtualKey()  # la tecla física (igual en teclado español o inglés, con o sin Mayús)
        slot = vk - 0x31 if 0x31 <= vk <= 0x38 else vk - 0x61 if 0x61 <= vk <= 0x68 else             (k - K.Key_1 if K.Key_1 <= k <= K.Key_8 else -1)
        if mod & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False
        if 0 <= slot < 8:
            self.hot(slot, set_here=shift)
        elif k == K.Key_Space:
            self.play_pause()
        elif k in (K.Key_Return, K.Key_Enter):
            self.cue_button()
        elif k in (K.Key_Left, K.Key_Right):
            self.jump_beats((4 if shift else 1) * (-1 if k == K.Key_Left else 1))
        elif k in (K.Key_PageUp, K.Key_PageDown):
            self.jump_beats(32 * (-1 if k == K.Key_PageUp else 1))
        elif k in (K.Key_Up, K.Key_Down):
            self.step_track(-1 if k == K.Key_Up else 1)
        elif k == K.Key_M:
            self.add_memory()
        elif k == K.Key_G:
            self.downbeat_here()
        elif k in (K.Key_BracketLeft, K.Key_BracketRight, K.Key_BraceLeft, K.Key_BraceRight):
            d = 0.001 if (shift or k in (K.Key_BraceLeft, K.Key_BraceRight)) else 0.005
            self.shift_grid(-d if k in (K.Key_BracketLeft, K.Key_BraceLeft) else d)
        elif k == K.Key_Q:
            self.c_quant.toggle()
        elif k == K.Key_T:
            self.c_metro.toggle()
        elif k in (K.Key_Plus, K.Key_Equal):
            self._zoom(1 / 1.25)
        elif k == K.Key_Minus:
            self._zoom(1.25)
        elif k == K.Key_Home:
            self.seek(self.cue_point)
        elif k in (K.Key_Delete, K.Key_Backspace):
            self.delete_memory()
        else:
            return False
        return True
