import os

import pytest

from cajon import quality as Q
from cajon.db import DB
from cajon.decode import available, decode, encode
from cajon.demo import music
from cajon.index import scan
from cajon.matcher import Catalog
from cajon.mover import Unit, execute, plan_units, undo_batch

pytestmark = pytest.mark.skipif(not available(), reason="PyAV no instalado")
SR = 44100


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    root = tmp_path_factory.mktemp("q")
    inbox = root / "complete"
    (inbox / "fakeuser" / "Album").mkdir(parents=True)
    (inbox / "gooduser" / "Album").mkdir(parents=True)
    (root / "Musica").mkdir()
    a = music(45, SR, 110, seed=3)
    b = music(45, SR, 146, seed=9)
    encode(str(root / "Musica" / "Artista - Tema.flac"), a, SR, "flac")
    encode(str(root / "Musica" / "tmp128.mp3"), a, SR, "libmp3lame", 128)
    x128, _ = decode(str(root / "Musica" / "tmp128.mp3"))
    os.remove(root / "Musica" / "tmp128.mp3")
    encode(str(inbox / "fakeuser" / "Album" / "01 tema.flac"), x128, SR, "flac")  # FLAC falso
    encode(str(inbox / "fakeuser" / "Album" / "02 tema 320.mp3"), x128, SR, "libmp3lame", 320)  # 320 falso
    encode(str(inbox / "gooduser" / "Album" / "tema.mp3"), a, SR, "libmp3lame", 320)
    encode(str(inbox / "gooduser" / "Album" / "otra.flac"), b, SR, "flac")
    db = DB(str(root / "t.db"))
    roots = [str(root / "Musica"), str(inbox)]
    for r in roots:
        scan(db, [r], inbox_dir=str(inbox))
    cat = Catalog(db.load_tracks(), roots)
    stats = Q.run_batch(db, cat.audio)
    return dict(root=root, db=db, cat=cat, rows=Q.load_rows(db), stats=stats)


def _row(lib, name):
    return next(r for p, r in lib["rows"].items() if p.endswith(name.lower()))


def test_detecta_falsos(lib):
    assert lib["stats"]["errors"] == 0
    assert _row(lib, "01 tema.flac")["level"] == "malo"
    assert _row(lib, "02 tema 320.mp3")["level"] == "malo"
    assert _row(lib, "artista - tema.flac")["level"] == "bueno"
    assert _row(lib, "otra.flac")["level"] == "bueno"


def test_duplicados_y_mejor_version(lib):
    groups = Q.find_duplicates(lib["cat"], lib["rows"], use_tags=False)
    assert len(groups) == 1
    g = groups[0]
    names = {i.track.name for i in g.items}
    assert names == {"Artista - Tema.flac", "01 tema.flac", "02 tema 320.mp3", "tema.mp3"}
    best = next(i for i in g.items if i.best)
    assert best.track.name == "Artista - Tema.flac"
    ranks = {i.track.name: i.rank[0] for i in g.items}
    assert ranks["tema.mp3"] > ranks["01 tema.flac"]  # un 320 real gana a un FLAC falso


def test_usuarios_soulseek(lib):
    users = {u: (f, s, n) for u, f, s, n in Q.soulseek_users(lib["cat"], lib["rows"])}
    assert users["fakeuser"][0] == 2
    assert users["gooduser"][0] == 0


def test_cuarentena_se_deshace(lib, tmp_path):
    t = next(t for t in lib["cat"].audio if t.name == "01 tema.flac")
    u = Unit(1, "file", t.path, [], 1, 0, ("", ""), "", [])
    q = tmp_path / "cuarentena"
    plan = plan_units(lib["cat"], [u], str(q), stable_seconds=0)
    res = execute(lib["db"], plan, "Cuarentena", "rename")
    assert (q / "01 tema.flac").exists() and not os.path.exists(t.path)
    rows = Q.load_rows(lib["db"])
    assert any(p.endswith("01 tema.flac") and "cuarentena" in p for p in rows)  # el análisis viaja con el archivo
    undo_batch(lib["db"], res.batch_id)
    assert os.path.exists(t.path)
