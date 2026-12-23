import os

import pytest

from cajon import mover as M
from cajon.db import DB
from cajon.index import scan
from cajon.matcher import Catalog, Query
from cajon.demo import _file, _mp3


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "lib"
    dest = tmp_path / "dest"
    root.mkdir()
    db = DB(str(tmp_path / "t.db"))

    def mk(*parts):
        p = root.joinpath(*parts)
        p.mkdir(parents=True, exist_ok=True)
        return str(p)

    def sweep(artist="Burial", **kw):
        scan(db, [str(root)])
        cat = Catalog(db.load_tracks(), [str(root)])
        res = cat.sweep(Query(artist, **kw))
        units = M.build_units(cat, res, {os.path.normcase(str(root))})
        return cat, res, units

    return dict(root=root, dest=dest, db=db, mk=mk, sweep=sweep)


def run(env, units, cat, policy="skip", **kw):
    plan = M.plan_units(cat, units, str(env["dest"]), stable_seconds=0, artist="Burial", **kw)
    res = M.execute(env["db"], plan, "Burial", conflict_policy=policy, cat=cat)
    return plan, res


def test_album_se_mueve_entero_y_se_deshace(env):
    d = env["mk"]("A", "Burial - Untrue (2007)")
    _mp3(os.path.join(d, "01 Archangel.mp3"), artist="Burial")
    _mp3(os.path.join(d, "02 Near Dark.mp3"), artist="Burial")
    _file(os.path.join(d, "cover.jpg"))
    o = env["mk"]("A", "Four Tet - Rounds")
    _mp3(os.path.join(o, "01 Hands.mp3"), artist="Four Tet")
    cat, res, units = env["sweep"]()
    assert len(units) == 1 and units[0].kind == "folder"
    plan, r = run(env, units, cat)
    assert plan.ops[0].kind == "dir"
    moved = env["dest"] / "Burial - Untrue (2007)"
    assert (moved / "cover.jpg").exists() and (moved / "01 Archangel.mp3").exists()
    assert not os.path.exists(d)
    assert os.path.exists(o)
    u = M.undo_batch(env["db"], r.batch_id)
    assert not u.errors
    assert os.path.exists(os.path.join(d, "cover.jpg"))
    assert not moved.exists()


def test_carpeta_de_artista_vuelca_su_contenido(env):
    for alb in ("Untrue", "Kindred"):
        d = env["mk"]("Electronic", "Burial", alb)
        _mp3(os.path.join(d, "01 a.mp3"), artist="Burial")
        _mp3(os.path.join(d, "02 b.mp3"), artist="Burial")
    cat, res, units = env["sweep"]()
    assert len(units) == 1 and units[0].kind == "artist_folder"
    run(env, units, cat)
    assert (env["dest"] / "Untrue" / "01 a.mp3").exists()
    assert (env["dest"] / "Kindred" / "02 b.mp3").exists()


def test_multidisco_sube_al_album(env):
    for cd in ("CD1", "CD2"):
        d = env["mk"]("Burial - Rival Dealer (2013)", cd)
        _mp3(os.path.join(d, "01 x.mp3"), artist="Burial")
    cat, res, units = env["sweep"]()
    assert len(units) == 1 and units[0].name == "Burial - Rival Dealer (2013)"


def test_archivo_suelto_no_arrastra_la_carpeta(env):
    d = env["mk"]("Descargas")
    _mp3(os.path.join(d, "01 - Burial - Archangel.mp3"))
    _mp3(os.path.join(d, "Coldplay - Yellow.mp3"), artist="Coldplay")
    _mp3(os.path.join(d, "Low - Words.mp3"), artist="Low")
    cat, res, units = env["sweep"]()
    assert len(units) == 1 and units[0].kind == "file"
    run(env, units, cat)
    assert (env["dest"] / "01 - Burial - Archangel.mp3").exists()
    assert os.path.exists(os.path.join(d, "Coldplay - Yellow.mp3"))


