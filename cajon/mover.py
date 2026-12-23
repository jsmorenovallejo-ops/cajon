"""Agrupar coincidencias en unidades (álbum entero o archivo suelto), planificar, mover y deshacer.

Principios:
- Nunca se borra un archivo. Entre discos distintos: copiar, verificar hash y solo entonces quitar el original.
- Cada operación queda en el historial (SQLite) para poder deshacer el lote entero.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

from . import normalize as N
from .db import DB
from .matcher import Catalog, FileMatch, SweepResult, bucket_of
from .models import AUDIO_EXT, JUNK_FILES, quality_rank
from .paths import is_drive_root, is_within, lp, same_volume
from .tags import read_tags

REPLACED_DIR = "_Reemplazados por Cajón"
Progress = Callable[[str, int, int], None]


# ---------------------------------------------------------------------------
# Unidades
# ---------------------------------------------------------------------------
@dataclass
class Unit:
    id: int
    kind: str  # folder | artist_folder | file
    path: str
    matches: list[FileMatch]
    total_audio: int
    score: int
    variant_key: tuple[str, str]
    label: str
    reasons: list[str]

    @property
    def name(self) -> str:
        return os.path.basename(self.path.rstrip("\\/")) or self.path

    @property
    def bucket(self) -> str:
        return bucket_of(self.score)

    @property
    def collab(self) -> bool:
        return any(m.collab for m in self.matches) and not any(m.kind == "exact" for m in self.matches)

    @property
    def best(self) -> FileMatch:
        return max(self.matches, key=lambda m: m.score)

    @property
    def variant_keys(self) -> set[tuple[str, str]]:
        return {m.variant_key for m in self.matches}


def build_units(cat: Catalog, result: SweepResult, protected: set[str]) -> list[Unit]:
    q = result.query
    matched_rec: Counter = Counter()
    for m in result.matches:
        for a in cat.ancestors(m.track):
            matched_rec[a] += 1

    def relates(name: str) -> bool:
        ap, cleaned = N.parse_folder(name)
        h = q.match_credit(ap) if ap else q.match_credit(cleaned)
        if not h:
            return False
        if h.kind in ("exact", "main_collab", "with", "feat", "fuzzy"):
            return True
        return h.kind == "contains" and not ap and h.pos == 0

    def is_artist_folder(name: str) -> bool:
        h = q.match_credit(name)
        return bool(h and h.kind == "exact")

    cache: dict[str, tuple[str, str] | None] = {}

    def unit_dir_for(t) -> tuple[str, str] | None:
        key = os.path.normcase(t.dir)
        if key in cache:
            return cache[key]
        root = cat.root_of(t)
        d = os.path.normpath(t.dir)
        cand: tuple[str, str] | None = None
        for _ in range(5):
            nd = os.path.normcase(d)
            if nd == root or nd in protected or is_drive_root(d) or len(nd) <= len(root):
                break
            total = cat.subtree_audio.get(nd, 0)
            m = matched_rec.get(nd, 0)
            if total == 0 or m / total < 0.8:
                break
            name = os.path.basename(d)
            if total == 1 and cand is None and not relates(name) and not N.is_disc_folder(name):
                break
            if is_artist_folder(name):
                cand = (d, "artist_folder")
                break
            cand = (d, "folder")
            parent = os.path.dirname(d)
            pn = os.path.normcase(parent)
            if pn == root or pn in protected or parent == d:
                break
            if not (relates(os.path.basename(parent)) or N.is_disc_folder(name)):
                break
            d = parent
        cache[key] = cand
        return cand

    groups: dict[str, tuple[str, str, list[FileMatch]]] = {}
    singles: list[FileMatch] = []
    for m in result.matches:
        u = unit_dir_for(m.track)
        if u is None:
            singles.append(m)
            continue
        k = os.path.normcase(u[0])
        if k not in groups:
            groups[k] = (u[0], u[1], [])
        groups[k][2].append(m)

    # fusionar unidades anidadas en la exterior
    keys = sorted(groups, key=len)
    for i, k in enumerate(keys):
        for outer in keys[:i]:
            if outer in groups and k in groups and k.startswith(outer.rstrip("\\/") + os.sep):
                groups[outer][2].extend(groups.pop(k)[2])
                break

    units: list[Unit] = []
    for k, (path, kind, ms) in groups.items():
        best = max(ms, key=lambda m: m.score)
        total = cat.subtree_audio.get(k, len(ms))
        what = "carpeta del artista" if kind == "artist_folder" else "carpeta"
        reasons = [f"{what}: {len(ms)} de {total} pistas coinciden"] + best.reasons
        units.append(Unit(0, kind, path, ms, total, best.score, best.variant_key, best.label, reasons))
    for m in singles:
        units.append(Unit(0, "file", m.track.path, [m], 1, m.score, m.variant_key, m.label, list(m.reasons)))
    units.sort(key=lambda u: (-u.score, u.kind == "file", u.path.lower()))
    for i, u in enumerate(units, 1):
        u.id = i
    return units


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------
@dataclass
class Op:
    kind: str  # dir | file
    src: str
    dst: str
    size: int = 0
    count: int = 1
    unit_id: int = 0
    conflict: str = ""  # '' | same | differ
    is_audio: bool = False
    audio: int = 0


@dataclass
class Plan:
    dest: str
    mode: str
    structure: str
    ops: list[Op] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    trees: list[str] = field(default_factory=list)  # carpetas movidas archivo a archivo (para limpiar vacías)
    shared_exit: int = 0

    @property
    def conflicts(self) -> list[Op]:
        return [o for o in self.ops if o.conflict]

    @property
    def file_count(self) -> int:
        return sum(o.count for o in self.ops)

    @property
    def audio_count(self) -> int:
        return sum(o.audio if o.kind == "dir" else int(o.is_audio) for o in self.ops)

    @property
    def total_bytes(self) -> int:
        return sum(o.size for o in self.ops)


def _hash_file(path: str) -> str:
    h = hashlib.blake2b(digest_size=16)
    with open(lp(path), "rb") as fh:
        while True:
            b = fh.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def same_content(a: str, b: str) -> bool:
    try:
        if os.path.getsize(lp(a)) != os.path.getsize(lp(b)):
            return False
        return _hash_file(a) == _hash_file(b)
    except OSError:
        return False


def unique_name(path: str, taken: set[str] | None = None) -> str:
    base, ext = os.path.splitext(path)
    i = 2
    cand = path
    while os.path.exists(lp(cand)) or (taken is not None and os.path.normcase(cand) in taken):
        cand = f"{base} ({i}){ext}"
        i += 1
    return cand


def _walk_files(top: str):
    for d, dirs, files in os.walk(lp(top)):
        real_d = d[4:] if d.startswith("\\\\?\\") and not d.startswith("\\\\?\\UNC\\") else d
        for f in files:
            p = os.path.join(real_d, f)
            try:
                st = os.stat(lp(p))
            except OSError:
                continue
            yield p, st.st_size, st.st_mtime


_TPL_VAR = re.compile(r"\{([^}]+)\}")


def render_template(template: str, tags: dict, artist: str, stem: str, ext: str) -> str:
    track = (tags.get("track") or "").strip()
    if track.isdigit():
        track = f"{int(track):02d}"
    vals = {
        "artista": artist, "artist": artist,
        "álbum": tags.get("album") or "Sin álbum", "album": tags.get("album") or "Sin álbum",
        "año": tags.get("year") or "", "ano": tags.get("year") or "", "year": tags.get("year") or "",
        "pista": track, "track": track,
        "título": tags.get("title") or stem, "titulo": tags.get("title") or stem, "title": tags.get("title") or stem,
        "género": tags.get("genre") or "", "genero": tags.get("genre") or "", "genre": tags.get("genre") or "",
        "artista_etiqueta": N.clean_tag(tags.get("albumartist")) or N.clean_tag(tags.get("artist")) or artist,
    }
    segs = template.replace("\\", "/").split("/")
    out = []
    for i, seg in enumerate(segs):
        s = _TPL_VAR.sub(lambda m: str(vals.get(m.group(1).strip().lower(), "")), seg)
        s = re.sub(r"^[\s\-–_.]+|[\s\-–_]+$", "", s)
        s = re.sub(r"\s+-\s+(?:-\s+)+", " - ", s)
        s = N.safe_filename(s, "") if s else ""
        if s:
            out.append(s)
        elif i == len(segs) - 1:
            out.append(N.safe_filename(stem))
    if not out:
        out = [N.safe_filename(stem)]
    out[-1] = out[-1] + ext
    return os.path.join(*out)


def plan_units(cat: Catalog, units: list[Unit], dest: str, mode: str = "move", structure: str = "keep",
               template: str = "", artist: str = "", stable_seconds: int = 60,
               shared_dirs: list[str] | None = None) -> Plan:
    dest = os.path.normpath(os.path.abspath(dest))
    plan = Plan(dest, mode, structure)
    now = time.time()
    taken: set[str] = set()
    taken_dirs: set[str] = set()
    vol_cache: dict[str, bool] = {}

    def same_vol(src: str) -> bool:
        k = os.path.splitdrive(os.path.abspath(src))[0].lower() or src[:2]
        if k not in vol_cache:
            vol_cache[k] = same_volume(src, dest)
        return vol_cache[k]

    def add_file(unit: Unit, src: str, dst: str, size: int | None = None, mtime: float | None = None) -> None:
        try:
            if size is None or mtime is None:
                st = os.stat(lp(src))
                size, mtime = st.st_size, st.st_mtime
        except OSError:
            plan.skipped.append((src, "no se encuentra"))
            return
        if now - mtime < stable_seconds:
            plan.skipped.append((src, "se está descargando (modificado hace menos de "
                                      f"{stable_seconds} s)"))
            return
        if os.path.normcase(src) == os.path.normcase(dst):
            plan.skipped.append((src, "ya está en su sitio"))
            return
        if os.path.normcase(dst) in taken:
            dst = unique_name(dst, taken)
        conflict = ""
        if os.path.exists(lp(dst)):
            conflict = "same" if same_content(src, dst) else "differ"
        taken.add(os.path.normcase(dst))
        plan.ops.append(Op("file", src, dst, size, 1, unit.id, conflict,
                           os.path.splitext(src)[1].lower() in AUDIO_EXT))

    def add_tree(unit: Unit, src_dir: str, dst_dir: str) -> None:
        files = list(_walk_files(src_dir))
        recent = [f for f in files if now - f[2] < stable_seconds]
        if (mode == "move" and not recent and files and not os.path.exists(lp(dst_dir))
                and os.path.normcase(dst_dir) not in taken_dirs and same_vol(src_dir)):
            n_audio = sum(1 for f in files if os.path.splitext(f[0])[1].lower() in AUDIO_EXT)
            plan.ops.append(Op("dir", src_dir, dst_dir, sum(f[1] for f in files), len(files), unit.id,
                               "", n_audio > 0, n_audio))
            taken_dirs.add(os.path.normcase(dst_dir))
            return
        if mode == "move":
            plan.trees.append(src_dir)
        for p, size, mtime in files:
            add_file(unit, p, os.path.join(dst_dir, os.path.relpath(p, src_dir)), size, mtime)

    def tags_for(p: str) -> dict:
        t = cat.by_path.get(os.path.normcase(p))
        if t is not None:
            return {"artist": t.artist, "albumartist": t.albumartist, "album": t.album, "title": t.title,
                    "year": t.year, "track": t.track, "genre": t.genre}
        return read_tags(p)

    def add_tree_template(unit: Unit, src_dir: str) -> None:
        files = list(_walk_files(src_dir))
        album_dir: dict[str, str] = {}
        pending: list[tuple[str, int, float]] = []
        for p, size, mtime in sorted(files):
            ext = os.path.splitext(p)[1].lower()
            if ext in AUDIO_EXT:
                rel = render_template(template, tags_for(p), artist, os.path.splitext(os.path.basename(p))[0], ext)
                dst = os.path.join(dest, rel)
                album_dir.setdefault(os.path.normcase(os.path.dirname(p)), os.path.dirname(dst))
                add_file(unit, p, dst, size, mtime)
            else:
                pending.append((p, size, mtime))
        for p, size, mtime in pending:
            d = os.path.normcase(os.path.dirname(p))
            target = None
            while True:
                if d in album_dir:
                    target = album_dir[d]
                    break
                nd = os.path.dirname(d)
                if nd == d or len(nd) < len(os.path.normcase(src_dir)):
                    break
                d = nd
            if target is None:
                target = next(iter(album_dir.values()), os.path.join(dest, N.safe_filename(os.path.basename(src_dir))))
            add_file(unit, p, os.path.join(target, os.path.basename(p)), size, mtime)
        if mode == "move":
            plan.trees.append(src_dir)

    for u in units:
        if is_within(u.path, dest):
            plan.skipped.append((u.path, "ya está en el destino"))
            continue
        if u.kind != "file" and is_within(dest, u.path):
            plan.skipped.append((u.path, "el destino está dentro de esta carpeta"))
            continue
        if u.kind == "file":
            if structure == "template":
                ext = os.path.splitext(u.path)[1].lower()
                rel = render_template(template, tags_for(u.path), artist, os.path.splitext(u.name)[0], ext)
                add_file(u, u.path, os.path.join(dest, rel))
            else:
                add_file(u, u.path, os.path.join(dest, u.name))
        elif structure == "template":
            add_tree_template(u, u.path)
        elif u.kind == "folder":
            add_tree(u, u.path, os.path.join(dest, u.name))
        else:  # artist_folder: su contenido va directo al destino
            try:
                entries = list(os.scandir(lp(u.path)))
            except OSError:
                plan.skipped.append((u.path, "no se puede leer la carpeta"))
                continue
            for e in entries:
                src = os.path.join(u.path, e.name)
                if e.is_dir(follow_symlinks=False):
                    add_tree(u, src, os.path.join(dest, e.name))
                elif e.name.lower() not in JUNK_FILES:
                    add_file(u, src, os.path.join(dest, e.name))
            if mode == "move":
                plan.trees.append(u.path)

    if shared_dirs:
        def shared(p: str) -> bool:
            return any(is_within(p, s) for s in shared_dirs)
        if not shared(dest):
            plan.shared_exit = sum(o.count for o in plan.ops if shared(o.src))
    return plan


# ---------------------------------------------------------------------------
# Ejecución
# ---------------------------------------------------------------------------
@dataclass
class ExecResult:
    batch_id: int
    moved: int = 0
    bytes: int = 0
    duplicates: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    status: str = "hecho"


def copy_verify(src: str, dst: str) -> str:
    """Copia src -> dst verificando el contenido. Devuelve el hash. Nunca deja una copia a medias."""
    tmp = dst + ".cajon-parcial"
    h = hashlib.blake2b(digest_size=16)
    try:
        with open(lp(src), "rb") as fi, open(lp(tmp), "wb") as fo:
            while True:
                b = fi.read(1 << 20)
                if not b:
                    break
                h.update(b)
                fo.write(b)
        shutil.copystat(lp(src), lp(tmp))
        if _hash_file(tmp) != h.hexdigest():
            raise OSError("la copia no coincide con el original (verificación fallida)")
        os.replace(lp(tmp), lp(dst))
    except BaseException:
        try:
            if os.path.exists(lp(tmp)):
                os.remove(lp(tmp))
        except OSError:
            pass
        raise
    return h.hexdigest()


def _quality_of(cat: Catalog | None, path: str) -> int:
    t = cat.by_path.get(os.path.normcase(path)) if cat else None
    if t is not None:
        return quality_rank(t.ext, t.bitrate)
    tags = read_tags(path)
    return quality_rank(os.path.splitext(path)[1], tags.get("bitrate", 0))


class _Journal:
    def __init__(self, db: DB, batch_id: int):
        self.db = db
        self.batch_id = batch_id
        self.con = db.connect()
        self.seq = 0

    def add(self, kind: str, src: str, dst: str, size: int = 0, hsh: str = "") -> None:
        self.seq += 1
        self.db.add_op(self.con, self.batch_id, self.seq, kind, src, dst, size, hsh)

    def mkdirs(self, path: str) -> None:
        missing = []
        p = os.path.abspath(path)
        while not os.path.exists(lp(p)):
            missing.append(p)
            np = os.path.dirname(p)
            if np == p:
                break
            p = np
        for d in reversed(missing):
            os.mkdir(lp(d))
            self.add("mkdir", d, "")

    def commit(self) -> None:
        self.con.commit()

    def close(self) -> None:
        self.con.commit()
        self.con.close()


def _remove_empty_tree(j: _Journal, top: str, protected: set[str], remove_top: bool = True) -> None:
    """Borra carpetas vacías (o solo con Thumbs.db / desktop.ini / .DS_Store), de abajo arriba."""
    if not os.path.isdir(lp(top)):
        return
    for d, dirs, files in os.walk(lp(top), topdown=False):
        real = d[4:] if d.startswith("\\\\?\\") and not d.startswith("\\\\?\\UNC\\") else d
        if os.path.normcase(os.path.normpath(real)) in protected:
            continue
        if not remove_top and os.path.normcase(os.path.normpath(real)) == os.path.normcase(os.path.normpath(top)):
            continue
        try:
            entries = os.listdir(lp(real))
        except OSError:
            continue
        if all(e.lower() in JUNK_FILES for e in entries):
            try:
                for e in entries:
                    os.remove(lp(os.path.join(real, e)))
                os.rmdir(lp(real))
                j.add("rmdir", real, "")
            except OSError:
                pass


def execute(db: DB, plan: Plan, artist: str, conflict_policy: str = "skip", cat: Catalog | None = None,
            protected: set[str] | None = None, root_for: Callable[[str], str | None] | None = None,
            clean_empty: bool = False, progress: Progress | None = None,
            cancel: threading.Event | None = None) -> ExecResult:
    protected = protected or set()
    batch_id = db.create_batch(artist, plan.dest, plan.mode)
    res = ExecResult(batch_id)
    j = _Journal(db, batch_id)
    total = len(plan.ops)
    verb = "Copiando" if plan.mode == "copy" else "Moviendo"
    try:
        j.mkdirs(plan.dest)
        for i, op in enumerate(plan.ops, 1):
            if cancel is not None and cancel.is_set():
                res.status = "cancelado"
                break
            if progress:
                progress(f"{verb} {os.path.basename(op.src)}", i - 1, total)
            try:
                root = root_for(op.dst) if root_for else None
                if op.kind == "dir":
                    if os.path.exists(lp(op.dst)):
                        raise OSError("la carpeta de destino ya existe")
                    j.mkdirs(os.path.dirname(op.dst))
                    os.rename(lp(op.src), lp(op.dst))
                    j.add("move_dir", op.src, op.dst, op.size)
                    db.relocate_dir(j.con, op.src, op.dst, root)
                    res.moved += op.count
                    res.bytes += op.size
                    continue
                dst = op.dst
                if os.path.exists(lp(dst)):
                    if op.conflict == "same" or same_content(op.src, dst):
                        res.duplicates.append(op.src)
                        continue
                    if conflict_policy == "rename":
                        dst = unique_name(dst)
                    elif conflict_policy == "keep_best":
                        if _quality_of(cat, op.src) > _quality_of(cat, dst):
                            rel = os.path.relpath(dst, plan.dest)
                            if rel.startswith(".."):
                                rel = os.path.basename(dst)
                            stamp = time.strftime("%Y-%m-%d %H.%M.%S")
                            disp = unique_name(os.path.join(plan.dest, REPLACED_DIR, stamp, rel))
                            j.mkdirs(os.path.dirname(disp))
                            os.rename(lp(dst), lp(disp))
                            j.add("displace", dst, disp)
                            db.relocate_file(j.con, dst, disp)
                            res.replaced.append(dst)
                        else:
                            res.skipped.append((op.src, "el que ya hay en el destino tiene igual o mejor calidad"))
                            continue
                    else:
                        res.skipped.append((op.src, "ya existe un archivo distinto con ese nombre"))
                        continue
                j.mkdirs(os.path.dirname(dst))
                if plan.mode == "copy":
                    hsh = copy_verify(op.src, dst)
                    j.add("copy_file", op.src, dst, op.size, hsh)
                    if root_for is None or root:  # copias fuera de la biblioteca (USB...) no se indexan
                        db.copy_row(j.con, op.src, dst, root)
                elif same_volume(op.src, dst):
                    os.rename(lp(op.src), lp(dst))
                    j.add("move_file", op.src, dst, op.size)
                    db.relocate_file(j.con, op.src, dst, root)
                else:
                    hsh = copy_verify(op.src, dst)
                    os.remove(lp(op.src))
                    j.add("xmove_file", op.src, dst, op.size, hsh)
                    db.relocate_file(j.con, op.src, dst, root)
                res.moved += 1
                res.bytes += op.size
            except OSError as e:
                res.errors.append((op.src, e.strerror or str(e)))
            if i % 25 == 0:
                j.commit()
        if plan.mode == "move":
            for top in plan.trees:
                _remove_empty_tree(j, top, protected)
            if clean_empty:
                parents = {os.path.dirname(o.src.rstrip("\\/")) for o in plan.ops}
                for p in sorted(parents, key=len, reverse=True):
                    d = p
                    for _ in range(4):
                        nd = os.path.normcase(os.path.normpath(d))
                        if nd in protected or is_drive_root(d) or not os.path.isdir(lp(d)):
                            break
                        try:
                            entries = os.listdir(lp(d))
                        except OSError:
                            break
                        if not all(e.lower() in JUNK_FILES for e in entries):
                            break
                        _remove_empty_tree(j, d, protected)
                        d = os.path.dirname(d)
        if progress:
            progress("Listo", total, total)
    finally:
        j.close()
    if res.status != "cancelado":
        res.status = "parcial" if res.errors else "hecho"
    note = f"{len(res.duplicates)} duplicados, {len(res.errors)} errores" if (res.duplicates or res.errors) else ""
    db.finish_batch(batch_id, res.moved, res.bytes, res.status, note)
    return res


# ---------------------------------------------------------------------------
# Deshacer
# ---------------------------------------------------------------------------
@dataclass
class UndoResult:
    restored: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)


def undo_batch(db: DB, batch_id: int, root_for: Callable[[str], str | None] | None = None,
               progress: Progress | None = None) -> UndoResult:
    res = UndoResult()
    ops = [o for o in db.batch_ops(batch_id) if not o["undone"]]
    con = db.connect()
    try:
        total = len(ops)
        for i, op in enumerate(reversed(ops), 1):
            kind, src, dst = op["kind"], op["src"], op["dst"]
            if progress:
                progress(f"Deshaciendo {os.path.basename(src)}", i - 1, total)
            try:
                root = root_for(src) if root_for else None
                if kind in ("move_dir", "move_file", "displace"):
                    if os.path.exists(lp(src)):
                        raise OSError(f"ya existe algo en «{src}»")
                    if not os.path.exists(lp(dst)):
                        raise OSError(f"no se encuentra «{dst}»")
                    os.makedirs(lp(os.path.dirname(src)), exist_ok=True)
                    os.rename(lp(dst), lp(src))
                    if kind == "move_dir":
                        db.relocate_dir(con, dst, src, root)
                    else:
                        db.relocate_file(con, dst, src, root)
                    if kind != "displace":
                        res.restored += 1
                elif kind == "xmove_file":
                    if os.path.exists(lp(src)):
                        raise OSError(f"ya existe algo en «{src}»")
                    os.makedirs(lp(os.path.dirname(src)), exist_ok=True)
                    copy_verify(dst, src)
                    os.remove(lp(dst))
                    db.relocate_file(con, dst, src, root)
                    res.restored += 1
                elif kind == "copy_file":
                    if os.path.exists(lp(dst)):
                        if op["hash"] and _hash_file(dst) != op["hash"]:
                            raise OSError(f"«{os.path.basename(dst)}» ha cambiado desde la copia; no se toca")
                        os.remove(lp(dst))
                    db.remove_path(con, dst)
                    res.restored += 1
                elif kind == "retag":
                    import json as _json
                    from .tagger import restore, update_index
                    snap = _json.loads(dst)
                    restore(src, snap)
                    update_index(con, src)
                    q = snap.get("_quality")
                    if q is not None:  # BPM / tono corregidos a mano en Propiedades: vuelven los de antes
                        con.execute("UPDATE quality SET bpm=?, camelot=?, keyname=? WHERE path=?",
                                    (q.get("bpm"), q.get("camelot"), q.get("keyname"), src))
                    res.restored += 1
                elif kind == "mkdir":
                    try:
                        os.rmdir(lp(src))
                    except OSError:
                        pass
                elif kind == "rmdir":
                    os.makedirs(lp(src), exist_ok=True)
                db.mark_op_undone(con, op["id"])
            except OSError as e:
                res.errors.append((src, e.strerror or str(e)))
            if i % 25 == 0:
                con.commit()
        con.commit()
    finally:
        con.close()
    db.set_batch_status(batch_id, "deshecho" if not res.errors else "deshecho a medias")
    return res
