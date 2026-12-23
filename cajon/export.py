"""Exportar cajones al software de DJ y volcarlos a carpetas (o a un USB).

- Rekordbox: XML (Preferencias → Avanzado → Base de datos → rekordbox xml).
- Traktor: NML (Explorador → Import Collection / arrastrar el .nml).
- Serato: archivos .crate en la carpeta _Serato_ (aparecen como crates «Cajón» al abrir Serato).
- M3U8: listas universales (VirtualDJ, Engine DJ, djay, foobar…).
"""
from __future__ import annotations

import os
import struct
import time
import uuid
from urllib.parse import quote
from xml.sax.saxutils import quoteattr

from . import VERSION
from . import musicinfo as MI
from . import normalize as N
from .models import AUDIO_EXT, Track
from .mover import Op, Plan, same_content

KIND = {".mp3": "MP3 File", ".flac": "FLAC File", ".wav": "WAV File", ".aiff": "AIFF File", ".aif": "AIFF File",
        ".m4a": "M4A File", ".aac": "M4A File", ".ogg": "OGG File", ".opus": "OPUS File", ".alac": "M4A File"}

# cajón exportable: (ruta de carpetas, nombre, pistas)
Crate = tuple[list[str], str, list[Track]]


def _info(rows: dict[str, dict], t: Track) -> dict:
    return rows.get(os.path.normcase(t.path)) or {}


def _bpm(i: dict) -> float:
    return float(i.get("bpm") or 0)


def _rgb(hexcolor: str) -> tuple[int, int, int]:
    h = (hexcolor or "#E62828").lstrip("#")
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except (ValueError, IndexError):
        return 230, 40, 40


# ---------------------------------------------------------------------------
# Rekordbox XML
# ---------------------------------------------------------------------------
def rekordbox_location(path: str) -> str:
    p = os.path.abspath(path).replace("\\", "/")
    return "file://localhost/" + quote(p, safe="/:")


def rekordbox_xml(crates: list[Crate], rows: dict[str, dict], root_name: str = "Cajón", marks: dict | None = None
                  ) -> str:
    """marks: {ruta normalizada: (Grid, [Cue])} de cues.load_marks → grid (TEMPO) y cues (POSITION_MARK)."""
    marks = marks or {}
    ids: dict[str, int] = {}
    tracks: list[Track] = []
    for _f, _n, ts in crates:
        for t in ts:
            k = os.path.normcase(t.path)
            if k not in ids:
                ids[k] = len(ids) + 1
                tracks.append(t)
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<DJ_PLAYLISTS Version="1.0.0">',
           f'  <PRODUCT Name="Cajón" Version="{VERSION}" Company="corsa"/>', f'  <COLLECTION Entries="{len(tracks)}">']
    for t in tracks:
        i = _info(rows, t)
        grid, cues = marks.get(os.path.normcase(t.path), (None, []))
        a = {
            "TrackID": ids[os.path.normcase(t.path)], "Name": t.title or t.stem, "Artist": t.artist,
            "Album": t.album, "Genre": t.genre, "Kind": KIND.get(t.ext.lower(), "MP3 File"), "Size": t.size,
            "TotalTime": int(i.get("duration") or t.duration or 0), "Year": (t.year or "")[:4],
            "AverageBpm": f"{grid.bpm if grid else _bpm(i):.2f}", "BitRate": t.bitrate or "",
            "SampleRate": i.get("sr") or "",
            "Tonality": i.get("keyname") or "", "Comments": f"{i.get('camelot') or ''} · Cajón".strip(" ·"),
            "Location": rekordbox_location(t.path),
        }
        attrs = " ".join(f"{k}={quoteattr(str(v))}" for k, v in a.items())
        if not grid and not cues:
            out.append(f"    <TRACK {attrs}/>")
            continue
        out.append(f"    <TRACK {attrs}>")
        if grid:
            g = grid.normalized()
            out.append(f'      <TEMPO Inizio="{g.offset:.3f}" Bpm="{g.bpm:.2f}" Metro="4/4" Battito="1"/>')
        for c in cues:
            r, gg, b = _rgb(c.color)
            col = f' Red="{r}" Green="{gg}" Blue="{b}"' if c.is_hot else ""
            out.append(f'      <POSITION_MARK Name={quoteattr(c.name)} Type="0" Start="{c.pos:.3f}" '
                       f'Num="{c.slot if c.is_hot else -1}"{col}/>')
        out.append("    </TRACK>")
    out.append("  </COLLECTION>")
    out.append("  <PLAYLISTS>")

    # árbol de carpetas
    tree: dict = {}
    for folders, name, ts in crates:
        node = tree
        for f in folders:
            node = node.setdefault(("F", f), {})
        node[("P", name)] = ts

    def emit(node: dict, depth: int):
        pad = "  " * depth
        for (kind, name), val in node.items():
            if kind == "F":
                out.append(f'{pad}<NODE Type="0" Name={quoteattr(name)} Count="{len(val)}">')
                emit(val, depth + 1)
                out.append(f"{pad}</NODE>")
            else:
                out.append(f'{pad}<NODE Name={quoteattr(name)} Type="1" KeyType="0" Entries="{len(val)}">')
                for t in val:
                    out.append(f'{pad}  <TRACK Key="{ids[os.path.normcase(t.path)]}"/>')
                out.append(f"{pad}</NODE>")

    out.append(f'    <NODE Type="0" Name="ROOT" Count="1">')
    out.append(f'      <NODE Type="0" Name={quoteattr(root_name)} Count="{len(tree)}">')
    emit(tree, 4)
    out.append("      </NODE>")
    out.append("    </NODE>")
    out.append("  </PLAYLISTS>")
    out.append("</DJ_PLAYLISTS>")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# Traktor NML
