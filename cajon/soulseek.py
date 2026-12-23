"""Soulseek: detección de carpetas, bandeja de entrada y reglas automáticas."""
from __future__ import annotations

import ast
import configparser
import os
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

from . import normalize as N
from .db import DB
from .matcher import Catalog, Query, SweepResult
from .models import Track
from .mover import ExecResult, build_units, execute, plan_units
from .paths import is_within
from .settings import Settings

AUTO_MIN_SCORE = 80  # "Artista - Título" en el nombre de archivo ya cuenta; erratas y remixes no


def detect() -> dict:
    """Busca la configuración de Nicotine+ o las carpetas por defecto de SoulseekQt."""
    found = {"client": "", "inbox": "", "incomplete": "", "shared": []}
    appdata = os.environ.get("APPDATA", "")
    local = os.environ.get("LOCALAPPDATA", "")
    for cfg in (os.path.join(appdata, "nicotine", "config", "config"),
                os.path.join(local, "nicotine", "config", "config")):
        if not os.path.isfile(cfg):
            continue
        try:
            cp = configparser.RawConfigParser(strict=False)
            cp.read(cfg, encoding="utf-8")
            if cp.has_section("transfers"):
                dl = cp.get("transfers", "downloaddir", fallback="").strip()
                inc = cp.get("transfers", "incompletedir", fallback="").strip()
                shared_raw = cp.get("transfers", "shared", fallback="[]")
                shared = []
                try:
                    for item in ast.literal_eval(shared_raw):
                        p = item[1] if isinstance(item, (list, tuple)) and len(item) > 1 else item
                        if isinstance(p, str):
                            shared.append(p)
                except (ValueError, SyntaxError):
                    pass
                if dl and os.path.isdir(dl):
                    found.update(client="Nicotine+", inbox=dl, incomplete=inc if os.path.isdir(inc) else "",
                                 shared=[s for s in shared if os.path.isdir(s)])
                    return found
        except (OSError, configparser.Error):
            continue
    home = os.path.expanduser("~")
    for base in (os.path.join(home, "Documents", "Soulseek Downloads"),
                 os.path.join(home, "Documentos", "Soulseek Downloads"),
                 os.path.join(home, "Downloads", "Soulseek Downloads")):
        comp = os.path.join(base, "complete")
        if os.path.isdir(comp):
            inc = os.path.join(base, "incomplete")
            found.update(client="SoulseekQt", inbox=comp, incomplete=inc if os.path.isdir(inc) else "")
            return found
    return found


@dataclass
class InboxItem:
    path: str
    rel: str
    tracks: list[Track]
    artist: str
    rule: dict | None
    recent: bool
    is_folder: bool
    extra: int = 0


def _artist_guess(t: Track, cat: Catalog) -> str:
    a = N.clean_tag(t.artist) or N.clean_tag(t.albumartist)
    if a:
        return a
    ap, _ = N.parse_artist_title(t.stem)
    if ap:
        return ap
    for f in cat.folder_chain(t):
        if f.artist_part:
            return f.artist_part
    return ""


def rule_hits(cat: Catalog, rules: list[dict], aliases_for: Callable[[str], list[str]], inbox_ids: set[int],
              fuzzy: int = 85) -> dict[int, dict]:
    """track_id -> regla, solo coincidencias claras (>= AUTO_MIN_SCORE)."""
    hits: dict[int, dict] = {}
    for r in rules:
        q = Query(r["artist"], aliases_for(r["artist"]), fuzzy, include_collabs=bool(r["include_collabs"]))
        res = cat.sweep(q, restrict=inbox_ids)
        for m in res.matches:
            if m.score < AUTO_MIN_SCORE or m.label == "¿otro artista?":
                continue
            if not r["include_collabs"] and m.collab:
                continue
            hits.setdefault(m.track.id, r)
    return hits


