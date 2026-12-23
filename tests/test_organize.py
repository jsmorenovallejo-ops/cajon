import os

from cajon import organize as O
from cajon.db import DB
from cajon.demo import _mp3
from cajon.index import scan
from cajon.matcher import Catalog
from cajon.mover import execute, undo_batch


def _lib(tmp_path):
    d = tmp_path / "Descargas"
    d.mkdir()
    _mp3(str(d / "01 - Burial - Archangel.mp3"))
    _mp3(str(d / "Four Tet - Moth.mp3"), artist="Four Tet feat. Burial")
    _mp3(str(d / "track07.mp3"))  # sin nada: se queda
    _mp3(str(d / "Burrial - Etched Headplate.mp3"))  # errata: va con Burial
    _mp3(str(d / "Burial Hex - Initiation.mp3"))     # otro artista: aparte
    alb = d / "Burial - Untrue (2007)"
    alb.mkdir()
    for i in (1, 2, 3):
        _mp3(str(alb / f"0{i}.mp3"), artist="Burial", album="Untrue")
    (alb / "cover.jpg").write_bytes(b"x")
    comp = d / "Fabric 40 [FLAC]"
    comp.mkdir()
    for i, a in enumerate(("Ricardo Villalobos", "Baby Ford", "Sweet n Candy", "Ricardo Villalobos"), 1):
        _mp3(str(comp / f"0{i}.mp3"), artist=a, album="Fabric 40")
    db = DB(str(tmp_path / "t.db"))
    scan(db, [str(d)])
    return d, db, Catalog(db.load_tracks(), [str(d)])


def test_agrupa_por_artista(tmp_path):
    d, db, cat = _lib(tmp_path)
    groups, unassigned = O.group_by_artist(cat, str(d))
    by = {g.name: len(g.tracks) for g in groups}
    assert by["Burial"] == 5                      # 3 del álbum + el suelto + «Burrial»
    assert by["Burial Hex"] == 1
    assert by["Four Tet"] == 1                    # el feat. no cuenta como Burial
    assert by[O.VARIOUS] == 4                     # el recopilatorio no se separa
    assert [t.name for t in unassigned] == ["track07.mp3"]


def test_ordena_dentro_de_la_misma_carpeta_y_se_deshace(tmp_path):
    d, db, cat = _lib(tmp_path)
    groups, _ = O.group_by_artist(cat, str(d))
    plan = O.make_plan(cat, str(d), str(d), groups, stable_seconds=0)
    res = execute(db, plan, "Ordenar carpeta", "rename", cat)
    assert not res.errors, res.errors
    assert (d / "Burial" / "Burial - Untrue (2007)" / "cover.jpg").exists()   # el álbum entero
    assert (d / "Burial" / "01 - Burial - Archangel.mp3").exists()
    assert (d / "Four Tet" / "Four Tet - Moth.mp3").exists()
    assert (d / O.VARIOUS / "Fabric 40 [FLAC]" / "02.mp3").exists()
    assert (d / "track07.mp3").exists()                                     # lo dudoso no se toca
    undo_batch(db, res.batch_id)
    assert (d / "Burial - Untrue (2007)" / "01.mp3").exists() and not (d / "Burial").exists()


def test_a_otra_carpeta_y_artistas_desmarcados(tmp_path):
    d, db, cat = _lib(tmp_path)
    groups, _ = O.group_by_artist(cat, str(d))
    for g in groups:
        g.enabled = g.name == "Burial"
    dest = tmp_path / "Ordenado"
    plan = O.make_plan(cat, str(d), str(dest), groups, stable_seconds=0)
    execute(db, plan, "Ordenar carpeta", "rename", cat)
    assert sorted(os.listdir(dest)) == ["Burial"]
    assert (d / "Four Tet - Moth.mp3").exists()