# ---------------------------------------------------------------------------
def _traktor_parts(path: str) -> tuple[str, str, str]:
    p = os.path.abspath(path)
    drive, rest = os.path.splitdrive(p)
    d, f = os.path.split(rest)
    dir_ = "/:" + "/:".join(x for x in d.replace("\\", "/").split("/") if x) + "/:"
    return drive, dir_, f


def traktor_nml(crates: list[Crate], rows: dict[str, dict], root_name: str = "Cajón", marks: dict | None = None
                ) -> str:
    """marks: {ruta normalizada: (Grid, [Cue])} → marcador de grid (TYPE 4) y cues (TYPE 0, con su hot cue)."""
    marks = marks or {}
    seen: dict[str, Track] = {}
    for _f, _n, ts in crates:
        for t in ts:
            seen.setdefault(os.path.normcase(t.path), t)
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="no" ?>', '<NML VERSION="19">',
           '<HEAD COMPANY="www.native-instruments.com" PROGRAM="Traktor"></HEAD>',
           '<MUSICFOLDERS></MUSICFOLDERS>', f'<COLLECTION ENTRIES="{len(seen)}">']
    keys = {}
    for k, t in seen.items():
        i = _info(rows, t)
        vol, dir_, f = _traktor_parts(t.path)
        keys[k] = f"{vol}{dir_}{f}"
        out.append(f"<ENTRY TITLE={quoteattr(t.title or t.stem)} ARTIST={quoteattr(t.artist)}>")
        out.append(f"<LOCATION DIR={quoteattr(dir_)} FILE={quoteattr(f)} VOLUME={quoteattr(vol)} VOLUMEID=\"\"></LOCATION>")
        out.append(f"<ALBUM TITLE={quoteattr(t.album)}></ALBUM>")
        out.append(f"<INFO GENRE={quoteattr(t.genre)} PLAYTIME=\"{int(i.get('duration') or t.duration or 0)}\" "
                   f"KEY={quoteattr(i.get('camelot') or '')} COMMENT=\"Cajón\"></INFO>")
        grid, cues = marks.get(k, (None, []))
        bpm = grid.bpm if grid else _bpm(i)
        if bpm:
            out.append(f'<TEMPO BPM="{bpm:.6f}" BPM_QUALITY="100.000000"></TEMPO>')
        kn = i.get("keyname")
        if kn in MI.TRAKTOR_KEY:
            out.append(f'<MUSICAL_KEY VALUE="{MI.TRAKTOR_KEY[kn]}"></MUSICAL_KEY>')
        order = 0
        if grid:
            g = grid.normalized()
            out.append(f'<CUE_V2 NAME="AutoGrid" DISPL_ORDER="0" TYPE="4" START="{g.offset * 1000:.6f}" '
                       'LEN="0.000000" REPEATS="-1" HOTCUE="-1"></CUE_V2>')
            order = 1
        for c in cues:
            out.append(f'<CUE_V2 NAME={quoteattr(c.name)} DISPL_ORDER="{order}" TYPE="0" START="{c.pos * 1000:.6f}" '
                       f'LEN="0.000000" REPEATS="-1" HOTCUE="{c.slot if c.is_hot else -1}"></CUE_V2>')
            order += 1
        out.append("</ENTRY>")
    out.append("</COLLECTION>")
    out.append("<SETS ENTRIES=\"0\"></SETS>")
    tree: dict = {}
    for folders, name, ts in crates:
        node = tree
        for f in folders:
            node = node.setdefault(("F", f), {})
        node[("P", name)] = ts

    def emit(node: dict):
        out.append(f'<SUBNODES COUNT="{len(node)}">')
        for (kind, name), val in node.items():
            if kind == "F":
                out.append(f'<NODE TYPE="FOLDER" NAME={quoteattr(name)}>')
                emit(val)
                out.append("</NODE>")
            else:
                out.append(f'<NODE TYPE="PLAYLIST" NAME={quoteattr(name)}>')
                out.append(f'<PLAYLIST ENTRIES="{len(val)}" TYPE="LIST" UUID="{uuid.uuid4().hex}">')
                for t in val:
                    out.append(f'<ENTRY><PRIMARYKEY TYPE="TRACK" KEY={quoteattr(keys[os.path.normcase(t.path)])}>'
                               "</PRIMARYKEY></ENTRY>")
                out.append("</PLAYLIST></NODE>")
        out.append("</SUBNODES>")

    out.append('<PLAYLISTS><NODE TYPE="FOLDER" NAME="$ROOT">')
    out.append('<SUBNODES COUNT="1">')
    out.append(f'<NODE TYPE="FOLDER" NAME={quoteattr(root_name)}>')
    emit(tree)
    out.append("</NODE></SUBNODES></NODE></PLAYLISTS>")
    out.append("</NML>")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# Serato (.crate)
