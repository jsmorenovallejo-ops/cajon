"""La prueba que no puede fallar antes de publicar: el .exe arranca y un Cajón antiguo se actualiza solo a él.

Compila una copia «antigua» (0.0.1) que pulsa sola «Actualizar ahora», la abre contra un GitHub de mentira en este
ordenador y comprueba que se cambia por el .exe nuevo, se reabre, conserva los ajustes y no deja restos.
Todo en una carpeta temporal y sin ventanas.

Uso:  python tools/update_test.py dist/Cajon.exe
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = dict(os.environ, QT_QPA_PLATFORM="offscreen")


def starts(exe: str, tmp: str) -> bool:
    shot = os.path.join(tmp, "arranque.png")
    r = subprocess.run([exe, "--datos", os.path.join(tmp, "datos_arranque"), "--captura", shot, "--vista", "library"],
                       env=ENV, timeout=90)
    return r.returncode == 0 and os.path.exists(shot) and os.path.getsize(shot) > 20_000


def build_old(tmp: str) -> str:
    src = os.path.join(tmp, "src")
    skip = shutil.ignore_patterns("__pycache__")
    for d in ("cajon", "tools"):
        shutil.copytree(os.path.join(ROOT, d), os.path.join(src, d), ignore=skip)
    shutil.copy(os.path.join(ROOT, "run_cajon.py"), src)

    def edit(f: str, *pairs) -> None:
        p = os.path.join(src, *f.split("/"))
        with open(p, encoding="utf-8") as fh:
            s = fh.read()
        for a, b in pairs:
            if s.count(a) != 1:
                sys.exit(f"update_test: {f} ha cambiado y ya no encuentro «{a.strip()[:60]}»")
            s = s.replace(a, b)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(s)
    from cajon import VERSION
    edit("cajon/__init__.py", (f'VERSION = "{VERSION}"', 'VERSION = "0.0.1"'))
    edit("cajon/updater.py",
         ('LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"', 'LATEST = os.environ["CAJON_PRUEBA"] + "/latest"'),
         ('DOWNLOADS = f"https://github.com/{REPO}/releases/download/"', 'DOWNLOADS = os.environ["CAJON_PRUEBA"] + "/dl/"'))
    edit("cajon/ui/updates.py", ("        if any(s.isVisible()", "        return self.install(u)\n        if any(s.isVisible()"))
    r = subprocess.run([sys.executable, "tools/build_exe.py"], cwd=src, capture_output=True, text=True, errors="replace")
    if r.returncode:
        sys.exit("No compila la copia antigua:\n" + r.stderr[-2000:])
    return os.path.join(src, "dist", "Cajon.exe")


def serve(body: bytes, sha: str) -> str:
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            b = body if self.path.startswith("/dl/") else json.dumps({"tag_name": "v9999.0.0", "body": "- Prueba", "assets": [
                {"name": "Cajon.exe", "state": "uploaded", "size": len(body), "digest": "sha256:" + sha,
                 "browser_download_url": base + "/dl/Cajon.exe"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    base = f"http://127.0.0.1:{srv.server_port}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return base


def running(folder: str) -> list[str]:
    """PID de los Cajon.exe abiertos desde esa carpeta (nunca el que tengas abierto tú)."""
    cmd = "Get-CimInstance Win32_Process -Filter \"Name like 'Cajon.exe%'\" | % { \"$($_.ProcessId)|$($_.ExecutablePath)\" }"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + cmd],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    name = os.path.basename(os.path.dirname(folder))  # la carpeta temporal: única y sin tildes
    return [line.split("|")[0] for line in out.splitlines() if name in line]


def updates(new: str, old: str, tmp: str) -> dict[str, bool]:
    with open(new, "rb") as fh:
        body = fh.read()
    sha = hashlib.sha256(body).hexdigest()
    run = os.path.join(tmp, "Cajón con espacios")
    data = os.path.join(run, "datos")
    os.makedirs(data)
    exe = os.path.join(run, "Cajon.exe")
    shutil.copy(old, exe)
    with open(os.path.join(data, "ajustes.json"), "w", encoding="utf-8") as fh:
        json.dump({"rescan_on_start": False, "volume": 37}, fh)

    def is_new() -> bool:
        try:
            with open(exe, "rb") as fh:
                return hashlib.sha256(fh.read()).hexdigest() == sha
        except OSError:  # justo en el cambio
            return False
    p = subprocess.Popen([exe, "--datos", data], env=dict(ENV, CAJON_PRUEBA=serve(body, sha)), cwd=run)
    end, clean, pids = time.time() + 90, False, []
    try:
        while time.time() < end:
            time.sleep(1)
            if p.poll() is not None and is_new():
                pids = running(run)
                clean = sorted(os.listdir(run)) == ["Cajon.exe", "datos"]
                if pids and clean:
                    break
        time.sleep(4)
        alive = bool(running(run))  # sigue abierto, no se ha caído al arrancar
    finally:
        for pid in running(run):
            subprocess.run(["taskkill", "/F", "/T", "/PID", pid], capture_output=True)
    with open(os.path.join(data, "ajustes.json"), encoding="utf-8") as fh:
        kept = json.load(fh).get("volume") == 37
    return {"el antiguo se cambia por el nuevo": is_new(), "se vuelve a abrir solo": bool(pids) and alive,
            "no deja restos": clean, "conserva los ajustes": kept}


def main() -> None:
    sys.path.insert(0, ROOT)
    sys.stdout.reconfigure(encoding="utf-8")
    new = os.path.abspath(sys.argv[1])
    tmp = tempfile.mkdtemp(prefix="cajon_actualiza_")
    try:
        res = {"el .exe arranca": starts(new, tmp)}
        res |= updates(new, build_old(tmp), tmp)
    finally:
        time.sleep(1)
        shutil.rmtree(tmp, ignore_errors=True)
    for name, ok in res.items():
        print("OK   " if ok else "FALLO", name)
    sys.exit(0 if all(res.values()) else 1)


if __name__ == "__main__":
    main()
