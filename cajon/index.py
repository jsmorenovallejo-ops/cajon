"""Indexador: recorre las carpetas, lee etiquetas solo de lo que ha cambiado y lo guarda en SQLite."""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from .db import DB, _like_prefix
from .models import AUDIO_EXT, COMPANION_EXT
from .paths import lp
from .tags import read_tags

INCOMPLETE_NAMES = {"incomplete", "incompletos", "incomplete downloads", "descargas incompletas", "incompleto"}
# Se saltan a cualquier profundidad (sistema, juegos, programación: miles de sonidos que no son música)
SKIP_DIR_NAMES = {
    "$recycle.bin", "system volume information", "_reemplazados por cajón", "appdata", "windowsapps",
    "steamapps", "node_modules", "site-packages", "__pycache__", "$windows.~bt", "$windows.~ws", "$winreagent",
    "$sysreset", "onedrivetemp",
}
# Se saltan solo justo debajo de la raíz de un disco (C:\Windows, C:\Program Files...)
SKIP_TOP_NAMES = {
    "windows", "program files", "program files (x86)", "programdata", "recovery", "perflogs", "msocache",
    "intel", "amd", "nvidia", "drivers", "xboxgames", "steamlibrary", "epic games", "riot games",
    "origin games", "gog games", "ea games", "ubisoft", "battle.net", "windows.old", "esd", "boot",
}

Progress = Callable[[str, int, int], None]


def list_drives() -> list[str]:
    """Discos locales y externos (no unidades de red ni de CD)."""
    if os.name != "nt":
        return ["/"]
    import ctypes
    out = []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if mask & (1 << i):
            root = f"{chr(65 + i)}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) in (2, 3):  # extraíble o fijo
                out.append(root)
    return out


def walk(root: str, ignore: set[str], cancel: threading.Event | None = None, min_bytes: int = 0):
    """Genera (path, dir, name, ext, size, mtime, is_audio).

    Ignora incompletos, carpetas de sistema y audios diminutos (sonidos de sistema). Las imágenes,
    .cue, .log... solo se apuntan si están en una carpeta con audio.
    """
    stack = [os.path.normpath(root)]
    while stack:
        if cancel is not None and cancel.is_set():
            return
        d = stack.pop()
        try:
            it = os.scandir(lp(d))
        except OSError:
            continue
        at_top = os.path.dirname(d) == d
        audio, comp = [], []
        with it:
            for e in it:
                name = e.name
                try:
                    if e.is_dir(follow_symlinks=False):
                        low = name.lower()
                        if (low in SKIP_DIR_NAMES or low in INCOMPLETE_NAMES or name.startswith(".")
                                or (at_top and low in SKIP_TOP_NAMES)):
                            continue
                        full = os.path.join(d, name)
                        if os.path.normcase(full) in ignore:
                            continue
                        stack.append(full)
                    elif e.is_file(follow_symlinks=False):
                        ext = os.path.splitext(name)[1].lower()
                        if ext in AUDIO_EXT:
                            st = e.stat(follow_symlinks=False)
                            if st.st_size >= min_bytes:
                                audio.append((os.path.join(d, name), d, name, ext, st.st_size, st.st_mtime, True))
                        elif ext in COMPANION_EXT:
                            comp.append((d, name, ext, e))
                except OSError:
                    continue
        yield from audio
        if audio:
            for d2, name, ext, e in comp:
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                yield os.path.join(d2, name), d2, name, ext, st.st_size, st.st_mtime, False


