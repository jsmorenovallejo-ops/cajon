"""Ventana principal: barra unificada + LCD, lista lateral, vistas y barra de estado."""
from __future__ import annotations

import ctypes
import os
import time

from PySide6.QtCore import QByteArray, QModelIndex, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QHBoxLayout, QMenu, QSplitter,
                               QStackedWidget, QToolButton, QTreeView, QVBoxLayout, QWidget)

from .. import APP_NAME
from .. import normalize as N
from ..db import DB
from ..index import scan
from ..matcher import Catalog
from ..mover import execute, undo_batch
from ..paths import is_within, protected_dirs
from ..settings import Settings
from ..soulseek import apply_rules
from . import icons, theme, util
from ..analysis import verdict
from ..tags import read_stream_info
from .analyzer import AudioAnalyzer
from .player import Preview
from .transport import Transport
from .updates import Updates
from ..models import AUDIO_EXT
from .prefs import PrefsDialog
from .preview import PreviewPanel, describe
from .views.history import HistoryView
from .. import quality as Q
from ..mover import Unit, plan_units
from .views.inbox import InboxView
from .views.crates import CratesView
from .views.sets import SetsView
from .views.tagging import TaggingView
from .views.folder import FolderView
from .views.similar import SimilarView
from .views.cues import CuesView
from .views.quality import DuplicatesView, QualityView
from .views.library import LibraryView
from .views.rules import RulesView
from .views.sweep import SweepView
from .widgets import (LCD, LogoWatermark, MiniBar, SearchField, Sheet, Signature, SourceList, StatusBar,
                      ToolbarButton, UnifiedToolbar)
from .workers import Runner


class _Bridge(QObject):
    changed = Signal()


class Grip(QWidget):
    """Borde invisible para redimensionar una ventana sin marco."""

    def __init__(self, parent, edges):
        super().__init__(parent)
        self.edges = edges
        cursors = {
            Qt.Edge.LeftEdge: Qt.CursorShape.SizeHorCursor, Qt.Edge.RightEdge: Qt.CursorShape.SizeHorCursor,
            Qt.Edge.TopEdge: Qt.CursorShape.SizeVerCursor, Qt.Edge.BottomEdge: Qt.CursorShape.SizeVerCursor,
        }
        if edges in (Qt.Edge.LeftEdge | Qt.Edge.TopEdge, Qt.Edge.RightEdge | Qt.Edge.BottomEdge):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif edges in (Qt.Edge.RightEdge | Qt.Edge.TopEdge, Qt.Edge.LeftEdge | Qt.Edge.BottomEdge):
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        else:
            self.setCursor(cursors.get(edges, Qt.CursorShape.ArrowCursor))

    def mousePressEvent(self, e):
        h = self.window().windowHandle()
        if h is not None and e.button() == Qt.MouseButton.LeftButton:
            h.startSystemResize(self.edges)


