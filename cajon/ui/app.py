from __future__ import annotations

import argparse
import os
import sys
import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from .. import APP_ID, APP_NAME
from .. import paths, updater
from ..db import DB
from ..settings import Settings


def _demo_setup(settings: Settings, db: DB) -> None:
    """Modo demo: biblioteca de prueba con nombres feos tipo Soulseek."""
    from ..demo import default_dir, make
    base = default_dir()
    if not os.path.isdir(base):
        make(base)
    settings.min_audio_kb = 0
    settings.min_song_seconds = 0  # la demo usa clips cortos
    settings.whole_pc = False
    settings.roots = [os.path.join(base, "Musica")]
    settings.inbox_dir = os.path.join(base, "Soulseek Downloads", "complete")
    settings.incomplete_dir = os.path.join(base, "Soulseek Downloads", "incomplete")
    settings.stable_seconds = 10
    settings.save()
    if not db.list_aliases():
        db.save_alias(["MF DOOM", "Viktor Vaughn", "King Geedorah", "Metal Fingers"])
        db.save_alias(["Mos Def", "Yasiin Bey"])
        db.save_alias(["Ryuichi Sakamoto", "坂本龍一"])
    if not db.list_rules():
        db.save_rule("Björk", os.path.join(base, "Musica", "Björk"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cajon")
    ap.add_argument("--datos", help="carpeta de datos (ajustes, índice, historial)")
    ap.add_argument("--demo", action="store_true", help="usar la biblioteca de prueba")
    ap.add_argument("--captura", help="guardar una captura PNG y salir")
    ap.add_argument("--vista", default="sweep", help="vista inicial para la captura")
    ap.add_argument("--barrer", help="artista a barrer al abrir")
    ap.add_argument("--tema", choices=["aqua", "graphite"])
    ap.add_argument("--analizar", action="store_true", help="analizar la calidad al abrir (para la captura)")
    args = ap.parse_args(argv)

    if args.datos:
        paths.set_data_dir(args.datos)
    elif args.demo:
        from ..demo import demo_root
        paths.set_data_dir(os.path.join(demo_root(), "datos"))
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{APP_ID}.App")
        except Exception:
            pass

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_ID)
    app.setStyle("Fusion")

    from . import fonts, theme
    from .main_window import MainWindow

    fonts.load_fonts()
    settings = Settings.load()
    db = DB(paths.db_path())
    if args.demo:
        _demo_setup(settings, db)
    if args.tema:
        settings.theme = args.tema
    fonts.set_ui_family(settings.font_family)
    theme.apply_theme(app, settings.theme, settings.pinstripes)
    from . import motion
    motion.set_enabled(settings.animations)

    if not args.captura:
        # pantalla de carga: el logo entra, y mientras se monta la ventana y se lee la biblioteca, la barra avanza
        from .splash import Splash
        splash = Splash()
        splash.set_progress(6, "Arrancando…", 12)
        splash.show()
        holder = {}
        if updater.exe_path():  # restos de la última actualización
            threading.Thread(target=updater.cleanup, args=(updater.exe_path(),), daemon=True).start()

        def build():
            splash.set_progress(12, "Preparando la interfaz…", 24)
            splash.repaint()
            w = MainWindow(settings, db)
            holder["w"] = w
            if args.barrer:
                w.pending_sweep = args.barrer
            w.booting = True
            w.on_boot = splash.set_progress
            w.on_boot_done = lambda: splash.finish(lambda: (motion.enter_window(w, w.enter_pieces),
                                                            QTimer.singleShot(1200, w.updates.start)))
            splash.on_skip = w._boot_finish
            splash.set_progress(26, "Abriendo tu biblioteca…", 40)
        # deja que el logo empiece a entrar antes de montar la ventana (eso congela un momento la animación)
        QTimer.singleShot(650, build)
        rc = app.exec()
        if "w" in holder and holder["w"].update_path:
            updater.install_and_restart(holder["w"].update_path)
        return rc

    w = MainWindow(settings, db)
    w.resize(1360, 820)
    w.show()
    if args.barrer:
        w.pending_sweep = args.barrer

    if args.captura:
        state = {"analyzed": not args.analizar}

        def shoot():
            if w.catalog is None or w.heavy or w.runner.busy or w.quality_running:
                QTimer.singleShot(300, shoot)
                return
            if not state["analyzed"]:
                state["analyzed"] = True
                w.run_quality()
                QTimer.singleShot(500, shoot)
                return
            if args.vista != "sweep":
                w.go(args.vista)
            QTimer.singleShot(1500, lambda: (w.grab().save(args.captura), app.quit()))
        QTimer.singleShot(1500, shoot)
    return app.exec()
