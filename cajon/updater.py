"""Actualizaciones: mira la última versión publicada en GitHub, la descarga, la comprueba y cambia el .exe.

- Solo cuenta lo publicado en Releases (los borradores y el código subido sin publicar no avisan a nadie).
- El archivo se compara con la huella SHA-256 que da GitHub: si no coincide, no se instala.
- Windows no deja borrar un .exe en marcha, pero sí cambiarle el nombre: el viejo se aparta, el nuevo ocupa
  su sitio y la próxima vez que se abre Cajón se borra el viejo. Si algo falla a medias, vuelve el de antes.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass, field

from . import VERSION

REPO = "jsmorenovallejo-ops/cajon"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
PAGE = f"https://github.com/{REPO}/releases/latest"
ASSET = "Cajon.exe"
OLD, NEW, PART = ".viejo", ".nuevo", ".nuevo.part"


@dataclass
class Update:
    version: str
    url: str
    size: int
    sha256: str
    notes: list[str] = field(default_factory=list)


class CannotWrite(Exception):
    """La carpeta del programa no deja escribir (p. ej. Archivos de programa)."""


def parse(v: str) -> tuple[int, ...]:
    """«v1.10.0» → (1, 10, 0). Lo que no sea una versión normal → ()."""
    try:
        out = tuple(int(x) for x in v.strip().lstrip("vV").split("."))
    except ValueError:
        return ()
    return (out + (0, 0, 0))[:max(3, len(out))]


def exe_path() -> str | None:
    """El .exe en marcha, o None si se ejecuta desde el código (ahí no hay nada que cambiar)."""
    return sys.executable if getattr(sys, "frozen", False) and os.name == "nt" else None


def bullets(body: str, limit: int = 6) -> list[str]:
    """Las novedades de las notas: sus líneas con guion, sin marcas de Markdown."""
    out = []
    for line in (body or "").splitlines():
        line = line.strip()
        if line[:2] in ("- ", "* "):
            out.append(line[2:].replace("**", "").replace("`", "").strip())
    return out[:limit]


def _open(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": f"Cajon/{VERSION}", "Accept": "*/*"})
    return urllib.request.urlopen(req, timeout=timeout)


def check(current: str = VERSION, timeout: float = 10.0) -> Update | None:
    """La versión publicada si es más nueva que esta; None si estás al día."""
    with _open(LATEST, timeout) as r:
        rel = json.loads(r.read().decode("utf-8"))
    ver = str(rel.get("tag_name") or "")
    if rel.get("draft") or rel.get("prerelease") or not parse(ver) or parse(ver) <= parse(current):
        return None
    a = next((x for x in rel.get("assets") or [] if x.get("name") == ASSET and x.get("state") == "uploaded"), None)
    if a is None:
        return None
    digest = str(a.get("digest") or "")
    url = str(a.get("browser_download_url") or "")
    if not digest.startswith("sha256:") or not url.startswith(DOWNLOADS):
        return None  # sin huella o de otro sitio: no se toca nada
    return Update(ver.lstrip("vV"), url, int(a.get("size") or 0), digest[7:].lower(), bullets(rel.get("body") or ""))


def download(u: Update, exe: str, progress=None, cancel: threading.Event | None = None) -> str:
    """Descarga al lado del programa y comprueba tamaño y huella. Devuelve la ruta del .exe nuevo."""
    part, new = exe + PART, exe + NEW
    try:
        out = open(part, "wb")
    except OSError as e:
        raise CannotWrite(str(e)) from e
    h, done = hashlib.sha256(), 0
    try:
        with out, _open(u.url, 30.0) as r:
            while True:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress:
                    progress("Descargando", done, u.size)
        if done != u.size or h.hexdigest() != u.sha256:
            raise ValueError("la descarga ha llegado incompleta o no es el archivo publicado")
        os.replace(part, new)
    except BaseException:
        _remove(part)
        raise
    return new


def _remove(path: str) -> bool:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def _retry(fn, seconds: float = 6.0) -> None:
    """El antivirus suele tener el archivo nuevo cogido un momento."""
    end = time.monotonic() + seconds
    while True:
        try:
            return fn()
        except OSError:
            if time.monotonic() > end:
                raise
            time.sleep(0.25)


def swap(new: str, exe: str) -> None:
    """Pone el .exe nuevo en el sitio del que está en marcha. Si falla, deja el de antes donde estaba."""
    old = exe + OLD
    if not _remove(old):
        old = f"{exe}{OLD}{int(time.time())}"
    _retry(lambda: os.rename(exe, old))
    try:
        _retry(lambda: os.rename(new, exe))
    except OSError:
        os.rename(old, exe)
        raise


def cleanup(exe: str, seconds: float = 40.0) -> None:
    """Borra lo que dejó la última actualización (el programa viejo puede tardar un poco en cerrarse)."""
    base = os.path.basename(exe)
    folder = os.path.dirname(exe) or "."
    end = time.monotonic() + seconds
    while True:
        try:
            left = [os.path.join(folder, n) for n in os.listdir(folder)
                    if n.startswith(base + OLD) or n in (base + NEW, base + PART)]
        except OSError:
            return
        if all([_remove(p) for p in left]) or time.monotonic() > end:
            return
        time.sleep(1.0)


def _clean_env() -> dict[str, str]:
    """El entorno sin rastro de la copia temporal de esta versión, que desaparece al cerrarse."""
    env = dict(os.environ)
    tmp = os.path.normcase(getattr(sys, "_MEIPASS", "") or "")
    if tmp:
        env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                      if not os.path.normcase(p).startswith(tmp))
        env = {k: v for k, v in env.items() if k == "PATH" or tmp not in os.path.normcase(v)}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def launch(exe: str, args: list[str]) -> None:
    if os.name == "nt":
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    subprocess.Popen([exe, *args], env=_clean_env(), cwd=os.path.dirname(exe) or None, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))


def install_and_restart(new: str) -> None:
    """Lo último que hace el programa antes de cerrarse: cambiar el .exe y abrir el nuevo."""
    exe = exe_path()
    if exe is None:
        return
    try:
        swap(new, exe)
    except OSError as e:
        _message(f"No se ha podido instalar la actualización ({e}).\n\nCajón sigue como estaba. Puedes descargar la "
                 f"versión nueva en:\n{PAGE}")
    try:
        launch(exe, sys.argv[1:])
    except OSError as e:
        _message(f"Cajón está listo, pero no se ha podido abrir solo ({e}). Ábrelo tú desde:\n{exe}")


def _message(text: str) -> None:
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, text, "Cajón", 0x40)
