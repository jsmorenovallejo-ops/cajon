"""Grid y cues: análisis sobre una pista de electrónica sintética con estructura conocida, y guardado."""
import os

import numpy as np
import pytest

from cajon import cues as CU
from cajon.db import DB

SR = 44100
BPM = 126.0
FIRST = 0.731          # aquí cae el primer «1»
# compases: intro (bombo + hats) 16, tema 32, break 16, drop 32, outro (solo bombo) 16
PLAN = [("intro", 16), ("main", 32), ("break", 16), ("main", 32), ("outro", 16)]


def _track(path: str, bpm: float = BPM, first: float = FIRST) -> dict:
    beat = 60.0 / bpm
    bars = sum(n for _, n in PLAN)
    dur = first + bars * 4 * beat + 2.0
    x = np.zeros(int(dur * SR), np.float32)
    rng = np.random.default_rng(7)
    tk = np.arange(int(0.18 * SR)) / SR
    kick = (np.sin(2 * np.pi * (50 * tk + 70 * (1 - np.exp(-tk * 30)) / 30)) * np.exp(-tk * 18)).astype(np.float32)
    th = np.arange(int(0.03 * SR)) / SR
    hat = (np.diff(rng.standard_normal(th.size + 1)) * np.exp(-th * 120) * 0.25).astype(np.float32)
    tc = np.arange(int(1.2 * SR)) / SR
    crash = (np.diff(rng.standard_normal(tc.size + 1)) * np.exp(-tc * 3) * 0.35).astype(np.float32)
    tb = np.arange(int(beat / 2 * SR)) / SR
    bass = (np.sin(2 * np.pi * 55 * tb) * np.minimum(1, tb * 200) * np.exp(-tb * 4) * 0.5).astype(np.float32)
    tp = np.arange(int(4 * beat * SR)) / SR
    pad = (0.08 * (np.sin(2 * np.pi * 220 * tp) + np.sin(2 * np.pi * 277.2 * tp) + np.sin(2 * np.pi * 329.6 * tp))
           ).astype(np.float32)

    def put(sig, t):
        i = int(round(t * SR))
        j = min(x.size, i + sig.size)
        if i < x.size:
            x[i:j] += sig[:j - i]

    bar = 0
    marks = {}
    for kind, n in PLAN:
        marks.setdefault(kind, []).append(bar)
        for b in range(bar, bar + n):
            t0 = first + b * 4 * beat
            if (b - bar) % 8 == 0 and kind != "outro":
                put(crash, t0)
            for k in range(4):
                tb_ = t0 + k * beat
                if kind != "break":
                    put(kick, tb_)
                if kind != "outro":
                    put(hat, tb_ + beat / 2)
                if kind == "main":
                    put(bass, tb_ + beat / 2)
            if kind in ("break", "main"):
                put(pad * (1.0 if kind == "break" else 0.5), t0)
        bar += n
    x /= np.abs(x).max() * 1.1
    from cajon.decode import encode
    encode(path, x, SR, "flac")
    return {"beat": beat, "marks": marks, "first": first}


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    d = tmp_path_factory.mktemp("cues")
    p = str(d / "techno.flac")
    info = _track(p)
    a = CU.analyze(p)
    return p, info, a


def test_bpm_exacto(synth):
    _p, _info, a = synth
    assert a.grid is not None and a.grid.bpm == pytest.approx(BPM, abs=0.02)
    assert a.confidence > 0.3


def test_grid_cae_en_el_bombo_y_el_1_en_su_sitio(synth):
    _p, info, a = synth
    g = a.grid
    bar = 4 * info["beat"]
    err = (g.offset - info["first"]) % bar
    err = min(err, bar - err)
    assert err < 0.008, f"el «1» está a {err * 1000:.1f} ms"


def test_secciones_y_cues(synth):
    _p, info, a = synth
    g = a.grid
    bar = 4 * info["beat"]
    t_break = info["first"] + info["marks"]["break"][0] * bar
    t_drop = info["first"] + info["marks"]["main"][1] * bar
    t_outro = info["first"] + info["marks"]["outro"][0] * bar
    kinds = [(s.kind, s.start) for s in a.sections]
    assert any(k == "break" and abs(t - t_break) < bar * 1.01 for k, t in kinds), kinds
    mem = {c.name: c.pos for c in a.cues if not c.is_hot}
    assert mem["Inicio"] == pytest.approx(info["first"], abs=0.01)
    assert mem["Break"] == pytest.approx(t_break, abs=bar * 1.01)
    assert mem["Drop"] == pytest.approx(t_drop, abs=bar * 1.01)
    assert mem["Outro"] == pytest.approx(t_outro, abs=bar * 1.01)
    hot = sorted((c for c in a.cues if c.is_hot), key=lambda c: c.slot)
    assert [c.letter for c in hot][:4] == ["A", "B", "C", "D"] and hot[0].name == "Inicio"
    assert all(abs(g.snap(c.pos) - c.pos) < 0.002 for c in a.cues)  # todos caen en un tiempo del grid


