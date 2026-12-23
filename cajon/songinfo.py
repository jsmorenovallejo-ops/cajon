"""Propiedades de una canción (el «Obtener información» de iTunes): leer y guardar etiquetas y carátula.

Se puede editar una canción o varias a la vez (solo se escriben los campos que cambias). Todo queda en el
Historial y se deshace con Ctrl+Z, carátula incluida.
"""
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field

from . import musicinfo as MI
from . import tagger as T
from .db import DB
from .paths import lp

# (campo, etiqueta en pantalla)
FIELDS = [("title", "Título"), ("artist", "Artista"), ("albumartist", "Artista del álbum"), ("album", "Álbum"),
          ("composer", "Compositor"), ("genre", "Género"), ("year", "Año"), ("track", "Pista"), ("disc", "Disco"),
          ("bpm", "BPM"), ("key", "Tono"), ("label", "Sello"), ("catalog", "Nº de catálogo"),
          ("comment", "Comentarios")]
NAMES = [k for k, _ in FIELDS]
MAX_COVER = 1000  # px: las carátulas nuevas se guardan como JPEG de hasta 1000 × 1000 (los CDJ las leen bien)


def _join(v) -> str:
    if not v:
        return ""
    if isinstance(v[0], (list, tuple)):  # pista/disco de MP4: [(3, 12)]
        a, b = (list(v[0]) + [0, 0])[:2]
        return f"{a}/{b}" if b else (str(a) if a else "")
    return " / ".join(str(x).replace("\x00", " / ").strip() for x in v if str(x).strip())


def read(path: str) -> dict:
    """{campo: texto} + _cover (mime, bytes) | None + _kind + _editable + _error."""
    out = {k: "" for k in NAMES}
    out.update(_cover=None, _kind="", _editable=False, _error="")
    try:
        snap = T.snapshot(path, with_cover=True)
    except Exception as e:
        out["_error"] = str(e)[:200]
        return out
    k = snap["_kind"]
    out["_kind"], out["_editable"] = k, True
    for name in NAMES:
        out[name] = _join(snap.get(name))
    if k == "vorbis":  # en FLAC/OGG el total va aparte (tracktotal / disctotal)
        for name, total in (("track", "tracktotal"), ("disc", "disctotal")):
            t = _join(snap.get(total))
            if out[name] and t and "/" not in out[name]:
                out[name] = f"{out[name]}/{t}"
    if out["year"] and len(out["year"]) > 4 and out["year"][:4].isdigit():
        out["year"] = out["year"][:4]
    c = snap.get("_cover")
    if c:
        import base64
        out["_cover"] = (c[0], base64.b64decode(c[1]))
    return out


def _for_file(kind: str, values: dict) -> dict:
    """Pasa los valores de pantalla al formato del archivo."""
    out = dict(values)
    if kind == "vorbis":
        for name, total in (("track", "tracktotal"), ("disc", "disctotal")):
            if name in out:
                a, _, b = str(out[name]).partition("/")
                out[name] = a.strip()
                out[total] = b.strip()
    for name in ("track", "disc"):
        if name in out and kind != "vorbis":
            a, _, b = str(out[name]).partition("/")
            a, b = a.strip(), b.strip()
            out[name] = f"{a}/{b}" if a and b else a
    if "bpm" in out and out["bpm"]:
        try:
            b = float(str(out["bpm"]).replace(",", "."))
            out["bpm"] = f"{b:.2f}".rstrip("0").rstrip(".") if kind != "id3" else str(int(round(b)))
        except ValueError:
            pass
    return out


