"""Asistente de sets: curva de energía, orden del set y sugerencias para la siguiente canción."""
from __future__ import annotations

import json
import os

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QPushButton, QSpinBox, QSplitter, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ... import crates as C
from ... import quality as Q
from ... import sets as S
from ...models import Track
from .. import dragout, fonts, icons, theme, util
from ..widgets import ActionBar, AquaDialog, EmptyState, HeaderBar, SectionLabel, primary, tidy_view

LEVEL_COLOR = {"bueno": "#3E9A2B", "aceptable": "#D49A00", "choque": "#C62B1E"}
LEVEL_TEXT = {"bueno": "Mezcla bien", "aceptable": "Aceptable", "choque": "Choque"}


class EnergyCurve(QWidget):
    pointClicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(130)
        self.energies: list[float] = []
        self.bpms: list[float] = []
        self.levels: list[str] = []
        self.template = "viaje"
        self.length = 15
        self.selected = -1

    def set_data(self, energies, bpms, levels, template, length, selected=-1):
        from .. import motion
        grew = len(energies) != len(self.energies)
        start = (len(self.energies) / len(energies)) if energies and self.energies and grew else 0.0
        self.energies, self.bpms, self.levels = energies, bpms, levels
        self.template, self.length, self.selected = template, length, selected
        if grew and energies:
            # la línea se dibuja de izquierda a derecha (desde donde estaba)
            self._draw = start

            def step(v):
                self._draw = v
                self.update()
            motion.tween(self, start, 1.0, 550, step)
        self.update()

    def _plot(self) -> QRectF:
        return QRectF(34, 18, self.width() - 80, self.height() - 34)

    def _x(self, i: int, n: int, r: QRectF) -> float:
        return r.left() + (r.width() * i / (n - 1) if n > 1 else r.width() / 2)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        R = QRectF(self.rect())
        g = QLinearGradient(R.topLeft(), R.bottomLeft())
        g.setColorAt(0, QColor("#FFFFFF"))
        g.setColorAt(1, QColor("#EEF2F7"))
        p.fillRect(R, QBrush(g))
        r = self._plot()
        p.setFont(fonts.ui_font(10))
        for lv in (2, 4, 6, 8, 10):
            y = r.bottom() - r.height() * (lv - 1) / 9
            p.setPen(QColor(0, 0, 0, 22))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor("#8A8A8A"))
            p.drawText(QRectF(0, y - 7, r.left() - 6, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       str(lv))
        p.setPen(QColor("#6E6E6E"))
        p.drawText(QRectF(r.left(), 1, r.width(), 15), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "ENERGÍA — real (azul) · objetivo (discontinua) · BPM (gris)")
        n = max(self.length, len(self.energies), 2)
        # objetivo
        path = QPainterPath()
        for k in range(101):
            x = k / 100
            ev = S.target_energy(self.template, round(x * (n - 1)), n) if n > 1 else 5
            pt = QPointF(r.left() + r.width() * x, r.bottom() - r.height() * (ev - 1) / 9)
            path.moveTo(pt) if k == 0 else path.lineTo(pt)
        pen = QPen(QColor("#9AA4B1"), 1.6, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawPath(path)
        if not self.energies:
            p.setPen(QColor("#8A8A8A"))
            p.setFont(fonts.ui_font(12))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "Añade la primera canción para empezar")
            return
        # BPM (eje derecho)
        bpms = [b for b in self.bpms if b]
        if len(bpms) >= 2:
            lo, hi = min(bpms) - 2, max(bpms) + 2
            bp = QPainterPath()
            first = True
            for i, b in enumerate(self.bpms):
                if not b:
                    continue
                pt = QPointF(self._x(i, n, r), r.bottom() - r.height() * (b - lo) / (hi - lo))
                bp.moveTo(pt) if first else bp.lineTo(pt)
                first = False
            p.setPen(QPen(QColor(0, 0, 0, 70), 1.2))
            p.drawPath(bp)
            p.setPen(QColor("#7A7A7A"))
            p.drawText(QRectF(r.right() + 6, r.top() - 7, 44, 14), Qt.AlignmentFlag.AlignLeft, f"{hi - 2:.0f}")
            p.drawText(QRectF(r.right() + 6, r.bottom() - 7, 44, 14), Qt.AlignmentFlag.AlignLeft, f"{lo + 2:.0f} BPM")
        # energía real (se va dibujando de izquierda a derecha)
        draw = getattr(self, "_draw", 1.0)
        if draw < 0.999:
            span = self._x(len(self.energies) - 1, n, r) - r.left() + 8
            p.setClipRect(QRectF(0, 0, r.left() + span * draw, self.height()))
        acc = QColor(theme.current["acc_bot"])
        ep = QPainterPath()
        pts = []
        for i, ev in enumerate(self.energies):
            pt = QPointF(self._x(i, n, r), r.bottom() - r.height() * ((ev or 5) - 1) / 9)
            pts.append(pt)
            ep.moveTo(pt) if i == 0 else ep.lineTo(pt)
        p.setPen(QPen(acc, 2.2))
        p.drawPath(ep)
        for i, pt in enumerate(pts):
            lv = self.levels[i] if i < len(self.levels) else ""
            col = QColor(LEVEL_COLOR.get(lv, theme.current["acc_top"]))
            p.setPen(QPen(QColor("#FFFFFF"), 1.5))
            p.setBrush(col)
            rad = 6.5 if i == self.selected else 4.5
            p.drawEllipse(pt, rad, rad)
            if n <= 40:
                p.setPen(QColor("#6E6E6E"))
                p.setFont(fonts.ui_font(9))
                p.drawText(QRectF(pt.x() - 10, r.bottom() + 2, 20, 12), Qt.AlignmentFlag.AlignCenter, str(i + 1))

    def mousePressEvent(self, e):
        if not self.energies:
            return
        r = self._plot()
        n = max(self.length, len(self.energies), 2)
        xs = [self._x(i, n, r) for i in range(len(self.energies))]
        i = int(np.argmin([abs(x - e.position().x()) for x in xs]))
        self.pointClicked.emit(i)


class NewSetDialog(AquaDialog):
    def __init__(self, parent):
        super().__init__("Nuevo set", parent)
        self.setFixedWidth(440)
        f = QFormLayout(self.body)
        f.setContentsMargins(20, 16, 20, 14)
        f.setVerticalSpacing(10)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Viernes en la sala, warm up 23:00…")
        f.addRow("Nombre", self.name)
        self.template = QComboBox()
        for k, (label, _f) in S.TEMPLATES.items():
            self.template.addItem(label, k)
        self.template.setCurrentIndex(list(S.TEMPLATES).index("viaje"))
        f.addRow("Curva de energía", self.template)
        self.length = QSpinBox()
        self.length.setRange(3, 80)
        self.length.setValue(15)
        self.length.setSuffix(" canciones")
        self.length.setFixedWidth(140)
        f.addRow("Duración", self.length)
        row = QHBoxLayout()
        row.addStretch(1)
        c = QPushButton("Cancelar")
        c.clicked.connect(self.reject)
        ok = primary(QPushButton("Crear set"))
        ok.clicked.connect(lambda: self.accept() if self.name.text().strip() else None)
        row.addWidget(c)
        row.addWidget(ok)
        f.addRow(row)


class SetsView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.sets: list[dict] = []
        self.current: dict | None = None
        self.rows: dict[str, dict] = {}
        self.pool: S.Pool | None = None
        self.seq: list[int] = []          # índices del pool, en orden
        self.missing: list[str] = []      # rutas del set que no están en el pool
        self.sugg: list[tuple[int, float]] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Sets"))
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        hb.lay.addSpacing(8)
        hb.lay.addWidget(self.summary)
        hb.lay.addStretch(1)
        new = primary(QPushButton("Nuevo set…"))
        new.clicked.connect(lambda: self.new_set())
        hb.lay.addWidget(new)
        self.auto_btn = QPushButton("Autocompletar")
        self.auto_btn.setToolTip("Completa el set siguiendo la curva: tono compatible, BPM cercano y energía objetivo.")
        self.auto_btn.clicked.connect(self.autocomplete)
        hb.lay.addWidget(self.auto_btn)
        self.usb_btn = QPushButton("Llevar al USB…")
        self.usb_btn.clicked.connect(self.to_usb)
        hb.lay.addWidget(self.usb_btn)
        exp = QPushButton("Exportar")
        em = QMenu(exp)
        for label, kind in (("A Rekordbox (XML)…", "rekordbox"), ("A Traktor (NML)…", "traktor"),
                            ("A Serato (crates)", "serato"), ("Lista M3U8…", "m3u")):
            em.addAction(label, lambda k=kind: self.current and self.app.export_crates(k, [self.current["id"]]))
        exp.setMenu(em)
        hb.lay.addWidget(exp)
        lay.addWidget(hb)

        self.stack = QStackedWidget()
        self.empty = EmptyState("crates", "Monta tu set",
                                "Elige una curva de energía (calentar, peak time, viaje completo, cierre…) y la primera "
                                "canción. Cajón te propone la siguiente según el tono, el BPM y la energía, o completa "
                                "el set entero por ti.")
        b = self.empty.add_button("Nuevo set…", True)
        b.clicked.connect(lambda: self.new_set())
        self.stack.addWidget(self.empty)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.list = QListWidget()
        self.list.setAlternatingRowColors(True)
        self.list.currentRowChanged.connect(self._set_selected)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._list_menu)
        split.addWidget(self.list)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        top = QWidget()
        top.setObjectName("Pinstripe")
        top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        tl = QHBoxLayout(top)
        tl.setContentsMargins(12, 6, 10, 6)
        self.title = QLabel("")
        self.title.setFont(fonts.ui_font(15, QFont.Weight.DemiBold))
        tl.addWidget(self.title, 1)
        tl.addWidget(QLabel("Curva"))
        self.template = QComboBox()
        for k, (label, _f) in S.TEMPLATES.items():
            self.template.addItem(label, k)
        self.template.currentIndexChanged.connect(self._meta_changed)
        tl.addWidget(self.template)
        self.length = QSpinBox()
        self.length.setRange(3, 80)
        self.length.setSuffix(" canciones")
        self.length.setFixedWidth(130)
        self.length.valueChanged.connect(self._meta_changed)
        tl.addWidget(self.length)
        self.info = QLabel("")
        self.info.setObjectName("Muted")
        tl.addWidget(self.info)
        rl.addWidget(top)
        self.curve = EnergyCurve()
        self.curve.pointClicked.connect(lambda i: self.table.selectRow(i))
        rl.addWidget(self.curve)

        vs = QSplitter(Qt.Orientation.Vertical)
        setbox = QWidget()
        sl = QVBoxLayout(setbox)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        self.table = QTableWidget(0, 8)
        dragout.enable(self.table, lambda i: self.pool.tracks[self.seq[i.row()]].path)
        self.table.setHorizontalHeaderLabels(["#", "Título", "Artista", "BPM", "Tono", "Energía", "Transición", "Dur."])
        self._style_table(self.table, (30, 220, 150, 50, 74, 56, 250))
        self.table.itemSelectionChanged.connect(self._row_selected)
        self.table.doubleClicked.connect(lambda idx: self._play_set(idx.row()))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._set_menu)
        sl.addWidget(self.table, 1)
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 4, 8, 4)
        for label, fn in (("Subir", lambda: self._move(-1)), ("Bajar", lambda: self._move(1)),
                          ("Quitar del set", self._remove), ("Escuchar", lambda: self._play_set(self.table.currentRow()))):
            b = QPushButton(label)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        wrap = QWidget()
        wrap.setObjectName("Pinstripe")
        wrap.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        wrap.setLayout(bar)
        sl.addWidget(wrap)
        vs.addWidget(setbox)

        sbox = QWidget()
        sbl = QVBoxLayout(sbox)
        sbl.setContentsMargins(0, 0, 0, 0)
        sbl.setSpacing(0)
        sh = HeaderBar()
        self.sugg_title = SectionLabel("Siguiente canción")
        sh.lay.addWidget(self.sugg_title)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Busca la primera canción…")
        self.search.setFixedWidth(220)
        self.search.textChanged.connect(lambda _t: self._t.start(200))
        sh.lay.addWidget(self.search)
        sh.lay.addStretch(1)
        sh.lay.addWidget(QLabel("Buscar en"))
        self.pool_combo = QComboBox()
        self.pool_combo.setMinimumWidth(180)
        self.pool_combo.currentIndexChanged.connect(lambda _i: self._rebuild_pool())
        sh.lay.addWidget(self.pool_combo)
        self.lossless = QCheckBox("Solo sin pérdida")
        self.lossless.toggled.connect(lambda _b: self._rebuild_pool())
        sh.lay.addWidget(self.lossless)
        sbl.addWidget(sh)
        self.sugg_table = QTableWidget(0, 7)
        dragout.enable(self.sugg_table, lambda i: self.pool.tracks[self.sugg[i.row()][0]].path)
        self.sugg_table.setHorizontalHeaderLabels(["Encaje", "Título", "Artista", "BPM", "Tono", "Energía", "Por qué"])
        self._style_table(self.sugg_table, (66, 220, 150, 50, 74, 56))
        self.sugg_table.doubleClicked.connect(lambda idx: self._add_suggestion(idx.row()))
        sbl.addWidget(self.sugg_table, 1)
        ab = ActionBar()
        self.hint = QLabel("Doble clic en una sugerencia para añadirla al final del set.")
        self.hint.setObjectName("Muted")
        ab.lay.addWidget(self.hint, 1)
        play = QPushButton("Escuchar")
        play.clicked.connect(lambda: self._play_sugg(self.sugg_table.currentRow()))
        ab.lay.addWidget(play)
        add = primary(QPushButton("Añadir al set"))
        add.clicked.connect(lambda: self._add_suggestion(self.sugg_table.currentRow()))
        ab.lay.addWidget(add)
        sbl.addWidget(ab)
        vs.addWidget(sbox)
        vs.setSizes([300, 260])
        rl.addWidget(vs, 1)
        split.addWidget(right)
        split.setSizes([200, 980])
        split.setStretchFactor(1, 1)
        self.stack.addWidget(split)
        lay.addWidget(self.stack, 1)
        self._t = QTimer(self)
        self._t.setSingleShot(True)
        self._t.timeout.connect(self._refresh_suggestions)
        self._loading = False

    @staticmethod
    def _style_table(t: QTableWidget, widths) -> None:
        t.setAlternatingRowColors(True)
        t.setShowGrid(False)
        t.verticalHeader().hide()
        t.verticalHeader().setDefaultSectionSize(19)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.horizontalHeader().setStretchLastSection(True)
        t.horizontalHeader().setHighlightSections(False)
        for i, w in enumerate(widths):
            t.setColumnWidth(i, w)
        tidy_view(t)

    # ------------------------------------------------------------------ datos
    def load(self, select_id: int | None = None) -> None:
        if self.app.catalog is None:
            return
        self.rows = Q.load_rows(self.app.db, with_fp=False)
        self.sets = S.list_sets(self.app.db)
        keep = select_id if select_id is not None else (self.current["id"] if self.current else None)
        self._loading = True
        self.pool_combo.blockSignals(True)
        cur_pool = self.pool_combo.currentData()
        self.pool_combo.clear()
        self.pool_combo.addItem("Toda la biblioteca", None)
        for c in C.list_crates(self.app.db):
            if c["folder"] != S.SETS_FOLDER:
                self.pool_combo.addItem(f"{c['folder'] + ' › ' if c['folder'] else ''}{c['name']}", c["id"])
        i = self.pool_combo.findData(cur_pool)
        self.pool_combo.setCurrentIndex(i if i >= 0 else 0)
        self.pool_combo.blockSignals(False)
        self.list.blockSignals(True)
        self.list.clear()
        sel = 0
        for k, s in enumerate(self.sets):
            it = QListWidgetItem(icons.icon("crates", 16), s["name"])
            it.setData(Qt.ItemDataRole.UserRole, s["id"])
            self.list.addItem(it)
            if s["id"] == keep:
                sel = k
        self.list.blockSignals(False)
        self._loading = False
        self.stack.setCurrentIndex(1 if self.sets else 0)
        self.summary.setText(util.plural(len(self.sets), "set", "sets"))
        self.app.sidebar.set_badge("sets", len(self.sets))
        self._rebuild_pool(reload_set=False)
        if self.sets:
            self.list.setCurrentRow(sel)
            self._set_selected(sel)

    def _rebuild_pool(self, reload_set: bool = True) -> None:
        if self._loading or self.app.catalog is None:
            return
        cat = self.app.catalog
        cid = self.pool_combo.currentData()
        qdir = os.path.normcase(self.app.settings.quarantine())
        if cid is None:
            tracks = [t for t in cat.audio if not os.path.normcase(t.path).startswith(qdir)]
        else:
            crate = next((c for c in C.list_crates(self.app.db) if c["id"] == cid), None)
            tracks = C.crate_tracks(self.app.db, cat, self.rows, crate) if crate else []
        # las canciones del set siempre tienen que estar en el pool (también las falsas: si no, al guardar el
        # orden desaparecerían del set)
        mine: set[str] = set()
        if self.current:
            have = {os.path.normcase(t.path) for t in tracks}
            for p in C.crate_paths(self.app.db, self.current["id"]):
                k = os.path.normcase(p)
                mine.add(k)
                t = cat.by_path.get(k)
                if t is not None and k not in have:
                    tracks.append(t)
        self.pool = S.Pool.build(tracks, self.rows, self.lossless.isChecked(), always=mine)
        if reload_set:
            self._load_sequence()

    def _set_selected(self, row: int) -> None:
        if self._loading:
            return
        self.current = self.sets[row] if 0 <= row < len(self.sets) else None
        if self.current is None:
            return
        meta = S.set_meta(self.current)
        self._loading = True
        i = self.template.findData(meta.get("template", "viaje"))
        self.template.setCurrentIndex(i if i >= 0 else 0)
        self.length.setValue(int(meta.get("length", 15)))
        self._loading = False
        self.title.setText(self.current["name"])
        self._rebuild_pool()

    def _load_sequence(self) -> None:
        self.seq, self.missing = [], []
        if self.current and self.pool:
            for p in C.crate_paths(self.app.db, self.current["id"]):
                k = self.pool.index.get(os.path.normcase(p))
                if k is None:
                    self.missing.append(p)
                else:
                    self.seq.append(k)
        self._render()

    def _save_sequence(self) -> None:
        if self.current and self.pool:
            S.set_order(self.app.db, self.current["id"], [self.pool.tracks[i].path for i in self.seq])

    def _meta_changed(self, *_):
        if self._loading or not self.current:
            return
        S.save_meta(self.app.db, self.current["id"], {"template": self.template.currentData(),
                                                      "length": self.length.value()})
        self.current["rules"] = json.dumps({"template": self.template.currentData(), "length": self.length.value()})
        self._render()

    # ------------------------------------------------------------------ pintar
    def _info(self, k: int) -> dict:
        return self.rows.get(os.path.normcase(self.pool.tracks[k].path)) or {}

    def _cell(self, t: QTableWidget, r: int, c: int, text: str, color: str | None = None, right: bool = False):
        it = QTableWidgetItem(text)
        if color:
            it.setForeground(QBrush(QColor(color)))
        if right:
            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        t.setItem(r, c, it)

    def _render(self) -> None:
        pool = self.pool
        tpl, length = self.template.currentData() or "viaje", self.length.value()
        self.table.setRowCount(len(self.seq))
        energies, bpms, levels = [], [], []
        total = 0.0
        for r, k in enumerate(self.seq):
            t = pool.tracks[k]
            i = self._info(k)
            total += float(i.get("duration") or t.duration or 0)
            lv, why = ("", "inicio")
            if r > 0:
                lv, why = S.describe(pool, self.seq[r - 1], k, S.target_energy(tpl, r, max(length, len(self.seq))))
            for c, (txt, right) in enumerate([
                (str(r + 1), True), (t.title or t.stem, False), (t.artist or "—", False),
                (f"{pool.bpm[k]:.1f}".rstrip("0").rstrip(".") if pool.bpm[k] else "", True),
                (f"{i.get('camelot') or ''}  {i.get('keyname') or ''}".strip(), False),
                (f"{pool.energy[k]:.0f}" if pool.energy[k] else "", True),
                ((LEVEL_TEXT[lv] + " · " + why) if lv else why, False),
                (util.duration(i.get("duration") or t.duration), True)]):
                self._cell(self.table, r, c, txt, LEVEL_COLOR.get(lv) if c == 6 else None, right)
            energies.append(float(pool.energy[k]))
            bpms.append(float(pool.bpm[k]))
            levels.append(lv)
        clashes = levels.count("choque")
        self.info.setText(f"{util.plural(len(self.seq), 'canción', 'canciones')} · {util.duration(total) or '0:00'}"
                          + (f" · {util.plural(clashes, 'choque', 'choques')}" if clashes else "")
                          + (f" · {len(self.missing)} sin encontrar" if self.missing else ""))
        self.curve.set_data(energies, bpms, levels, tpl, length, self.table.currentRow())
        self._refresh_suggestions()

    def _refresh_suggestions(self) -> None:
        pool = self.pool
        if pool is None or not self.current:
            self.sugg_table.setRowCount(0)
            return
        tpl, length = self.template.currentData() or "viaje", self.length.value()
        self.search.setVisible(not self.seq)
        if not self.seq:
            self.sugg_title.setText("Para empezar")
            target = S.target_energy(tpl, 0, length)
            q = self.search.text().strip().lower()
            idx = [k for k, t in enumerate(pool.tracks)
                   if not q or q in f"{t.title} {t.artist} {t.name}".lower()]
            idx.sort(key=lambda k: (abs(float(pool.energy[k] or 5) - target), 0 if pool.bpm[k] > 0 else 1))
            self.sugg = [(k, 0.0) for k in idx[:60]]
            self.hint.setText(f"Elige con qué abrir: arriba las de energía cercana a {target:.0f}, que es lo que pide "
                              "la curva al principio.")
        else:
            self.sugg_title.setText(f"Siguiente canción (n.º {len(self.seq) + 1})")
            self.sugg = S.suggestions(pool, self.seq, tpl, length, 40)
            target = S.target_energy(tpl, len(self.seq), max(length, len(self.seq) + 1))
            self.hint.setText(f"Ordenadas por encaje con «{pool.tracks[self.seq[-1]].title or pool.tracks[self.seq[-1]].stem}»"
                              f" y la energía que pide la curva ({target:.0f}). Doble clic para añadir.")
        self.sugg_table.setRowCount(len(self.sugg))
        for r, (k, sc) in enumerate(self.sugg):
            t = pool.tracks[k]
            i = self._info(k)
            lv, why = ("", "")
            if self.seq:
                lv, why = S.describe(pool, self.seq[-1], k)
            for c, (txt, right) in enumerate([
                (f"{sc * 100:.0f} %" if self.seq else "", True), (t.title or t.stem, False), (t.artist or "—", False),
                (f"{pool.bpm[k]:.1f}".rstrip("0").rstrip(".") if pool.bpm[k] else "", True),
                (f"{i.get('camelot') or ''}  {i.get('keyname') or ''}".strip(), False),
                (f"{pool.energy[k]:.0f}" if pool.energy[k] else "", True),
                ((LEVEL_TEXT[lv] + " · " + why) if lv else "", False)]):
                self._cell(self.sugg_table, r, c, txt, LEVEL_COLOR.get(lv) if c in (0, 6) else None, right)

    # ------------------------------------------------------------------ acciones
    def new_set(self, paths: list[str] | None = None) -> int | None:
        dlg = NewSetDialog(self.window())
        if not dlg.exec():
            return None
        cid = S.new_set(self.app.db, dlg.name.text().strip(), dlg.template.currentData(), dlg.length.value())
        if paths:
            C.add_to_crate(self.app.db, cid, paths)
        self.current = None
        self.load(cid)
        return cid

    def _add_suggestion(self, row: int) -> None:
        if not (0 <= row < len(self.sugg)) or not self.current:
            return
        self.seq.append(self.sugg[row][0])
        self._save_sequence()
        self._render()
        self.table.selectRow(len(self.seq) - 1)

    def _move(self, d: int) -> None:
        r = self.table.currentRow()
        j = r + d
        if 0 <= r < len(self.seq) and 0 <= j < len(self.seq):
            self.seq[r], self.seq[j] = self.seq[j], self.seq[r]
            self._save_sequence()
            self._render()
            self.table.selectRow(j)

    def _remove(self) -> None:
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()}, reverse=True)
        for r in rows:
            if 0 <= r < len(self.seq):
                self.seq.pop(r)
        if rows:
            self._save_sequence()
            self._render()

    def _row_selected(self) -> None:
        self.curve.selected = self.table.currentRow()
        self.curve.update()

    def _play_set(self, row: int) -> None:
        if 0 <= row < len(self.seq):
            self.app.play(self.pool.tracks[self.seq[row]].path)

    def _play_sugg(self, row: int) -> None:
        if 0 <= row < len(self.sugg):
            self.app.play(self.pool.tracks[self.sugg[row][0]].path)

    def autocomplete(self) -> None:
        if not self.current or self.pool is None:
            return
        if not self.seq:
            self.app.sheet("Elige primero con qué abrir", "Añade la primera canción del set y Cajón completa el resto "
                           "siguiendo la curva.", ["Vale"], "Vale", icon="crates")
            return
        length = self.length.value()
        if len(self.seq) >= length:
            self.length.setValue(len(self.seq) + 5)
            length = self.length.value()
        before = len(self.seq)
        self.seq = S.autocomplete(self.pool, self.seq, self.template.currentData(), length)
        self._save_sequence()
        self._render()
        clashes = sum(1 for a, b in zip(self.seq, self.seq[1:]) if S.describe(self.pool, a, b)[0] == "choque")
        self.app.lcd_flash("Set", f"{util.plural(len(self.seq) - before, 'canción añadida', 'canciones añadidas')}"
                                  + (f" · {clashes} choques" if clashes else " · sin choques"), 6000)
        if len(self.seq) < length:
            analyzed = int((self.pool.bpm > 0).sum())
            self.app.sheet(f"Solo he podido llegar a {len(self.seq)} canciones",
                           f"Hay {util.plural(analyzed, 'canción analizada', 'canciones analizadas')} con BPM y tono "
                           "donde buscar. Analiza tu biblioteca (Herramientas → Calidad) o busca en «Toda la "
                           "biblioteca» para tener más donde elegir.", ["Vale"], "Vale", icon="crates")

    def to_usb(self) -> None:
        if not self.current:
            return
        self.app.go("crates")
        self.app.crates_view.load(self.current["id"])
        QTimer.singleShot(600, self.app.crates_view.prepare_usb)

    def _set_menu(self, pos) -> None:
        r = self.table.rowAt(pos.y())
        if not (0 <= r < len(self.seq)):
            return
        t = self.pool.tracks[self.seq[r]]
        m = QMenu(self)
        m.addAction("Escuchar", lambda: self._play_set(r))
        m.addAction("Ver espectro", lambda: self.app.analyze_quality(t.path))
        m.addAction("Quitar del set", self._remove)
        m.addAction("Rehacer desde aquí", lambda: self._redo_from(r))
        self.app.info_action(m, [t.path])
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _redo_from(self, r: int) -> None:
        self.seq = self.seq[: r + 1]
        self.seq = S.autocomplete(self.pool, self.seq, self.template.currentData(), self.length.value())
        self._save_sequence()
        self._render()

    def _list_menu(self, pos) -> None:
        it = self.list.itemAt(pos)
        if not it:
            return
        cid = it.data(Qt.ItemDataRole.UserRole)
        m = QMenu(self)

        def rename():
            from PySide6.QtWidgets import QInputDialog
            name, ok = QInputDialog.getText(self, "Renombrar set", "Nombre", text=it.text())
            if ok and name.strip():
                with self.app.db.connect() as con:
                    con.execute("UPDATE crates SET name=? WHERE id=?", (name.strip(), cid))
                self.load(cid)

        def delete():
            if self.app.sheet(f"¿Eliminar el set «{it.text()}»?", "Solo se borra el set: tus canciones no se tocan.",
                              ["Cancelar", "Eliminar"], "Eliminar", "Cancelar", icon="crates") == "Eliminar":
                C.delete_crate(self.app.db, cid)
                self.current = None
                self.load()
        m.addAction("Renombrar…", rename)
        m.addAction("Eliminar", delete)
        m.exec(self.list.viewport().mapToGlobal(pos))
