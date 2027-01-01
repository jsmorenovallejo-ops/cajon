"""Prueba de humo de la interfaz: barrer, simular, mover de verdad, deshacer, reglas, bandeja y capturas.

Uso:  python tools/ui_smoke.py <carpeta_de_trabajo>
Trabaja SIEMPRE sobre una biblioteca falsa creada en esa carpeta.
"""
from __future__ import annotations

import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from cajon import paths  # noqa: E402
from tools.make_fake_library import make  # noqa: E402

work = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "_smoke"))
if os.path.exists(work):
    shutil.rmtree(work)
lib = os.path.join(work, "lib")
make(lib)
shots = os.path.join(work, "capturas")
os.makedirs(shots)
paths.set_data_dir(os.path.join(work, "datos"))
# una pista de techno sintética con estructura conocida (126 BPM; intro, tema, break, drop, outro) para Grid y cues
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tests"))
from test_cues import _track as _techno  # noqa: E402
techno = os.path.join(work, "extra", "Techno sintetico.flac")
os.makedirs(os.path.dirname(techno))
techno_info = _techno(techno)

from cajon import quality as Q  # noqa: E402
from cajon.db import DB  # noqa: E402
from cajon.settings import Settings  # noqa: E402
from cajon.ui import fonts, theme  # noqa: E402

app = QApplication(sys.argv[:1])
app.setStyle("Fusion")
fonts.load_fonts()
s = Settings.load()
s.roots = [os.path.join(lib, "Musica")]
s.inbox_dir = os.path.join(lib, "Soulseek Downloads", "complete")
s.incomplete_dir = os.path.join(lib, "Soulseek Downloads", "incomplete")
s.stable_seconds = 0
s.min_audio_kb = 0
s.min_song_seconds = 0
s.simulate = False
s.quarantine_dir = os.path.join(work, "cuarentena")
s.check_inbox_quality = False
s.save()
db = DB(paths.db_path())
db.save_alias(["MF DOOM", "Viktor Vaughn", "King Geedorah"])
db.save_rule("Björk", os.path.join(work, "Organizado", "Björk"))
theme.apply_theme(app, "aqua", True)
from cajon.ui.main_window import MainWindow  # noqa: E402

w = MainWindow(s, db)
w.resize(1360, 820)
w.show()
dest = os.path.join(work, "Organizado", "Burial")
log = []
step = {"i": 0}


def shot(name):
    w.grab().save(os.path.join(shots, name + ".png"))


def check(cond, msg):
    log.append(("OK " if cond else "FALLO ") + msg)


def idle():
    return w.catalog is not None and not w.heavy and not w.runner.busy and not w.quality_running


def answer_next_sheet(label, capture=None):
    """Cuando aparezca la próxima hoja, (captura y) pulsa el botón indicado."""
    from cajon.ui.widgets import Sheet

    def poll():
        sh = [c for c in w.findChildren(Sheet) if c.isVisible()]
        if not sh:
            QTimer.singleShot(150, poll)
            return
        if capture:
            QTimer.singleShot(400, lambda: (shot(capture), sh[0]._finish(label)))
        else:
            sh[0]._finish(label)
    QTimer.singleShot(150, poll)