# ---------------------------------------------------------------------------
def _tag(name: str, payload: bytes) -> bytes:
    return name.encode("ascii") + struct.pack(">I", len(payload)) + payload


def serato_crate_bytes(paths: list[str]) -> bytes:
    data = _tag("vrsn", "1.0/Serato ScratchLive Crate".encode("utf-16-be"))
    for p in paths:
        rel = os.path.splitdrive(os.path.abspath(p))[1].lstrip("\\/").replace("\\", "/")
        data += _tag("otrk", _tag("ptrk", rel.encode("utf-16-be")))
    return data


def serato_dir_for(path: str) -> str:
    """Serato guarda los crates de cada disco en <disco>\\_Serato_ (el del sistema en Música\\_Serato_)."""
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    sysdrive = os.path.splitdrive(os.path.expanduser("~"))[0]
    if drive.lower() == sysdrive.lower():
        return os.path.join(os.path.expanduser("~"), "Music", "_Serato_")
    return os.path.join(drive + os.sep, "_Serato_")


def write_serato(crates: list[Crate], root_name: str = "Cajón") -> list[str]:
    written = []
    for folders, name, ts in crates:
        by_drive: dict[str, list[str]] = {}
        for t in ts:
            by_drive.setdefault(serato_dir_for(t.path), []).append(t.path)
        parts = [root_name] + folders + [name]
        fname = "%%".join(N.safe_filename(x).replace("%%", "%") for x in parts) + ".crate"
        for sdir, paths in by_drive.items():
            sub = os.path.join(sdir, "Subcrates")
            os.makedirs(sub, exist_ok=True)
            p = os.path.join(sub, fname)
            with open(p, "wb") as fh:
                fh.write(serato_crate_bytes(paths))
            written.append(p)
    return written