def prepare_cover(data: bytes) -> tuple[str, bytes]:
    """Imagen nueva → JPEG de hasta MAX_COVER px (sin transparencias raras ni PNG gigantes que pesan megas)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    img = QImage.fromData(data)
    if img.isNull():
        raise ValueError("no es una imagen que Cajón pueda leer")
    if max(img.width(), img.height()) > MAX_COVER:
        img = img.scaled(MAX_COVER, MAX_COVER, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    if img.hasAlphaChannel():  # el JPEG no tiene transparencia: fondo blanco
        flat = QImage(img.size(), QImage.Format.Format_RGB32)
        flat.fill(QColor("white"))
        p = QPainter(flat)
        p.drawImage(0, 0, img)
        p.end()
        img = flat
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPEG", 90)
    buf.close()
    return "image/jpeg", bytes(ba)


@dataclass
class SaveResult:
    batch_id: int = 0
    written: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)


def save(db: DB, paths: list[str], values: dict, cover: str | tuple[str, bytes] = "keep",
         progress=None, cancel: threading.Event | None = None) -> SaveResult:
    """Escribe `values` (solo los campos cambiados) en cada archivo.
    track_total / disc_total: cambia solo el «de N» y cada canción conserva su número.
    cover: «keep», «remove» o (mime, bytes) para ponerla/cambiarla."""
    res = SaveResult()
    totals = {k: (values.get(f"{k}_total") or "").strip() for k in ("track", "disc") if f"{k}_total" in values}
    values = {k: (v or "").strip() for k, v in values.items() if k in NAMES}
    if not values and not totals and cover == "keep":
        return res
    label = "Propiedades" if len(paths) == 1 else f"Propiedades de {len(paths)} canciones"
    res.batch_id = db.create_batch(label, os.path.basename(paths[0]) if len(paths) == 1 else "", "tags")
    q_new = None
    if "bpm" in values or "key" in values:
        q_new = {}
        if "bpm" in values:
            try:
                q_new["bpm"] = float(values["bpm"].replace(",", ".")) if values["bpm"] else None
            except ValueError:
                pass
        if "key" in values:
            k = MI.parse_key(values["key"])
            if k is not None:
                q_new["camelot"], q_new["keyname"] = MI.camelot(*k), MI.key_name(*k)
            elif not values["key"]:
                q_new["camelot"] = q_new["keyname"] = None
    con = db.connect()
    try:
        for n, path in enumerate(paths, 1):
            if cancel is not None and cancel.is_set():
                break
            if progress:
                progress(f"Guardando {os.path.basename(path)}", n - 1, len(paths))
            try:
                snap = T.snapshot(path, with_cover=cover != "keep")
                todo = dict(values)
                if totals:  # «de N» para varias: cada canción conserva su número
                    now = read(path)
                    for k, tot in totals.items():
                        num = now[k].partition("/")[0].strip()
                        todo[k] = f"{num}/{tot}" if num and tot else num
                vals = _for_file(snap["_kind"], todo)
                if q_new:
                    row = con.execute("SELECT bpm, camelot, keyname FROM quality WHERE path=?", (path,)).fetchone()
                    if row is not None:
                        snap["_quality"] = {"bpm": row[0], "camelot": row[1], "keyname": row[2]}
                if cover == "keep":
                    T.write(path, vals)
                elif cover == "remove":
                    T.write(path, vals, cover_mode="remove")
                else:
                    T.write(path, vals, cover, cover_mode="replace")
                db.add_op(con, res.batch_id, n, "retag", path, json.dumps(snap, ensure_ascii=False))
                T.update_index(con, path)
                if q_new and "_quality" in snap:
                    sets = ", ".join(f"{k}=?" for k in q_new)
                    con.execute(f"UPDATE quality SET {sets} WHERE path=?", (*q_new.values(), path))
                res.written += 1
            except Exception as e:
                res.errors.append((path, _human(e)))
            if n % 20 == 0:
                con.commit()
        con.commit()
    finally:
        con.close()
    db.finish_batch(res.batch_id, res.written, 0, "hecho" if not res.errors else "parcial",
                    f"{len(res.errors)} errores" if res.errors else "")
    return res


def _human(e: Exception) -> str:
    if isinstance(e, PermissionError):
        return "el archivo está abierto en otro programa o es de solo lectura"
    return str(e)[:200]


def file_facts(path: str) -> dict:
    """Datos del archivo para la pestaña Resumen."""
    from .tags import read_stream_info
    out = read_stream_info(path)
    try:
        st = os.stat(lp(path))
        out["size"], out["mtime"] = st.st_size, st.st_mtime
    except OSError:
        out["size"], out["mtime"] = 0, 0.0
    return out


def cover_of(path: str) -> bytes | None:
    """Solo la carátula (para la miniatura de la vista previa). None si no tiene o no se puede leer."""
    try:
        f = T._open(path)
        c = T.get_cover(f, T._kind(f))
    except Exception:
        return None
    return c[1] if c else None
