"""Propiedades de la canción: guardar etiquetas y carátula en cada formato, y deshacerlo."""
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from cajon import musicinfo as MI  # noqa: E402
from cajon import songinfo as SI  # noqa: E402
from cajon.db import DB  # noqa: E402
from cajon.demo import _flac, _mp3  # noqa: E402
from cajon.index import scan  # noqa: E402
from cajon.mover import undo_batch  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def _encode(path, fmt, codec, rate=44100):
    import av
    out = av.open(path, "w", format=fmt)
    s = out.add_stream(codec, rate=rate)
    s.layout = "stereo"
    x = np.sin(np.arange(rate) / rate * 2 * np.pi * 440) * 0.2
    f = s.format
    if f.name.startswith("s16"):
        x = (x * 32767).astype("int16")
    else:
        x = x.astype("float32")
    arr = np.vstack([x, x]).T.reshape(1, -1) if f.is_packed else np.vstack([x, x])
    fr = av.AudioFrame.from_ndarray(np.ascontiguousarray(arr), format=f.name, layout="stereo")
    fr.sample_rate = rate
    for pkt in s.encode(fr):
        out.mux(pkt)
    for pkt in s.encode(None):
        out.mux(pkt)
    out.close()


def _png(w=800, h=800, color="#3366CC") -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def _make(tmp_path, ext):
    p = str(tmp_path / f"cancion{ext}")
    if ext == ".mp3":
        _mp3(p, artist="viejo", title="viejo")
    elif ext == ".flac":
        _flac(p, seconds=10)
    elif ext == ".m4a":
        _encode(p, "ipod", "aac")
    elif ext == ".opus":
        _encode(p, "ogg", "libopus", 48000)
    elif ext == ".wav":
        _encode(p, "wav", "pcm_s16le")
    elif ext == ".aiff":
        _encode(p, "aiff", "pcm_s16be")
    db = DB(str(tmp_path / "t.db"))
    scan(db, [str(tmp_path)])
    return db, p


VALUES = {"title": "Near Dark", "artist": "Burial", "albumartist": "Burial", "album": "Untrue", "composer": "W. Bevan",
          "genre": "Dubstep", "year": "2007", "track": "3/13", "disc": "1/2", "bpm": "138", "key": "8A",
          "label": "Hyperdub", "catalog": "HDBCD002", "comment": "joya"}


@pytest.mark.parametrize("ext", [".mp3", ".flac", ".m4a", ".opus", ".wav", ".aiff"])
def test_guarda_todo_con_caratula_y_se_deshace(tmp_path, ext):
    db, p = _make(tmp_path, ext)
    before = SI.read(p)
    assert before["_editable"], before["_error"]
    cover = SI.prepare_cover(_png())
    res = SI.save(db, [p], VALUES, cover)
    assert res.written == 1 and not res.errors, res.errors
    after = SI.read(p)
    for k, v in VALUES.items():
        assert after[k] == v, (ext, k, after[k])
    assert after["_cover"] is not None and after["_cover"][1][:3] == b"\xff\xd8\xff"  # JPEG
    assert {t.title for t in db.load_tracks()} == {"Near Dark"}  # el índice se entera
    undo_batch(db, res.batch_id)
    back = SI.read(p)
    for k in VALUES:
        assert back[k] == before[k], (ext, k, back[k], before[k])
    assert back["_cover"] is None


def test_cambiar_y_quitar_caratula_se_deshace(tmp_path):
    db, p = _make(tmp_path, ".mp3")
    first = SI.prepare_cover(_png(color="#FF0000"))
    SI.save(db, [p], {}, first)
    r = SI.save(db, [p], {}, SI.prepare_cover(_png(color="#00FF00")))
    assert SI.read(p)["_cover"][1] != first[1]
    undo_batch(db, r.batch_id)
    assert SI.read(p)["_cover"][1] == first[1]  # vuelve la carátula de antes, no se pierde
    r = SI.save(db, [p], {}, "remove")
    assert SI.read(p)["_cover"] is None
    undo_batch(db, r.batch_id)
    assert SI.read(p)["_cover"][1] == first[1]


def test_varias_a_la_vez_solo_cambia_lo_tocado(tmp_path):
    a, b = str(tmp_path / "a.mp3"), str(tmp_path / "b.mp3")
    _mp3(a, artist="Uno", title="Primera")
    _mp3(b, artist="Dos", title="Segunda")
    db = DB(str(tmp_path / "t.db"))
    scan(db, [str(tmp_path)])
    res = SI.save(db, [a, b], {"album": "Recopilatorio", "genre": "Garage"})
    assert res.written == 2
    ra, rb = SI.read(a), SI.read(b)
    assert (ra["title"], ra["artist"], ra["album"]) == ("Primera", "Uno", "Recopilatorio")
    assert (rb["title"], rb["artist"], rb["album"]) == ("Segunda", "Dos", "Recopilatorio")


def test_vaciar_un_campo_lo_borra(tmp_path):
    db, p = _make(tmp_path, ".flac")
    SI.save(db, [p], {"comment": "algo", "genre": "House"})
    SI.save(db, [p], {"comment": ""})
    r = SI.read(p)
    assert r["comment"] == "" and r["genre"] == "House"


def test_bpm_y_tono_a_mano_actualizan_cajon_y_se_deshacen(tmp_path):
    db, p = _make(tmp_path, ".mp3")
    with db.connect() as con:
        con.execute("INSERT INTO quality(path, size, mtime, bpm, camelot, keyname) VALUES(?,?,?,?,?,?)",
                    (p, os.path.getsize(p), os.path.getmtime(p), 69.0, "5A", "Cm"))
    res = SI.save(db, [p], {"bpm": "138", "key": "F#m"})
    with db.connect() as con:
        row = con.execute("SELECT bpm, camelot, keyname FROM quality WHERE path=?", (p,)).fetchone()
    assert (row[0], row[1], row[2]) == (138.0, "11A", "F#m")
    undo_batch(db, res.batch_id)
    with db.connect() as con:
        row = con.execute("SELECT bpm, camelot, keyname FROM quality WHERE path=?", (p,)).fetchone()
    assert (row[0], row[1], row[2]) == (69.0, "5A", "Cm")


def test_caratula_grande_se_reduce():
    mime, data = SI.prepare_cover(_png(2400, 1600))
    from PySide6.QtGui import QImage
    img = QImage.fromData(data)
    assert mime == "image/jpeg" and max(img.width(), img.height()) == SI.MAX_COVER


@pytest.mark.parametrize("txt,cam", [("8A", "8A"), ("Am", "8A"), ("a minor", "8A"), ("La menor", "8A"),
                                     ("F#m", "11A"), ("Gbm", "11A"), ("C", "8B"), ("Bb", "6B"), ("b", "1B"),
                                     ("Ebm", "2A"), ("12b", "12B")])
def test_entiende_el_tono_escrito_a_mano(txt, cam):
    k = MI.parse_key(txt)
    assert k is not None and MI.camelot(*k) == cam


def test_tono_raro_no_se_inventa():
    assert MI.parse_key("H#x") is None and MI.parse_key("") is None


def test_varias_cambiar_solo_el_total_de_pistas(tmp_path):
    db = DB(str(tmp_path / "t.db"))
    paths = []
    for i in (1, 2):
        p = str(tmp_path / f"{i}.flac")
        _flac(p, seconds=10)
        paths.append(p)
    SI.save(db, [paths[0]], {"track": "1"})
    SI.save(db, [paths[1]], {"track": "2"})
    SI.save(db, paths, {"track_total": "9"})
    assert [SI.read(p)["track"] for p in paths] == ["1/9", "2/9"]
