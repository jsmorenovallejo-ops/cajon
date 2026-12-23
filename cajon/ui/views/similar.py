"""«Suena parecido a esta»: eliges una canción y salen las de tu biblioteca con un sonido parecido."""
from __future__ import annotations

import os

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QStackedWidget, QTableView, QVBoxLayout, QWidget)

from ... import crates as C
from ... import normalize as N
from ... import quality as Q
from ...similar import Match, SimilarityIndex
from .. import dragout, fonts, icons, util
from ..widgets import ActionBar, EmptyState, HeaderBar, SCORE_ROLE, ScoreDelegate, SectionLabel, primary, tidy_view


class MatchModel(QAbstractTableModel):
    COLS = ["Parecido", "Título", "Artista", "BPM", "Tono", "Energía", "Género", "Por qué"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: list[Match] = []
        self.rows: dict[str, dict] = {}

    def set_items(self, items, rows) -> None:
        self.beginResetModel()
        self.items, self.rows = items, rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=QModelIndex()):
        return len(self.COLS)

    def headerData(self, s, o, role=Qt.ItemDataRole.DisplayRole):
        if o == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.COLS[s]
        return None

    def data(self, idx, role=Qt.ItemDataRole.DisplayRole):
        if not idx.isValid():
            return None
        m = self.items[idx.row()]
        t = m.track
        i = self.rows.get(os.path.normcase(t.path)) or {}
        c = idx.column()
        if role == SCORE_ROLE and c == 0:
            return m.score
        if role == Qt.ItemDataRole.DisplayRole:
            if c == 0:
                return ""
            return [None, t.title or t.stem, t.artist or "—",
                    f"{i['bpm']:.1f}".rstrip("0").rstrip(".") if i.get("bpm") else "",
                    f"{i.get('camelot') or ''}  {i.get('keyname') or ''}".strip(),
                    str(i.get("energy") or ""), t.genre, " · ".join(m.reasons)][c]
        if role == Qt.ItemDataRole.TextAlignmentRole and c in (3, 5):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole and c == 7:
            return QBrush(QColor("#555555"))
        if role == Qt.ItemDataRole.ToolTipRole:
            return t.path
        return None


