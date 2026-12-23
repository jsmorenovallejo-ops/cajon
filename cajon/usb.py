"""USB listo para CDJ: perfiles de equipo, conversión de lo que no lee, etiquetas DJ en las copias,
sincronización incremental (manifiesto en el USB) y comprobaciones.

Reglas de seguridad:
- Tus originales nunca se tocan: en el USB solo se escriben copias o conversiones.
- En el USB solo se borra lo que Cajón puso ahí (está en el manifiesto) y no ha cambiado desde entonces.
"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Callable

from . import normalize as N
from .export import dj_filename, rekordbox_xml
from .models import LOSSLESS_EXT, Track
from .mover import copy_verify
from .paths import lp

MANIFEST = "_cajon_usb.json"
BASE_DIR = "Cajón"
Progress = Callable[[str, int, int], None]


@dataclass(frozen=True)
class Profile:
    key: str
    name: str
    formats: frozenset
    max_sr: int
    max_bits: int
    fs_ok: frozenset
    fs_maybe: frozenset = frozenset()


_MODERN = frozenset({".mp3", ".m4a", ".aac", ".wav", ".aiff", ".aif", ".flac", ".alac"})
_CLASSIC = frozenset({".mp3", ".m4a", ".aac", ".wav", ".aiff", ".aif"})

PROFILES = [
    Profile("cdj3000", "CDJ-3000 · XDJ-AZ · Opus Quad", _MODERN, 96000, 24,
            frozenset({"FAT32", "EXFAT", "HFS+"})),
    Profile("nxs2", "CDJ-2000NXS2 · XDJ-1000MK2 · XDJ-XZ · XDJ-RX2/RX3", _MODERN, 96000, 24,
            frozenset({"FAT32", "HFS+"}), frozenset({"EXFAT"})),
    Profile("nxs", "CDJ-2000NXS · CDJ-900NXS · XDJ-1000 · XDJ-RX", _CLASSIC, 48000, 24,
            frozenset({"FAT32", "FAT", "HFS+"})),
    Profile("cdj2000", "CDJ-2000 · CDJ-900 · CDJ-850 · CDJ-350", _CLASSIC, 48000, 24,
            frozenset({"FAT32", "FAT", "HFS+"})),
    Profile("denon", "Denon SC6000 · Prime 4 · SC Live", _MODERN | {".ogg"}, 96000, 24,
            frozenset({"FAT32", "EXFAT"})),
    Profile("safe", "Máxima compatibilidad (cualquier equipo)", frozenset({".mp3", ".wav", ".aiff", ".aif"}),
            48000, 16, frozenset({"FAT32"})),
]
PROFILE_BY_KEY = {p.key: p for p in PROFILES}

TARGETS = {"aiff": (".aiff", "aiff"), "wav": (".wav", "wav"), "mp3": (".mp3", "mp3")}


def drive_info(path: str) -> dict:
    """{'fs': 'FAT32', 'label': 'KINGSTON', 'free': bytes, 'total': bytes, 'root': 'E:\\'}"""
    import shutil
    root = os.path.splitdrive(os.path.abspath(path))[0] + os.sep
    info = {"fs": "", "label": "", "free": 0, "total": 0, "root": root}
    try:
        du = shutil.disk_usage(root)
        info["free"], info["total"] = du.free, du.total
    except OSError:
        pass
    if os.name == "nt":
        import ctypes
        label = ctypes.create_unicode_buffer(261)
        fs = ctypes.create_unicode_buffer(261)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(root), label, 261, None, None, None, fs, 261)
        if ok:
            info["fs"], info["label"] = fs.value.upper(), label.value
    return info


def external_drives() -> list[dict]:
    """Discos que no son el del sistema (USB, discos externos), con su información."""
    from .index import list_drives
    sysd = os.path.splitdrive(os.path.expanduser("~"))[0].upper()
    out = []
    for d in list_drives():
        if os.path.splitdrive(d)[0].upper() == sysd:
            continue
        i = drive_info(d)
        if i["total"]:
            out.append(i)
    return out


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------
@dataclass
class Options:
    profile: str = "nxs2"
    target: str = "aiff"            # aiff | wav | mp3 (para lo que no lea el equipo)
    prefix: bool = True              # «124 8A - Artista - Título»
    write_tags: bool = True          # BPM y tono dentro de las copias
    remove_old: bool = True          # quitar del USB lo que ya no está en los cajones
    playlists: bool = True           # .m3u8 en cada carpeta
    rekordbox: bool = True           # rekordbox.xml con las rutas del USB


@dataclass
class Action:
    kind: str                        # copy | convert | skip | delete
    src: str
    dst: str
    rel: str
    size: int = 0                    # bytes estimados en el USB
    crate: str = ""
    reason: str = ""
    track: Track | None = None
    out_sr: int = 0
    out_bits: int = 16


@dataclass
class SyncPlan:
    usb_root: str
    base: str
    profile: Profile
    opts: Options
    actions: list[Action] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    crates: list = field(default_factory=list)  # [(carpetas, nombre, [(Track, rel_dst)])]
    manifest: dict = field(default_factory=dict)

    def count(self, kind: str) -> int:
        return sum(1 for a in self.actions if a.kind == kind)

    @property
    def need_bytes(self) -> int:
        return sum(a.size for a in self.actions if a.kind in ("copy", "convert"))

    @property
    def freed_bytes(self) -> int:
        return sum(a.size for a in self.actions if a.kind == "delete")


def load_manifest(base: str) -> dict:
    p = os.path.join(base, MANIFEST)
    try:
        with open(lp(p), encoding="utf-8") as fh:
            m = json.load(fh)
            if isinstance(m, dict) and isinstance(m.get("files"), dict):
                return m
    except (OSError, ValueError):
        pass
    return {"version": 1, "files": {}}


def save_manifest(base: str, m: dict) -> None:
    os.makedirs(lp(base), exist_ok=True)
    p = os.path.join(base, MANIFEST)
    tmp = p + ".tmp"
    with open(lp(tmp), "w", encoding="utf-8") as fh:
        json.dump(m, fh, ensure_ascii=False, indent=1)
    os.replace(lp(tmp), lp(p))


def _needs_convert(t: Track, i: dict, prof: Profile) -> tuple[bool, str]:
    ext = t.ext.lower()
    if ext not in prof.formats:
        return True, f"{ext.lstrip('.').upper()} no lo lee este equipo"
    sr = int(i.get("sr") or 0)
    if ext in LOSSLESS_EXT and sr and sr > prof.max_sr:
        return True, f"{sr / 1000:g} kHz es demasiado para este equipo"
    return False, ""


def _target_for(t: Track, opts: Options, prof: Profile) -> str:
    """Formato de conversión: sin pérdida → el elegido; con pérdida que no lee → MP3 320."""
    if t.ext.lower() not in LOSSLESS_EXT:
        return "mp3"
    tgt = opts.target
    if TARGETS[tgt][0] not in prof.formats and tgt != "mp3":
        tgt = "aiff" if ".aiff" in prof.formats else ("wav" if ".wav" in prof.formats else "mp3")
    return tgt


def _estimate(t: Track, i: dict, kind: str, target: str, out_sr: int, bits: int) -> int:
    if kind == "copy":
        return t.size
    dur = float(i.get("duration") or t.duration or 0) or (t.size / 40000)
    if target == "mp3":
        return int(dur * 40000) + 4096
    return int(dur * out_sr * 2 * (bits // 8)) + 65536


def _short(rel_dir: str, name: str, limit: int = 200) -> str:
    """Rutas cortas: algunos CDJ y FAT32 se atragantan con rutas muy largas."""
    stem, ext = os.path.splitext(name)
    room = limit - len(rel_dir) - len(ext) - 1
    if len(stem) > room:
        stem = stem[: max(20, room)].rstrip(" .-")
    return stem + ext


def plan_sync(crates: list, rows: dict[str, dict], usb_root: str, opts: Options) -> SyncPlan:
    prof = PROFILE_BY_KEY.get(opts.profile, PROFILES[1])
    usb_root = os.path.normpath(os.path.abspath(usb_root))
    base = os.path.join(usb_root, BASE_DIR)
    plan = SyncPlan(usb_root, base, prof, opts, manifest=load_manifest(base))
    old = plan.manifest["files"]
    desired: set[str] = set()
    taken: set[str] = set()
    no_bpm = 0
    for folders, name, tracks in crates:
        rel_dir = os.path.join(*[N.safe_filename(f) for f in folders], N.safe_filename(name)) if folders \
            else N.safe_filename(name)
        entries = []
        for t in tracks:
            if not os.path.exists(lp(t.path)):
                plan.actions.append(Action("skip", t.path, "", "", crate=name, reason="no se encuentra el original"))
                continue
            i = dict(rows.get(os.path.normcase(t.path)) or {})
            if not i.get("bpm"):
                no_bpm += 1
            if t.ext.lower() in LOSSLESS_EXT and not i.get("sr"):
                from .tags import read_stream_info
                si = read_stream_info(t.path)
                i["sr"], i["bits"] = si.get("sr"), si.get("bits")
            conv, why = _needs_convert(t, i, prof)
            src_sr = int(i.get("sr") or 44100)
            out_sr = src_sr if src_sr <= prof.max_sr else (48000 if src_sr % 48000 == 0 else 44100)
            bits = 24 if prof.max_bits >= 24 and (i.get("bits") or 16) >= 24 else 16
            target = _target_for(t, opts, prof) if conv else ""
            fname = dj_filename(t, i, opts.prefix)
            if conv:
                fname = os.path.splitext(fname)[0] + TARGETS[target][0]
            fname = _short(rel_dir, fname)
            rel = os.path.join(rel_dir, fname)
            stem, ext = os.path.splitext(rel)
            k = 2
            while os.path.normcase(rel) in taken:
                rel = f"{stem} ({k}){ext}"
                k += 1
            taken.add(os.path.normcase(rel))
            desired.add(os.path.normcase(rel))
            dst = os.path.join(base, rel)
            prev = old.get(rel)
            if (prev and prev.get("src") == t.path and prev.get("size") == t.size
                    and abs((prev.get("mtime") or 0) - t.mtime) < 1 and os.path.exists(lp(dst))
                    and os.path.getsize(lp(dst)) == prev.get("dst_size")):
                plan.actions.append(Action("skip", t.path, dst, rel, prev.get("dst_size") or 0, name, "ya está en el USB",
                                           t))
            else:
                kind = "convert" if conv else "copy"
                plan.actions.append(Action(kind, t.path, dst, rel, _estimate(t, i, kind, target, out_sr, bits), name,
                                           why if conv else "", t, out_sr, bits))
                if conv:
                    plan.actions[-1].reason = f"{why} → {target.upper()}"
            entries.append((t, rel))
        plan.crates.append((folders, name, entries))
    if opts.remove_old:
        for rel, e in old.items():
            if os.path.normcase(rel) in desired:
                continue
            dst = os.path.join(base, rel)
            if os.path.exists(lp(dst)) and os.path.getsize(lp(dst)) == e.get("dst_size"):
                plan.actions.append(Action("delete", e.get("src", ""), dst, rel, e.get("dst_size") or 0, e.get("crate", ""),
                                           "ya no está en los cajones"))
    # avisos
    info = drive_info(usb_root)
    fs = info["fs"]
    if fs == "NTFS":
        plan.warnings.append("El USB está en NTFS: los CDJ de Pioneer no lo leen. Formatéalo en FAT32 "
                             "(o exFAT si tu equipo lo admite).")
    elif fs and fs not in prof.fs_ok:
        if fs in prof.fs_maybe:
            plan.warnings.append(f"El USB está en {fs}: este equipo puede no leerlo según su firmware. "
                                 "FAT32 es lo más seguro.")
        else:
            plan.warnings.append(f"El USB está en {fs} y este equipo necesita FAT32.")
    if fs in ("FAT32", "FAT"):
        big = [a for a in plan.actions if a.kind in ("copy", "convert") and a.size >= 4 * 1024 ** 3]
        if big:
            plan.warnings.append(f"{len(big)} archivo(s) pasan de 4 GB y no caben en FAT32.")
    need = plan.need_bytes - (plan.freed_bytes if opts.remove_old else 0)
    if info["free"] and need > info["free"]:
        plan.warnings.append(f"No cabe: hacen falta {need / 1024 ** 3:.1f} GB y hay {info['free'] / 1024 ** 3:.1f} GB "
                             "libres.".replace(".", ","))
    if no_bpm:
        plan.warnings.append(f"{no_bpm} canción(es) sin analizar: irán sin BPM ni tono en el nombre y las etiquetas.")
    return plan


# ---------------------------------------------------------------------------
# Conversión y etiquetas
# ---------------------------------------------------------------------------
def convert(src: str, dst: str, target: str, out_sr: int, bits: int = 16) -> None:
    """Convierte con PyAV (FFmpeg). Escribe en un temporal y lo renombra al final."""
    import av
    tmp = dst + ".cajon-parcial"
    fmt = TARGETS[target][1]
    codec = {"aiff": "pcm_s24be" if bits >= 24 else "pcm_s16be",
             "wav": "pcm_s24le" if bits >= 24 else "pcm_s16le", "mp3": "libmp3lame"}[target]
    try:
        with av.open(lp(src)) as inp:
            ist = inp.streams.audio[0]
            ch = ist.codec_context.channels or 2
            layout = "mono" if ch == 1 else "stereo"
            with av.open(lp(tmp), "w", format=fmt) as out:
                ost = out.add_stream(codec, rate=out_sr)
                ost.layout = layout
                if target == "mp3":
                    ost.bit_rate = 320_000
                rs = av.AudioResampler(format=ost.codec_context.format.name, layout=layout, rate=out_sr)
                for frame in inp.decode(ist):
                    for f in rs.resample(frame):
                        f.pts = None
                        for pkt in ost.encode(f):
                            out.mux(pkt)
                for f in rs.resample(None):
                    f.pts = None
                    for pkt in ost.encode(f):
                        out.mux(pkt)
                for pkt in ost.encode(None):
                    out.mux(pkt)
        os.replace(lp(tmp), lp(dst))
    except BaseException:
        try:
            if os.path.exists(lp(tmp)):
                os.remove(lp(tmp))
        except OSError:
            pass
        raise


def read_cover(path: str) -> tuple[str, bytes] | None:
    try:
        import mutagen
        f = mutagen.File(lp(path))
    except Exception:
        return None
    if f is None:
        return None
    pics = getattr(f, "pictures", None)
    if pics:
        return pics[0].mime or "image/jpeg", pics[0].data
    tags = getattr(f, "tags", None)
    if tags is None:
        return None
    try:
        if hasattr(tags, "getall"):
            ap = tags.getall("APIC")
            if ap:
                return ap[0].mime or "image/jpeg", ap[0].data
        if "covr" in tags and tags["covr"]:
            c = tags["covr"][0]
            return ("image/png" if getattr(c, "imageformat", 0) == 14 else "image/jpeg"), bytes(c)
    except Exception:
        return None
    return None


def write_tags(path: str, t: Track, info: dict, cover: tuple[str, bytes] | None = None) -> None:
    """Etiquetas DJ en la copia del USB: título, artista, álbum, género, año, BPM y tono."""
    import mutagen
    from mutagen.id3 import APIC, ID3, TALB, TBPM, TCON, TDRC, TIT2, TKEY, TPE1, TRCK
    ext = os.path.splitext(path)[1].lower()
    bpm = info.get("bpm")
    key = info.get("keyname") or ""
    vals = {"title": t.title or t.stem, "artist": t.artist, "album": t.album, "genre": t.genre,
            "year": (t.year or "")[:4], "track": t.track}
    if ext in (".mp3", ".aiff", ".aif", ".wav"):
        if ext == ".mp3":
            try:
                id3 = ID3(lp(path))
            except Exception:
                id3 = ID3()
            target = id3
        else:
            f = mutagen.File(lp(path))
            if f.tags is None:
                f.add_tags()
            target = f.tags
        for frame, v in ((TIT2, vals["title"]), (TPE1, vals["artist"]), (TALB, vals["album"]),
                         (TCON, vals["genre"]), (TDRC, vals["year"]), (TRCK, vals["track"])):
            if v:
                target.setall(frame.__name__, [frame(encoding=3, text=[str(v)])])
        if bpm:
            target.setall("TBPM", [TBPM(encoding=3, text=[str(int(round(float(bpm))))])])
        if key:
            target.setall("TKEY", [TKEY(encoding=3, text=[key])])
        if cover and not target.getall("APIC"):
            target.add(APIC(encoding=3, mime=cover[0], type=3, desc="Cover", data=cover[1]))
        if ext == ".mp3":
            target.save(lp(path))
        else:
            f.save()
    elif ext == ".flac":
        from mutagen.flac import FLAC
        f = FLAC(lp(path))
        if bpm:
            f["bpm"] = str(int(round(float(bpm))))
        if key:
            f["initialkey"] = key
        f.save()
    elif ext in (".m4a", ".aac"):
        from mutagen.mp4 import MP4, MP4FreeForm
        f = MP4(lp(path))
        if bpm:
            f["tmpo"] = [int(round(float(bpm)))]
        if key:
            f["----:com.apple.iTunes:initialkey"] = [MP4FreeForm(key.encode())]
        f.save()


# ---------------------------------------------------------------------------
# Ejecución
# ---------------------------------------------------------------------------
@dataclass
class SyncResult:
    copied: int = 0
    converted: int = 0
    deleted: int = 0
    skipped: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)
    checked: int = 0
    seconds: float = 0.0
    cancelled: bool = False


def _verify(src: str, dst: str, kind: str) -> str:
    """'' si está bien, o el problema."""
    if not os.path.exists(lp(dst)) or os.path.getsize(lp(dst)) == 0:
        return "el archivo no se ha escrito"
    if kind == "convert":
        from .decode import probe
        a, b = probe(src), probe(dst)
        if not b:
            return "la conversión no se puede leer"
        if a.get("duration") and abs(a["duration"] - b.get("duration", 0)) > 1.5:
            return "la conversión no dura lo mismo que el original"
    return ""


def run_sync(plan: SyncPlan, rows: dict[str, dict], progress: Progress | None = None,
             cancel: threading.Event | None = None, marks: dict | None = None) -> SyncResult:
    t0 = time.time()
    res = SyncResult()
    m = plan.manifest
    m["profile"] = plan.profile.key
    files = m.setdefault("files", {})
    work = [a for a in plan.actions if a.kind != "skip"]
    res.skipped = len(plan.actions) - len(work)
    total = len(work)
    try:
        for n, a in enumerate(work, 1):
            if cancel is not None and cancel.is_set():
                res.cancelled = True
                break
            if progress:
                verb = {"copy": "Copiando", "convert": "Convirtiendo", "delete": "Quitando"}[a.kind]
                progress(f"{verb} {os.path.basename(a.dst)}", n - 1, total)
            try:
                if a.kind == "delete":
                    os.remove(lp(a.dst))
                    files.pop(a.rel, None)
                    d = os.path.dirname(a.dst)
                    while os.path.normcase(d) != os.path.normcase(plan.base) and os.path.isdir(lp(d)) \
                            and not os.listdir(lp(d)):
                        os.rmdir(lp(d))
                        d = os.path.dirname(d)
                    res.deleted += 1
                    continue
                os.makedirs(lp(os.path.dirname(a.dst)), exist_ok=True)
                t = a.track
                i = rows.get(os.path.normcase(a.src)) or {}
                if a.kind == "convert":
                    target = os.path.splitext(a.dst)[1].lower().lstrip(".")
                    target = "aiff" if target in ("aiff", "aif") else target
                    convert(a.src, a.dst, target, a.out_sr or 44100, a.out_bits)
                    if plan.opts.write_tags and t is not None:
                        write_tags(a.dst, t, i, read_cover(a.src))
                    res.converted += 1
                else:
                    copy_verify(a.src, a.dst)
                    if plan.opts.write_tags and t is not None and (i.get("bpm") or i.get("keyname")):
                        try:
                            write_tags(a.dst, t, i)
                        except Exception:
                            pass  # la copia vale igual; solo faltan las etiquetas extra
                    res.copied += 1
                problem = _verify(a.src, a.dst, a.kind)
                res.checked += 1
                if problem:
                    res.errors.append((a.src, problem))
                    continue
                files[a.rel] = {"src": a.src, "size": t.size if t else 0, "mtime": t.mtime if t else 0,
                                "dst_size": os.path.getsize(lp(a.dst)), "crate": a.crate, "kind": a.kind}
            except Exception as e:  # archivo roto, USB lleno, desconectado...
                res.errors.append((a.src or a.dst, str(e)[:200]))
            if n % 20 == 0:
                save_manifest(plan.base, m)
        m["synced"] = time.time()
        save_manifest(plan.base, m)
        _write_extras(plan, rows, marks)
    finally:
        res.seconds = round(time.time() - t0, 1)
    if progress:
        progress("Listo", total, total)
    return res


def _write_extras(plan: SyncPlan, rows: dict[str, dict], marks: dict | None = None) -> None:
    usb_crates = []
    usb_rows: dict[str, dict] = {}
    usb_marks: dict = {}
    marks = marks or {}
    files = plan.manifest.get("files", {})
    for folders, name, entries in plan.crates:
        present = []
        for t, rel in entries:
            if rel not in files:
                continue
            dst = os.path.join(plan.base, rel)
            ut = replace(t, path=dst, dir=os.path.dirname(dst), name=os.path.basename(dst),
                         ext=os.path.splitext(dst)[1].lower(), size=files[rel].get("dst_size") or t.size)
            usb_rows[os.path.normcase(dst)] = rows.get(os.path.normcase(t.path)) or {}
            if os.path.normcase(t.path) in marks:  # grid y cues de la original
                usb_marks[os.path.normcase(dst)] = marks[os.path.normcase(t.path)]
            present.append(ut)
        if present:
            usb_crates.append((folders, name, present))
            if plan.opts.playlists:
                d = os.path.dirname(present[0].path)
                lines = ["#EXTM3U"]
                for ut in present:
                    i = usb_rows[os.path.normcase(ut.path)]
                    lines.append(f"#EXTINF:{int(i.get('duration') or ut.duration or 0)},"
                                 + " - ".join(x for x in (ut.artist, ut.title or ut.stem) if x))
                    lines.append(os.path.basename(ut.path))
                try:
                    with open(lp(os.path.join(d, N.safe_filename(name) + ".m3u8")), "w", encoding="utf-8",
                              newline="\n") as fh:
                        fh.write("\n".join(lines) + "\n")
                except OSError:
                    pass
    if plan.opts.rekordbox and usb_crates:
        try:
            with open(lp(os.path.join(plan.base, "rekordbox.xml")), "w", encoding="utf-8") as fh:
                fh.write(rekordbox_xml(usb_crates, usb_rows, "Cajón USB", marks=usb_marks))
        except OSError:
            pass