def steps():
    fake = os.path.join(lib, "Soulseek Downloads", "complete", "randomuser", "Burial - Archangel [LOSSLESS].wav")
    real = os.path.join(lib, "Soulseek Downloads", "complete", "nordic", "Burial - Rival Dealer (2013)", "CD1",
                        "01 Rival Dealer.wav")
    yield lambda: (w.sweep("Burial"), w.analyze_quality(fake))

    def after_spec():
        check(w.preview.isVisible() and w.preview.spec.a is not None, "espectrograma calculado")
        check("Falso" in w.preview.pill.text(), f"veredicto FLAC falso: «{w.preview.pill.text()}»")
        shot("00_espectro_falso")
        w.play(real)
    yield after_spec

    def after_play():
        check(w.player.is_active(), "reproduciendo")
        check(w.preview.wave.pmax is not None, "forma de onda dibujada")
        check("sin pérdida" in w.preview.pill.text().lower(), f"veredicto auténtico: «{w.preview.pill.text()}»")
        w.preview._preview_seek = None
        w._preview_seek(0.6)
    yield after_play

    def after_seek():
        shot("00b_onda_reproduciendo")
        w.player.stop()
        w.preview.show_spectrum(False)
    yield after_seek

    def quality_start():
        w.go("quality")
        w.run_quality()
    yield quality_start

    def quality_done():
        rows = Q.load_rows(db, with_fp=False)
        fakes = {os.path.basename(p) for p, r in rows.items() if r.get("level") == "malo"}
        check({"01 archangel.flac", "four tet - angel echoes 320.mp3", "burial - archangel [lossless].wav"} <= fakes,
              f"calidad: falsos detectados {sorted(fakes)}")
        users = {u: f for u, f, _s, _n in Q.soulseek_users(w.catalog, rows)}
        check(users.get("flacfaker") == 2, f"usuario flacfaker con 2 falsos ({users})")
        shot("13_calidad")
        w.go("dupes")
        w.find_duplicates(use_tags=False)
    yield quality_done

    def dupes_done():
        gs = w.dupes_view.groups
        arch = next((g for g in gs if any(i.track.name == "01 Archangel.flac" for i in g.items)), None)
        check(arch is not None and len(arch.items) >= 3, f"duplicados Archangel: {len(arch.items) if arch else 0}")
        best = next(i.track.name for i in arch.items if i.best) if arch else ""
        check(best == "01 - Archangel.mp3", f"mejor versión = 320 real ({best})")
        echo = next((g for g in gs if any("Angel Echoes" in i.track.name for i in g.items)), None)
        check(echo is not None and next(i.track.ext for i in echo.items if i.best) == ".flac",
              "Angel Echoes: gana el FLAC auténtico al 320 falso")
        shot("14_duplicados")
        answer_next_sheet("Mover a cuarentena")
        w.dupes_view._quarantine()
    yield dupes_done

    def after_quarantine():
        q = s.quarantine()
        n = len(os.listdir(q)) if os.path.isdir(q) else 0
        check(n >= 3, f"cuarentena: {n} archivos")
        check(not os.path.exists(os.path.join(lib, "Soulseek Downloads", "complete", "flacfaker",
                                              "Burial - Archangel (WEB FLAC)", "01 Archangel.flac")),
              "el FLAC falso duplicado ya no está en descargas")
        w.undo_last_no_confirm = True
        answer_next_sheet("Deshacer")
        w.undo_last()
    yield after_quarantine
    yield lambda: check(os.path.exists(os.path.join(lib, "Soulseek Downloads", "complete", "flacfaker",
                                                    "Burial - Archangel (WEB FLAC)", "01 Archangel.flac")),
                        "deshacer cuarentena")

    def crates_start():
        from cajon import crates as C
        rows = Q.load_rows(db, with_fp=False)
        rd = next((r for p, r in rows.items() if p.endswith("01 rival dealer.wav")), {})
        check(abs((rd.get("bpm") or 0) - 132) < 1, f"BPM de Rival Dealer ≈ 132 ({rd.get('bpm')}), tono {rd.get('camelot')}")
        n = C.create_auto(db, w.catalog, rows, C.AutoOptions(min_tracks=1))
        check(n > 0, f"cajones automáticos creados: {n}")
        w.go("crates")
    yield crates_start

    def crates_shot():
        from cajon import crates as C
        cs = C.list_crates(db)
        band = next((c for c in cs if c["name"] == "130–134 BPM"), None)
        check(band is not None and len(w.crates_view.contents.get(band["id"], [])) >= 3, "cajón 130–134 BPM con canciones")
        if band:
            w.crates_view.load(band["id"])
    yield crates_shot

    def crates_dump():
        shot("15_cajones")
        from cajon import crates as C
        band = next(c for c in C.list_crates(db) if c["name"] == "130–134 BPM")
        answer_next_sheet("Volcar")
        w.dump_crates([band["id"]], os.path.join(work, "USB"), True, True)
    yield crates_dump

    def crates_check():
        d = os.path.join(work, "USB", "Auto · Por BPM", "130–134 BPM")
        files = os.listdir(d) if os.path.isdir(d) else []
        check(any(f.startswith("132 ") for f in files) and any(f.endswith(".m3u8") for f in files),
              f"volcado a USB con BPM en el nombre ({len(files)} archivos)")
        from cajon import export as X
        crates, rows = w._crates_for(None)
        with open(os.path.join(work, "rekordbox.xml"), "w", encoding="utf-8") as fh:
            fh.write(X.rekordbox_xml(crates, rows))
        check(os.path.getsize(os.path.join(work, "rekordbox.xml")) > 500, "XML de Rekordbox exportado")
    yield crates_check

    def usb_start():
        from cajon import crates as C
        from cajon import usb as U
        from cajon.ui.widgets import Sheet
        band = next(c for c in C.list_crates(db) if c["name"] == "130–134 BPM")
        os.makedirs(os.path.join(work, "USB2"), exist_ok=True)
        state = {"n": 0}

        def poll():
            sh = [c for c in w.findChildren(Sheet) if c.isVisible()]
            if sh:
                labels = list(sh[0]._buttons)
                if "Preparar USB" in labels:
                    shot("16_usb_resumen")
                    sh[0]._finish("Preparar USB")
                else:
                    shot("17_usb_listo")
                    sh[0]._finish("Vale")
                    state["n"] += 1
            if state["n"] < 1:
                QTimer.singleShot(200, poll)
        QTimer.singleShot(200, poll)
        w.sync_usb([band["id"]], os.path.join(work, "USB2"), U.Options(profile="cdj2000"))
    yield usb_start

    def usb_check():
        d = os.path.join(work, "USB2", "Cajón", "Auto · Por BPM", "130–134 BPM")
        files = os.listdir(d) if os.path.isdir(d) else []
        check(any(f.endswith(".aiff") for f in files), f"USB CDJ: FLAC convertido a AIFF ({files})")
        check(os.path.exists(os.path.join(work, "USB2", "Cajón", "_cajon_usb.json")), "USB: manifiesto escrito")
    yield usb_check

    def similar_button_start():
        """«Analizar mi biblioteca» desde la pantalla vacía: al acabar tiene que salir algo con lo que empezar."""
        v = w.similar_view
        v.ref, v.trail, v.index, v._cat_id = "", [], None, None
        w.player.stop()
        w.preview.path = ""
        w.go("similar")
        v.analyze()
    yield similar_button_start

    def similar_button_check():
        v = w.similar_view
        check(v.stack.currentIndex() == 1 and v.picker.count() >= 2,
              f"tras «Analizar mi biblioteca» sale la lista para elegir (página {v.stack.currentIndex()}, "
              f"{v.picker.count()} canciones)")
        shot("21a_parecidas_elegir")
        v.picker.itemClicked.emit(v.picker.item(0))
        check(v.stack.currentIndex() == 2 and v.ref, "un clic en la lista enseña las parecidas")
        v.go_back()
        check(v.stack.currentIndex() == 1, "«Otra canción» vuelve a la lista")
        v.search.setText("rival")
        v._search()
        check(v.picker.count() >= 1 and all("rival" in v.picker.item(i).text().lower() for i in range(v.picker.count())),
              f"buscar filtra la lista ({v.picker.count()})")
        v.search.clear()
    yield similar_button_check

    def similar_start():
        rd = os.path.join(lib, "Soulseek Downloads", "complete", "nordic", "Burial - Rival Dealer (2013)", "CD1",
                          "01 Rival Dealer.wav")
        w.find_similar(rd)
    yield similar_start

    def similar_check():
        v = w.similar_view
        items = v.model.items
        check(len(items) >= 2 and items[0].score >= items[-1].score, f"parecidas: {len(items)} resultados")
        names = [m.track.name for m in items[:5]]
        check(any(n.endswith(".wav") for n in names[:3]), f"lo que suena parecido sale arriba ({names[:3]})")
        shot("21_parecidas")
    yield similar_check

    def drag_check():
        """Arrastrar fuera: cada lista entrega archivos que existen (y de la lista de parecidas, varias a la vez)."""
        def first_paths(view):
            m = view.model()
            if m is None or m.rowCount() == 0:
                return None
            return view._dragout.paths([m.index(0, 0)])
        w.library_view.load()
        for name, view in (("parecidas", w.similar_view.table), ("biblioteca", w.library_view.table)):
            ps = first_paths(view)
            check(bool(ps) and all(os.path.exists(p) for p in ps), f"arrastrar fuera desde {name}: {ps and len(ps)}")
        v = w.similar_view.table
        rows = [v.model().index(r, 0) for r in range(min(3, v.model().rowCount()))]
        ps = v._dragout.paths(rows)
        check(len(ps) == len(rows), f"arrastrar varias a la vez ({len(ps)})")
        mime = __import__("cajon.ui.dragout", fromlist=["mime_for"]).mime_for(ps)
        check(mime is not None and all(u.isLocalFile() for u in mime.urls()), "arrastre = lista de archivos locales")
    yield drag_check

    def transport_check():
        """Anterior / siguiente / play / volumen sobre la lista de parecidas."""
        items = [m.track.path for m in w.similar_view.model.items]
        nc = os.path.normcase
        w.player.play(items[0])
        w.skip(1)
        check(nc(w.player.path) == nc(items[1]), "botón siguiente: pasa al 2.º tema de la lista")
        check(w.similar_view.table.currentIndex().row() == 1, "la lista marca el tema que suena")
        w.skip(-1)
        check(nc(w.player.path) == nc(items[0]), "botón anterior: vuelve al 1.º")
        w.player.stop()
        w.similar_view.table.setCurrentIndex(w.similar_view.model.index(2, 0))
        w.transport_play()
        check(nc(w.player.path) == nc(items[2]), "play sin nada sonando: empieza por la seleccionada")
        w._play_ended(items[2])
        check(nc(w.player.path) == nc(items[3]), "al acabar una canción pasa sola a la siguiente")
        w.player.play(items[-1])
        w._play_ended(items[-1])
        check(not w.player.is_active(), "al acabar la última, para")
        w.transport.volume.setValue(30)
        check(w.player.volume == 30 and w.settings.volume == 30, "volumen al 30 %")
        w.transport.volume.toggle_mute()
        check(w.player.volume == 0, "silenciar")
        w.transport.volume.toggle_mute()
        check(w.player.volume == 30, "quitar silencio vuelve al 30 %")
        w.transport.volume.setValue(80)
        w.player.play(items[0])
        shot("22_transporte")
        w.player.stop()
    yield transport_check

    props = {}

    def props_start():
        """Editar propiedades: menú, ventana con sus tres pestañas, carátula nueva y guardar."""
        from PySide6.QtWidgets import QMenu
        from cajon import songinfo as SI
        from cajon.ui.info import InfoDialog
        w.player.stop()
        w.go("library")
        w.library_view.load()
        rows = w.library_view.model.rows
        cands = [t for t in rows if t and t.ext in (".mp3", ".flac") and SI.read(t.path)["_editable"]]
        t = cands[0]
        props["path"] = t.path
        props["before"] = SI.read(t.path)
        m = QMenu()
        w.crate_menu(m, [t.path])
        check(any(a.text().startswith("Editar propiedades") for a in m.actions()),
              "el clic derecho tiene «Editar propiedades…»")
        row = next(i for i, x in enumerate(rows) if x is t)
        w.library_view.table.setFocus()
        w.library_view.table.selectRow(row)
        siblings = [p for p, _ in w._view_tracks(w.library_view.table)]
        dlg = InfoDialog(w, [t.path], siblings, "summary")
        dlg.adjustSize()
        dlg.show()
        props["dlg"] = dlg
        app.processEvents()
        dlg.grab().save(os.path.join(shots, "23a_propiedades_resumen.png"))
        dlg.seg.set_current(1, emit=False)
        dlg.stack.setCurrentIndex(1)
        dlg.edits["title"].setText("Título cambiado")
        dlg.edits["genre"].setText("Garage")
        dlg.edits["key"].setText("Am")
        dlg.pairs["track"][1].setText("12")
        app.processEvents()
        dlg.grab().save(os.path.join(shots, "23b_propiedades_info.png"))
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
        img = QImage(1400, 1400, QImage.Format.Format_RGB32)
        p = QPainter(img)
        g = QLinearGradient(0, 0, 1400, 1400)
        g.setColorAt(0, QColor("#1B2A49"))
        g.setColorAt(1, QColor("#C33764"))
        p.fillRect(img.rect(), g)
        p.end()
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        dlg._set_cover_bytes(bytes(ba))
        dlg.seg.set_current(2, emit=False)
        dlg.stack.setCurrentIndex(2)
        app.processEvents()
        dlg.grab().save(os.path.join(shots, "23c_propiedades_caratula.png"))
        check(dlg.changes().keys() >= {"title", "genre", "key", "track"} and isinstance(dlg.cover_action, tuple),
              f"la ventana sabe qué ha cambiado ({sorted(dlg.changes())})")
        dlg._save(close=True)
    yield props_start

    def props_check():
        from cajon import songinfo as SI
        p = props["path"]
        r = SI.read(p)
        check(r["title"] == "Título cambiado" and r["genre"] == "Garage" and r["key"] == "Am"
              and r["track"].endswith("/12"), f"propiedades guardadas en el archivo ({r['title']}, {r['track']})")
        check(r["_cover"] is not None and r["_cover"][1][:3] == b"\xff\xd8\xff", "carátula nueva dentro del archivo")
        t = w.catalog.by_path.get(os.path.normcase(p))
        check(t is not None and t.title == "Título cambiado", "la biblioteca se entera del título nuevo")
        check(not props["dlg"].isVisible(), "la ventana se cierra al guardar")
        # «Siguiente» dentro de la ventana recorre la lista
        from cajon.ui.info import InfoDialog
        w.library_view.load()
        siblings = [x for x, _ in w._view_tracks(w.library_view.table)]
        i = next(k for k, x in enumerate(siblings) if os.path.normcase(x) == os.path.normcase(p))
        dlg = InfoDialog(w, [siblings[i]], siblings, "info")
        dlg.show()
        if i + 1 < len(siblings):
            dlg._step(1)
            check(dlg.paths == [siblings[i + 1]], "«Siguiente» pasa a la canción de abajo sin cerrar")
        dlg.reject()
        props["batch"] = w.db.last_undoable_batch()
        check(props["batch"] and props["batch"]["artist"] == "Propiedades", "queda en el historial para deshacer")
        answer_next_sheet("Deshacer", "23d_deshacer_propiedades")
        w.undo_batch(props["batch"])
    yield props_check

    def props_undo_check():
        from cajon import songinfo as SI
        r, b = SI.read(props["path"]), props["before"]
        check(r["title"] == b["title"] and r["genre"] == b["genre"] and r["_cover"] == b["_cover"],
              "deshacer deja la canción como estaba (carátula incluida)")
    yield props_undo_check

    def update_check():
        """La ventana de «Nueva actualización»: avisa, y si la descarga falla Cajón sigue como estaba."""
        from cajon import updater as UP
        from cajon.ui import updates as UU
        exe = os.path.join(work, "extra", "Cajon.exe")
        with open(exe, "wb") as fh:
            fh.write(b"viejo")
        u = UP.Update("9.9.0", "http://127.0.0.1:9/nada", 98_800_000, "0" * 64,
                      ["Columnas Curada y Cajones en Toda la música", "Aviso de versiones nuevas"])
        real, real_dl = UP.exe_path, UP.download
        UP.exe_path = lambda: exe
        said = []
        real_sheet = w.sheet
        w.sheet = lambda title, *a, **k: (said.append(title), real_sheet(title, *a, **k))[1]
        try:
            answer_next_sheet(UU.LATER, "26_actualizacion")
            w.updates.offer(u)
            check(said[-1] == "Nueva actualización: Cajón 9.9.0" and not w.update_path, "«Más tarde» no toca nada")

            def slow(u, exe, progress=None, cancel=None):
                import time as _t
                for i in range(12):
                    progress("Descargando", u.size * i // 20, u.size)
                    _t.sleep(0.1)
                raise ValueError("incompleta")
            UP.download = slow
            QTimer.singleShot(900, lambda: shot("26b_descargando"))
            QTimer.singleShot(1500, lambda: answer_next_sheet("Ahora no", "26c_fallo"))
            w.updates.install(u)
            check(said[-1] == "No se ha podido actualizar solo" and not w.update_path and w.isVisible(),
                  "si la descarga falla, avisa y Cajón sigue abierto")
        finally:
            UP.exe_path, UP.download = real, real_dl
            del w.sheet
    yield update_check

    cur = {}

    def curate_start():
        """Bandeja de entrada: varias a la vez, a un cajón y a un set."""
        from cajon import crates as C
        from cajon import sets as S
        cur["crate"] = C.save_crate(db, "Fichajes", smart=False)
        cur["set"] = S.new_set(db, "Set bandeja", "viaje", 10)
        w.go("inbox")
    yield curate_start

    def curate_add():
        from PySide6.QtCore import Qt
        from cajon import crates as C
        v = w.inbox_view
        role = Qt.ItemDataRole.UserRole
        tops = [v.tree.topLevelItem(i) for i in range(v.tree.topLevelItemCount())]
        folder = next(i for i in tops if i.childCount() >= 2)
        loose = next(i for i in tops if os.path.isfile(i.data(0, role)))
        check(not v.add_btn.isEnabled(), "botón «Añadir a cajón» apagado sin nada seleccionado")
        folder.setExpanded(True)
        folder.setSelected(True)
        folder.child(0).setSelected(True)   # ya va dentro de la carpeta: no debe contar dos veces
        loose.setSelected(True)
        n = folder.childCount() + 1
        m = v.build_menu(folder)
        subs = {x.text(): x.menu() for x in m.actions() if x.menu()}
        check({"Añadir a cajón", "Añadir a un set"} <= set(subs), f"la Bandeja deja añadir a cajones y sets ({list(subs)})")
        check("Set bandeja" not in [x.text() for x in subs["Añadir a cajón"].actions()], "los sets van en su propio menú")
        # el cajón, con el botón de arriba; el set, con el clic derecho
        bm = v.add_btn.menu()
        bm.aboutToShow.emit()
        check(v.add_btn.isEnabled() and {"Fichajes", "Nuevo cajón con esto…", "Añadir a un set"}
              <= {x.text() for x in bm.actions()}, f"el botón enseña los cajones ({[x.text() for x in bm.actions()]})")
        shot("27_bandeja_boton")
        bm.popup(v.add_btn.mapToGlobal(v.add_btn.rect().bottomLeft()))
        app.processEvents()
        bm.grab().save(os.path.join(shots, "27b_bandeja_menu.png"))
        act = next(x for x in bm.actions() if x.text() == "Fichajes")
        bm.hide()
        act.trigger()
        next(x for x in subs["Añadir a un set"].actions() if x.text() == "Set bandeja").trigger()
        cur["paths"] = C.crate_paths(db, cur["crate"])
        check(len(cur["paths"]) == n and C.crate_paths(db, cur["set"]) == cur["paths"],
              f"carpeta + suelta seleccionadas → {len(cur['paths'])} canciones en el cajón y en el set (esperadas {n})")
        cur["other"] = next(i for i in tops if i is not folder and i is not loose)
        one = v._paths_of([cur["other"]])
        lone = v.build_menu(cur["other"])
        check(any(x.text().startswith(f"Eliminar {len(one)} ") for x in lone.actions()),
              "clic derecho fuera de la selección: solo esa fila")
        cur["open"] = folder.data(0, role)
        with db.connect() as con:  # una de ellas, marcada como falsa
            con.execute("INSERT OR IGNORE INTO quality(path) VALUES(?)", (cur["paths"][0],))
            cur["level"] = con.execute("SELECT level FROM quality WHERE path=?", (cur["paths"][0],)).fetchone()[0]
            con.execute("UPDATE quality SET level='malo' WHERE path=?", (cur["paths"][0],))
        w.inbox_view.compute()
    yield curate_add

    def curate_inbox_check():
        from PySide6.QtCore import Qt
        v = w.inbox_view
        role = Qt.ItemDataRole.UserRole
        opened = [i.data(0, role) for i in v._all_items() if i.isExpanded()]
        check(cur["open"] in opened and len(v.tree.selectedItems()) == 3,
              "al actualizarse la Bandeja no se pierde la selección ni lo desplegado")
        w.go("sets")
        w.sets_view.load(cur["set"])
    yield curate_inbox_check

    def curate_set_check():
        from cajon import crates as C
        from cajon.ui.views import sets as SV
        v = w.sets_view
        check(len(v.seq) == len(cur["paths"]) and not v.missing, f"el set enseña las de la Bandeja, falsa incluida ({len(v.seq)})")
        v.table.selectRow(0)
        v._move(1)
        check(sorted(C.crate_paths(db, cur["set"])) == sorted(cur["paths"]), "reordenar el set no pierde la falsa")
        real = SV.NewSetDialog.exec
        SV.NewSetDialog.exec = lambda dlg: (dlg.name.setText("Set nuevo"), 1)[1]
        try:
            cur["set2"] = v.new_set(cur["paths"][:2])
        finally:
            SV.NewSetDialog.exec = real
        check(C.crate_paths(db, cur["set2"]) == cur["paths"][:2], "«Nuevo set con esto…» lo crea ya con las canciones")
        w.go("library")
    yield curate_set_check

    def curate_library_check():
        from PySide6.QtCore import Qt
        from cajon import crates as C
        from cajon.ui.views import library as LV
        v = w.library_view
        md = v.model
        mine = {os.path.normcase(p) for p in cur["paths"]}
        rows = {os.path.normcase(t.path): r for r, t in enumerate(md.rows)}
        r = rows[os.path.normcase(cur["paths"][0])]
        txt = md.index(r, LV.CRATES).data()
        tip = md.index(r, LV.CRATES).data(Qt.ItemDataRole.ToolTipRole)
        check(txt.startswith("Fichajes, Set bandeja") and "Sets › Set bandeja" in tip,
              f"Toda la música dice a qué cajones pertenece ({txt})")
        check(all(not md.index(rows[k], LV.CURATED).data(Qt.ItemDataRole.DecorationRole).isNull() for k in mine),
              "las añadidas salen con el visto de Curada")
        rule_only = next((t for t in md.rows if md.crates_of(t)[1] and not md.curated(t)), None)
        check(rule_only is not None and md.index(md.rows.index(rule_only), LV.CURATED).data(Qt.ItemDataRole.DecorationRole)
              is None, "entrar por reglas en un cajón inteligente no cuenta como curada")
        check("curada" in v.count.text(), f"resumen de curadas ({v.count.text()})")
        # ordenar por Curada: primero las curadas, y la selección sigue en la misma canción
        other = next(t for t in md.rows if not md.curated(t))
        v.table.selectRow(md.rows.index(other))
        v.table.sortByColumn(LV.CURATED, Qt.SortOrder.AscendingOrder)
        k = sum(1 for t in md.rows if md.curated(t))
        check(all(md.curated(t) for t in md.rows[:k]), "ordenar por Curada pone delante las curadas")
        sel = [md.track_at(i.row()) for i in v.table.selectionModel().selectedRows()]
        check(sel == [other], "al ordenar, la selección sigue en la misma canción")
        w._add_to_crate(cur["crate"], "Fichajes", [other.path])
        check(md.curated(other) and "Fichajes" in md._value(other, LV.CRATES), "al añadir desde la lista se ve al momento")
        v.table.clearSelection()
        v.table.scrollToTop()
        shot("25_curadas")
        v.table.sortByColumn(LV.ARTIST, Qt.SortOrder.AscendingOrder)
        for c in (cur["crate"], cur["set"], cur["set2"]):
            C.delete_crate(db, c)
        w.sets_view.current = None
        with db.connect() as con:
            con.execute("UPDATE quality SET level=? WHERE path=?", (cur["level"], cur["paths"][0]))
    yield curate_library_check

    def cues_start():
        w.player.stop()
        w.go("cues")
        check(w.stack.currentWidget() is w.cues_view and w.cues_view.model.rowCount() > 0,
              f"Grid y cues: la lista de canciones ({w.cues_view.model.rowCount()})")
        w.cues_view.load_track(techno)
    yield cues_start

    def cues_check():
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        v = w.cues_view
        g = v.grid
        check(v.analysis is not None and g is not None and abs(g.bpm - 126) < 0.02, f"grid calculado ({g})")
        bar = 4 * techno_info["beat"]
        err = (g.offset - techno_info["first"]) % bar
        check(min(err, bar - err) < 0.01, f"el 1 cae en su sitio ({min(err, bar - err) * 1000:.1f} ms)")
        names = [c.name for c in v.cues if not c.is_hot]
        check({"Inicio", "Break", "Drop", "Outro"} <= set(names), f"memory cues automáticos ({names})")
        check(v.pads[0].cue is not None and v.pads[0].cue.name == "Inicio", "hot cue A = Inicio")
        check(v.mem.rowCount() == len(names), "la lista de memory cues")
        v.seek(60.0)
        app.processEvents()
        shot("24_grid_cues")
        v.deck.setFocus()
        QTest.keyClick(v.deck, Qt.Key.Key_3, Qt.KeyboardModifier.ShiftModifier)
        c = next((x for x in v.cues if x.slot == 2), None)
        check(c is not None and abs(c.pos - g.snap(60.0)) < 0.002, "Mayús+3 pone el hot cue C en el tiempo más cercano")
        n_mem = v.mem.rowCount()
        QTest.keyClick(v.deck, Qt.Key.Key_M)
        check(v.mem.rowCount() == n_mem + 1, "M añade un memory cue")
        off = v.grid.offset
        QTest.keyClick(v.deck, Qt.Key.Key_BracketRight)
        check(abs((v.grid.offset - off) - 0.005) < 1e-6, "] mueve el grid 5 ms")
        v.undo()
        check(abs(v.grid.offset - off) < 1e-6, "deshacer devuelve el grid")
        v._set_bpm(127.0)
        check(abs(v.grid.bpm - 127) < 1e-6 and abs(v.grid.snap(60.0, 4) - g.snap(60.0, 4)) < 0.05,
              "cambiar el BPM deja clavado el compás que miras")
        v.undo()
        v.seek(61.234)
        QTest.keyClick(v.deck, Qt.Key.Key_G)
        check(abs(v.grid.offset - (61.234 % v.grid.bar)) < 1e-4, "G pone el 1 en el cabezal")
        v.undo()
        v._persist_grid()
        from cajon import cues as CU
        from cajon import export as X
        g2, cs = CU.load(db, techno)
        check(g2 is not None and abs(g2.offset - off) < 1e-4 and len(cs) == len(v.cues), "se guarda solo")
        t = next(iter(w.catalog.audio))
        from dataclasses import replace
        tt = replace(t, path=techno)
        xml = X.rekordbox_xml([([], "Prueba", [tt])], {}, marks=CU.load_marks(db, [techno]))
        check("<TEMPO " in xml and xml.count("<POSITION_MARK") == len(cs), "sale en el XML de rekordbox")
        rows = Q.load_rows(db, with_fp=False)
        props["batch_paths"] = [x.path for x in w.catalog.audio if (rows.get(os.path.normcase(x.path)) or {}).get("bpm")][:4]
        w.prepare_cues(props["batch_paths"])
    yield cues_check

    def cues_batch_check():
        from cajon import cues as CU
        summ = CU.summary(db)
        n = sum(1 for p in props["batch_paths"] if summ.get(os.path.normcase(p), (False, 0))[0])
        check(len(props["batch_paths"]) > 0 and n >= 1, f"preparar en lote: {n} de {len(props['batch_paths'])} con grid")
    yield cues_batch_check

    def sets_start():
        from cajon import sets as S
        cid = S.new_set(db, "Prueba viernes", "calentar", 8)
        w.go("sets")
        w.sets_view.load(cid)
    yield sets_start

    def sets_first():
        v = w.sets_view
        check(v.current is not None and v.sugg, f"set creado y sugerencias para empezar ({len(v.sugg)})")
        rd = next(i for i, (k, _s) in enumerate(v.sugg) if v.pool.tracks[k].name == "01 Rival Dealer.wav") \
            if any(v.pool.tracks[k].name == "01 Rival Dealer.wav" for k, _s in v.sugg) else 0
        v._add_suggestion(rd)
        check(len(v.seq) == 1 and len(v.sugg) > 0, f"tras la primera, sugiere la siguiente ({len(v.sugg)})")
        analyzed = int((v.pool.bpm > 0).sum())
        if analyzed < 8:
            answer_next_sheet("Vale")
        v.autocomplete()
        expect = min(8, analyzed)
        check(len(v.seq) == expect, f"autocompletar llega a {expect} canciones ({len(v.seq)}; analizadas {analyzed})")
        from cajon import crates as C
        check(len(C.crate_paths(db, v.current["id"])) == len(v.seq), "el set se guarda en orden")
    yield sets_first
    yield lambda: shot("18_sets")

    def tags_start():
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tests"))
        from test_tagger import FakeClient
        folder = os.path.join(lib, "Soulseek Downloads", "complete", "dubstepfan", "Burial_-_Untrue-(HDB013)-WEB-2007-XXX")
        paths = [t.path for t in w.catalog.audio if t.dir == folder]
        w.tag_files(paths)
        v = w.tagging_view
        v.source.setCurrentIndex(v.source.findData("musicbrainz"))
        v._client = lambda: (FakeClient(), None)
        v.search()
    yield tags_start

    def tags_found():
        v = w.tagging_view
        g = v.groups[0] if v.groups else None
        check(g is not None and g.status == "encontrado", f"etiquetas: disco encontrado ({g.status if g else '-'})")
        v._group_selected()
        shot("19_etiquetas")
        v.apply_current()
    yield tags_found

    def tags_applied():
        from cajon.tags import read_tags
        folder = os.path.join(lib, "Soulseek Downloads", "complete", "dubstepfan", "Burial_-_Untrue-(HDB013)-WEB-2007-XXX")
        tg = read_tags(os.path.join(folder, "02-burial-archangel.mp3"))
        check(tg["title"] == "Archangel" and tg["album"] == "Untrue", f"etiquetas escritas ({tg['title']}, {tg['album']})")
        answer_next_sheet("Deshacer")
        w.undo_last()
    yield tags_applied

    def tags_undone():
        from cajon.tags import read_tags
        folder = os.path.join(lib, "Soulseek Downloads", "complete", "dubstepfan", "Burial_-_Untrue-(HDB013)-WEB-2007-XXX")
        tg = read_tags(os.path.join(folder, "02-burial-archangel.mp3"))
        check(tg["title"] == "" and tg["album"] == "", "deshacer etiquetas")
    yield tags_undone
    yield lambda: w.sweep("Burial")
    def after_sweep():
        sv = w.sweep_view
        check(sv.result is not None and len(sv.result.matches) >= 19, f"barrido Burial: {len(sv.result.matches)} archivos")
        shot("01_barrido")
        sv.dest.setText(dest)
        sv.simulate.setChecked(True)
        answer_next_sheet("Cerrar", "02_simulacion")
        sv.do_move()
    yield after_sweep
    def real_move():
        sv = w.sweep_view
        sv.simulate.setChecked(False)
        answer_next_sheet("Mover", "03_confirmar")
        sv.do_move()
    yield real_move
    def after_move():
        ok = os.path.isdir(os.path.join(dest, "Untrue (2007)")) and os.path.isdir(os.path.join(dest, "Burial - Rival Dealer (2013)"))
        check(ok, "álbumes movidos al destino")
        check(not os.path.exists(os.path.join(lib, "Soulseek Downloads", "complete", "randomuser", "01 - Burial - Archangel.mp3")),
              "archivo suelto movido")
        check(os.path.exists(os.path.join(lib, "Soulseek Downloads", "complete", "randomuser", "Burial Hex - Initiation.mp3")),
              "Burial Hex NO se ha tocado")
        check(db.rule_for("Burial") is not None, "regla Burial guardada")
        shot("04_tras_mover")
        answer_next_sheet("Deshacer", "05_deshacer")
        w.undo_last()
    yield after_move
    def after_undo():
        check(os.path.exists(os.path.join(lib, "Soulseek Downloads", "complete", "randomuser", "01 - Burial - Archangel.mp3")),
              "deshacer: archivo suelto vuelve")
        check(os.path.isdir(os.path.join(lib, "Musica", "Electronic", "Burial", "Untrue (2007)")), "deshacer: álbum vuelve")
        check(not os.path.exists(os.path.join(dest, "Untrue (2007)")), "deshacer: destino vacío")
        w.go("inbox")
    yield after_undo
    def inbox():
        shot("06_bandeja")
        items = w.inbox_view.items
        check(any(i.rule and i.rule["artist"] == "Björk" for i in items), "bandeja: Björk tiene regla")
        answer_next_sheet("Aplicar")
        w.apply_rules(ask=True)
    yield inbox
    def after_rules():
        check(os.path.isdir(os.path.join(work, "Organizado", "Björk")), "regla Björk aplicada")
        w.go("history")
    yield after_rules
    yield lambda: (shot("07_historial"), w.go("rules"))
    yield lambda: (shot("08_reglas"), w.go("library"))
    yield lambda: (shot("09_biblioteca"), w.sweep("MF DOOM"))
    def doom():
        res = w.sweep_view.result
        check(any(m.is_alias for m in res.matches), "alias: aparece Viktor Vaughn al barrer MF DOOM")
        shot("10_alias")
        from cajon.ui.prefs import PrefsDialog
        dlg = PrefsDialog(w, s, "soulseek")
        dlg.show()
        QTimer.singleShot(500, lambda: (dlg.grab().save(os.path.join(shots, "11_ajustes.png")), dlg.reject()))
    yield doom

    def scope_sweep():
        w.sweep_in("Burial", os.path.join(lib, "Musica"))
    yield scope_sweep

    def scope_check():
        res = w.sweep_view.result
        inside = all(m.track.path.startswith(os.path.join(lib, "Musica")) for m in res.matches)
        check(res is not None and res.matches and inside, f"barrido solo en la carpeta Musica ({len(res.matches)})")
        w.go("folder")
        w.folder_view.open_folder(os.path.join(lib, "Soulseek Downloads", "complete"))
    yield scope_check

    def folder_check():
        v = w.folder_view
        names = {g.name for g in v.groups}
        check("Burial" in names and len(v.groups) >= 5, f"carpeta: artistas detectados ({len(v.groups)})")
        shot("20_carpeta")
        v.simulate.setChecked(False)
        v.r_other.setChecked(True)
        v.dest.setText(os.path.join(work, "Ordenado2"))
        answer_next_sheet("Ordenar")
        v.organize()
    yield folder_check

    def folder_done():
        d = os.path.join(work, "Ordenado2")
        subs = sorted(os.listdir(d)) if os.path.isdir(d) else []
        check("Burial" in subs and len(subs) >= 5, f"carpeta ordenada por artista ({subs[:8]})")
    yield folder_done

    def graphite():
        theme.apply_theme(app, "graphite", True)
        w.sidebar.restyle()
        w.sweep("Burial")
    yield graphite
    yield lambda: shot("12_graphite")


it = steps()


def tick():
    if not idle() or any(c.isVisible() for c in w.findChildren(__import__("cajon.ui.widgets", fromlist=["Sheet"]).Sheet)):
        QTimer.singleShot(250, tick)
        return
    try:
        fn = next(it)
    except StopIteration:
        print("\n".join(log))
        with open(os.path.join(work, "resultado.txt"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(log))
        app.quit()
        return
    fn()
    QTimer.singleShot(900, tick)


QTimer.singleShot(2500, tick)
def _timeout():
    from cajon.ui.widgets import Sheet
    print("TIMEOUT", log)
    print("estado:", "catalog", w.catalog is not None, "heavy", w.heavy, "tareas", list(w.runner._tasks),
          "hojas", [s.result for s in w.findChildren(Sheet) if s.isVisible()], "lcd", w.lcd.title, w.lcd.text)
    from PySide6.QtWidgets import QLabel
    for s in w.findChildren(Sheet):
        print("hoja:", [lb.text()[:300] for lb in s.findChildren(QLabel)])
    app.quit()


QTimer.singleShot(240_000, _timeout)
app.exec()
