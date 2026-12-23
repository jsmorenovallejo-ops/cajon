import os

from cajon.db import DB
from cajon.demo import _file, _mp3
from cajon.index import scan, walk


def test_salta_sistema_y_audios_diminutos(tmp_path):
    lib = tmp_path / "lib"
    (lib / "AppData" / "x").mkdir(parents=True)
    (lib / "node_modules").mkdir()
    (lib / "Discos" / "Album").mkdir(parents=True)
    (lib / "Fotos").mkdir()
    _mp3(str(lib / "AppData" / "x" / "ding.mp3"), n_frames=400)
    _mp3(str(lib / "node_modules" / "beep.mp3"), n_frames=400)
    _mp3(str(lib / "Discos" / "Album" / "01.mp3"), n_frames=400)   # ~167 KB
    _mp3(str(lib / "Discos" / "Album" / "click.mp3"), n_frames=10)  # ~4 KB
    _file(str(lib / "Discos" / "Album" / "cover.jpg"))
    _file(str(lib / "Fotos" / "playa.jpg"))
    names = {os.path.basename(e[0]) for e in walk(str(lib), set(), None, min_bytes=100 * 1024)}
    assert names == {"01.mp3", "cover.jpg"}


def test_samples_cortos_fuera(tmp_path):
    from cajon.demo import _wav
    lib = tmp_path / "lib"
    (lib / "FL Studio" / "Packs" / "Drums").mkdir(parents=True)
    _wav(str(lib / "FL Studio" / "Packs" / "Drums" / "kick.wav"), seconds=1.5)
    _wav(str(lib / "tema.wav"), seconds=70)
    db = DB(str(tmp_path / "t.db"))
    st = scan(db, [str(lib)], min_seconds=60)
    assert [t.name for t in db.load_tracks()] == ["tema.wav"]
    assert st.get("short") == 1
    st2 = scan(db, [str(lib)], min_seconds=60)  # el sample no se vuelve a leer
    assert st2.get("short", 0) == 0 and st2["new"] == 0
    scan(db, [str(lib)], min_seconds=0)  # sin filtro vuelve a aparecer
    assert sorted(t.name for t in db.load_tracks()) == ["kick.wav", "tema.wav"]
    scan(db, [str(lib)], min_seconds=60)  # y al activarlo se quita lo ya indexado
    assert [t.name for t in db.load_tracks()] == ["tema.wav"]


def test_min_bytes_en_scan(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    _mp3(str(lib / "a.mp3"), n_frames=400)
    _mp3(str(lib / "b.mp3"), n_frames=10)
    db = DB(str(tmp_path / "t.db"))
    scan(db, [str(lib)], min_bytes=100 * 1024)
    assert [t.name for t in db.load_tracks()] == ["a.mp3"]