def inbox_items(cat: Catalog, inbox_dir: str, rules: list[dict], aliases_for: Callable[[str], list[str]],
                stable_seconds: int = 60, fuzzy: int = 85) -> list[InboxItem]:
    if not inbox_dir:
        return []
    tracks = [t for t in cat.audio if is_within(t.path, inbox_dir)]
    if not tracks:
        return []
    hits = rule_hits(cat, rules, aliases_for, {t.id for t in tracks}, fuzzy)
    now = time.time()

    by_dir: dict[str, list[Track]] = {}
    for t in tracks:
        d = t.dir
        if N.is_disc_folder(os.path.basename(d)):
            d = os.path.dirname(d)
        by_dir.setdefault(d, []).append(t)

    items: list[InboxItem] = []
    for d, ts in by_dir.items():
        guesses = Counter(N.artist_key(_artist_guess(t, cat)) for t in ts)
        loose = os.path.normcase(d) == os.path.normcase(os.path.normpath(inbox_dir))
        mixed = len([g for g in guesses if g]) >= 3 and guesses.most_common(1)[0][1] < len(ts) * 0.6
        groups = [[t] for t in ts] if (loose or mixed) else [ts]
        for g in groups:
            names = Counter(_artist_guess(t, cat) for t in g)
            artist = names.most_common(1)[0][0] if names else ""
            rc = Counter(hits[t.id]["id"] for t in g if t.id in hits)
            rule = None
            if rc:
                rid, n = rc.most_common(1)[0]
                if n >= len(g) / 2:
                    rule = next(r for r in rules if r["id"] == rid)
            path = d if len(groups) == 1 else g[0].path
            items.append(InboxItem(
                path=path, rel=os.path.relpath(path, inbox_dir), tracks=g, artist=artist, rule=rule,
                recent=any(now - t.mtime < stable_seconds for t in g), is_folder=len(groups) == 1,
            ))
    items.sort(key=lambda i: (i.rule is None, i.rel.lower()))
    return items


@dataclass
class RuleRun:
    rule: dict
    result: ExecResult


def apply_rules(db: DB, cat: Catalog, settings: Settings, rules: list[dict],
                aliases_for: Callable[[str], list[str]], protected: set[str],
                root_for: Callable[[str], str | None] | None = None, only_auto: bool = False,
                progress=None, cancel: threading.Event | None = None,
                skip_paths: set[str] | None = None) -> list[RuleRun]:
    """skip_paths: rutas (normcase) que no se mueven, p. ej. archivos detectados como falsos."""
    skip_paths = skip_paths or set()
    inbox = settings.inbox_dir
    if not inbox:
        return []
    inbox_ids = {t.id for t in cat.audio if is_within(t.path, inbox)}
    done_paths: set[str] = set()
    out: list[RuleRun] = []
    policy = settings.conflict if settings.conflict != "ask" else "skip"
    for r in rules:
        if only_auto and not r["auto_inbox"]:
            continue
        if cancel is not None and cancel.is_set():
            break
        q = Query(r["artist"], aliases_for(r["artist"]), settings.fuzzy_threshold,
                  include_collabs=bool(r["include_collabs"]))
        res = cat.sweep(q, restrict=inbox_ids)
        keep = [m for m in res.matches
                if m.score >= AUTO_MIN_SCORE and m.label != "¿otro artista?"
                and (r["include_collabs"] or not m.collab)
                and os.path.normcase(m.track.path) not in done_paths
                and os.path.normcase(m.track.path) not in skip_paths
                and os.path.exists(m.track.path)]
        if not keep:
            continue
        sub = SweepResult(q, keep, res.variants, 0.0)
        units = build_units(cat, sub, protected)
        plan = plan_units(cat, units, r["dest"], r["mode"] or "move", settings.structure, settings.template,
                          r["artist"], settings.stable_seconds, settings.shared_dirs)
        if not plan.ops:
            continue
        er = execute(db, plan, r["artist"], policy, cat, protected, root_for, settings.clean_empty, progress, cancel)
        db.touch_rule(r["artist"])
        for m in keep:
            done_paths.add(os.path.normcase(m.track.path))
        out.append(RuleRun(r, er))
    return out
