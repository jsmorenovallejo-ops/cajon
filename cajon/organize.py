"""Ordenar una carpeta entera por artista: cada artista a su carpeta, álbumes enteros, recopilatorios juntos.

Se apoya en las mismas piezas que el barrido (unidades por álbum, plan, ejecución con historial),
así que tiene simulación, conflictos y Ctrl+Z igual que el resto.
"""
from __future__ import annotations

import os
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from . import normalize as N
from .matcher import Catalog, FileMatch, Query, SweepResult
from .models import Track
from .mover import Plan, Unit, build_units, plan_units
from .paths import is_within

VARIOUS = "Varios artistas"


def tracks_in(cat: Catalog, folder: str) -> list[Track]:
    return [t for t in cat.audio if is_within(t.path, folder)]


def primary_artist(t: Track) -> str:
    """El artista principal de una pista: etiqueta (sin feat./&), si no, el nombre del archivo o de la carpeta."""
    a = N.clean_tag(t.albumartist) or N.clean_tag(t.artist)
    if not a:
        a, _ = N.parse_artist_title(t.stem)
    if not a:
        fa, _ = N.parse_folder(os.path.basename(t.dir))
        a = fa or ""
    if not a:
        return ""
    parts = N.split_credits(a)
    return N.clean_spaces(parts[0][0]) if parts else N.clean_spaces(a)


@dataclass
class ArtistGroup:
    name: str
    tracks: list[Track]
    units: list[Unit] = field(default_factory=list)
    enabled: bool = True


@dataclass
class FolderPlan:
    folder: str
    dest: str
    groups: list[ArtistGroup]
    unassigned: list[Track]
    plan: Plan | None = None


def group_by_artist(cat: Catalog, folder: str) -> tuple[list[ArtistGroup], list[Track]]:
    tracks = tracks_in(cat, folder)
    by_dir: dict[str, list[Track]] = defaultdict(list)
    for t in tracks:
        d = t.dir
        if N.is_disc_folder(os.path.basename(d)):
            d = os.path.dirname(d)
        by_dir[d].append(t)
    assign: dict[int, str] = {}
    for d, ts in by_dir.items():
        if os.path.normcase(d) == os.path.normcase(folder):
            for t in ts:  # sueltos en la carpeta de arriba: uno a uno
                assign[t.id] = primary_artist(t)
            continue
        arts = Counter(N.artist_key(primary_artist(t)) for t in ts)
        arts.pop("", None)
        album = Counter(t.album for t in ts if t.album)
        various_tag = any(N.fold(t.albumartist).strip() in ("various artists", "various", "va", "varios artistas")
                          for t in ts)
        if len(ts) >= 3 and (various_tag or (len(arts) >= 3 and album and album.most_common(1)[0][1] >= len(ts) * 0.6)):
            for t in ts:  # recopilatorio: el disco no se separa
                assign[t.id] = VARIOUS
            continue
        for t in ts:
            assign[t.id] = primary_artist(t)
    names: dict[str, Counter] = defaultdict(Counter)
    members: dict[str, list[Track]] = defaultdict(list)
    unassigned = []
    for t in tracks:
        a = assign.get(t.id, "")
        if not a:
            unassigned.append(t)
            continue
        k = VARIOUS if a == VARIOUS else N.artist_key(a)
        names[k][a] += 1
        members[k].append(t)
    # erratas («Burrial») con el artista parecido más grande; «Burial Hex» no se parece lo bastante
    from rapidfuzz import fuzz
    keys = sorted(members, key=lambda k: -len(members[k]))
    for i, small in enumerate(reversed(keys)):
        if small == VARIOUS or len(small) < 5 or small not in members:
            continue
        for big in keys:
            if big == small or big == VARIOUS or big not in members or len(members[big]) < len(members[small]):
                continue
            if len(big) >= 5 and fuzz.ratio(small, big) >= 90:
                members[big].extend(members.pop(small))
                names[big].update(names.pop(small))
                break
    groups = [ArtistGroup(names[k].most_common(1)[0][0], ts) for k, ts in members.items()]
    groups.sort(key=lambda g: (-len(g.tracks), g.name.lower()))
    return groups, unassigned


def make_plan(cat: Catalog, folder: str, dest: str, groups: list[ArtistGroup], mode: str = "move",
              structure: str = "keep", template: str = "", stable_seconds: int = 60,
              protected: set[str] | None = None) -> Plan:
    """Un único plan (un único Ctrl+Z) con cada artista en dest\\<Artista>\\."""
    protected = set(protected or set()) | {os.path.normcase(os.path.normpath(folder))}
    dest = os.path.normpath(os.path.abspath(dest))
    total = Plan(dest, mode, structure)
    claimed: set[str] = set()
    for g in groups:
        g.units = []
        if not g.enabled:
            continue
        q = Query(g.name)
        ms = [FileMatch(t, 100, "exact", "tag", g.name, "principal", ["artista de la carpeta"], False)
              for t in g.tracks if os.path.normcase(t.path) not in claimed]
        if not ms:
            continue
        res = SweepResult(q, ms, [], 0.0)
        units = build_units(cat, res, protected)
        # una carpeta-álbum solo se mueve entera si todas sus pistas son de este artista
        units = [u for u in units if u.kind == "file" or len(u.matches) >= u.total_audio * 0.8]
        g.units = units
        sub = plan_units(cat, units, os.path.join(dest, N.safe_filename(g.name)), mode, structure, template,
                         g.name, stable_seconds)
        total.ops.extend(sub.ops)
        total.skipped.extend(sub.skipped)
        total.trees.extend(sub.trees)
        for t in g.tracks:
            claimed.add(os.path.normcase(t.path))
    return total
