"""Actualizaciones contra un GitHub de mentira en este ordenador."""
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from cajon import updater as UP

EXE = b"MZ" + bytes(range(256)) * 4000


@pytest.fixture
def github(monkeypatch):
    rel = {"tag_name": "v9.2.0", "draft": False, "prerelease": False,
           "body": "Intro\n\n**Novedades**\n- Columna **Curada**\n- `Ctrl+I`\n\nSHA-256: `x`",
           "assets": [{"name": "Cajon.exe", "state": "uploaded", "size": len(EXE),
                       "digest": "sha256:" + hashlib.sha256(EXE).hexdigest()}]}
    served = {"exe": EXE}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(rel).encode() if self.path == "/latest" else served["exe"]
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    rel["assets"][0]["browser_download_url"] = base + "/dl/Cajon.exe"
    monkeypatch.setattr(UP, "LATEST", base + "/latest")
    monkeypatch.setattr(UP, "DOWNLOADS", base + "/dl/")
    yield rel, served
    srv.shutdown()


def test_versiones():
    assert UP.parse("v1.10.0") > UP.parse("1.9.9") and UP.parse("1.1") == UP.parse("v1.1.0")
    assert UP.parse("beta") == ()


def test_avisa_solo_si_hay_una_mas_nueva(github):
    rel, _ = github
    u = UP.check("1.1.0")
    assert u.version == "9.2.0" and u.notes == ["Columna Curada", "Ctrl+I"]
    assert UP.check("9.2.0") is None and UP.check("9.3.0") is None
    for change in ({"draft": True}, {"prerelease": True}, {"tag_name": "pruebas"}, {"assets": []}):
        old = {k: rel[k] for k in change}
        rel.update(change)
        assert UP.check("1.1.0") is None, change
        rel.update(old)


def test_no_se_fia_de_otro_sitio_ni_sin_huella(github):
    rel, _ = github
    a = rel["assets"][0]
    good = dict(a)
    a["browser_download_url"] = "https://example.com/Cajon.exe"
    assert UP.check("1.1.0") is None
    a.update(good, digest=None)
    assert UP.check("1.1.0") is None


def test_descarga_y_cambia_el_exe(github, tmp_path):
    exe = tmp_path / "Cajon.exe"
    exe.write_bytes(b"viejo")
    seen = []
    new = UP.download(UP.check("1.1.0"), str(exe), lambda _f, n, t: seen.append((n, t)))
    assert seen[-1] == (len(EXE), len(EXE)) and exe.read_bytes() == b"viejo"  # aún no se ha tocado
    UP.swap(new, str(exe))
    assert exe.read_bytes() == EXE and (tmp_path / "Cajon.exe.viejo").read_bytes() == b"viejo"
    (tmp_path / "Cajon.exe.notas.txt").write_text("mío")
    UP.cleanup(str(exe), 2)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Cajon.exe", "Cajon.exe.notas.txt"]


def test_una_descarga_alterada_no_se_instala(github, tmp_path):
    _, served = github
    exe = tmp_path / "Cajon.exe"
    exe.write_bytes(b"viejo")
    u = UP.check("1.1.0")
    for bad in (EXE[:-1] + b"!", EXE[:5000]):
        served["exe"] = bad
        with pytest.raises(Exception):
            UP.download(u, str(exe))
        assert [p.name for p in tmp_path.iterdir()] == ["Cajon.exe"]


def test_cancelar_no_deja_restos(github, tmp_path):
    exe = tmp_path / "Cajon.exe"
    exe.write_bytes(b"viejo")
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        UP.download(UP.check("1.1.0"), str(exe), None, stop)
    assert [p.name for p in tmp_path.iterdir()] == ["Cajon.exe"]


def test_si_el_cambio_falla_vuelve_el_de_antes(tmp_path, monkeypatch):
    exe = tmp_path / "Cajon.exe"
    exe.write_bytes(b"viejo")
    monkeypatch.setattr(UP, "_retry", lambda fn, seconds=0: fn())
    with pytest.raises(OSError):
        UP.swap(str(tmp_path / "no-existe.nuevo"), str(exe))
    assert exe.read_bytes() == b"viejo"


def test_carpeta_sin_permiso(github, tmp_path):
    with pytest.raises(UP.CannotWrite):
        UP.download(UP.check("1.1.0"), str(tmp_path / "no" / "existe" / "Cajon.exe"))
