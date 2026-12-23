import os

import numpy as np
import pytest

from cajon import musicinfo as MI
from cajon import quality as Q
from cajon.db import DB
from cajon.decode import available, encode
from cajon.demo import music
from cajon.index import scan
from cajon.matcher import Catalog
from cajon.similar import SimilarityIndex

pytestmark = pytest.mark.skipif(not available(), reason="PyAV no instalado")
SR = 44100


def _pad(seconds, sr, kind, seed):
    """Otro «estilo»: pad suave sin batería (timbre muy distinto)."""
    t = np.arange(int(seconds * sr)) / sr
    rnd = np.random.default_rng(seed)
    x = sum(np.sin(2 * np.pi * f * t + rnd.uniform(0, 6)) for f in (110, 165, 220, 330)) * 0.15
    x = x * (0.6 + 0.4 * np.sin(2 * np.pi * t / 7)) + 0.002 * rnd.standard_normal(t.size)
    return x.astype(np.float32)


def test_misma_cancion_y_mismo_estilo_salen_primero(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    a = music(40, SR, 110, seed=1)
    encode(str(lib / "a.flac"), a, SR, "flac")
    encode(str(lib / "a_copia.mp3"), a, SR, "libmp3lame", 192)             # la misma, en MP3
    encode(str(lib / "b_mismo_estilo.flac"), music(40, SR, 98, seed=7), SR, "flac")
    encode(str(lib / "c_ambient.flac"), _pad(40, SR, "pad", 3), SR, "flac")
    encode(str(lib / "d_ambient.flac"), _pad(40, SR, "pad", 9), SR, "flac")
    db = DB(str(tmp_path / "t.db"))
    scan(db, [str(lib)])
    cat = Catalog(db.load_tracks(), [str(lib)])
    Q.run_batch(db, cat.audio)
    rows = Q.load_rows(db, with_fp=False)
    idx = SimilarityIndex(cat.audio, rows)
    assert len(idx) == 5
    res = idx.similar(str(lib / "a.flac"), same_artist=True)
    names = [m.track.name for m in res]
    assert names[0] == "a_copia.mp3", names
    assert "b_mismo_estilo.flac" in names
    if "c_ambient.flac" in names:  # el ambient o no sale (no se parece) o sale detrás
        assert names.index("b_mismo_estilo.flac") < names.index("c_ambient.flac")
    assert res[0].score > 80 and "timbre" in " ".join(res[0].reasons)
    amb = [m.track.name for m in idx.similar(str(lib / "c_ambient.flac"), same_artist=True)]
    assert amb[0] == "d_ambient.flac", amb


def test_vector_estable():
    f = MI.features(music(20, SR, 110, seed=1), SR)
    assert f.shape == (MI.FEATURE_DIM,) and np.isfinite(f).all()