def user_folder_layout(inbox: str) -> bool:
    """¿El cliente guarda las descargas en carpetas por usuario (complete\\usuario\\álbum)?

    Se considera que sí si la mayoría de las carpetas de primer nivel contienen subcarpetas.
    """
    try:
        dirs = [e for e in os.scandir(lp(inbox)) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return False
    if not dirs:
        return False
    with_sub = 0
    for e in dirs[:200]:
        try:
            if any(x.is_dir(follow_symlinks=False) for x in os.scandir(lp(os.path.join(inbox, e.name)))):
                with_sub += 1
        except OSError:
            continue
    return with_sub >= max(1, 0.6 * min(len(dirs), 200))


def origin_of(path: str, inbox: str, user_layout: bool) -> str | None:
    if not inbox or not user_layout:
        return None
    try:
        rel = os.path.relpath(path, inbox)
    except ValueError:
        return None
    parts = rel.split(os.sep)
    if rel.startswith("..") or len(parts) < 2:
        return None
    return parts[0]


def scan(db: DB, roots: list[str], ignore_dirs: list[str] | tuple[str, ...] = (),
         progress: Progress | None = None, cancel: threading.Event | None = None, workers: int = 8,
         min_bytes: int = 0, inbox_dir: str = "", min_seconds: float = 0) -> dict:
    """min_seconds: los audios más cortos (samples, one-shots, loops) no se indexan.
    Si no se puede leer la duración (0) el archivo se conserva."""
    t0 = time.time()
    user_layout = user_folder_layout(inbox_dir) if inbox_dir and os.path.isdir(lp(inbox_dir)) else False
    ignore = {os.path.normcase(os.path.normpath(p)) for p in ignore_dirs if p}
    stats = {"files": 0, "audio": 0, "new": 0, "updated": 0, "removed": 0}

    def report(phase: str, done: int, total: int) -> None:
        if progress:
            progress(phase, done, total)

    for root in roots:
        if cancel is not None and cancel.is_set():
            break
        if not os.path.isdir(lp(root)):
            continue
        root = os.path.normpath(root)
        con = db.connect()
        try:
            existing = db.existing_under(con, root)
            short_known: dict[str, tuple] = {}
            if min_seconds:
                for r in con.execute("SELECT path, size, mtime, duration FROM short_audio WHERE path LIKE ? ESCAPE '!'",
                                     (_like_prefix(root),)):
                    short_known[r["path"]] = (r["size"], r["mtime"], r["duration"])
            seen: set[str] = set()
            todo_audio: list[tuple] = []
            todo_other: list[dict] = []
            n = 0
            for entry in walk(root, ignore, cancel, min_bytes):
                path, d, name, ext, size, mtime, is_audio = entry
                seen.add(path)
                n += 1
                if n % 200 == 0:
                    report(f"Buscando audio en {os.path.basename(root.rstrip(os.sep)) or root}", n, 0)
                old = existing.get(path)
                if old and old[1] == size and abs((old[2] or 0) - mtime) < 1:
                    continue
                sk = short_known.get(path)
                if sk and sk[0] == size and abs((sk[1] or 0) - mtime) < 1 and 0 < (sk[2] or 0) < min_seconds:
                    continue  # sample ya conocido: no se vuelve a leer
                if is_audio:
                    todo_audio.append(entry)
                else:
                    todo_other.append(dict(path=path, dir=d, name=name, ext=ext, size=size, mtime=mtime,
                                           is_audio=0, root=root))
                if old:
                    stats["updated"] += 1
                else:
                    stats["new"] += 1
            stats["files"] += n
            if todo_other:
                db.upsert(con, todo_other)
                con.commit()

            total = len(todo_audio)
            done = 0
            batch: list[dict] = []

            def read(entry):
                path, d, name, ext, size, mtime, _ = entry
                tags = read_tags(path)
                return dict(path=path, dir=d, name=name, ext=ext, size=size, mtime=mtime, is_audio=1,
                            root=root, origin=origin_of(path, inbox_dir, user_layout), **tags)

            if total:
                report("Leyendo etiquetas", 0, total)
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    for row in pool.map(read, todo_audio):
                        done += 1
                        dur = row.get("duration") or 0
                        if min_seconds and 0 < dur < min_seconds:
                            stats["short"] = stats.get("short", 0) + 1
                            old = existing.get(row["path"])
                            if old:
                                db.delete_ids(con, [old[0]])
                            con.execute("INSERT OR REPLACE INTO short_audio(path, size, mtime, duration) "
                                        "VALUES(?,?,?,?)", (row["path"], row["size"], row["mtime"], dur))
                        else:
                            batch.append(row)
                        if len(batch) >= 400:
                            db.upsert(con, batch)
                            con.commit()
                            batch.clear()
                        if done % 50 == 0 or done == total:
                            report("Leyendo etiquetas", done, total)
                        if cancel is not None and cancel.is_set():
                            break
                if batch:
                    db.upsert(con, batch)
            if cancel is None or not cancel.is_set():
                dead = [v[0] for p, v in existing.items() if p not in seen]
                if dead:
                    db.delete_ids(con, dead)
                    stats["removed"] += len(dead)
            if min_seconds:  # los que ya estaban indexados de antes de activar el filtro
                like = _like_prefix(root)
                con.execute("INSERT OR REPLACE INTO short_audio(path, size, mtime, duration) SELECT path, size, mtime, "
                            "duration FROM files WHERE is_audio=1 AND duration>0 AND duration<? AND path LIKE ? "
                            "ESCAPE '!'", (min_seconds, like))
                cur = con.execute("DELETE FROM files WHERE is_audio=1 AND duration>0 AND duration<? "
                                  "AND path LIKE ? ESCAPE '!'", (min_seconds, like))
                stats["removed"] += cur.rowcount or 0
                gone = [p for p in short_known if p not in seen]
                if gone:
                    con.executemany("DELETE FROM short_audio WHERE path=?", [(p,) for p in gone])
            con.commit()
        finally:
            con.close()
    with db.connect() as con:
        stats["audio"] = con.execute("SELECT COUNT(*) FROM files WHERE is_audio=1").fetchone()[0]
    stats["seconds"] = round(time.time() - t0, 2)
    db.set_meta("last_scan", str(time.time()))
    return stats
