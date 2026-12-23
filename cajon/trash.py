"""Eliminar canciones enviándolas a la Papelera de reciclaje de Windows (se pueden recuperar).

En unidades sin papelera (USB extraíbles, red) Windows las borraría para siempre: por eso se detectan
aparte y la interfaz pide una confirmación distinta.
"""
from __future__ import annotations

import os

from .paths import lp


def has_recycle_bin(path: str) -> bool:
    if os.name != "nt":
        return True
    import ctypes
    root = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
    t = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))
    return t == 3  # DRIVE_FIXED (los extraíbles y de red no tienen papelera)


def _recycle_one(path: str) -> str:
    """'' si fue a la papelera; si no, el motivo."""
    if os.name != "nt":
        try:
            os.remove(path)
            return ""
        except OSError as e:
            return e.strerror or str(e)
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE = 3
    flags = 0x40 | 0x10 | 0x04 | 0x400  # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
    op = SHFILEOPSTRUCTW(None, FO_DELETE, os.path.abspath(path) + "\0\0", None, flags, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted:
        return f"Windows no pudo moverlo a la papelera (código {rc})"
    if os.path.exists(lp(path)):
        return "sigue ahí (¿abierto en otro programa?)"
    return ""


def delete_files(paths: list[str], allow_permanent: bool = False, progress=None) -> tuple[list[str], list[tuple[str, str]]]:
    """Devuelve (eliminados, errores). Los de unidades sin papelera solo se borran si allow_permanent."""
    done, errors = [], []
    for n, p in enumerate(paths, 1):
        if progress:
            progress(f"Eliminando {os.path.basename(p)}", n - 1, len(paths))
        if not os.path.exists(lp(p)):
            done.append(p)  # ya no estaba: se limpia del índice igualmente
            continue
        if not has_recycle_bin(p):
            if not allow_permanent:
                errors.append((p, "está en una unidad sin papelera"))
                continue
            try:
                os.remove(lp(p))
                done.append(p)
            except OSError as e:
                errors.append((p, e.strerror or str(e)))
            continue
        why = _recycle_one(p)
        if why:
            errors.append((p, why))
        else:
            done.append(p)
    return done, errors
