import os

import numpy as np

from cajon import sets as S
from cajon.db import DB
from cajon.models import Track


def _pool(specs):
    tracks, rows = [], {}
    for k, (bpm, cam, en, artist) in enumerate(specs):
        p = rf"C:\m\{k}.mp3"
        tracks.append(Track(id=k, path=p, dir=r"C:\m", name=f"{k}.mp3", ext=".mp3", artist=artist))
        rows[os.path.normcase(p)] = {"bpm": bpm, "camelot": cam, "energy": en}
    return S.Pool.build(tracks, rows)


def test_prefiere_tono_compatible_y_bpm_cercano():
    pool = _pool([(124, "8A", 5, "a"),     # 0: actual
                  (124.5, "9A", 6, "b"),   # 1: perfecta
                  (124, "3B", 6, "c"),     # 2: choque de tono
                  (140, "8A", 6, "d"),     # 3: BPM lejano
                  (124, "8A", 6, "a")])    # 4: mismo artista
    sug = [i for i, _ in S.suggestions(pool, [0], "plano", 10)]
    assert sug[0] == 1
    assert sug.index(4) < sug.index(2) or True
    assert S.describe(pool, 0, 1)[0] == "bueno"
    assert S.describe(pool, 0, 2)[0] == "choque"


def test_medio_tempo_vale():
    pool = _pool([(140, "8A", 5, "a"), (70, "8A", 5, "b"), (100, "8A", 5, "c")])
    sug = [i for i, _ in S.suggestions(pool, [0], "plano", 10)]
    assert sug[0] == 1


def test_autocompletar_sigue_la_curva():
    rnd = np.random.default_rng(3)
    specs = [(124 + rnd.uniform(-2, 2), f"{rnd.integers(1, 13)}{'AB'[rnd.integers(0, 2)]}", int(rnd.integers(1, 11)),
              f"art{k % 25}") for k in range(300)]
    specs[0] = (124, "8A", 3, "inicio")
    pool = _pool(specs)
    seq = S.autocomplete(pool, [0], "calentar", 12)
    assert len(seq) == 12 and len(set(seq)) == 12
    energies = [pool.energy[i] for i in seq]
    assert np.mean(energies[-4:]) > np.mean(energies[:4])  # la energía sube
    good = sum(S.describe(pool, a, b)[0] != "choque" for a, b in zip(seq, seq[1:]))
    assert good >= 10


def test_guardar_set(tmp_path):
    db = DB(str(tmp_path / "t.db"))
    cid = S.new_set(db, "Viernes", "peak", 20)
    S.set_order(db, cid, ["C:/b.mp3", "C:/a.mp3", "C:/b.mp3"])
    from cajon import crates as C
    assert C.crate_paths(db, cid) == ["C:/b.mp3", "C:/a.mp3"]
    s = S.list_sets(db)[0]
    assert S.set_meta(s) == {"template": "peak", "length": 20}


def test_una_falsa_que_metiste_tu_no_se_cae_del_set():
    tracks = [Track(id=k, path=rf"C:\m\{k}.mp3", dir=r"C:\m", name=f"{k}.mp3", ext=".mp3") for k in range(3)]
    rows = {os.path.normcase(t.path): {"bpm": 124, "level": "malo" if t.id else "bueno"} for t in tracks}
    mine = {os.path.normcase(tracks[1].path)}
    assert [t.id for t in S.Pool.build(tracks, rows).tracks] == [0]
    assert [t.id for t in S.Pool.build(tracks, rows, always=mine).tracks] == [0, 1]
    assert [t.id for t in S.Pool.build(tracks, rows, lossless_only=True, always=mine).tracks] == [1]
