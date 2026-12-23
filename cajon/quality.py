"""Análisis por lotes de toda la biblioteca: calidad real (falsos FLAC/320) + huella acústica,
y búsqueda de duplicados quedándose con la mejor versión.
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from . import musicinfo as MI
from . import normalize as N
from .analysis import StreamAnalyzer, verdict
from .db import DB, QUALITY_COLS
from .decode import available, decode, probe  # noqa: F401  (available se usa desde la interfaz)
from .fingerprint import MATCH_BER, ber, candidate_pairs, fingerprint, from_blob, to_blob
from .matcher import Catalog
from .models import Track, quality_rank

LEVELS = {"malo": "Falso", "dudoso": "Sospechoso", "bueno": "Bien", "info": "No concluyente"}
Progress = Callable[[str, int, int], None]


def analyze_file(path: str, ext: str, bitrate: int) -> dict:
    """Decodifica el principio (75 s) y un trozo del medio. ~0,1–0,5 s por archivo."""
    info = probe(path)
    dur = float(info.get("duration") or 0.0)
    x, sr = decode(path, 0.0, 75.0)
    if x.size < sr:
        raise ValueError("audio demasiado corto o ilegible")
    extra = None
    if dur > 150:
        try:
            extra, _ = decode(path, dur * 0.6, 20.0)
        except Exception:
            extra = None
    total = x.size + (extra.size if extra is not None else 0)
    an = StreamAnalyzer(sr, total, n_cols=320, n_peaks=32)
    an.feed(x)
    if extra is not None and extra.size:
        an.feed(extra)
    a = an.finish()
    v = verdict(a, ext, bitrate)
    fp = fingerprint(x, sr)
    full = np.concatenate([x, extra]) if extra is not None and extra.size else x
    bpm, _bconf = MI.estimate_bpm(x, sr)
    tonic, minor, kconf = MI.estimate_key(full, sr)
    return dict(sr=sr, duration=dur or a.duration, cutoff=a.cutoff_hz, cliff=int(a.cliff), level=v.level,
                title=v.title, detail=v.detail, peak=a.peak_db, rms=a.rms_db, clipped=a.clipped, fp=to_blob(fp),
                error=None, bpm=bpm or None, camelot=MI.camelot(tonic, minor) if kconf > 0 else None,
                keyname=MI.key_name(tonic, minor) if kconf > 0 else None, keyconf=kconf,
                energy=MI.energy_level(x, sr, a.rms_db),
                features=MI.features(full, sr, a.rms_db).astype("<f4").tobytes())


def load_rows(db: DB, with_fp: bool = True) -> dict[str, dict]:
    cols = "*" if with_fp else ", ".join(c for c in QUALITY_COLS if c != "fp")
    with db.connect() as con:
        rows = con.execute(f"SELECT {cols} FROM quality").fetchall()
    return {os.path.normcase(r["path"]): dict(r) for r in rows}


def pending(tracks: list[Track], rows: dict[str, dict]) -> list[Track]:
    out = []
    for t in tracks:
        r = rows.get(os.path.normcase(t.path))
        if r is None or r["size"] != t.size or abs((r["mtime"] or 0) - t.mtime) >= 1:
            out.append(t)
        elif not r.get("error") and "bpm" in r and r.get("bpm") is None and r.get("energy") is None:
            out.append(t)  # analizado antes de que existiera el BPM/tono
        elif not r.get("error") and "features" in r and r.get("features") is None:
            out.append(t)  # analizado antes de que existiera la huella de sonido
    return out


def run_batch(db: DB, tracks: list[Track], progress: Progress | None = None,
              cancel: threading.Event | None = None, workers: int = 4) -> dict:
    t0 = time.time()
    stats = {"done": 0, "errors": 0, "fakes": 0, "suspects": 0}
    total = len(tracks)
    if not total:
        return stats | {"seconds": 0.0}

    def work(t: Track):
        if cancel is not None and cancel.is_set():
            return t, None
        try:
            return t, analyze_file(t.path, t.ext, t.bitrate)
        except Exception as e:  # archivo roto, formato raro...
            return t, {"error": str(e)[:200]}

    cols = QUALITY_COLS
    sql = f"INSERT OR REPLACE INTO quality({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})"
    con = db.connect()
    batch = []
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for t, res in pool.map(work, tracks):
                if res is None:
                    continue
                row = {"path": t.path, "size": t.size, "mtime": t.mtime, "analyzed": time.time(), **res}
                batch.append(tuple(row.get(c) for c in cols))
                stats["done"] += 1
                if res.get("error"):
                    stats["errors"] += 1
                elif res.get("level") == "malo":
                    stats["fakes"] += 1
                elif res.get("level") == "dudoso":
                    stats["suspects"] += 1
                if len(batch) >= 40:
                    con.executemany(sql, batch)
                    con.commit()
                    batch.clear()
                if progress:
                    progress(f"Analizando {t.name}", stats["done"], total)
        if batch:
            con.executemany(sql, batch)
        con.commit()
    finally:
        con.close()
    stats["seconds"] = round(time.time() - t0, 1)
    return stats


# ---------------------------------------------------------------------------
# Duplicados
# ---------------------------------------------------------------------------
def _kbps_from_cutoff(cut: float) -> int:
    k = (cut or 0) / 1000
    for limit, kb in ((11.5, 64), (15.5, 96), (16.8, 128), (18.3, 192), (19.4, 224), (20.6, 256)):
        if k < limit:
            return kb
    return 320


def effective_rank(t: Track, row: dict | None) -> tuple:
    """Calidad real: un FLAC falso cuenta como el MP3 que es en realidad."""
    base = quality_rank(t.ext, t.bitrate)
    if row and not row.get("error"):
        if row.get("level") == "malo":
            base = _kbps_from_cutoff(row.get("cutoff") or 0)
        elif row.get("level") == "dudoso":
            base = min(base, 256)
    return (base, t.size)


@dataclass
class DupItem:
    track: Track
    row: dict | None
    rank: tuple
    best: bool = False


@dataclass
class DupGroup:
    title: str
    items: list[DupItem]
    how: str  # "sonido" | "etiquetas"

    @property
    def spare_bytes(self) -> int:
        return sum(i.track.size for i in self.items if not i.best)


class _UF:
    def __init__(self):
        self.p: dict[int, int] = {}

    def find(self, a: int) -> int:
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def find_duplicates(cat: Catalog, rows: dict[str, dict], use_tags: bool = True,
                    exclude: list[str] | None = None) -> list[DupGroup]:
    excl = [os.path.normcase(os.path.normpath(e)).rstrip("\\/") + os.sep for e in (exclude or []) if e]
    tracks = [t for t in cat.audio if not any(os.path.normcase(t.path).startswith(e) for e in excl)]
    by_id = {t.id: t for t in tracks}
    row_of = {t.id: rows.get(os.path.normcase(t.path)) for t in tracks}
    fps = {}
    durs = {}
    for t in tracks:
        r = row_of[t.id]
        if r and r.get("fp"):
            fp = from_blob(r["fp"])
            if fp.size >= 200:
                fps[t.id] = fp
        durs[t.id] = (r.get("duration") if r else 0) or t.duration
    uf = _UF()
    how: dict[int, str] = {}
    for a, b in candidate_pairs(fps):
        if durs[a] and durs[b] and abs(durs[a] - durs[b]) > 6:
            continue
        if ber(fps[a], fps[b]) < MATCH_BER:
            uf.union(a, b)
            how[uf.find(a)] = "sonido"
    if use_tags:
        keyed: dict[tuple, list[int]] = {}
        for t in tracks:
            art = N.artist_key(N.clean_tag(t.artist) or N.clean_tag(t.albumartist))
            tit = N.norm_artist(t.title)
            if art and tit:
                keyed.setdefault((art, tit), []).append(t.id)
        for ids in keyed.values():
            if len(ids) < 2 or len(ids) > 12:
                continue
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    a, b = ids[i], ids[j]
                    da, db_ = durs[a], durs[b]
                    if da and db_ and abs(da - db_) > 4:
                        continue
                    if a in fps and b in fps and ber(fps[a], fps[b]) > 0.38:
                        continue  # mismo título pero otra grabación (remix, directo...)
                    if uf.find(a) != uf.find(b):
                        uf.union(a, b)
                        how.setdefault(uf.find(a), "etiquetas")
    groups: dict[int, list[int]] = {}
    for tid in list(uf.p):
        groups.setdefault(uf.find(tid), []).append(tid)
    out: list[DupGroup] = []
    for root, ids in groups.items():
        if len(ids) < 2:
            continue
        items = [DupItem(by_id[i], row_of[i], effective_rank(by_id[i], row_of[i])) for i in ids]
        items.sort(key=lambda it: it.rank, reverse=True)
        items[0].best = True
        t0 = items[0].track
        title = " — ".join(x for x in (t0.title or t0.stem, t0.artist) if x)
        out.append(DupGroup(title, items, how.get(root, "sonido")))
    out.sort(key=lambda g: g.title.lower())
    return out


def soulseek_users(cat: Catalog, rows: dict[str, dict]) -> list[tuple[str, int, int, int]]:
    """(usuario, falsos, sospechosos, total analizados) de lo descargado por Soulseek."""
    agg: dict[str, list[int]] = {}
    for t in cat.audio:
        if not t.origin:
            continue
        r = rows.get(os.path.normcase(t.path))
        if not r or r.get("error"):
            continue
        a = agg.setdefault(t.origin, [0, 0, 0])
        a[2] += 1
        if r.get("level") == "malo":
            a[0] += 1
        elif r.get("level") == "dudoso":
            a[1] += 1
    res = [(u, f, s, n) for u, (f, s, n) in agg.items()]
    res.sort(key=lambda x: (-x[1], -x[2], x[0].lower()))
    return res
