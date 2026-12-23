import os

import pytest

from cajon import usb as U
from cajon.db import DB
from cajon.decode import available, encode, probe
from cajon.demo import music
from cajon.index import scan
from cajon.matcher import Catalog

pytestmark = pytest.mark.skipif(not available(), reason="PyAV no instalado")


@pytest.fixture
def env(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    x = music(20, 96000, 110, seed=1)
    encode(str(lib / "hires.flac"), x, 96000, "flac")             # FLAC 96 kHz
    encode(str(lib / "tema.mp3"), music(20, 44100, 130, seed=2), 44100, "libmp3lame", 320)
    from mutagen.flac import FLAC
    f = FLAC(str(lib / "hires.flac"))
    f["artist"], f["title"] = "Burial", "Archangel"
    f.save()
    db = DB(str(tmp_path / "t.db"))
    scan(db, [str(lib)])
    cat = Catalog(db.load_tracks(), [str(lib)])
    rows = {os.path.normcase(t.path): {"bpm": 132.0, "camelot": "8A", "keyname": "Am", "duration": 20,
                                       "sr": 96000 if t.ext == ".flac" else 44100} for t in cat.audio}
    usb = tmp_path / "USB"
    usb.mkdir()
    return lib, cat, rows, usb


def test_cdj_antiguo_convierte_flac_a_aiff(env):
    lib, cat, rows, usb = env
    crates = [(["Por BPM"], "130–134 BPM", list(cat.audio))]
    plan = U.plan_sync(crates, rows, str(usb), U.Options(profile="cdj2000"))
    kinds = sorted(a.kind for a in plan.actions)
    assert kinds == ["convert", "copy"]
    conv = next(a for a in plan.actions if a.kind == "convert")
    assert conv.dst.endswith(".aiff") and conv.out_sr == 48000
    res = U.run_sync(plan, rows)
    assert not res.errors, res.errors
    folder = usb / "Cajón" / "Por BPM" / "130–134 BPM"
    names = sorted(os.listdir(folder))
    assert "132 8A - Burial - Archangel.aiff" in names
    assert any(n.endswith(".m3u8") for n in names)
    p = probe(str(folder / "132 8A - Burial - Archangel.aiff"))
    assert p["sr"] == 48000 and abs(p["duration"] - 20) < 1
    from mutagen.aiff import AIFF
    tags = AIFF(str(folder / "132 8A - Burial - Archangel.aiff")).tags
    assert str(tags["TBPM"]) == "132" and str(tags["TKEY"]) == "Am"
    assert (usb / "Cajón" / "rekordbox.xml").exists()
    assert (lib / "hires.flac").exists()  # el original no se toca


def test_cdj_moderno_copia_flac_y_sincroniza(env):
    lib, cat, rows, usb = env
    crates = [([], "Set", list(cat.audio))]
    plan = U.plan_sync(crates, rows, str(usb), U.Options(profile="cdj3000"))
    assert sorted(a.kind for a in plan.actions) == ["copy", "copy"]
    U.run_sync(plan, rows)
    # segunda vez: no hay nada que hacer
    plan2 = U.plan_sync(crates, rows, str(usb), U.Options(profile="cdj3000"))
    assert all(a.kind == "skip" for a in plan2.actions)
    # quito una canción del cajón: se quita del USB, pero un archivo mío no se toca
    mine = usb / "Cajón" / "Set" / "mio.mp3"
    mine.write_bytes(b"x")
    crates3 = [([], "Set", [t for t in cat.audio if t.ext == ".mp3"])]
    plan3 = U.plan_sync(crates3, rows, str(usb), U.Options(profile="cdj3000"))
    assert [a.kind for a in plan3.actions if a.kind != "skip"] == ["delete"]
    U.run_sync(plan3, rows)
    left = sorted(os.listdir(usb / "Cajón" / "Set"))
    assert "mio.mp3" in left and not any(n.endswith(".flac") for n in left)
