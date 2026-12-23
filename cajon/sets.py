"""Asistente de sets: qué canción poner después y cómo montar un set entero siguiendo una curva de energía.

Puntuación de una transición A → B (0–1):
- tono (45 %): misma Camelot 1 · ±1 0,9 · relativa 0,85 · +2 («energy boost») 0,6 · +7 (un semitono) 0,5 ·
  resto 0,15 · sin analizar 0,4
- BPM (35 %): diferencia relativa (también a doble/mitad de tempo); 0 % → 1, 3 % → 0,37
- energía (20 %): cercanía a la energía que pide la plantilla en ese punto del set
- penalizaciones: el mismo artista en las 3 anteriores (−0,15)
Todo vectorizado con numpy: puntuar 50.000 candidatas cuesta milisegundos.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

import numpy as np

from . import crates as C
from . import normalize as N
from .db import DB
from .models import LOSSLESS_EXT, Track

TEMPLATES = {
    "calentar": ("Calentar", lambda x: 3 + 3 * x),
    "peak": ("Peak time", lambda x: 7 + 2 * np.sin(np.pi * np.clip(x, 0, 1)) - 0.5 * x),
    "viaje": ("Viaje completo", lambda x: np.where(x < 0.7, 3 + 6 * (x / 0.7), 9 - 3 * ((x - 0.7) / 0.3))),
    "cierre": ("Cierre", lambda x: 8 - 4 * x),
    "plano": ("Plano", lambda x: 6 + 0 * x),
}
W_KEY, W_BPM, W_ENERGY = 0.45, 0.35, 0.20


def target_energy(template: str, pos: int, length: int) -> float:
    f = TEMPLATES.get(template, TEMPLATES["viaje"])[1]
    x = 0.0 if length <= 1 else pos / (length - 1)
    return float(np.clip(f(np.float64(x)), 1, 10))


@dataclass
class Pool:
    """Candidatas en arrays para puntuar rápido."""
    tracks: list[Track]
    bpm: np.ndarray
    num: np.ndarray      # Camelot 1–12 (0 = sin tono)
    letter: np.ndarray   # 0 = A (menor), 1 = B (mayor)
    energy: np.ndarray   # 0 = sin dato
    artist: list[str]
    index: dict[str, int]

    @classmethod
    def build(cls, tracks: list[Track], rows: dict[str, dict], lossless_only: bool = False,
              exclude_fakes: bool = True, always: set[str] | None = None) -> "Pool":
        """always: rutas (normcase) que entran aunque sean falsas o con pérdida (las que ya están en el set)."""
        always = always or set()
        keep, bpm, num, let, en, art = [], [], [], [], [], []
        for t in tracks:
            k = os.path.normcase(t.path)
            i = rows.get(k) or {}
            if exclude_fakes and i.get("level") == "malo" and k not in always:
                continue
            if lossless_only and t.ext.lower() not in LOSSLESS_EXT and k not in always:
                continue
            cam = i.get("camelot") or ""
            keep.append(t)
            bpm.append(float(i.get("bpm") or 0))
            num.append(int(cam[:-1]) if cam[:-1].isdigit() else 0)
            let.append(1 if cam.endswith("B") else 0)
            en.append(float(i.get("energy") or 0))
            art.append(N.artist_key(N.clean_tag(t.artist) or N.clean_tag(t.albumartist)) or "")
        return cls(keep, np.array(bpm), np.array(num), np.array(let), np.array(en), art,
                   {os.path.normcase(t.path): k for k, t in enumerate(keep)})


def key_scores(n0: int, l0: int, num: np.ndarray, letter: np.ndarray) -> np.ndarray:
    out = np.full(num.shape, 0.15)
    if n0 == 0:
        return np.full(num.shape, 0.4)
    dn = (num - n0) % 12
    same_l = letter == l0
    out[(dn == 0) & same_l] = 1.0
    out[((dn == 1) | (dn == 11)) & same_l] = 0.9
    out[(dn == 0) & ~same_l] = 0.85
    out[(dn == 2) & same_l] = 0.6
    out[(dn == 7) & same_l] = 0.5
    out[num == 0] = 0.4
    return out


def bpm_scores(b0: float, bpm: np.ndarray) -> np.ndarray:
    if not b0:
        return np.full(bpm.shape, 0.5)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = bpm / b0
        d = np.minimum.reduce([np.abs(r - 1), np.abs(r * 2 - 1) + 0.02, np.abs(r / 2 - 1) + 0.02])
    s = np.exp(-(d / 0.03) ** 2)
    s[bpm == 0] = 0.3
    return s


def energy_scores(target: float, energy: np.ndarray) -> np.ndarray:
    s = np.clip(1 - np.abs(energy - target) / 5.0, 0, 1)
    s[energy == 0] = 0.5
    return s


def score_next(pool: Pool, prev: int, target: float, used: np.ndarray, recent_artists: list[str]) -> np.ndarray:
    s = (W_KEY * key_scores(int(pool.num[prev]), int(pool.letter[prev]), pool.num, pool.letter)
         + W_BPM * bpm_scores(float(pool.bpm[prev]), pool.bpm)
         + W_ENERGY * energy_scores(target, pool.energy))
    if recent_artists:
        bad = np.array([a in recent_artists and a != "" for a in pool.artist])
        s = s - 0.15 * bad
    s = s.copy()
    if (pool.bpm > 0).any():
        s[pool.bpm == 0] = -1  # sin analizar: no se sabe si encaja
    s[used] = -1
    return s


def describe(pool: Pool, a: int, b: int, target: float | None = None) -> tuple[str, str]:
    """(nivel bueno|aceptable|choque, texto) de la transición a → b."""
    ka = f"{pool.num[a]}{'B' if pool.letter[a] else 'A'}" if pool.num[a] else "?"
    kb = f"{pool.num[b]}{'B' if pool.letter[b] else 'A'}" if pool.num[b] else "?"
    k = float(key_scores(int(pool.num[a]), int(pool.letter[a]), pool.num[b:b + 1], pool.letter[b:b + 1])[0])
    bs = float(bpm_scores(float(pool.bpm[a]), pool.bpm[b:b + 1])[0])
    pct = (pool.bpm[b] / pool.bpm[a] - 1) * 100 if pool.bpm[a] and pool.bpm[b] else 0.0
    text = f"{ka}→{kb} · {pct:+.1f} % BPM".replace(".", ",")
    if target is not None and pool.energy[b]:
        text += f" · energía {pool.energy[b]:.0f} (objetivo {target:.0f})"
    if k >= 0.85 and bs >= 0.6:
        return "bueno", text
    if k >= 0.5 and bs >= 0.3:
        return "aceptable", text
    return "choque", text


def suggestions(pool: Pool, sequence: list[int], template: str, length: int, n: int = 25) -> list[tuple[int, float]]:
    if not sequence:
        return []
    used = np.zeros(len(pool.tracks), dtype=bool)
    used[sequence] = True
    recent = [pool.artist[i] for i in sequence[-3:]]
    target = target_energy(template, len(sequence), max(length, len(sequence) + 1))
    s = score_next(pool, sequence[-1], target, used, recent)
    order = np.argsort(-s)[:n]
    return [(int(i), float(s[i])) for i in order if s[i] > 0]


def autocomplete(pool: Pool, start: list[int], template: str, length: int, beam: int = 6, branch: int = 8
                 ) -> list[int]:
    """Completa el set hasta `length` canciones con búsqueda en haz (no solo la mejor de cada paso)."""
    if not start or not len(pool.tracks):
        return list(start)
    states = [(0.0, list(start))]
    for pos in range(len(start), length):
        target = target_energy(template, pos, length)
        cand = []
        for total, seq in states:
            used = np.zeros(len(pool.tracks), dtype=bool)
            used[seq] = True
            s = score_next(pool, seq[-1], target, used, [pool.artist[i] for i in seq[-3:]])
            top = np.argsort(-s)[:branch]
            for i in top:
                if s[i] > 0:
                    cand.append((total + float(s[i]), seq + [int(i)]))
        if not cand:
            break
        cand.sort(key=lambda c: -c[0])
        states = cand[:beam]
    return states[0][1]


# ---------------------------------------------------------------------------
# Guardar: un set es un cajón normal en la carpeta «Sets», con su plantilla y longitud
# ---------------------------------------------------------------------------
SETS_FOLDER = "Sets"


def list_sets(db: DB) -> list[dict]:
    return [c for c in C.list_crates(db) if c["folder"] == SETS_FOLDER and not c["smart"]]


def set_meta(crate: dict) -> dict:
    try:
        m = json.loads(crate.get("rules") or "{}")
        return m if isinstance(m, dict) else {}
    except ValueError:
        return {}


def save_meta(db: DB, crate_id: int, meta: dict) -> None:
    with db.connect() as con:
        con.execute("UPDATE crates SET rules=? WHERE id=?", (json.dumps(meta), crate_id))


def new_set(db: DB, name: str, template: str = "viaje", length: int = 15) -> int:
    cid = C.save_crate(db, name, SETS_FOLDER, smart=False)
    save_meta(db, cid, {"template": template, "length": length})
    return cid


def set_order(db: DB, crate_id: int, paths: list[str]) -> None:
    with db.connect() as con:
        con.execute("DELETE FROM crate_items WHERE crate_id=?", (crate_id,))
        seen = set()
        rows = []
        for i, p in enumerate(paths, 1):
            if os.path.normcase(p) in seen:
                continue
            seen.add(os.path.normcase(p))
            rows.append((crate_id, p, i))
        con.executemany("INSERT INTO crate_items(crate_id, path, pos) VALUES(?,?,?)", rows)
