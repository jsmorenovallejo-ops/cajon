from __future__ import annotations

import os
import subprocess
import time


def n(x: int) -> str:
    """1234567 -> 1.234.567"""
    return f"{int(x):,}".replace(",", ".")


def size(b: int) -> str:
    b = float(b or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or unit == "TB":
            if unit in ("B", "KB"):
                return f"{b:.0f} {unit}"
            return f"{b:.1f} {unit}".replace(".", ",")
        b /= 1024
    return f"{b:.1f} TB"


def ago(ts: float) -> str:
    if not ts:
        return "nunca"
    d = time.time() - ts
    if d < 60:
        return "hace un momento"
    if d < 3600:
        return f"hace {int(d // 60)} min"
    if d < 86400:
        return f"hace {int(d // 3600)} h"
    days = int(d // 86400)
    return "ayer" if days == 1 else f"hace {days} días"


def when(ts: float) -> str:
    return time.strftime("%d/%m/%Y %H:%M", time.localtime(ts)) if ts else ""


def duration(sec: float) -> str:
    sec = int(sec or 0)
    if not sec:
        return ""
    return f"{sec // 60}:{sec % 60:02d}"


def reveal(path: str) -> None:
    if os.name == "nt":
        if os.path.isdir(path):
            subprocess.Popen(["explorer", os.path.normpath(path)])
        else:
            subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
    else:  # pragma: no cover
        subprocess.Popen(["xdg-open", os.path.dirname(path)])


def plural(k: int, one: str, many: str) -> str:
    return f"{n(k)} {one if k == 1 else many}"