# ---------------------------------------------------------------------------
# M3U8
# ---------------------------------------------------------------------------
def m3u8(tracks: list[Track], rows: dict[str, dict], relative_to: str | None = None) -> str:
    lines = ["#EXTM3U"]
    for t in tracks:
        i = _info(rows, t)
        dur = int(i.get("duration") or t.duration or 0)
        label = " - ".join(x for x in (t.artist, t.title or t.stem) if x)
        lines.append(f"#EXTINF:{dur},{label}")
        p = os.path.relpath(t.path, relative_to) if relative_to else t.path
        lines.append(p)
    return "\n".join(lines) + "\n"


def write_m3u(crates: list[Crate], rows: dict[str, dict], dest: str) -> list[str]:
    written = []
    for folders, name, ts in crates:
        d = os.path.join(dest, *[N.safe_filename(f) for f in folders])
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, N.safe_filename(name) + ".m3u8")
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(m3u8(ts, rows))
        written.append(p)
    return written


# ---------------------------------------------------------------------------
# Volcar a carpetas (USB, disco...)
# ---------------------------------------------------------------------------
def dj_filename(t: Track, i: dict, prefix: bool) -> str:
    if not prefix:
        return t.name
    bpm = _bpm(i)
    cam = i.get("camelot") or ""
    head = " ".join(x for x in (f"{bpm:.0f}" if bpm else "", cam) if x)
    body = " - ".join(x for x in (t.artist, t.title) if x) or t.stem
    return N.safe_filename(f"{head} - {body}" if head else body) + t.ext.lower()


def folder_plan(crates: list[Crate], rows: dict[str, dict], dest: str, prefix: bool = False,
                with_playlist: bool = True, mode: str = "copy") -> tuple[Plan, list[tuple[str, str]]]:
    """Copia cada cajón a dest\\<carpeta>\\<cajón>\\. Devuelve el plan (para el historial/deshacer)
    y las listas M3U8 a escribir después (ruta, contenido)."""
    dest = os.path.normpath(os.path.abspath(dest))
    plan = Plan(dest, mode, "crates")
    playlists: list[tuple[str, str]] = []
    taken: set[str] = set()
    for folders, name, ts in crates:
        d = os.path.join(dest, *[N.safe_filename(f) for f in folders], N.safe_filename(name))
        dst_tracks = []
        for t in ts:
            if os.path.splitext(t.path)[1].lower() not in AUDIO_EXT or not os.path.exists(t.path):
                plan.skipped.append((t.path, "no se encuentra"))
                continue
            dst = os.path.join(d, dj_filename(t, _info(rows, t), prefix))
            base, ext = os.path.splitext(dst)
            n = 2
            while os.path.normcase(dst) in taken:
                dst = f"{base} ({n}){ext}"
                n += 1
            taken.add(os.path.normcase(dst))
            conflict = ""
            if os.path.exists(dst):
                conflict = "same" if same_content(t.path, dst) else "differ"
            plan.ops.append(Op("file", t.path, dst, t.size, 1, 0, conflict, True))
            dst_tracks.append((t, dst))
        if with_playlist and dst_tracks:
            lines = ["#EXTM3U"]
            for t, dst in dst_tracks:
                i = _info(rows, t)
                lines.append(f"#EXTINF:{int(i.get('duration') or t.duration or 0)},"
                             + " - ".join(x for x in (t.artist, t.title or t.stem) if x))
                lines.append(os.path.basename(dst))
            playlists.append((os.path.join(d, N.safe_filename(name) + ".m3u8"), "\n".join(lines) + "\n"))
    return plan, playlists
