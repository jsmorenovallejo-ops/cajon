import os

from cajon import tagger as TG
from cajon.db import DB
from cajon.demo import _flac, _mp3
from cajon.index import scan
from cajon.matcher import Catalog
from cajon.mover import undo_batch
from cajon.tags import read_tags


class FakeClient:
    """Imita a Discogs sin internet."""

    def __init__(self):
        self.calls = []

    def search(self, artist, album="", track="", limit=6):
        self.calls.append((artist, album, track))
        return [
            TG.Candidate("discogs", "1", "Untrue (Remastered Bonus Edition)", "Burial", "2017", "Otro", "X1"),
            TG.Candidate("discogs", "2", "Untrue", "Burial", "2007", "Hyperdub", "HDBCD002", "UK", "CD", "Dubstep"),
        ]

    def details(self, c):
        if c.id == "2":
            c.tracks = [TG.RemoteTrack(str(i), t, "Burial", 240) for i, t in
                        enumerate(["Untitled", "Archangel", "Near Dark", "Ghost Hardware"], 1)]
            c.genre = "Dubstep"
        else:
            c.tracks = [TG.RemoteTrack(str(i), f"Bonus {i}", "Burial", 100) for i in range(1, 12)]
        c.detailed = True
        return c


def _lib(tmp_path):
    d = tmp_path / "lib" / "Burial_-_Untrue-(HDB013)-WEB-2007-XXX"
    d.mkdir(parents=True)
    _mp3(str(d / "01-burial-untitled.mp3"))
    _mp3(str(d / "02-burial-archangel.mp3"), artist="burial", title="archangel")
    _flac(str(d / "03-burial-near_dark.flac"), seconds=240)
    _mp3(str(d / "04-burial-ghost_hardware.mp3"))
    db = DB(str(tmp_path / "t.db"))
    scan(db, [str(tmp_path / "lib")])
    cat = Catalog(db.load_tracks(), [str(tmp_path / "lib")])
    return db, cat


def test_agrupa_por_disco_y_saca_la_busqueda_de_la_carpeta(tmp_path):
    db, cat = _lib(tmp_path)
    groups = TG.make_groups(cat.audio)
    assert len(groups) == 1
    g = groups[0]
    assert g.artist.lower() == "burial" and g.album == "Untrue" and not g.single


def test_elige_el_disco_correcto_y_empareja(tmp_path):
    db, cat = _lib(tmp_path)
    g = TG.lookup(TG.make_groups(cat.audio)[0], FakeClient())
    assert g.candidate.id == "2" and g.status == "encontrado", (g.confidence, g.status)
    titles = {t.name: g.candidate.tracks[g.mapping[t.id]].title for t in g.tracks}
    assert titles["03-burial-near_dark.flac"] == "Near Dark"
    ch = dict((k, v) for k, _o, v in TG.changes(g, next(t for t in g.tracks if t.name.startswith("02"))))
    assert ch["title"] == "Archangel" and ch["label"] == "Hyperdub" and ch["catalog"] == "HDBCD002"


def test_escribe_y_se_deshace(tmp_path):
    db, cat = _lib(tmp_path)
    g = TG.lookup(TG.make_groups(cat.audio)[0], FakeClient())
    res = TG.apply(db, [g], web=None, with_cover=False)
    assert res.written == 4 and not res.errors
    flac = next(t for t in g.tracks if t.ext == ".flac")
    tg = read_tags(flac.path)
    assert tg["title"] == "Near Dark" and tg["artist"] == "Burial" and tg["album"] == "Untrue"
    from mutagen.flac import FLAC
    assert FLAC(flac.path)["catalognumber"] == ["HDBCD002"]
    mp3 = next(t for t in g.tracks if t.name.startswith("02"))
    from mutagen.id3 import ID3
    id3 = ID3(mp3.path)
    assert str(id3["TPUB"]) == "Hyperdub" and str(id3["TXXX:CATALOGNUMBER"]) == "HDBCD002"
    assert {t.title for t in db.load_tracks()} >= {"Near Dark", "Archangel"}  # el índice se actualiza
    undo_batch(db, res.batch_id)
    assert read_tags(mp3.path)["title"] == "archangel"  # vuelve el título que tenía
    assert "TPUB" not in ID3(mp3.path)
    assert read_tags(flac.path)["title"] == ""


def test_archivos_sueltos_se_buscan_uno_a_uno(tmp_path):
    d = tmp_path / "lib" / "Descargas"
    d.mkdir(parents=True)
    _mp3(str(d / "Burial - Archangel.mp3"))
    _mp3(str(d / "Four Tet - Angel Echoes.mp3"))
    _mp3(str(d / "Coldplay - Yellow.mp3"))
    db = DB(str(tmp_path / "t.db"))
    scan(db, [str(tmp_path / "lib")])
    groups = TG.make_groups(Catalog(db.load_tracks(), [str(tmp_path / "lib")]).audio)
    assert len(groups) == 3 and all(g.single for g in groups)
    assert {(g.artist, g.album) for g in groups} >= {("Burial", "Archangel")}


def test_nombres_de_discogs():
    assert TG._clean_artist("Burial (2)") == "Burial"
    assert TG._join_discogs([{"name": "Burial", "join": "&"}, {"name": "Four Tet (3)"}]) == "Burial & Four Tet"
    assert TG._dur("4:33") == 273