class MainWindow(QWidget):
    PAGES = ("sweep", "library", "untagged", "inbox", "rules", "history")

    def __init__(self, settings: Settings, db: DB):
        super().__init__()
        self.settings = settings
        self.db = db
        self.catalog: Catalog | None = None
        self.pending_sweep: str | None = None
        self.heavy = False
        self.quality_running = False
        self._qtask = None
        self._quality_then: list = []
        # pantalla de carga (app.py): on_boot(%, texto, techo) mientras arranca y on_boot_done() al terminar
        self.booting = False
        self.on_boot = None
        self.on_boot_done = None
        self.updates = Updates(self)
        self.update_path = ""   # .exe nuevo ya descargado: app.main lo instala al cerrarse
        self._inbox_pending = False
        self._observer = None
        self._lcd_timer = QTimer(self)
        self._lcd_timer.setSingleShot(True)
        self._lcd_timer.timeout.connect(self.lcd_idle)
        self.frameless = not settings.native_frame
        self.setObjectName("Window")
        self.setWindowTitle(APP_NAME)
        icon = icons.icon("app", 32)
        icon.addPixmap(icons.pixmap("app", 256, 1))
        self.setWindowIcon(icon)
        if self.frameless:
            self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint |
                                Qt.WindowType.WindowMinMaxButtonsHint | Qt.WindowType.WindowSystemMenuHint)
        self.setMinimumSize(1000, 620)
        self.runner = Runner(self)
        self.player = Preview(self)
        self.player.started.connect(self._play_started)
        self.player.stopped.connect(self._play_stopped)
        self.player.position.connect(self._on_position)
        self.player.paused.connect(lambda p: (self.preview.set_playing(not p), self.lcd.set_playing(not p),
                                              self.transport.set_playing(not p)))
        self.player.ended.connect(self._play_ended)
        self.player.set_volume(settings.volume)
        self._vol_save = QTimer(self)
        self._vol_save.setSingleShot(True)
        self._vol_save.timeout.connect(self.settings.save)
        self.analyzer = AudioAnalyzer(self)
        self.analyzer.progress.connect(lambda path, f: self.preview.set_loading(f)
                                       if os.path.normcase(path) == os.path.normcase(self.preview.path) else None)
        self.analyzer.finished.connect(self._analysis_done)
        self.analyzer.failed.connect(lambda path, msg: self.preview.set_failed(msg)
                                     if os.path.normcase(path) == os.path.normcase(self.preview.path) else None)
        self._last_sec = -1

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # barra unificada
        self.toolbar = UnifiedToolbar(APP_NAME, self, frameless=self.frameless)
        self.toolbar.lights.closeClicked.connect(self.close)
        self.toolbar.lights.minimizeClicked.connect(self.showMinimized)
        self.toolbar.lights.zoomClicked.connect(lambda: self.showNormal() if self.isMaximized() else self.showMaximized())
        row = self.toolbar.row
        self.b_scan = ToolbarButton("Indexar", "refresh")
        self.b_scan.setToolTip("Buscar cambios en tus carpetas (Ctrl+R)")
        self.b_scan.clicked.connect(lambda: self.rescan())
        self.b_undo = ToolbarButton("Deshacer", "undo")
        self.b_undo.setToolTip("Deshacer el último lote (Ctrl+Z)")
        self.b_undo.clicked.connect(self.undo_last)
        self.b_prefs = ToolbarButton("Ajustes", "gear")
        self.b_prefs.clicked.connect(lambda: self.open_prefs())
        for b in (self.b_scan, self.b_undo, self.b_prefs):
            row.addWidget(b)
        row.addStretch(1)
        self.transport = Transport()
        self.transport.volume.setValue(settings.volume, emit=False)
        self.transport.prevClicked.connect(lambda: self.skip(-1))
        self.transport.nextClicked.connect(lambda: self.skip(1))
        self.transport.playClicked.connect(self.transport_play)
        self.transport.volumeChanged.connect(self._volume_changed)
        tw = QWidget()
        twl = QVBoxLayout(tw)
        twl.setContentsMargins(0, 0, 0, 0)
        twl.addStretch(1)
        twl.addWidget(self.transport)
        twl.addStretch(1)
        row.addWidget(tw)
        row.addSpacing(8)
        self.lcd = LCD()
        self.lcd.clicked.connect(lambda: self.player.stop() if self.player.is_playing() else None)
        row.addWidget(self.lcd, 3)
        row.addStretch(1)
        self.search = SearchField("Barrer artista")
        self.search.returnPressed.connect(self._search_enter)
        self.search.textChanged.connect(self._search_text)
        sw = QWidget()
        swl = QVBoxLayout(sw)
        swl.setContentsMargins(0, 0, 0, 0)
        swl.addStretch(1)
        swl.addWidget(self.search)
        swl.addStretch(1)
        row.addWidget(sw)
        root.addWidget(self.toolbar)

        # cuerpo
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        self.sidebar = SourceList()
        s_lib = self.sidebar.section("Biblioteca")
        self.sidebar.add(s_lib, "sweep", "Barrer artista", "sweep")
        self.sidebar.add(s_lib, "library", "Toda la música", "note")
        self.sidebar.add(s_lib, "untagged", "Sin etiquetas", "tag")
        self.sidebar.add(s_lib, "folder", "Ordenar una carpeta", "folder")
        s_sl = self.sidebar.section("Soulseek")
        self.sidebar.add(s_sl, "inbox", "Bandeja de entrada", "inbox")
        s_dj = self.sidebar.section("DJ")
        self.sidebar.add(s_dj, "crates", "Cajones", "crates")
        self.sidebar.add(s_dj, "sets", "Sets", "quality")
        self.sidebar.add(s_dj, "similar", "Suena parecido", "note")
        self.sidebar.add(s_dj, "cues", "Grid y cues", "cue")
        s_tools = self.sidebar.section("Herramientas")
        self.sidebar.add(s_tools, "quality", "Calidad", "quality")
        self.sidebar.add(s_tools, "dupes", "Duplicados", "dupes")
        self.sidebar.add(s_tools, "tagging", "Etiquetas", "tag")
        self.s_rules = self.sidebar.section("Reglas")
        self.sidebar.add(self.s_rules, "rules", "Reglas y alias", "rules")
        s_h = self.sidebar.section("Historial")
        self.sidebar.add(s_h, "history", "Historial", "history")
        self.sidebar.selected.connect(self.go)
        sl.addWidget(self.sidebar, 1)
        mini = MiniBar()
        plus = QToolButton()
        plus.setObjectName("Mini")
        plus.setText("+")
        plus.setToolTip("Añadir")
        m_plus = QMenu(plus)
        m_plus.addAction("Añadir carpeta de música…", self.add_root)
        m_plus.addAction("Indexar todo el ordenador…", self.index_whole_pc)
        m_plus.addAction("Nueva regla…", lambda: (self.go("rules"), self.rules_view.new_rule()))
        m_plus.addAction("Nuevo alias", lambda: (self.go("rules"), self.rules_view.new_alias()))
        plus.setMenu(m_plus)
        plus.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        gear = QToolButton()
        gear.setObjectName("Mini")
        gear.setIcon(icons.icon("gear", 16))
        gear.setIconSize(QSize(14, 14))
        m_gear = QMenu(gear)
        m_gear.addAction("Ajustes…", lambda: self.open_prefs())
        m_gear.addAction("Indexar ahora", self.rescan)
        m_gear.addAction("Abrir carpeta de datos", lambda: util.reveal(os.path.dirname(self.db.path)))
        m_gear.addSeparator()
        m_gear.addAction("Buscar actualizaciones…", lambda: self.updates.check_now())
        m_gear.addAction(f"Acerca de {APP_NAME}", self.about)
        gear.setMenu(m_gear)
        gear.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        mini.lay.addWidget(plus)
        mini.lay.addWidget(gear)
        mini.lay.addStretch(1)
        mini.lay.addWidget(Signature())
        mini.lay.addSpacing(8)
        sl.addWidget(mini)
        self.split.addWidget(side)

        self.stack = QStackedWidget()
        self.sweep_view = SweepView(self)
        self.library_view = LibraryView(self)
        self.untagged_view = LibraryView(self, untagged=True)
        self.inbox_view = InboxView(self)
        self.rules_view = RulesView(self)
        self.history_view = HistoryView(self)
        self.quality_view = QualityView(self)
        self.dupes_view = DuplicatesView(self)
        self.crates_view = CratesView(self)
        self.sets_view = SetsView(self)
        self.tagging_view = TaggingView(self)
        self.folder_view = FolderView(self)
        self.similar_view = SimilarView(self)
        self.cues_view = CuesView(self)
        self.pages = {"cues": self.cues_view, "similar": self.similar_view, "sets": self.sets_view, "tagging": self.tagging_view, "folder": self.folder_view,"sweep": self.sweep_view, "library": self.library_view, "untagged": self.untagged_view,
                      "inbox": self.inbox_view, "rules": self.rules_view, "history": self.history_view,
                      "quality": self.quality_view, "dupes": self.dupes_view, "crates": self.crates_view}
        for w in self.pages.values():
            self.stack.addWidget(w)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(self.stack, 1)
        self.preview = PreviewPanel()
        self.preview.hide()
        self.preview.show_spectrum(settings.show_spectrum)
        self.preview.spectrumToggled.connect(self._spectrum_toggled)
        self.preview.seek.connect(self._preview_seek)
        self.preview.playPause.connect(self._preview_play_pause)
        self.preview.closed.connect(self.player.stop)
        self.preview.coverClicked.connect(lambda: self.preview.path and self.open_info([self.preview.path], "cover"))
        rl.addWidget(self.preview)
        self.split.addWidget(right)
        self.watermark = LogoWatermark(right, settings.logo_opacity / 100)
        self.watermark.set_opacity(settings.logo_opacity / 100)
        self.stack.installEventFilter(self)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([200, 1080])
        root.addWidget(self.split, 1)
        self.status = StatusBar()
        root.addWidget(self.status)

        self.grips = []
        if self.frameless:
            E = Qt.Edge
            for edges in (E.LeftEdge, E.RightEdge, E.TopEdge, E.BottomEdge, E.LeftEdge | E.TopEdge,
                          E.RightEdge | E.TopEdge, E.LeftEdge | E.BottomEdge, E.RightEdge | E.BottomEdge):
                g = Grip(self, edges)
                self.grips.append(g)

        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo_last)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self.rescan)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=lambda: self.open_prefs())
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.player.stop)
        QShortcut(QKeySequence("Ctrl+I"), self, activated=self._info_shortcut)
        QShortcut(QKeySequence("Ctrl+Right"), self, activated=lambda: self.skip(1))
        QShortcut(QKeySequence("Ctrl+Left"), self, activated=lambda: self.skip(-1))
        QShortcut(QKeySequence("Ctrl+Up"), self, activated=lambda: self.transport.volume.setValue(
            self.transport.volume.value() + 10))
        QShortcut(QKeySequence("Ctrl+Down"), self, activated=lambda: self.transport.volume.setValue(
            self.transport.volume.value() - 10))
        QShortcut(QKeySequence(Qt.Key.Key_MediaNext), self, activated=lambda: self.skip(1))
        QShortcut(QKeySequence(Qt.Key.Key_MediaPrevious), self, activated=lambda: self.skip(-1))
        QShortcut(QKeySequence(Qt.Key.Key_MediaPlay), self, activated=self.transport_play)
        QShortcut(QKeySequence(Qt.Key.Key_MediaTogglePlayPause), self, activated=self.transport_play)
        QShortcut(QKeySequence(Qt.Key.Key_MediaStop), self, activated=self.player.stop)

        self._bridge = _Bridge()
        self._inbox_timer = QTimer(self)
        self._inbox_timer.setSingleShot(True)
        self._inbox_timer.timeout.connect(self.refresh_inbox)
        self._bridge.changed.connect(lambda: self._inbox_timer.start(3000))
        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self.update_status)
        self._status_timer.start(60_000)
        self._recheck = QTimer(self)
        self._recheck.timeout.connect(self._periodic)
        self._recheck.start(45_000)

        if settings.geometry:
            self.restoreGeometry(QByteArray.fromBase64(settings.geometry.encode()))
        else:
            self.resize(1280, 800)
        self.refresh_rules_sidebar()
        self.sidebar.select_key("sweep")
        self.lcd_idle()
        QTimer.singleShot(0, self.startup)

    # ------------------------------------------------------------------ ventana
    def showEvent(self, e):
        super().showEvent(e)
        if self.frameless and os.name == "nt":
            try:
                hwnd = int(self.winId())
                pref = ctypes.c_int(2)  # DWMWCP_ROUND
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
            except Exception:
                pass

    def eventFilter(self, obj, ev):
        if obj is getattr(self, "stack", None) and ev.type() in (ev.Type.Resize, ev.Type.Move, ev.Type.Show):
            self.watermark.setGeometry(self.stack.geometry())
            self.watermark.raise_()
        return super().eventFilter(obj, ev)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self.grips:
            return
        w, h, m = self.width(), self.height(), 5
        E = Qt.Edge
        geo = {
            E.LeftEdge: (0, m, m, h - 2 * m), E.RightEdge: (w - m, m, m, h - 2 * m),
            E.TopEdge: (m, 0, w - 2 * m, 3), E.BottomEdge: (m, h - m, w - 2 * m, m),
            E.LeftEdge | E.TopEdge: (0, 0, m, m), E.RightEdge | E.TopEdge: (w - m, 0, m, m),
            E.LeftEdge | E.BottomEdge: (0, h - m, m, m), E.RightEdge | E.BottomEdge: (w - m, h - m, m, m),
        }
        for g in self.grips:
            g.setGeometry(*geo[g.edges])
            g.setVisible(not self.isMaximized())
            g.raise_()

    def changeEvent(self, e):
        super().changeEvent(e)
        if hasattr(self, "status"):
            self.update()
            self.status.update()
            self.sidebar.viewport().update()

    def closeEvent(self, e):
        self.settings.geometry = bytes(self.saveGeometry().toBase64()).decode()
        self.settings.save()
        self.player.stop()
        if self._observer is not None:
            try:
                self._observer.stop()
            except Exception:
                pass
        super().closeEvent(e)

    # ------------------------------------------------------------------ utilidades
    def protected(self) -> set[str]:
        s = self.settings
        extra = list(s.roots) + list(s.shared_dirs) + [s.inbox_dir, s.incomplete_dir]
        return protected_dirs([x for x in extra if x])

    def root_for(self, path: str) -> str | None:
        best = None
        for r in self.settings.scan_roots():
            if is_within(path, r) and (best is None or len(r) > len(best)):
                best = r
        return best

    def sheet(self, title: str, text: str, buttons: list[str], default: str, cancel: str | None = None,
              icon: str = "app", extra: QWidget | None = None) -> str:
        sh = Sheet(self, self.toolbar.height(), title, text, buttons, default, cancel, icon, extra)
        return sh.exec()

    def lcd_idle(self) -> None:
        if self.heavy or self.player.is_active():
            return
        cat = self.catalog
        if cat is None:
            self.lcd.set_message(APP_NAME, "Cargando biblioteca…" if self.settings.scan_roots()
                                 else "Añade una carpeta de música para empezar")
        else:
            n = len(cat.audio)
            self.lcd.set_message(APP_NAME, f"{util.plural(n, 'canción', 'canciones')} en tu biblioteca" if n
                                 else "Añade una carpeta de música para empezar")

    def lcd_flash(self, title: str, text: str, ms: int = 6000) -> None:
        self.lcd.set_message(title, text)
        self._lcd_timer.start(ms)

    def update_status(self) -> None:
        cat = self.catalog
        roots = self.settings.scan_roots()
        last = float(self.db.get_meta("last_scan", "0") or 0)
        if cat is None:
            self.status.set_text("Cargando…")
            return
        parts = [util.plural(len(cat.audio), "canción", "canciones"),
                 util.plural(len(roots), "carpeta", "carpetas"), f"indexado {util.ago(last)}"]
        self.status.set_text("  ·  ".join(parts))
        untagged = sum(1 for t in cat.audio if not (N.clean_tag(t.artist) or N.clean_tag(t.albumartist)))
        self.sidebar.set_badge("untagged", untagged)
        self.sidebar.viewport().update()

    def play(self, path: str) -> None:
        if not self.player.available:
            self.lcd_flash("Sin audio", "QtMultimedia no está disponible")
            return
        self.player.toggle(path)

    def _names(self, path: str) -> tuple[str, str, float]:
        t = self.catalog.by_path.get(os.path.normcase(path)) if self.catalog else None
        title = (t.title if t and t.title else os.path.splitext(os.path.basename(path))[0])
        artist = (t.artist if t and t.artist else "")
        return title, artist, (t.duration if t else 0.0)

    def _open_preview(self, path: str) -> None:
        if os.path.normcase(path) == os.path.normcase(self.preview.path) and self.preview.isVisible() \
                and self.preview.wave.pmax is not None:
            return
        title, artist, dur = self._names(path)
        info = read_stream_info(path)
        dur = info.get("length") or dur
        desc = describe(path, info)
        try:
            with self.db.connect() as con:
                r = con.execute("SELECT bpm, camelot, keyname, energy FROM quality WHERE path=?", (path,)).fetchone()
            if r and r["bpm"]:
                desc = f"{r['bpm']:.1f}".rstrip("0").rstrip(".") + " BPM · " + (
                    f"{r['camelot']} ({r['keyname']})" if r["camelot"] else "") + \
                    (f" · energía {r['energy']}" if r["energy"] else "") + "   ·   " + desc
        except Exception:
            pass
        self.preview.open(path, f"{title} — {artist}" if artist else title, desc, dur)
        self._preview_info = info
        self.analyzer.analyze(path, dur)

    def _analysis_done(self, path: str, a) -> None:
        if os.path.normcase(path) != os.path.normcase(self.preview.path):
            return
        info = getattr(self, "_preview_info", {}) or {}
        self.preview.set_analysis(a, verdict(a, os.path.splitext(path)[1], info.get("bitrate", 0)))

    def analyze_quality(self, path: str) -> None:
        self.preview.show_spectrum(True)
        self._open_preview(path)

    def _spectrum_toggled(self, on: bool) -> None:
        self.settings.show_spectrum = on
        self.settings.save()

    def _preview_seek(self, frac: float) -> None:
        path = self.preview.path
        if not path:
            return
        if self.player.is_active() and os.path.normcase(self.player.path) == os.path.normcase(path):
            self.player.seek(frac)
        else:
            self.player.play(path, at=frac)

    def _preview_play_pause(self) -> None:
        path = self.preview.path
        if path:
            self.player.toggle(path)

    def _play_started(self, path: str) -> None:
        title, artist, _ = self._names(path)
        if self.stack.currentWidget() is not self.cues_view:  # en Grid y cues ya está el deck
            self._open_preview(path)
        self.preview.set_playing(True)
        self.lcd.set_playing(True)
        self.transport.set_playing(True)
        self._now = (title, artist)
        self._last_sec = -1
        self.lcd.set_message(title, (artist + " · " if artist else "") + "Esc para parar")

    def _play_stopped(self) -> None:
        self.transport.set_playing(False)
        self.lcd.set_playing(False)
        self.lcd.set_track(None)
        self.preview.set_playing(False)
        self.lcd_idle()

    def _on_position(self, ms: int, dur: int) -> None:
        if os.path.normcase(self.player.path) == os.path.normcase(self.preview.path):
            self.preview.set_position(ms, dur)
        if self.heavy:
            return
        frac = ms / dur if dur > 0 else None
        self.lcd.set_track(frac)
        sec = ms // 1000
        if sec != self._last_sec:
            self._last_sec = sec
            title, artist = getattr(self, "_now", ("", ""))
            t = f"{util.duration(sec) or '0:00'} / {util.duration(dur / 1000) or '—'}"
            self.lcd.set_message(title, (artist + " · " if artist else "") + t)

    # ------------------------------------------------------------------ anterior / siguiente / volumen
    def _volume_changed(self, v: int) -> None:
        self.player.set_volume(v)
        self.settings.volume = v
        self._vol_save.start(600)  # guarda cuando dejas de mover la barra

    def _track_views(self) -> list:
        """Las listas de canciones de la página que tienes delante (la que tiene el foco, primero)."""
        page = self.stack.currentWidget()
        if page is None:
            return []
        views = [v for v in page.findChildren(QAbstractItemView)
                 if getattr(v, "_dragout", None) is not None and v.isVisible() and v.model() is not None]
        focus = QApplication.focusWidget()
        views.sort(key=lambda v: 0 if focus is not None and (focus is v or v.isAncestorOf(focus)) else 1)
        return views

    @staticmethod
    def _view_tracks(view) -> list:
        """(ruta, índice) de cada canción de la lista, en el orden en que la ves."""
        m, f = view.model(), view._dragout
        tree = isinstance(view, QTreeView)  # las tablas no tienen hijos (y algunos modelos no miran el padre)
        out, seen = [], set()

        def walk(parent):
            for r in range(m.rowCount(parent)):
                idx = m.index(r, 0, parent)
                for path in f.paths([idx]):
                    k = os.path.normcase(path)
                    if k not in seen and os.path.splitext(path)[1].lower() in AUDIO_EXT:
                        seen.add(k)
                        out.append((path, idx))
                if tree and m.rowCount(idx) > 0:
                    walk(idx)
        walk(QModelIndex())
        return out

    def playlist(self) -> tuple:
        """La lista donde está sonando la canción actual (o la que tienes delante, si no está en ninguna)."""
        cur = os.path.normcase(self.player.path or self.preview.path or "")
        first = None
        for v in self._track_views():
            items = self._view_tracks(v)
            if first is None and items:
                first = (v, items)
            if cur and any(os.path.normcase(p) == cur for p, _ in items):
                return v, items
        return first or (None, [])

    def skip(self, step: int, auto: bool = False) -> bool:
        """Pasa al tema siguiente (step=1) o anterior (step=-1) de la lista que estás viendo."""
        if not self.player.available or (auto and self.heavy):
            return False
        view, items = self.playlist()
        if not items:
            if not auto:
                self.lcd_flash("Siguiente", "No hay canciones en esta lista")
            return False
        cur = os.path.normcase(self.player.path or self.preview.path or "")
        pos = next((i for i, (p, _) in enumerate(items) if os.path.normcase(p) == cur), None)
        if pos is None:
            order = range(len(items)) if step > 0 else range(len(items) - 1, -1, -1)
        else:
            order = range(pos + step, len(items) if step > 0 else -1, step)
        for i in order:
            path, idx = items[i]
            if os.path.isfile(path):
                self.player.play(path, at=0.0 if auto else None)
                if view is not None and idx.isValid():
                    view.setCurrentIndex(idx)
                    view.scrollTo(idx)
                return True
        if not auto:
            self.lcd_flash("Fin de la lista" if step > 0 else "Principio de la lista",
                           "No hay más canciones" + (" después" if step > 0 else " antes"))
        return False

    def transport_play(self) -> None:
        """Botón de reproducir: pausa/sigue; si no suena nada, empieza por la seleccionada (o la primera)."""
        if not self.player.available:
            self.lcd_flash("Sin audio", "QtMultimedia no está disponible")
            return
        if self.player.is_active():
            self.player.pause_resume()
            return
        views = self._track_views()
        focus = QApplication.focusWidget()
        last, _items = self.playlist()  # la lista de lo último que sonó
        views.sort(key=lambda v: 0 if focus is not None and (focus is v or v.isAncestorOf(focus))
                   else 1 if v is last else 2)
        for v in views:
            idx = v.currentIndex()
            if idx.isValid():
                paths = [p for p in v._dragout.paths([idx.siblingAtColumn(0)])
                         if os.path.splitext(p)[1].lower() in AUDIO_EXT and os.path.isfile(p)]
                if paths:
                    self.player.play(paths[0])
                    return
        if self.preview.path and os.path.isfile(self.preview.path):
            self.player.play(self.preview.path)
            return
        self.skip(1)

    def _play_ended(self, path: str) -> None:
        if not (self.settings.autoplay_next and self.skip(1, auto=True)):
            self.player.stop()

    # ------------------------------------------------------------------ navegación
    def go(self, key: str) -> None:
        if key.startswith("rule:"):
            rid = int(key.split(":", 1)[1])
            rule = next((r for r in self.db.list_rules() if r["id"] == rid), None)
            if rule:
                self.sweep(rule["artist"])
            return
        if key not in self.pages:
            return
        self.sidebar.select_key(key)
        if self.stack.currentWidget() is not self.pages[key]:
            from . import motion
            motion.crossfade(self.stack, lambda: self.stack.setCurrentWidget(self.pages[key]))
        lib = key in ("library", "untagged")
        self.search.setPlaceholderText("Filtrar" if lib else "Barrer artista")
        if key in ("library", "untagged"):
            self.pages[key].load()
            if self.search.text():
                self.pages[key].set_filter(self.search.text())
        elif key == "inbox":
            self.inbox_view.compute()
        elif key == "rules":
            self.rules_view.load()
        elif key == "history":
            self.history_view.load()
        elif key == "quality":
            self.quality_view.load()
        elif key == "crates":
            self.crates_view.load()
        elif key == "sets":
            self.sets_view.load()
        elif key == "folder":
            self.folder_view.load()
        elif key == "similar":
            self.similar_view.load()
        elif key == "cues":
            self.cues_view.load()
            if self.preview.isVisible():  # el deck ya enseña la onda: más sitio para la lista
                from . import motion
                motion.slide_height(self.preview, False)
        elif key == "sweep":
            self.sweep_view.refresh_state()

    def sweep(self, artist: str) -> None:
        self.go("sweep")
        self.sweep_view.set_scope(None)
        self.sweep_view.run(artist)

    def sweep_in(self, artist: str, folder: str) -> None:
        """Barrer solo dentro de una carpeta."""
        self.go("sweep")
        self.sweep_view.set_scope(folder)
        if artist:
            self.sweep_view.run(artist)
        else:
            self.sweep_view.focus_artist()

    def add_work_dir(self, path: str, then=None) -> None:
        """Una carpeta para ordenar: se recuerda y, si no estaba indexada, se indexa (solo esa carpeta)."""
        s = self.settings
        path = os.path.normpath(path)
        if path in s.work_dirs:
            s.work_dirs.remove(path)
        s.work_dirs.insert(0, path)
        del s.work_dirs[8:]
        covered_before = any(is_within(path, r) for r in s.scan_roots() if os.path.normcase(r) != os.path.normcase(path))
        s.save()
        indexed = self.catalog is not None and any(is_within(t.path, path) for t in self.catalog.audio[:200000])
        if covered_before and indexed:
            if then:
                then()
            return
        if not self._begin_heavy("Indexando", os.path.basename(path) or path):
            return
        db, roots = self.db, s.scan_roots()
        ignore = [s.incomplete_dir, s.quarantine()]
        min_bytes, min_sec = max(0, int(s.min_audio_kb)) * 1024, max(0, int(s.min_song_seconds))

        def job(progress, cancel):
            scan(db, [path], ignore, progress, cancel, min_bytes=min_bytes, inbox_dir=s.inbox_dir, min_seconds=min_sec)
            cat = Catalog(db.load_tracks(), roots)
            cat.warm()
            return cat

        def done(cat):
            self._end_heavy()
            self._set_catalog(cat)
            if then:
                then()

        def fail(err):
            self._end_heavy()
            self.sheet("No se pudo leer la carpeta", err[-600:], ["Vale"], "Vale")
        self.runner.run(job, done, fail, self._progress_cb("Indexando"))

    def _focus_search(self) -> None:
        if self.stack.currentWidget() is self.sweep_view:
            self.sweep_view.focus_artist()
        else:
            self.search.setFocus()
            self.search.selectAll()

    def _search_enter(self) -> None:
        txt = self.search.text().strip()
        if not txt:
            return
        if self.stack.currentWidget() in (self.library_view, self.untagged_view):
            return
        self.sweep(txt)

    def _search_text(self, txt: str) -> None:
        cur = self.stack.currentWidget()
        if cur in (self.library_view, self.untagged_view):
            cur.set_filter(txt)

    def refresh_rules_sidebar(self) -> None:
        self.sidebar.remove_children(self.s_rules, "rule:")
        for r in self.db.list_rules()[:40]:
            self.sidebar.add(self.s_rules, f"rule:{r['id']}", r["artist"], "rule")

    def rules_changed(self) -> None:
        self.refresh_rules_sidebar()
        self.rules_view.load()
        if self.stack.currentWidget() is self.inbox_view:
            self.inbox_view.compute()

    # ------------------------------------------------------------------ arranque e índice
    def startup(self) -> None:
        self._boot(28, "Abriendo tu biblioteca…", 44)
        self.start_watcher()
        self._initial_scan = bool(self.settings.rescan_on_start and self.settings.scan_roots())
        self.reload_catalog(after=self._after_first_load)

    def _after_first_load(self) -> None:
        n = len(self.catalog.audio) if self.catalog else 0
        if self._initial_scan:
            self._boot(46, f"{util.plural(n, 'canción', 'canciones')} en el índice · buscando cambios…", 58)
            self.rescan(quiet=True)
            if not self.heavy:  # no ha podido empezar: no esperar por ella
                self._boot_warm()
        else:
            self._boot_warm()

    # ------------------------------------------------------------------ pantalla de carga
    def _boot(self, pct: float, text: str, ceiling: float | None = None) -> None:
        if self.booting and self.on_boot:
            self.on_boot(pct, text, ceiling)

    def _boot_warm(self) -> None:
        """Últimos preparativos con la barra casi llena: el índice de «Suena parecido»."""
        if not self.booting:
            return
        n = len(self.catalog.audio) if self.catalog else 0
        self._boot(92, f"{util.plural(n, 'canción', 'canciones')} · preparando «Suena parecido»…", 99)
        self.similar_view.warm(lambda: (self._boot(100, "Listo"), self._boot_finish()))

    def _boot_finish(self) -> None:
        if not self.booting:
            return
        self.booting = False
        if self.on_boot_done:
            self.on_boot_done()

    def enter_pieces(self) -> list[tuple]:
        """Zonas que entran por separado al abrir: la lista lateral desde la izquierda y el contenido desde abajo."""
        from PySide6.QtCore import QRect
        out = []
        for w, dx, dy, delay in ((self.split.widget(0), -28, 0, 40), (self.split.widget(1), 0, 22, 140)):
            if w is not None and w.isVisible():
                out.append((QRect(w.mapTo(self, w.rect().topLeft()), w.size()), dx, dy, delay))
        return out

    def _set_catalog(self, cat: Catalog) -> None:
        self.catalog = cat
        self.sweep_view.refresh_state()
        cur = self.stack.currentWidget()
        if cur in (self.library_view, self.untagged_view):
            cur.load()
        self.inbox_view.compute()
        self.update_status()
        self.lcd_idle()
        waiting = getattr(self, "_initial_scan", False) and not cat.audio
        if self.pending_sweep and not waiting:
            a, self.pending_sweep = self.pending_sweep, None
            self.sweep(a)

    def reload_catalog(self, after=None) -> None:
        roots = self.settings.scan_roots()
        db = self.db

        def job(progress, cancel):
            cat = Catalog(db.load_tracks(), roots)
            cat.warm()
            return cat

        def done(cat):
            self._set_catalog(cat)
            if after:
                after()

        def fail(err):
            self._boot_finish()
            self.sheet("No se pudo leer el índice", err[-800:], ["Vale"], "Vale")
        self.runner.run(job, on_done=done, on_error=fail)

    def _begin_heavy(self, title: str, text: str) -> bool:
        if self.heavy:
            self.lcd_flash("Un momento", "Hay otra tarea en marcha", 2500)
            return False
        self.heavy = True
        self._gen = getattr(self, "_gen", 0) + 1
        self.player.stop()
        self.analyzer.cancel()
        self.stop_quality()  # el análisis lee archivos: que no bloquee lo que se va a mover
        self.lcd.set_message(title, text)
        self.lcd.set_progress(0, 0)
        self.b_scan.setEnabled(False)
        self.b_undo.setEnabled(False)
        return True

    def _end_heavy(self) -> None:
        self.heavy = False
        self.lcd.clear_progress()
        self.b_scan.setEnabled(True)
        self.b_undo.setEnabled(True)
        if self._inbox_pending:
            self._inbox_pending = False
            QTimer.singleShot(500, self.refresh_inbox)

    def _progress_cb(self, title: str):
        def cb(phase: str, done: int, total: int) -> None:
            self.lcd.set_progress(done, total)
            txt = f"{phase} · {util.n(done)} / {util.n(total)}" if total else f"{phase} · {util.n(done)}"
            self.lcd.set_message(title, txt)
        return cb

    def rescan(self, quiet: bool = False) -> None:
        roots = self.settings.scan_roots()
        if not roots:
            self.add_root()
            return
        if not self._begin_heavy("Indexando", "Recorriendo carpetas…"):
            return
        db, ignore = self.db, [self.settings.incomplete_dir, self.settings.quarantine()]
        min_bytes = max(0, int(self.settings.min_audio_kb)) * 1024
        min_sec = max(0, int(self.settings.min_song_seconds))
        inbox = self.settings.inbox_dir

        def job(progress, cancel):
            stats = scan(db, roots, ignore, progress, cancel, min_bytes=min_bytes, inbox_dir=inbox,
                         min_seconds=min_sec)
            db.prune_outside(roots)
            cat = Catalog(db.load_tracks(), roots)
            cat.warm()
            return stats, cat

        def done(r):
            stats, cat = r
            self._end_heavy()
            self._initial_scan = False
            self._set_catalog(cat)
            self._boot_warm()
            changes = stats["new"] + stats["updated"] + stats["removed"]
            if quiet and not changes:
                return
            self.lcd_flash("Índice al día",
                           f"{util.plural(stats['audio'], 'canción', 'canciones')} · "
                           f"{util.plural(changes, 'cambio', 'cambios')} · {stats['seconds']:.1f} s".replace(".", ","))

        def fail(err):
            self._end_heavy()
            self._initial_scan = False
            self._boot_finish()  # que se vea la ventana antes del aviso
            self.sheet("No se pudo indexar", err[-800:], ["Vale"], "Vale")

        lcd_cb = self._progress_cb("Indexando")

        def prog(phase, done_n, total):
            lcd_cb(phase, done_n, total)
            if total:
                self._boot(58 + 32 * done_n / total, f"{phase} · {util.n(done_n)} / {util.n(total)}")
            else:
                self._boot(48, f"{phase} · {util.plural(done_n, 'archivo', 'archivos')}", 58)
        self.runner.run(job, done, fail, prog)

    def index_whole_pc(self) -> None:
        from ..index import list_drives
        drives = ", ".join(d.rstrip("\\") for d in list_drives())
        if self.sheet("¿Indexar todo el ordenador?",
                      f"Cajón buscará música en todos tus discos ({drives}). Solo lee: no mueve nada.\n\n"
                      "Se saltan Windows, Archivos de programa, AppData, juegos (Steam, Epic...) y los audios de "
                      f"menos de {self.settings.min_audio_kb} KB (sonidos del sistema). La primera vez puede "
                      "tardar unos minutos; después solo lee lo que cambie.",
                      ["Cancelar", "Indexar todo"], "Indexar todo", "Cancelar") != "Indexar todo":
            return
        self.settings.whole_pc = True
        self.settings.save()
        self.sweep_view.refresh_state()
        self.rescan()

    def add_root(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Añadir carpeta de música")
        if not d:
            return
        d = os.path.normpath(d)
        if d not in self.settings.roots:
            self.settings.roots.append(d)
            self.settings.save()
        self.sweep_view.refresh_state()
        self.rescan()

    # ------------------------------------------------------------------ mover / deshacer
    def execute_plan(self, plan, artist: str, policy: str, include_collabs: bool = True, on_done=None,
                     remember: bool = True) -> None:
        verb = "Copiando" if plan.mode == "copy" else "Moviendo"
        if not self._begin_heavy(artist, f"{verb}…"):
            return
        s = self.settings
        will_add = remember and s.add_dest_to_library and not any(is_within(plan.dest, r) for r in s.scan_roots())
        if will_add:
            s.roots.append(plan.dest)
            s.save()
        roots = s.scan_roots()
        db, cat, protected = self.db, self.catalog, self.protected()
        root_for = self.root_for
        clean = s.clean_empty

        def job(progress, cancel):
            res = execute(db, plan, artist, policy, cat, protected, root_for, clean, progress, cancel)
            cat2 = Catalog(db.load_tracks(), roots)
            cat2.warm()
            return res, cat2

        def done(r):
            res, cat2 = r
            self._end_heavy()
            if remember:
                db.save_rule(artist, plan.dest, plan.mode, include_collabs)
                s.last_dest = plan.dest
                if N.artist_key(os.path.basename(plan.dest)) == N.artist_key(artist):
                    s.dest_parent = os.path.dirname(plan.dest)
                s.save()
            self._set_catalog(cat2)
            self.rules_changed()
            self.history_view.load()
            verb2 = "Copiadas" if plan.mode == "copy" else "Movidas"
            extra = " · reescanea tus compartidos en Soulseek" if plan.shared_exit else ""
            self.lcd_flash(artist, f"{verb2} {util.n(res.moved)} · Ctrl+Z para deshacer{extra}", 12000)
            problems = []
            if res.errors:
                problems.append(f"{util.plural(len(res.errors), 'error', 'errores')}:")
                problems += [f"• {os.path.basename(p)}: {m}" for p, m in res.errors[:12]]
            if res.skipped:
                problems.append(f"{util.plural(len(res.skipped), 'archivo saltado', 'archivos saltados')}:")
                problems += [f"• {os.path.basename(p)}: {m}" for p, m in res.skipped[:8]]
            if problems:
                self.sheet(f"Hecho, con {len(res.errors) + len(res.skipped)} avisos", "\n".join(problems),
                           ["Vale"], "Vale")
            if on_done:
                on_done(res)

        def fail(err):
            self._end_heavy()
            self.sheet("Algo ha fallado", err[-800:], ["Vale"], "Vale")
        self.runner.run(job, done, fail, self._progress_cb(artist))

    def undo_last(self) -> None:
        if self.heavy:
            return
        if self.stack.currentWidget() is self.cues_view and self.cues_view.undo():
            return  # en «Grid y cues», Ctrl+Z deshace el último retoque de grid o cues
        b = self.db.last_undoable_batch()
        if not b:
            self.lcd_flash("Nada que deshacer", "El historial está vacío", 3000)
            return
        self.undo_batch(b)

    def undo_batch(self, b: dict) -> None:
        if b.get("status", "").startswith("deshecho"):
            self.sheet("Este lote ya está deshecho", "", ["Vale"], "Vale")
            return
        if b["mode"] == "tags":
            txt = (f"Etiquetas cambiadas en {util.plural(b['files'], 'canción', 'canciones')} el {util.when(b['ts'])}. "
                   "Volverán a estar como antes, carátula incluida.")
        else:
            verb = "copiados" if b["mode"] == "copy" else "movidos"
            txt = (f"{util.plural(b['files'], 'archivo', 'archivos')} {verb} a «{b['dest']}» el {util.when(b['ts'])}. "
                   + ("Se borrarán las copias (solo si no han cambiado)." if b["mode"] == "copy"
                      else "Volverán a su sitio original."))
        if self.sheet(f"¿Deshacer «{b['artist']}»?", txt, ["Cancelar", "Deshacer"], "Deshacer", "Cancelar",
                      icon="history") != "Deshacer":
            return
        if not self._begin_heavy("Deshaciendo", b["artist"]):
            return
        db, roots, root_for = self.db, self.settings.scan_roots(), self.root_for

        def job(progress, cancel):
            res = undo_batch(db, b["id"], root_for, progress)
            cat = Catalog(db.load_tracks(), roots)
            cat.warm()
            return res, cat

        def done(r):
            res, cat = r
            self._end_heavy()
            self._set_catalog(cat)
            self.history_view.load()
            self.lcd_flash("Deshecho", f"{util.plural(res.restored, 'canción', 'canciones')} como estaban" if b["mode"] == "tags"
                           else f"{util.plural(res.restored, 'archivo vuelve', 'archivos vuelven')} a su sitio")
            if res.errors:
                self.sheet("Algunas cosas no se pudieron deshacer",
                           "\n".join(f"• {os.path.basename(p)}: {m}" for p, m in res.errors[:15]), ["Vale"], "Vale")
            if self.stack.currentWidget() is self.sweep_view and self.sweep_view.result is not None:
                self.sweep_view.run(self.sweep_view.result.query.display)

        def fail(err):
            self._end_heavy()
            self.sheet("No se pudo deshacer", err[-800:], ["Vale"], "Vale")
        self.runner.run(job, done, fail, self._progress_cb("Deshaciendo"))

    # ------------------------------------------------------------------ calidad y duplicados
    def run_quality(self, tracks=None, then=None) -> None:
        """Analiza en segundo plano lo pendiente (o las pistas dadas). No bloquea mover: se para solo."""
        if not Q.available():
            self.sheet("Falta el decodificador", "No está instalado PyAV (pip install av).", ["Vale"], "Vale")
            return
        if self.quality_running:
            if then is not None:
                self._quality_then.append(then)  # ya se está analizando: avisar también al acabar
            return
        if self.heavy or self.catalog is None:
            return
        rows = Q.load_rows(self.db, with_fp=False)
        qdir = os.path.normcase(self.settings.quarantine())
        pool = tracks if tracks is not None else [t for t in self.catalog.audio
                                                   if not os.path.normcase(t.path).startswith(qdir)]
        todo = Q.pending(pool, rows)
        if not todo:
            if then:
                then()
            return
        self.quality_running = True
        self._quality_then = [then] if then is not None else []
        self.quality_view.set_running(True)
        db = self.db
        workers = max(2, min(6, (os.cpu_count() or 4) - 1))
        self.similar_view.quality_progress(0, len(todo))

        def job(progress, cancel):
            return Q.run_batch(db, todo, progress, cancel, workers=workers)

        def prog(phase, done, total):
            self.lcd.set_progress(done, total)
            self.similar_view.quality_progress(done, total)
            if not self.player.is_active():
                self.lcd.set_message("Analizando calidad", f"{util.n(done)} / {util.n(total)} · {phase[11:]}")

        def finish(stats):
            self.quality_running = False
            self._qtask = None
            self.quality_view.set_running(False)
            self.similar_view.quality_finished()
            self.lcd.clear_progress()
            if isinstance(stats, dict):
                self.lcd_flash("Calidad analizada",
                               f"{util.plural(stats['done'], 'canción', 'canciones')} · "
                               f"{util.plural(stats['fakes'], 'falsa', 'falsas')} · "
                               f"{util.plural(stats['suspects'], 'sospechosa', 'sospechosas')}", 9000)
            self.quality_view.load()
            self.similar_view._cat_id = None  # hay huellas nuevas: rehacer el índice de parecidas
            pending, self._quality_then = self._quality_then, []
            for cb in pending:
                cb()

        def fail(err):
            finish(None)
            self.sheet("No se pudo analizar", err[-800:], ["Vale"], "Vale")
        self._qtask = self.runner.run(job, finish, fail, prog)

    def stop_quality(self) -> None:
        if self._qtask is not None:
            self._qtask.cancel.set()

    def find_duplicates(self, use_tags: bool = True) -> None:
        if self.catalog is None or self.heavy:
            return
        if self.quality_running:
            self.lcd_flash("Un momento", "Termina el análisis de calidad y busco duplicados", 3000)
            return
        pend = Q.pending(self.catalog.audio, Q.load_rows(self.db, with_fp=False))
        if pend and Q.available():
            ans = self.sheet(f"Hay {util.plural(len(pend), 'canción', 'canciones')} sin analizar",
                             "Para reconocer duplicados por cómo suenan, Cajón tiene que escuchar cada canción una "
                             "vez (solo la primera vez; luego solo lo nuevo). Mientras tanto puedes seguir usando "
                             "la app.", ["Cancelar", "Solo por etiquetas", "Analizar y buscar"],
                             "Analizar y buscar", "Cancelar", icon="dupes")
            if ans == "Cancelar":
                return
            if ans == "Analizar y buscar":
                self.run_quality(then=lambda: self.find_duplicates(use_tags))
                return
        cat, db, excl = self.catalog, self.db, [self.settings.quarantine()]
        self.lcd.set_message("Duplicados", "Comparando huellas…")
        self.lcd.set_progress(0, 0)

        def job(progress, cancel):
            return Q.find_duplicates(cat, Q.load_rows(db), use_tags, excl)

        def done(groups):
            self.lcd.clear_progress()
            self.dupes_view.show_groups(groups)
            self.lcd_flash("Duplicados", f"{util.plural(len(groups), 'grupo', 'grupos')} de la misma canción", 6000)
        self.runner.run(job, done, lambda e: (self.lcd.clear_progress(),
                                              self.sheet("No se pudieron buscar duplicados", e[-800:], ["Vale"], "Vale")))

    def delete_files(self, paths: list[str]) -> None:
        """Eliminar canciones: a la Papelera de reciclaje (recuperables). Pide confirmación siempre."""
        from .. import trash
        paths = list(dict.fromkeys(p for p in paths if p))
        if not paths or self.heavy:
            return
        total = 0
        for p in paths:
            try:
                total += os.path.getsize(p)
            except OSError:
                pass
        no_bin = [p for p in paths if os.path.exists(p) and not trash.has_recycle_bin(p)]
        names = "\n".join(f"• {os.path.basename(p)}" for p in paths[:8]) + ("\n…" if len(paths) > 8 else "")
        if self.sheet(f"¿Eliminar {util.plural(len(paths), 'canción', 'canciones')} ({util.size(total)})?",
                      f"{names}\n\nVan a la Papelera de reciclaje de Windows: si te equivocas, las recuperas desde ahí.",
                      ["Cancelar", "Enviar a la papelera"], "Cancelar", "Cancelar", icon="history") \
                != "Enviar a la papelera":
            return
        permanent = False
        if no_bin:
            ans = self.sheet(f"{util.plural(len(no_bin), 'canción está', 'canciones están')} en un USB o unidad sin "
                             "papelera", "Windows no tiene papelera en esas unidades: se borrarían PARA SIEMPRE.",
                             ["Cancelar", "Saltarlas", "Borrar definitivamente"], "Saltarlas", "Cancelar",
                             icon="history")
            if ans == "Cancelar":
                return
            permanent = ans == "Borrar definitivamente"
        self.player.stop()        # que no estén abiertas
        self.analyzer.cancel()
        self.stop_quality()
        db, roots = self.db, self.settings.scan_roots()

        def job(progress, cancel):
            done, errors = trash.delete_files(paths, permanent, progress)
            db.forget(done)
            bid = db.create_batch("Papelera", "Papelera de reciclaje", "delete")
            db.finish_batch(bid, len(done), 0, "a la papelera", "\n".join(done[:200]))
            cat = Catalog(db.load_tracks(), roots)
            cat.warm()
            return done, errors, cat

        def finish(r):
            done, errors, cat = r
            self.lcd.clear_progress()
            self._set_catalog(cat)
            cur = self.stack.currentWidget()
            if cur is self.quality_view:
                self.quality_view.load()
            elif cur is self.crates_view:
                self.crates_view.load()
            elif cur is self.dupes_view:
                self.dupes_view.show_groups([g for g in (
                    Q.DupGroup(g.title, [i for i in g.items if os.path.exists(i.track.path)], g.how)
                    for g in self.dupes_view.groups) if len(g.items) > 1])
            elif cur is self.sweep_view and self.sweep_view.result is not None:
                self.sweep_view.run(self.sweep_view.result.query.display)
            self.history_view.load()
            self.lcd_flash("Papelera", f"{util.plural(len(done), 'canción eliminada', 'canciones eliminadas')}", 6000)
            if errors:
                self.sheet("Algunas no se pudieron eliminar",
                           "\n".join(f"• {os.path.basename(p)}: {m}" for p, m in errors[:12]), ["Vale"], "Vale")

        self.lcd.set_progress(0, 0)
        self.runner.run(job, finish, lambda e: (self.lcd.clear_progress(),
                                                self.sheet("No se pudo eliminar", e[-800:], ["Vale"], "Vale")),
                        self._progress_cb("Papelera"))

    def move_to_quarantine(self, paths: list[str], what: str) -> None:
        if self.catalog is None or not paths:
            return
        dest = self.settings.quarantine()
        units = [Unit(i, "file", p, [], 1, 0, ("", ""), "", []) for i, p in enumerate(paths, 1)]
        plan = plan_units(self.catalog, units, dest, "move", "keep", "", "", 0)
        if not plan.ops:
            self.sheet("No hay nada que mover", "\n".join(f"• {os.path.basename(p)}: {r}" for p, r in plan.skipped[:10]),
                       ["Vale"], "Vale")
            return
        if self.sheet(f"¿Mover {util.plural(len(plan.ops), 'canción', 'canciones')} {what} a cuarentena?",
                      f"Van a «{dest}» ({util.size(plan.total_bytes)}). No se borra nada: puedes revisarlas, "
                      "borrarlas tú cuando quieras o deshacer con Ctrl+Z.", ["Cancelar", "Mover a cuarentena"],
                      "Mover a cuarentena", "Cancelar", icon="quality") != "Mover a cuarentena":
            return

        def after(_res):
            self.quality_view.load()
            if self.stack.currentWidget() is self.dupes_view:
                self.dupes_view.show_groups([g for g in (
                    Q.DupGroup(g.title, [i for i in g.items if os.path.exists(i.track.path)], g.how)
                    for g in self.dupes_view.groups) if len(g.items) > 1])
        self.execute_plan(plan, "Cuarentena", "rename", on_done=after, remember=False)

    # ------------------------------------------------------------------ cajones de DJ
    # ------------------------------------------------------------------ etiquetas automáticas
    def tag_files(self, paths: list[str]) -> None:
        """Abre «Etiquetas» con estas canciones (agrupadas por disco)."""
        if self.catalog is None:
            return
        tracks = [self.catalog.by_path[os.path.normcase(p)] for p in paths if os.path.normcase(p) in self.catalog.by_path]
        self.go("tagging")
        self.tagging_view.set_tracks(tracks)

    def apply_tags(self, groups, only_ids, cover: bool, after=None) -> None:
        from .. import tagger as TG
        if not self._begin_heavy("Etiquetas", "Escribiendo…"):
            return
        db, roots = self.db, self.settings.scan_roots()
        web = TG.Web(self.db, self.settings.discogs_token)

        def job(progress, cancel):
            res = TG.apply(db, groups, web, cover, progress, cancel, only_ids)
            cat = Catalog(db.load_tracks(), roots)
            cat.warm()
            return res, cat

        def done(r):
            res, cat = r
            self._end_heavy()
            self._set_catalog(cat)
            self.history_view.load()
            self.lcd_flash("Etiquetas", f"{util.plural(res.written, 'archivo etiquetado', 'archivos etiquetados')}"
                                        " · Ctrl+Z deshace", 8000)
            if res.errors:
                self.sheet("Algunos archivos no se pudieron etiquetar",
                           "\n".join(f"• {os.path.basename(p)}: {m}" for p, m in res.errors[:12]), ["Vale"], "Vale")
            if after:
                after()

        def fail(err):
            self._end_heavy()
            self.sheet("No se pudieron escribir las etiquetas", err[-800:], ["Vale"], "Vale")
        self.runner.run(job, done, fail, self._progress_cb("Etiquetas"))

    def add_to_menu(self, menu: QMenu, paths: list[str], sets: bool = False) -> None:
        """Llena un menú con tus cajones (o tus sets) y «Nuevo… con esto»."""
        from .. import crates as C
        from ..sets import SETS_FOLDER
        mine = [c for c in C.list_crates(self.db) if not c["smart"] and (c["folder"] == SETS_FOLDER) == sets]
        for c in mine:
            menu.addAction(c["name"] if sets else C.crate_label(c),
                           lambda cid=c["id"], name=c["name"]: self._add_to_crate(cid, name, paths))
        if mine:
            menu.addSeparator()
        if sets:
            menu.addAction("Nuevo set con esto…", lambda: self._new_with(self.sets_view.new_set(paths), len(paths)))
        else:
            menu.addAction("Nuevo cajón con esto…",
                           lambda: self._new_with(self.crates_view.new_crate(False, paths), len(paths)))

    def crate_menu(self, menu: QMenu, paths: list[str]) -> None:
        """«Añadir a cajón» y «Añadir a un set», cada uno con los que hay y uno nuevo, y las demás acciones de pista."""
        self.add_to_menu(menu.addMenu("Añadir a cajón"), paths)
        self.add_to_menu(menu.addMenu("Añadir a un set"), paths, sets=True)
        self.info_action(menu, paths)
        self.cues_action(menu, paths)
        menu.addAction("Buscar etiquetas (Discogs)…", lambda: self.tag_files(paths))
        if paths:
            menu.addAction("Buscar parecidas a esta", lambda: self.find_similar(paths[0]))

    def find_similar(self, path: str) -> None:
        self.go("similar")
        self.similar_view.show_for(path)

    # ------------------------------------------------------------------ propiedades de la canción
    def info_action(self, menu: QMenu, paths: list[str]) -> None:
        """«Editar propiedades…» (etiquetas y carátula) en el menú de clic derecho."""
        paths = [p for p in paths if p and os.path.splitext(p)[1].lower() in AUDIO_EXT]
        if not paths:
            return
        label = "Editar propiedades…" if len(paths) == 1 else f"Editar propiedades de {len(paths)} canciones…"
        act = menu.addAction(icons.icon("tag", 16), label, lambda: self.open_info(paths))
        act.setShortcut(QKeySequence("Ctrl+I"))

    def open_info(self, paths: list[str], page: str = "info") -> None:
        from .info import InfoDialog
        seen, clean = set(), []
        for p in paths:
            k = os.path.normcase(p or "")
            if p and k not in seen and os.path.isfile(p) and os.path.splitext(p)[1].lower() in AUDIO_EXT:
                seen.add(k)
                clean.append(p)
        if not clean:
            self.lcd_flash("Propiedades", "Ese archivo ya no está en su sitio", 3000)
            return
        siblings: list[str] = []
        if len(clean) == 1:  # «Anterior / Siguiente» recorren la lista donde está
            k = os.path.normcase(clean[0])
            for v in self._track_views():
                items = [p for p, _ in self._view_tracks(v)]
                match = next((p for p in items if os.path.normcase(p) == k), None)
                if match:
                    siblings, clean = items, [match]
                    break
        dlg = InfoDialog(self, clean, siblings, page)
        dlg.adjustSize()
        geo = self.geometry()
        dlg.move(geo.center().x() - dlg.width() // 2, max(geo.top() + 60, geo.center().y() - dlg.height() // 2))
        from . import motion
        motion.window_fade_in(dlg, 180)
        dlg.exec()

    def _info_shortcut(self) -> None:
        """Ctrl+I: propiedades de lo seleccionado en la lista que tienes delante."""
        for v in self._track_views():
            sm = v.selectionModel()
            rows = sm.selectedRows() if sm is not None else []
            if not rows and v.currentIndex().isValid():
                rows = [v.currentIndex()]
            paths = v._dragout.paths(rows) if rows else []
            if paths:
                self.open_info(paths)
                return
        if self.preview.path:
            self.open_info([self.preview.path])

    def save_properties(self, paths: list[str], values: dict, cover, finished) -> None:
        """Guarda en segundo plano (InfoDialog). Si suena una de ellas, se para un momento y sigue donde iba."""
        from .. import songinfo as SI
        if self.heavy:
            self.lcd_flash("Un momento", "Termina la tarea en marcha y guardo", 3000)
            finished(SI.SaveResult(errors=[(paths[0], "hay otra tarea en marcha; prueba en unos segundos")]))
            return
        norm = {os.path.normcase(p) for p in paths}
        resume = None
        if self.player.path and os.path.normcase(self.player.path) in norm and self.player.is_active():
            qp = self.player.player
            dur = qp.duration() or 0
            if self.player.is_playing():
                resume = (self.player.path, (qp.position() / dur) if dur else 0.0)
            self.player.stop()  # Windows no deja escribir en un archivo que se está leyendo
        if os.path.normcase(self.preview.path or "") in norm:
            self.analyzer.cancel()
        db = self.db

        def job(progress, cancel):
            return SI.save(db, paths, values, cover, progress, cancel)

        def done(res):
            if resume:
                self.player.play(resume[0], at=resume[1])
            if res.written:
                self.lcd_flash("Propiedades guardadas",
                               f"{util.plural(res.written, 'canción', 'canciones')} · Ctrl+Z para deshacer", 4000)
                if os.path.normcase(self.preview.path or "") in norm:
                    self.preview.refresh_meta()
                self.reload_catalog(after=self._refresh_page)
                if self.stack.currentWidget() is self.history_view:
                    self.history_view.load()
            finished(res)

        def fail(err):
            finished(SI.SaveResult(errors=[(paths[0], err.strip().splitlines()[-1][:200])]))
        self.runner.run(job, done, fail, self._progress_cb("Guardando propiedades") if len(paths) > 5 else None)

    # ------------------------------------------------------------------ grid y cues
    def cues_action(self, menu: QMenu, paths: list[str]) -> None:
        paths = [p for p in paths if p and os.path.splitext(p)[1].lower() in AUDIO_EXT]
        if len(paths) == 1:
            menu.addAction(icons.icon("cue", 16), "Grid y cues…", lambda: self.open_cues(paths[0]))
        elif paths:
            menu.addAction(icons.icon("cue", 16), f"Preparar grid y cues ({len(paths)})",
                           lambda: self.prepare_cues(paths))

    def open_cues(self, path: str) -> None:
        self.go("cues")
        self.cues_view.load_track(path)

    def prepare_cues(self, paths: list[str], overwrite: bool = False) -> None:
        """Grid y cues automáticos en segundo plano (puedes seguir usando la app)."""
        from .. import cues as CU
        if getattr(self, "_cues_task", None) is not None:
            self.lcd_flash("Grid y cues", "Ya estoy preparando otra tanda", 3000)
            return
        rows = Q.load_rows(self.db, with_fp=False)
        bpms = {k: float(r.get("bpm") or 0) for k, r in rows.items()}
        db = self.db

        def job(progress, cancel):
            return CU.prepare(db, paths, bpms, overwrite, progress, cancel)

        def prog(phase, done, total):
            self.lcd.set_progress(done, total)
            if not self.player.is_active():
                self.lcd.set_message("Grid y cues", f"{util.n(done)} / {util.n(total)} · {phase[11:]}")

        def done(res):
            self._cues_task = None
            self.lcd.clear_progress()
            self.lcd_flash("Grid y cues listos", f"{util.plural(res.done, 'canción', 'canciones')}"
                           + (f" · {res.skipped} ya tenían" if res.skipped else "")
                           + (f" · {len(res.errors)} sin ritmo claro" if res.errors else ""), 6000)
            if self.stack.currentWidget() is self.cues_view:
                self.cues_view.load_list()
                if any(os.path.normcase(p) == os.path.normcase(self.cues_view.path) for p in paths):
                    path, self.cues_view.path = self.cues_view.path, ""
                    self.cues_view.load_track(path)

        def fail(err):
            self._cues_task = None
            self.lcd.clear_progress()
            self.sheet("No se pudieron preparar", err[-600:], ["Vale"], "Vale")
        self._cues_task = self.runner.run(job, done, fail, prog)

    def _refresh_page(self) -> None:
        """Tras cambiar etiquetas: la página que tienes delante vuelve a leer los datos."""
        cur = self.stack.currentWidget()
        key = next((k for k, w in self.pages.items() if w is cur), None)
        if key in ("crates", "sets", "similar", "quality"):
            self.go(key)

    def _add_to_crate(self, cid: int, name: str, paths: list[str]) -> None:
        from .. import crates as C
        n = C.add_to_crate(self.db, cid, paths)
        self.lcd_flash("Añadir", f"{util.plural(n, 'canción añadida', 'canciones añadidas')} a «{name}»" if n
                       else f"Ya estaba en «{name}»" if len(paths) == 1 else f"Ya estaban todas en «{name}»", 4000)
        self._crates_changed()

    def _new_with(self, cid: int | None, n: int) -> None:
        """Tras «Nuevo cajón/set con esto…» (cid es None si se canceló)."""
        if cid is not None:
            self.lcd_flash("Añadir", f"Creado con {util.plural(n, 'canción', 'canciones')}", 4000)
            self._crates_changed()

    def _crates_changed(self) -> None:
        """Las columnas Curada y Cajones de la biblioteca, si es lo que tienes delante (si no, se leen al entrar)."""
        cur = self.stack.currentWidget()
        if cur in (self.library_view, self.untagged_view):
            cur.load_crates()

    def _crates_for(self, ids: list[int] | None):
        """[(carpetas, nombre, pistas)] para exportar/volcar."""
        from .. import crates as C
        rows = Q.load_rows(self.db, with_fp=False)
        out = []
        for c in C.list_crates(self.db):
            if ids is not None and c["id"] not in ids:
                continue
            tracks = C.crate_tracks(self.db, self.catalog, rows, c, [self.settings.quarantine()])
            if tracks:
                out.append(([c["folder"]] if c["folder"] else [], c["name"], tracks))
        return out, rows

    def _marks_for(self, crates) -> dict:
        """Grid y cues de las canciones que se exportan (para rekordbox y Traktor)."""
        from .. import cues as CU
        return CU.load_marks(self.db, [t.path for _f, _n, ts in crates for t in ts])

    def export_crates(self, kind: str, current_ids: list[int] | None) -> None:
        from .. import export as X
        if self.catalog is None:
            return
        ids = None
        if current_ids:
            ans = self.sheet("¿Qué cajones exporto?", "", ["Cancelar", "Solo el seleccionado", "Todos"], "Todos",
                             "Cancelar", icon="crates")
            if ans == "Cancelar":
                return
            ids = current_ids if ans == "Solo el seleccionado" else None
        crates, rows = self._crates_for(ids)
        if not crates:
            self.sheet("No hay cajones con canciones", "", ["Vale"], "Vale")
            return
        start = self.settings.export_dir or os.path.join(os.path.expanduser("~"), "Documents")
        try:
            if kind == "rekordbox":
                p, _ = QFileDialog.getSaveFileName(self, "Exportar a Rekordbox", os.path.join(start, "Cajón - rekordbox.xml"),
                                                   "rekordbox XML (*.xml)")
                if not p:
                    return
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(X.rekordbox_xml(crates, rows, marks=self._marks_for(crates)))
                how = ("En Rekordbox: Preferencias → Avanzado → Base de datos → «Diseño de rekordbox xml»: elige este "
                       "archivo. Aparece en el árbol, en «rekordbox xml» → Cajón; arrastra los cajones a tus listas.")
                where = p
            elif kind == "traktor":
                p, _ = QFileDialog.getSaveFileName(self, "Exportar a Traktor", os.path.join(start, "Cajón - traktor.nml"),
                                                   "Traktor NML (*.nml)")
                if not p:
                    return
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(X.traktor_nml(crates, rows, marks=self._marks_for(crates)))
                how = "En Traktor: en el explorador, clic derecho en «Playlists» → Import Playlist y elige este .nml."
                where = p
            elif kind == "serato":
                if self.sheet("¿Crear los crates en Serato?",
                              "Se escriben como «Cajón» dentro de la carpeta _Serato_ de cada disco (la del disco del "
                              "sistema está en Música\\_Serato_). Cierra Serato antes: al abrirlo verás los crates.",
                              ["Cancelar", "Crear crates"], "Crear crates", "Cancelar", icon="crates") != "Crear crates":
                    return
                files = X.write_serato(crates)
                how = "Abre Serato: los crates aparecen dentro de «Cajón»."
                where = os.path.dirname(files[0]) if files else ""
                p = where
            else:
                d = QFileDialog.getExistingDirectory(self, "Carpeta para las listas M3U8", start)
                if not d:
                    return
                X.write_m3u(crates, rows, d)
                how = "Importa las listas .m3u8 en VirtualDJ, Engine DJ, djay o el programa que uses."
                where = p = d
        except OSError as e:
            self.sheet("No se pudo exportar", str(e), ["Vale"], "Vale")
            return
        self.settings.export_dir = os.path.dirname(p) if os.path.isfile(p) else p
        self.settings.save()
        n_tracks = len({os.path.normcase(t.path) for _f, _n, ts in crates for t in ts})
        if self.sheet(f"Exportados {util.plural(len(crates), 'cajón', 'cajones')} "
                      f"({util.plural(n_tracks, 'canción', 'canciones')})", f"{how}\n\n{where}",
                      ["Mostrar", "Vale"], "Vale", icon="crates") == "Mostrar" and where:
            util.reveal(where)

    def dump_crates(self, ids: list[int], dest: str, prefix: bool, playlist: bool) -> None:
        from .. import export as X
        import shutil
        crates, rows = self._crates_for(ids)
        if not crates:
            return
        plan, playlists = X.folder_plan(crates, rows, dest, prefix, playlist)
        need = sum(o.size for o in plan.ops if o.conflict != "same")
        try:
            free = shutil.disk_usage(os.path.splitdrive(os.path.abspath(dest))[0] + os.sep).free
        except OSError:
            free = 0
        warn = ""
        if free and need > free:
            warn = f"\n\nAtención: hacen falta {util.size(need)} y solo hay {util.size(free)} libres en ese disco."
        same = sum(1 for o in plan.ops if o.conflict == "same")
        if self.sheet(f"¿Volcar {util.plural(len(crates), 'cajón', 'cajones')} a «{dest}»?",
                      f"Se copian {util.plural(len(plan.ops) - same, 'canción', 'canciones')} ({util.size(need)}), cada "
                      "cajón en su carpeta." + (f" {same} ya estaban copiadas." if same else "")
                      + " Tus originales no se tocan." + warn,
                      ["Cancelar", "Volcar"], "Volcar", "Cancelar", icon="crates") != "Volcar":
            return

        def after(_res):
            for p, text in playlists:
                try:
                    with open(p, "w", encoding="utf-8", newline="\n") as fh:
                        fh.write(text)
                except OSError:
                    pass
            util.reveal(dest)
        self.execute_plan(plan, "Volcado de cajones", "rename", on_done=after, remember=False)

    def sync_usb(self, ids: list[int], dest: str, opts) -> None:
        from .. import usb as U
        if self.catalog is None or self.heavy:
            return
        if not os.path.isdir(dest):
            self.sheet("No encuentro el USB", f"«{dest}» no está conectado o no existe.", ["Vale"], "Vale", icon="crates")
            return
        crates, rows = self._crates_for(ids)
        if not crates:
            self.sheet("Esos cajones están vacíos", "", ["Vale"], "Vale", icon="crates")
            return
        self.lcd.set_message("USB", "Comparando con lo que ya hay…")
        self.lcd.set_progress(0, 0)

        def plan_job(progress, cancel):
            return U.plan_sync(crates, rows, dest, opts)

        def planned(plan):
            self.lcd.clear_progress()
            self.lcd_idle()
            cp, cv, dl, sk = plan.count("copy"), plan.count("convert"), plan.count("delete"), plan.count("skip")
            if not (cp or cv or dl):
                self.sheet("El USB ya está al día", f"{util.plural(sk, 'canción', 'canciones')} ya estaban en "
                           f"«{plan.usb_root}». No hay nada que copiar.", ["Vale"], "Vale", icon="crates")
                return
            lines = [f"Equipo: {plan.profile.name}"]
            if cp:
                lines.append(f"• Copiar {util.plural(cp, 'canción', 'canciones')}")
            if cv:
                why = next((a.reason for a in plan.actions if a.kind == "convert"), "")
                lines.append(f"• Convertir {util.plural(cv, 'canción', 'canciones')} ({why})")
            if sk:
                lines.append(f"• {util.plural(sk, 'canción ya está', 'canciones ya están')} en el USB")
            if dl:
                lines.append(f"• Quitar del USB {util.plural(dl, 'canción', 'canciones')} que ya no están en los cajones")
            info = U.drive_info(plan.usb_root)
            lines.append(f"Espacio: {util.size(plan.need_bytes)} nuevos · {util.size(info['free'])} libres"
                         + (f" · {info['fs']}" if info["fs"] else ""))
            if plan.warnings:
                lines.append("")
                lines += [f"Atención: {w}" for w in plan.warnings]
            if self.sheet(f"¿Preparar el USB «{plan.usb_root}»?", "\n".join(lines),
                          ["Cancelar", "Preparar USB"], "Preparar USB", "Cancelar", icon="crates") != "Preparar USB":
                return
            if not self._begin_heavy("USB", "Preparando…"):
                return

            from .. import cues as CU
            marks = CU.load_marks(self.db, [t.path for _f, _n, es in plan.crates for t, _r in es])

            def run_job(progress, cancel):
                return U.run_sync(plan, rows, progress, cancel, marks=marks)

            def done(res):
                self._end_heavy()
                msg = (f"{util.plural(res.copied, 'copiada', 'copiadas')} · "
                       f"{util.plural(res.converted, 'convertida', 'convertidas')}"
                       + (f" · {util.plural(res.deleted, 'quitada', 'quitadas')}" if res.deleted else ""))
                self.lcd_flash("USB listo" if not res.errors else "USB con avisos", msg, 12000)
                body = [msg + f" en {res.seconds:.0f} s.".replace(".", ","),
                        f"Comprobadas {util.plural(res.checked, 'canción', 'canciones')} después de copiarlas."]
                if opts.rekordbox:
                    body.append("Para tener formas de onda y cues en los CDJ: en rekordbox importa "
                                f"«{os.path.join(plan.base, 'rekordbox.xml')}» y exporta al USB. Sin rekordbox, "
                                "los CDJ lo leen igual desde la pestaña de carpetas.")
                if res.errors:
                    body.append("")
                    body.append(f"{util.plural(len(res.errors), 'problema', 'problemas')}:")
                    body += [f"• {os.path.basename(p)}: {m}" for p, m in res.errors[:10]]
                if res.cancelled:
                    body.append("Se ha parado a medias: la próxima vez seguirá por donde iba.")
                if self.sheet("USB listo para pinchar" if not res.errors else "USB preparado, con avisos",
                              "\n".join(body), ["Mostrar", "Vale"], "Vale", icon="crates") == "Mostrar":
                    util.reveal(plan.base)

            def fail(err):
                self._end_heavy()
                self.sheet("No se pudo preparar el USB", err[-800:], ["Vale"], "Vale")
            self.runner.run(run_job, done, fail, self._progress_cb("USB"))

        self.runner.run(plan_job, planned, lambda e: (self.lcd.clear_progress(),
                                                      self.sheet("No se pudo leer el USB", e[-800:], ["Vale"], "Vale")))

    # ------------------------------------------------------------------ Soulseek
    def start_watcher(self) -> None:
        if self._observer is not None:
            try:
                self._observer.stop()
            except Exception:
                pass
            self._observer = None
        inbox = self.settings.inbox_dir
        if not inbox or not os.path.isdir(inbox):
            return
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except Exception:
            return
        bridge = self._bridge

        class H(FileSystemEventHandler):
            def on_any_event(self, event):
                if not event.is_directory or event.event_type in ("moved", "created", "deleted"):
                    bridge.changed.emit()

        obs = Observer()
        obs.daemon = True
        try:
            obs.schedule(H(), inbox, recursive=True)
            obs.start()
            self._observer = obs
        except Exception:
            self._observer = None

    def _periodic(self) -> None:
        if self.settings.auto_apply_rules and self.settings.inbox_dir and not self.heavy:
            self.refresh_inbox()

    def refresh_inbox(self, force: bool = False) -> None:
        s = self.settings
        if not s.inbox_dir or not os.path.isdir(s.inbox_dir):
            self.inbox_view.compute()
            return
        if self.heavy or self.catalog is None:
            self._inbox_pending = True
            return
        db, inbox, ignore, roots = self.db, s.inbox_dir, [s.incomplete_dir, s.quarantine()], s.scan_roots()
        gen = getattr(self, "_gen", 0)
        min_bytes = max(0, int(s.min_audio_kb)) * 1024
        check = s.check_inbox_quality and Q.available()
        stable = s.stable_seconds
        min_sec = max(0, int(s.min_song_seconds))

        def job(progress, cancel):
            scan(db, [inbox], ignore, min_bytes=min_bytes, inbox_dir=inbox, min_seconds=min_sec)
            cat = Catalog(db.load_tracks(), roots)
            if check:  # analizar lo nuevo de Soulseek (ya terminado de bajar)
                now = time.time()
                new = [t for t in cat.audio if is_within(t.path, inbox) and now - t.mtime >= stable]
                todo = Q.pending(new, Q.load_rows(db, with_fp=False))
                if todo:
                    Q.run_batch(db, todo, workers=2)
            cat.warm()
            return cat

        def done(cat):
            if self.heavy or getattr(self, "_gen", 0) != gen:
                # mientras tanto se movió algo: este catálogo está desfasado
                self._inbox_pending = True
                if not self.heavy:
                    self._inbox_pending = False
                    self.reload_catalog()
                return
            self._set_catalog(cat)
            if s.auto_apply_rules:
                self.apply_rules(ask=False)
        self.runner.run(job, done)

    def apply_rules(self, ask: bool = True) -> None:
        rules = self.db.list_rules()
        s = self.settings
        if not s.inbox_dir:
            if ask:
                self.open_prefs("soulseek")
            return
        if not rules:
            if ask:
                self.sheet("Todavía no tienes reglas",
                           "Las reglas se crean solas cada vez que mueves un artista desde «Barrer artista», "
                           "o puedes crearlas en «Reglas y alias».", ["Vale"], "Vale")
            return
        if self.catalog is None:
            return
        if ask:
            ready = [i for i in self.inbox_view.items if i.rule and not i.recent]
            if not ready:
                self.sheet("No hay nada listo", "Nada de lo que hay en la bandeja coincide con una regla, "
                           "o aún se está descargando.", ["Vale"], "Vale")
                return
            n_files = sum(len(i.tracks) for i in ready)
            artists = sorted({i.rule["artist"] for i in ready})
            if self.sheet(f"¿Aplicar {util.plural(len(artists), 'regla', 'reglas')}?",
                          f"{util.plural(n_files, 'canción', 'canciones')} de: " + ", ".join(artists[:12]) +
                          ("…" if len(artists) > 12 else ""), ["Cancelar", "Aplicar"], "Aplicar", "Cancelar",
                          icon="inbox") != "Aplicar":
                return
        elif self.heavy:
            return
        if not self._begin_heavy("Reglas", "Ordenando la bandeja…"):
            return
        db, cat, protected, root_for, roots = self.db, self.catalog, self.protected(), self.root_for, s.scan_roots()
        aliases = self.db.aliases_for

        block = set()
        if s.block_fakes:
            block = {p for p, r in Q.load_rows(db, with_fp=False).items() if r.get("level") == "malo"}

        def job(progress, cancel):
            runs = apply_rules(db, cat, s, rules, aliases, protected, root_for, only_auto=not ask,
                               progress=progress, cancel=cancel, skip_paths=block)
            cat2 = Catalog(db.load_tracks(), roots)
            cat2.warm()
            return runs, cat2

        def done(r):
            runs, cat2 = r
            self._end_heavy()
            self._set_catalog(cat2)
            moved = sum(x.result.moved for x in runs)
            self.history_view.load()
            self.rules_changed()
            if moved:
                self.lcd_flash("Reglas aplicadas", f"{util.plural(len(runs), 'artista', 'artistas')} · "
                                                   f"{util.plural(moved, 'archivo', 'archivos')} · Ctrl+Z deshace", 10000)
            elif ask:
                self.lcd_flash("Reglas", "No había nada que mover")

        def fail(err):
            self._end_heavy()
            self.sheet("No se pudieron aplicar las reglas", err[-800:], ["Vale"], "Vale")
        self.runner.run(job, done, fail, self._progress_cb("Reglas"))

    # ------------------------------------------------------------------ ajustes
    def open_prefs(self, pane: str = "general") -> None:
        before = (list(self.settings.scan_roots()), self.settings.inbox_dir, self.settings.theme,
                  self.settings.pinstripes, self.settings.font_family)
        before_min = (self.settings.min_audio_kb, self.settings.min_song_seconds)
        dlg = PrefsDialog(self, self.settings, pane)
        geo = self.geometry()
        dlg.adjustSize()
        dlg.move(geo.center().x() - dlg.width() // 2, geo.top() + 90)
        if not dlg.exec():
            return
        s = self.settings
        self.watermark.set_opacity(s.logo_opacity / 100)
        if (s.theme, s.pinstripes, s.font_family) != before[2:]:
            from PySide6.QtWidgets import QApplication
            from . import fonts
            fonts.set_ui_family(s.font_family)
            theme.apply_theme(QApplication.instance(), s.theme, s.pinstripes)
            self.sidebar.restyle()
            self.update()
        if s.inbox_dir != before[1]:
            self.start_watcher()
        self.inbox_view.auto.setChecked(s.auto_apply_rules)
        self.sweep_view.simulate.setChecked(s.simulate)
        self.sweep_view.refresh_state()
        if list(s.scan_roots()) != before[0] or (s.min_audio_kb, s.min_song_seconds) != before_min:
            self.rescan()
        else:
            self.inbox_view.compute()

    def about(self) -> None:
        from .. import VERSION
        self.sheet(f"{APP_NAME} {VERSION} · by corsa",
                   "Organizador de música para diggers, hecho por corsa.\n\n"
                   "Tipografías: Saira Semi Condensed (Omnibus-Type) y Michroma (Vernon Adams), "
                   "ambas con licencia SIL Open Font License.\n\n"
                   f"Tus datos: {os.path.dirname(self.db.path)}", ["Vale"], "Vale")