def test_operaciones_del_grid():
    g = CU.Grid(120.0, 0.25)
    assert g.beat == 0.5 and g.bar == 2.0
    assert g.snap(1.1) == pytest.approx(1.25) and g.snap(0.9) == pytest.approx(0.75)
    assert g.snap(1.0, 4) == pytest.approx(0.25)
    assert g.bar_beat(0.25) == (1, 1) and g.bar_beat(2.3) == (2, 1) and g.bar_beat(1.3) == (1, 3)
    assert g.label(4.26) == "3.1"
    assert CU.Grid(120.0, 4.25).normalized().offset == pytest.approx(0.25)
    assert g.first_downbeat(1.0) == pytest.approx(2.25)


def test_guardar_mover_y_exportar(tmp_path, synth):
    p, _info, a = synth
    db = DB(str(tmp_path / "t.db"))
    CU.save_grid(db, p, a.grid, "auto")
    CU.save_cues(db, p, a.cues)
    g, cs = CU.load(db, p)
    assert g.bpm == pytest.approx(a.grid.bpm) and len(cs) == len(a.cues)
    with db.connect() as con:  # mover el archivo: el grid y los cues lo siguen
        db.relocate_file(con, p, p + ".movido")
    assert CU.load(db, p) == (None, [])
    g2, cs2 = CU.load(db, p + ".movido")
    assert g2 is not None and len(cs2) == len(cs)
    from cajon import export as X
    from cajon.models import Track
    t = Track(id=1, path=p + ".movido", dir=os.path.dirname(p), name="techno.flac", ext=".flac", size=1, mtime=0,
              is_audio=True, root="", artist="X", albumartist="", composer="", album="", title="Techno", year="",
              track="", genre="", duration=200.0, bitrate=900)
    marks = CU.load_marks(db, [t.path])
    rb = X.rekordbox_xml([([], "Prueba", [t])], {}, marks=marks)
    assert f'<TEMPO Inizio="{g2.offset:.3f}" Bpm="{g2.bpm:.2f}" Metro="4/4" Battito="1"' in rb
    assert rb.count("<POSITION_MARK") == len(cs2) and 'Num="-1"' in rb and 'Num="0"' in rb
    from xml.dom import minidom
    dom = minidom.parseString(rb.encode("utf-8"))
    assert dom.getElementsByTagName("TRACK")[0].getAttribute("AverageBpm") == f"{g2.bpm:.2f}"
    nml = X.traktor_nml([([], "Prueba", [t])], {}, marks=marks)
    assert 'TYPE="4"' in nml and nml.count("<CUE_V2") == 1 + len(cs2)
    minidom.parseString(nml.encode("utf-8"))


def test_cues_automaticos_respetan_los_tuyos():
    mine = [CU.Cue(10.0, "Mi entrada", "#DE44CF", 0, False), CU.Cue(50.0, "Mío", "", -1, False)]
    auto = [CU.Cue(1.0, "Inicio", "#28E214", -1, True), CU.Cue(1.0, "Inicio", "#28E214", 0, True),
            CU.Cue(30.0, "Drop", "#E62828", -1, True), CU.Cue(30.0, "Drop", "#E62828", 1, True)]
    out = CU.merge_auto(mine, auto)
    hot = {c.slot: c.name for c in out if c.is_hot}
    assert hot[0] == "Mi entrada" and hot[1] == "Inicio" and hot[2] == "Drop"
    assert {c.name for c in out if not c.is_hot} == {"Mío", "Inicio", "Drop"}


def test_preparar_en_lote_no_pisa_lo_bloqueado(tmp_path, synth):
    p, _info, a = synth
    db = DB(str(tmp_path / "t.db"))
    CU.save_grid(db, p, CU.Grid(125.0, 0.1, locked=True), "manual")
    res = CU.prepare(db, [p], overwrite=True)
    assert res.done == 1 and not res.errors
    g, cs = CU.load(db, p)
    assert g.bpm == 125.0 and g.locked  # el grid bloqueado se queda
    assert any(c.name == "Inicio" for c in cs)
    res2 = CU.prepare(db, [p])
    assert res2.skipped == 1
