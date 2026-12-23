from __future__ import annotations

import os
import sys

from . import APP_ID


def assets_dir() -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "cajon", "assets")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


_data_override: str | None = None


def set_data_dir(path: str) -> None:
    global _data_override
    _data_override = path


def data_dir() -> str:
    if _data_override:
        d = _data_override
    else:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        d = os.path.join(base, APP_ID)
    os.makedirs(d, exist_ok=True)
    return d


def db_path() -> str:
    return os.path.join(data_dir(), "cajon.db")


def settings_path() -> str:
    return os.path.join(data_dir(), "ajustes.json")


def lp(path: str) -> str:
    """Ruta larga de Windows (\\\\?\\) cuando hace falta (> 240 caracteres)."""
    if os.name != "nt" or len(path) < 240 or path.startswith("\\\\?\\"):
        return path
    p = os.path.abspath(path)
    if p.startswith("\\\\"):
        return "\\\\?\\UNC\\" + p[2:]
    return "\\\\?\\" + p


def is_within(path: str, parent: str) -> bool:
    """¿path está dentro de parent (o es parent)? Insensible a mayúsculas en Windows."""
    a = os.path.normcase(os.path.normpath(os.path.abspath(path)))
    b = os.path.normcase(os.path.normpath(os.path.abspath(parent)))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def same_volume(a: str, b: str) -> bool:
    """¿Están a y b en el mismo volumen? (b puede no existir aún: se busca el primer padre existente)."""
    def existing(p: str) -> str:
        p = os.path.abspath(p)
        while not os.path.exists(lp(p)):
            np = os.path.dirname(p)
            if np == p:
                break
            p = np
        return p
    try:
        return os.stat(lp(existing(a))).st_dev == os.stat(lp(existing(b))).st_dev
    except OSError:
        da = os.path.splitdrive(os.path.abspath(a))[0].lower()
        db = os.path.splitdrive(os.path.abspath(b))[0].lower()
        return da == db


def protected_dirs(extra: list[str] | tuple[str, ...] = ()) -> set[str]:
    """Carpetas que nunca se mueven enteras (raíces, perfil de usuario, Escritorio...)."""
    home = os.path.expanduser("~")
    cands = [home] + [os.path.join(home, n) for n in (
        "Desktop", "Escritorio", "Downloads", "Descargas", "Documents", "Documentos", "Music", "Música", "OneDrive",
    )]
    cands += list(extra)
    out = set()
    for c in cands:
        if c:
            out.add(os.path.normcase(os.path.normpath(os.path.abspath(c))))
    return out


def is_drive_root(path: str) -> bool:
    p = os.path.abspath(path)
    return os.path.dirname(p) == p
