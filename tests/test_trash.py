import os

import pytest

from cajon import trash
from cajon.db import DB
from cajon.demo import _mp3
from cajon.index import scan


def test_sin_papelera_no_borra_sin_permiso(tmp_path, monkeypatch):
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")
    monkeypatch.setattr(trash, "has_recycle_bin", lambda p: False)
    done, errors = trash.delete_files([str(f)])
    assert not done and errors and f.exists()
    done, errors = trash.delete_files([str(f)], allow_permanent=True)
    assert done == [str(f)] and not f.exists()


def test_olvidar_del_indice(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    _mp3(str(lib / "a.mp3"))
    _mp3(str(lib / "b.mp3"))
    db = DB(str(tmp_path / "t.db"))
    scan(db, [str(lib)])
    db.forget([str(lib / "a.mp3")])
    assert [t.name for t in db.load_tracks()] == ["b.mp3"]


@pytest.mark.skipif(os.environ.get("CAJON_TEST_RECYCLE") != "1", reason="usa la papelera real de Windows")
def test_papelera_real(tmp_path):
    f = tmp_path / "cajon_prueba_papelera.txt"
    f.write_text("prueba de Cajón: se puede borrar")
    done, errors = trash.delete_files([str(f)])
    assert done == [str(f)] and not errors and not f.exists()