class SimilarView(QWidget):
    HINT = "Doble clic o Espacio para escuchar · «Parecidas a esta» para seguir tirando del hilo"

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.index: SimilarityIndex | None = None
        self._cat_id = None
        self.rows: dict[str, dict] = {}
        self.ref: str = ""
        self.trail: list[str] = []
        self._pending = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        hb = HeaderBar()
        hb.lay.addWidget(SectionLabel("Suena parecido"))
        self.summary = QLabel("")
        self.summary.setObjectName("Muted")
        hb.lay.addSpacing(8)
        hb.lay.addWidget(self.summary)
        hb.lay.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Busca una canción para empezar…")
        self.search.setFixedWidth(260)
        self.search.textChanged.connect(lambda _t: self._st.start(200))
        hb.lay.addWidget(self.search)
        lay.addWidget(hb)

        self.stack = QStackedWidget()
        self.empty = EmptyState("note", "Encuentra lo que suena parecido",
                                "Elige una canción (aquí arriba, o clic derecho → «Buscar parecidas» en cualquier lista) "
                                "y Cajón te enseña las de tu biblioteca con un sonido parecido: timbre, tempo, energía "
                                "y armonía. Ideal para redescubrir música olvidada o montar sets.")
        self.empty_btn = self.empty.add_button("Analizar mi biblioteca", True)
        self.empty_btn.clicked.connect(self.analyze)
        self.stack.addWidget(self.empty)

        # elegir la canción de partida: todas las analizadas (o las que casan con la búsqueda)
        browse = QWidget()
        bl = QVBoxLayout(browse)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        bh = QWidget()
        bh.setObjectName("Pinstripe")
        bh.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bhl = QHBoxLayout(bh)
        bhl.setContentsMargins(12, 7, 12, 7)
        self.pick_hint = QLabel("")
        self.pick_hint.setFont(fonts.ui_font(13, QFont.Weight.DemiBold))
        bhl.addWidget(self.pick_hint, 1)
        self.more_btn = QPushButton("Analizar las que faltan")
        self.more_btn.clicked.connect(self.analyze)
        self.more_btn.hide()
        bhl.addWidget(self.more_btn)
        surprise = QPushButton("Sorpréndeme")
        surprise.setToolTip("Empieza por una canción al azar")
        surprise.clicked.connect(self._surprise)
        bhl.addWidget(surprise)
        bl.addWidget(bh)
        self.picker = QListWidget()
        dragout.enable(self.picker, dragout.item_paths(self.picker))
        self.picker.setAlternatingRowColors(True)
        # un clic basta: esta lista solo sirve para elegir la canción de partida
        self.picker.itemClicked.connect(lambda it: self.show_for(it.data(Qt.ItemDataRole.UserRole)))
        self.picker.itemActivated.connect(lambda it: self.show_for(it.data(Qt.ItemDataRole.UserRole)))
        bl.addWidget(self.picker, 1)
        self.stack.addWidget(browse)

        main = QWidget()
        ml = QVBoxLayout(main)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        top = QWidget()
        top.setObjectName("Pinstripe")
        top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        tl = QHBoxLayout(top)
        tl.setContentsMargins(12, 6, 12, 6)
        self.back = QPushButton("Atrás")
        self.back.setToolTip("Volver a la canción anterior del recorrido (o a la lista para elegir otra)")
        self.back.clicked.connect(self.go_back)
        tl.addWidget(self.back)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.title = QLabel("")
        self.title.setFont(fonts.ui_font(15, QFont.Weight.DemiBold))
        self.meta = QLabel("")
        self.meta.setObjectName("Muted")
        col.addWidget(self.title)
        col.addWidget(self.meta)
        tl.addLayout(col, 1)
        play = QPushButton("Escuchar")
        play.clicked.connect(lambda: self.ref and self.app.play(self.ref))
        tl.addWidget(play)
        ml.addWidget(top)
        frow = QWidget()
        frow.setObjectName("Pinstripe")
        frow.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        fl = QHBoxLayout(frow)
        fl.setContentsMargins(12, 2, 12, 6)
        self.f_bpm = QCheckBox("Tempo cercano (±6 %)")
        self.f_key = QCheckBox("Tono compatible")
        self.f_art = QCheckBox("Incluir el mismo artista")
        for c in (self.f_bpm, self.f_key, self.f_art):
            c.toggled.connect(lambda _b: self._refresh())
            fl.addWidget(c)
        fl.addStretch(1)
        fl.addWidget(QLabel("Buscar en"))
        self.pool = QComboBox()
        self.pool.setMinimumWidth(180)
        self.pool.currentIndexChanged.connect(lambda _i: self._refresh())
        fl.addWidget(self.pool)
        ml.addWidget(frow)
        self.model = MatchModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        dragout.enable(self.table, lambda i: self.model.items[i.row()].track.path)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(19)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setHighlightSections(False)
        for i, w in enumerate((74, 220, 150, 50, 74, 54, 100)):
            self.table.setColumnWidth(i, w)
        tidy_view(self.table)
        self.table.setItemDelegateForColumn(0, ScoreDelegate(self.table))
        self.table.doubleClicked.connect(lambda idx: self._play(idx.row()))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        QShortcut(QKeySequence(Qt.Key.Key_Space), self.table, activated=lambda: self._play(self.table.currentIndex().row()),
                  context=Qt.ShortcutContext.WidgetShortcut)
        self.res_stack = QStackedWidget()
        self.res_stack.addWidget(self.table)
        self.res_empty = EmptyState("note", "Nada parecido por aquí", "")
        self.res_other = self.res_empty.add_button("Elegir otra canción", True)
        self.res_other.clicked.connect(self.browse)
        self.res_stack.addWidget(self.res_empty)
        ml.addWidget(self.res_stack, 1)
        ab = ActionBar()
        self.hint = QLabel(self.HINT)
        self.hint.setObjectName("Muted")
        ab.lay.addWidget(self.hint, 1)
        chain = QPushButton("Parecidas a esta")
        chain.clicked.connect(self._chain)
        ab.lay.addWidget(chain)
        crate = primary(QPushButton("Crear cajón con estas"))
        crate.clicked.connect(self._make_crate)
        ab.lay.addWidget(crate)
        ml.addWidget(ab)
        self.stack.addWidget(main)
        lay.addWidget(self.stack, 1)
        self._st = QTimer(self)
        self._st.setSingleShot(True)
        self._st.timeout.connect(self._search)

    # ------------------------------------------------------------------ índice
    def load(self, then=None) -> None:
        cat = self.app.catalog
        if cat is None:
            return
        self.pool.blockSignals(True)
        cur = self.pool.currentData()
        self.pool.clear()
        self.pool.addItem("Toda la música", None)
        for c in C.list_crates(self.app.db):
            self.pool.addItem(f"{c['folder'] + ' › ' if c['folder'] else ''}{c['name']}", c["id"])
        for w in self.app.settings.work_dirs:
            self.pool.addItem(f"Carpeta: {os.path.basename(w.rstrip(chr(92) + '/')) or w}", "dir:" + w)
        i = self.pool.findData(cur)
        self.pool.setCurrentIndex(i if i >= 0 else 0)
        self.pool.blockSignals(False)
        if self.index is not None and self._cat_id == id(cat):
            self._after_index(then)
            return
        self._build(lambda: self._after_index(then))

    def _build(self, after, on_error=None) -> None:
        """Rehace el índice de huellas en segundo plano (lee la tabla de calidad de la base de datos)."""
        cat = self.app.catalog
        db, qdir = self.app.db, os.path.normcase(self.app.settings.quarantine())

        def job(progress, cancel):
            rows = Q.load_rows(db, with_fp=False)
            tracks = [t for t in cat.audio if not os.path.normcase(t.path).startswith(qdir)]
            return rows, SimilarityIndex(tracks, rows)

        def done(r):
            self.rows, self.index = r
            self._cat_id = id(cat)
            after()
        self.app.runner.run(job, done, on_error)

    def warm(self, done) -> None:
        """Prepara el índice durante la pantalla de carga; done() se llama siempre (vaya bien o mal)."""
        if self.app.catalog is None:
            done()
            return
        self._build(done, lambda _err: done())

    def _after_index(self, then=None) -> None:
        n = len(self.index) if self.index else 0
        cat = self.app.catalog
        total = len(cat.audio) if cat else 0
        qdir = os.path.normcase(self.app.settings.quarantine())
        pool = [t for t in cat.audio if not os.path.normcase(t.path).startswith(qdir)] if cat else []
        self._pending = len(Q.pending(pool, self.rows))
        self.summary.setText(f"{util.n(n)} de {util.n(total)} canciones con huella de sonido")
        self._sync_buttons()
        if n < 2:
            if not self.app.quality_running:
                self.empty.set_texts("Primero, que Cajón escuche tu música",
                                     "Para comparar cómo suenan, cada canción tiene que analizarse una vez. Pulsa "
                                     "«Analizar mi biblioteca» y puedes seguir usando la app mientras tanto.")
            self.stack.setCurrentIndex(0)
            return
        if then:
            then()
        elif self.ref:
            self._refresh()
        else:
            self.browse()

    # ------------------------------------------------------------------ analizar
    def analyze(self) -> None:
        """«Analizar mi biblioteca»: escucha lo pendiente y, al acabar, enseña con qué empezar."""
        if self.app.catalog is None:
            self.empty.set_texts("Cargando tu biblioteca…", "Un segundo: en cuanto esté, empiezo a analizar.")
            QTimer.singleShot(600, self.analyze)
            return
        if self.app.heavy:
            self.app.lcd_flash("Un momento", "Termina la tarea en marcha y analizo", 3000)
            return
        self.app.run_quality(then=self._analysis_done)
        self._sync_buttons()

    def _analysis_done(self) -> None:
        self._cat_id = None  # hay huellas nuevas: rehacer el índice
        self.load(then=self._pick_start)

    def quality_progress(self, done: int, total: int) -> None:
        """Lo llama la ventana mientras se analiza (así esta pantalla no parece parada)."""
        pct = int(100 * done / total) if total else 0
        if self.stack.currentIndex() == 0:
            self.empty.set_texts("Escuchando tu música…",
                                 f"{util.n(done)} de {util.n(total)} canciones ({pct} %). En cuanto acabe te enseño "
                                 "las que suenan parecido. Puedes seguir usando la app mientras tanto.")
        self._sync_buttons(f"Analizando… {pct} %")

    def quality_finished(self) -> None:
        self._sync_buttons()

    def _sync_buttons(self, running_text: str = "Analizando…") -> None:
        running = self.app.quality_running
        pending = getattr(self, "_pending", 0)
        for b, idle in ((self.empty_btn, "Analizar mi biblioteca"),
                        (self.more_btn, f"Analizar {util.plural(pending, 'canción que falta', 'canciones que faltan')}")):
            b.setEnabled(not running)
            b.setText(running_text if running else idle)
        self.empty_btn.setVisible(running or pending > 0 or not self.index or len(self.index) < 2)
        self.more_btn.setVisible(running or pending > 0)

    # ------------------------------------------------------------------ elegir la de partida
    def _pick_start(self) -> None:
        """Tras analizar: la que suena ahora (si está analizada) o la lista para elegir."""
        if self.index is None or len(self.index) < 2:
            return
        if self.ref and self.index.index.get(os.path.normcase(self.ref)) is not None:
            self._refresh()
            return
        p = self.app.player.path if self.app.player.is_active() else ""
        if p and self.index.index.get(os.path.normcase(p)) is not None:
            self.show_for(p)
            return
        self.browse()

    def browse(self) -> None:
        """La lista de canciones analizadas para elegir con cuál empezar."""
        if self.index is None or len(self.index) < 2:
            self.stack.setCurrentIndex(0)
            return
        self._fill_picker(N.tokens(self.search.text()))
        if self.stack.currentIndex() != 1:
            self.stack.setCurrentIndex(1)
            from .. import motion
            motion.fade_in(self.picker, 220)

    def _fill_picker(self, q: list[str]) -> None:
        self.picker.clear()
        tracks = self.index.tracks
        if q:
            tracks = [t for t in tracks if all(w in " ".join(N.tokens(f"{t.title} {t.artist} {t.name}")) for w in q)]
        else:
            tracks = sorted(tracks, key=lambda t: (N.fold(t.artist or "~"), N.fold(t.title or t.stem)))
        cap = 300 if q else 5000
        for t in tracks[:cap]:
            it = QListWidgetItem(icons.icon("note", 16), " — ".join(x for x in (t.title or t.stem, t.artist) if x))
            it.setData(Qt.ItemDataRole.UserRole, t.path)
            it.setToolTip(t.path)
            self.picker.addItem(it)
        if q:
            self.pick_hint.setText(f"{util.plural(len(tracks), 'canción', 'canciones')} con «{self.search.text().strip()}»"
                                   " · haz clic en una para ver las que suenan parecido" if tracks else
                                   "Nada con ese nombre entre las canciones analizadas")
        else:
            self.pick_hint.setText(f"Elige una canción y te enseño las que suenan parecido · "
                                   f"{util.plural(len(tracks), 'canción analizada', 'canciones analizadas')}")

    def _surprise(self) -> None:
        if self.index is not None and len(self.index):
            import random
            self.show_for(random.choice(self.index.tracks).path)

    def show_for(self, path: str, push: bool = True) -> None:
        if not path:
            return
        if self.index is None or self._cat_id != id(self.app.catalog):
            self.load(then=lambda: self.show_for(path, push))
            return
        if self.index.index.get(os.path.normcase(path)) is None:
            self.app.sheet("Esta canción aún no está analizada",
                           "Analízala (o toda la biblioteca) en Herramientas → Calidad y vuelve a probar.",
                           ["Vale"], "Vale", icon="note")
            return
        if push and self.ref and self.ref != path:
            self.trail.append(self.ref)
        self.ref = path
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._refresh()

    def go_back(self) -> None:
        if self.trail:
            self.show_for(self.trail.pop(), push=False)
        else:
            self.browse()

    def _refresh(self) -> None:
        if not self.ref or self.index is None:
            return
        t = self.app.catalog.by_path.get(os.path.normcase(self.ref)) if self.app.catalog else None
        i = self.rows.get(os.path.normcase(self.ref)) or {}
        if t is not None:
            self.title.setText(" — ".join(x for x in (t.title or t.stem, t.artist) if x))
        meta = []
        if i.get("bpm"):
            meta.append(f"{i['bpm']:.0f} BPM")
        if i.get("camelot"):
            meta.append(f"{i['camelot']} ({i.get('keyname')})")
        if i.get("energy"):
            meta.append(f"energía {i['energy']}")
        if t is not None and t.genre:
            meta.append(t.genre)
        self.meta.setText(" · ".join(meta) + (f"   ·   recorrido: {len(self.trail) + 1}" if self.trail else ""))
        self.back.setText("Atrás" if self.trail else "Otra canción")
        pool = None
        pd = self.pool.currentData()
        if isinstance(pd, int):
            crate = next((c for c in C.list_crates(self.app.db) if c["id"] == pd), None)
            if crate:
                pool = {os.path.normcase(x.path) for x in C.crate_tracks(self.app.db, self.app.catalog, self.rows, crate)}
        elif isinstance(pd, str) and pd.startswith("dir:"):
            d = os.path.normcase(pd[4:]).rstrip("\\/") + os.sep
            pool = {os.path.normcase(x.path) for x in self.index.tracks if os.path.normcase(x.path).startswith(d)}
        opts = dict(bpm_window=0.06 if self.f_bpm.isChecked() else 0.0, key_compatible=self.f_key.isChecked(),
                    pool=pool)
        items = self.index.similar(self.ref, 80, same_artist=self.f_art.isChecked(), **opts)
        note = ""
        if not items and not self.f_art.isChecked():
            items = self.index.similar(self.ref, 80, same_artist=True, **opts)
            if items:
                note = "Solo se le parecen canciones del mismo artista: te las enseño igualmente"
        self.model.set_items(items, self.rows)
        self.hint.setText(note or self.HINT)
        if items:
            self.res_stack.setCurrentIndex(0)
        else:
            filters = bool(opts["bpm_window"] or opts["key_compatible"] or pool is not None)
            self.res_empty.set_texts(
                "Nada parecido por aquí",
                "Con estos filtros no queda ninguna. Prueba a quitar alguno (tempo, tono o «Buscar en»)." if filters else
                "Ninguna canción de tu biblioteca se parece lo bastante a esta. Prueba con otra o analiza más música.")
            self.res_stack.setCurrentIndex(1)
        self.stack.setCurrentIndex(2)
        from .. import motion
        motion.fade_in(self.res_stack.currentWidget(), 220)
        if items:
            self.table.selectRow(0)

    def _search(self) -> None:
        if self.index is None or len(self.index) < 2:
            return
        if not N.tokens(self.search.text()) and self.ref:
            self.stack.setCurrentIndex(2)
            return
        self.browse()

    # ------------------------------------------------------------------ acciones
    def _play(self, row: int) -> None:
        if 0 <= row < len(self.model.items):
            self.app.play(self.model.items[row].track.path)

    def _chain(self) -> None:
        row = self.table.currentIndex().row()
        if 0 <= row < len(self.model.items):
            self.show_for(self.model.items[row].track.path)

    def _menu(self, pos) -> None:
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        t = self.model.items[idx.row()].track
        m = QMenu(self)
        m.addAction("Escuchar", lambda: self.app.play(t.path))
        m.addAction("Parecidas a esta", lambda: self.show_for(t.path))
        m.addAction("Ver espectro", lambda: self.app.analyze_quality(t.path))
        sel = [self.model.items[i.row()].track.path for i in self.table.selectionModel().selectedRows()] or [t.path]
        self.app.crate_menu(m, sel)
        m.addAction("Mostrar en el Explorador", lambda: util.reveal(t.path))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _make_crate(self) -> None:
        if not self.ref or not self.model.items:
            return
        t = self.app.catalog.by_path.get(os.path.normcase(self.ref))
        name = f"Suena como {(t.title or t.stem) if t else 'esta'}"[:60]
        paths = [self.ref] + [m.track.path for m in self.model.items[:40]]
        cid = C.save_crate(self.app.db, name, "Parecidas", smart=False)
        C.add_to_crate(self.app.db, cid, paths)
        if self.app.sheet(f"Cajón «{name}» creado", f"{util.plural(len(paths), 'canción', 'canciones')} (la de partida "
                          "y las 40 más parecidas). Puedes exportarlo o llevarlo al USB desde Cajones.",
                          ["Vale", "Abrir en Cajones"], "Vale", icon="crates") == "Abrir en Cajones":
            self.app.go("crates")
            self.app.crates_view.load(cid)