def test_copiar_y_deshacer(env):
    d = env["mk"]("Burial - Untrue")
    _mp3(os.path.join(d, "01.mp3"), artist="Burial")
    _mp3(os.path.join(d, "02.mp3"), artist="Burial")
    cat, res, units = env["sweep"]()
    plan, r = run(env, units, cat, mode="copy")
    assert os.path.exists(os.path.join(d, "01.mp3"))
    assert (env["dest"] / "Burial - Untrue" / "01.mp3").exists()
    M.undo_batch(env["db"], r.batch_id)
    assert not (env["dest"] / "Burial - Untrue" / "01.mp3").exists()
    assert os.path.exists(os.path.join(d, "01.mp3"))


def test_duplicado_identico_no_se_toca(env):
    d = env["mk"]("Descargas")
    _mp3(os.path.join(d, "Burial - Archangel.mp3"))
    env["dest"].mkdir()
    _mp3(str(env["dest"] / "Burial - Archangel.mp3"))
    cat, res, units = env["sweep"]()
    plan, r = run(env, units, cat)
    assert plan.conflicts[0].conflict == "same"
    assert r.duplicates and os.path.exists(os.path.join(d, "Burial - Archangel.mp3"))


def test_conflicto_renombrar(env):
    d = env["mk"]("Descargas")
    _mp3(os.path.join(d, "Burial - Archangel.mp3"), n_frames=90)
    env["dest"].mkdir()
    _mp3(str(env["dest"] / "Burial - Archangel.mp3"), n_frames=10)
    cat, res, units = env["sweep"]()
    plan, r = run(env, units, cat, policy="rename")
    assert (env["dest"] / "Burial - Archangel (2).mp3").exists()


def test_descargandose_se_salta(env):
    d = env["mk"]("Descargas")
    _mp3(os.path.join(d, "Burial - Archangel.mp3"))
    cat, res, units = env["sweep"]()
    plan = M.plan_units(cat, units, str(env["dest"]), stable_seconds=3600)
    assert not plan.ops and "descargando" in plan.skipped[0][1]


def test_plantilla(env):
    d = env["mk"]("Descargas", "Burial_-_Untrue-WEB-2007")
    _mp3(os.path.join(d, "01-burial-archangel.mp3"), artist="Burial", album="Untrue", year=2007, track=2,
         title="Archangel")
    _file(os.path.join(d, "cover.jpg"))
    cat, res, units = env["sweep"]()
    run(env, units, cat, structure="template", template="{artista}/{año} - {álbum}/{pista} - {título}")
    assert (env["dest"] / "Burial" / "2007 - Untrue" / "02 - Archangel.mp3").exists()
    assert (env["dest"] / "Burial" / "2007 - Untrue" / "cover.jpg").exists()


def test_entre_discos_copia_verifica_y_deshace(env, monkeypatch):
    monkeypatch.setattr(M, "same_volume", lambda a, b: False)
    d = env["mk"]("Burial - Untrue")
    _mp3(os.path.join(d, "01.mp3"), artist="Burial")
    _mp3(os.path.join(d, "02.mp3"), artist="Burial")
    cat, res, units = env["sweep"]()
    plan, r = run(env, units, cat)
    assert all(o.kind == "file" for o in plan.ops)
    assert (env["dest"] / "Burial - Untrue" / "02.mp3").exists()
    assert not os.path.exists(d)  # carpeta vacía eliminada
    u = M.undo_batch(env["db"], r.batch_id)
    assert not u.errors, u.errors
    assert os.path.exists(os.path.join(d, "02.mp3"))
    assert not (env["dest"] / "Burial - Untrue").exists()


def test_el_indice_sigue_a_los_archivos(env):
    d = env["mk"]("Burial - Untrue")
    _mp3(os.path.join(d, "01.mp3"), artist="Burial")
    cat, res, units = env["sweep"]()
    run(env, units, cat)
    paths = [t.path for t in env["db"].load_tracks()]
    assert str(env["dest"] / "Burial - Untrue" / "01.mp3") in paths


@pytest.mark.parametrize("tpl,expected", [
    ("{artista}/{año} - {álbum}/{pista} - {título}", os.path.join("Burial", "Untrue", "Archangel.mp3")),
])
def test_plantilla_sin_datos_no_deja_guiones(tpl, expected):
    out = M.render_template(tpl, {"album": "Untrue", "title": "Archangel"}, "Burial", "x", ".mp3")
    assert out == expected
