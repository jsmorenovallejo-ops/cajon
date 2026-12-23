import os
import struct
import xml.etree.ElementTree as ET

from cajon import crates as C
from cajon import export as X
from cajon.db import DB
from cajon.demo import _mp3
from cajon.index import scan
from cajon.matcher import Catalog
from cajon.mover import execute, undo_batch


def _lib(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    specs = [("a.mp3", "House", 124.0, "8A", 6), ("b.mp3", "House", 125.0, "9A", 8),
             ("c.mp3", "Techno", 132.0, "8A", 9), ("d.mp3", "Dubstep", 140.0, "1B", 9),
             ("e.mp3", "Dubstep", 140.0, "12A", 3)]
    for name, genre, *_ in specs:
        _mp3(str(lib / name), n_frames=60, artist="DJ " + name[0].upper(), title="Tema " + name[0], genre=genre)
    db = DB(str(tmp_path / "t.db"))
    scan(db, [str(lib)])
    cat = Catalog(db.load_tracks(), [str(lib)])
    rows = {}
    for (name, _g, bpm, cam, en) in specs:
        p = os.path.normcase(str(lib / name))
        rows[p] = {"bpm": bpm, "camelot": cam, "keyname": "Am", "energy": en, "duration": 200, "level": "bueno"}
    rows[os.path.normcase(str(lib / "e.mp3"))]["level"] = "malo"
    return lib, db, cat, rows


def names(ts):
    return [t.name for t in ts]


def test_reglas(tmp_path):
    lib, db, cat, rows = _lib(tmp_path)
    assert names(C.evaluate(cat, rows, C.Rules(bpm_min=122, bpm_max=125))) == ["a.mp3", "b.mp3"]
    assert names(C.evaluate(cat, rows, C.Rules(compatible_with="8A"))) == ["a.mp3", "b.mp3", "c.mp3"]
    assert names(C.evaluate(cat, rows, C.Rules(genres=["dubstep"]))) == ["d.mp3"]  # e es falso
    assert names(C.evaluate(cat, rows, C.Rules(genres=["dubstep"], exclude_fakes=False))) == ["d.mp3", "e.mp3"]
    assert names(C.evaluate(cat, rows, C.Rules(energy_min=8, sort="energy"))) == ["c.mp3", "d.mp3", "b.mp3"]


def test_automaticos(tmp_path):
    lib, db, cat, rows = _lib(tmp_path)
    found = C.auto_crates(cat, rows, C.AutoOptions(min_tracks=1))
    got = {(f, n) for f, n, _ in found}
    assert ("Por BPM", "122–125 BPM") in got
    assert ("Por tono", "8A · Am") in got
    assert ("Por género", "House") in got
    n = C.create_auto(db, cat, rows, C.AutoOptions(min_tracks=1))
    assert n == len(found) and len(C.list_crates(db)) == n
    C.create_auto(db, cat, rows, C.AutoOptions(min_tracks=1))  # reemplaza, no duplica
    assert len(C.list_crates(db)) == n


def test_manual(tmp_path):
    lib, db, cat, rows = _lib(tmp_path)
    cid = C.save_crate(db, "Warm up", "Mis sets", smart=False)
    C.add_to_crate(db, cid, [str(lib / "b.mp3"), str(lib / "a.mp3"), str(lib / "b.mp3")])
    crate = next(c for c in C.list_crates(db) if c["id"] == cid)
    assert names(C.crate_tracks(db, cat, rows, crate)) == ["b.mp3", "a.mp3"]


def test_exportaciones(tmp_path):
    lib, db, cat, rows = _lib(tmp_path)
    house = C.evaluate(cat, rows, C.Rules(genres=["house"]))
    crates = [(["Por género"], "House", house)]
    x = ET.fromstring(X.rekordbox_xml(crates, rows))
    tr = x.find("COLLECTION").findall("TRACK")
    assert len(tr) == 2 and tr[0].get("AverageBpm") == "124.00" and tr[0].get("Location").startswith("file://localhost/")
    pl = x.find(".//NODE[@Type='1']")
    assert pl.get("Name") == "House" and len(pl.findall("TRACK")) == 2
    n = ET.fromstring(X.traktor_nml(crates, rows))
    assert len(n.find("COLLECTION").findall("ENTRY")) == 2
    assert n.find(".//NODE[@TYPE='PLAYLIST']").get("NAME") == "House"
    b = X.serato_crate_bytes([t.path for t in house])
    assert b[:4] == b"vrsn" and b.count(b"otrk") == 2
    ln = struct.unpack(">I", b[4:8])[0]
    assert b[8:8 + ln].decode("utf-16-be") == "1.0/Serato ScratchLive Crate"


def test_volcar_a_carpetas_y_deshacer(tmp_path):
    lib, db, cat, rows = _lib(tmp_path)
    crates = [(["Por BPM"], "122–125 BPM", C.evaluate(cat, rows, C.Rules(bpm_min=122, bpm_max=125)))]
    usb = tmp_path / "USB"
    plan, playlists = X.folder_plan(crates, rows, str(usb), prefix=True)
    res = execute(db, plan, "Volcado", "rename")
    folder = usb / "Por BPM" / "122–125 BPM"
    assert sorted(os.listdir(folder)) == ["124 8A - DJ A - Tema a.mp3", "125 9A - DJ B - Tema b.mp3"]
    assert (lib / "a.mp3").exists()  # copiar, no mover
    undo_batch(db, res.batch_id)
    assert not folder.exists()


def test_a_que_cajones_pertenece_cada_cancion(tmp_path):
    from cajon import sets as S
    lib, db, cat, rows = _lib(tmp_path)
    p = {n: next(t.path for t in cat.audio if t.name == n) for n in ("a.mp3", "b.mp3", "c.mp3", "e.mp3")}
    C.add_to_crate(db, C.save_crate(db, "Favoritas", smart=False), [p["a.mp3"], p["b.mp3"]])
    C.add_to_crate(db, S.new_set(db, "Viernes"), [p["a.mp3"]])
    C.save_crate(db, "Rápidas", "Por BPM", True, C.Rules(bpm_min=130, exclude_fakes=False))
    manual = C.manual_members(db)
    assert manual == {os.path.normcase(p["a.mp3"]): ["Favoritas", "Sets › Viernes"],
                      os.path.normcase(p["b.mp3"]): ["Favoritas"]}  # las reglas no cuentan como añadida
    smart = C.smart_members(db, cat, rows)
    assert smart[os.path.normcase(p["c.mp3"])] == ["Por BPM › Rápidas"]
    assert os.path.normcase(p["a.mp3"]) not in smart
    with db.connect() as con:  # si Cajón mueve el archivo (p. ej. una regla de la Bandeja), sigue curada
        db.relocate_file(con, p["b.mp3"], p["b.mp3"] + ".movido.mp3")
    assert C.manual_members(db)[os.path.normcase(p["b.mp3"] + ".movido.mp3")] == ["Favoritas"]
