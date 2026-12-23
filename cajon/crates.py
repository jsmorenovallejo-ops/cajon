"""Cajones de DJ: inteligentes (por reglas, se actualizan solos) o manuales, y generación automática."""
from __future__ import annotations

import json
import os
import time
from collections import Counter
from dataclasses import asdict, dataclass, field

from . import musicinfo as MI
from . import normalize as N
from .db import DB
from .matcher import Catalog
from .models import LOSSLESS_EXT, Track

BPM_BANDS = [(70, 94), (95, 114), (115, 121), (122, 125), (126, 129), (130, 134), (135, 141), (142, 159),
             (160, 180)]


@dataclass
class Rules:
    bpm_min: float = 0
    bpm_max: float = 0
    keys: list[str] = field(default_factory=list)        # Camelot: ["8A", "9A"]
    compatible_with: str = ""                            # "8A" -> 8A, 7A, 9A, 8B
    genres: list[str] = field(default_factory=list)      # contiene alguno
    artist: str = ""
    text: str = ""                                       # título / archivo / álbum
    year_min: int = 0
    year_max: int = 0
    energy_min: int = 0
    energy_max: int = 0
    formats: str = ""                                    # "" | lossless | lossy
    exclude_fakes: bool = True
    added_days: int = 0
    folder: str = ""                                     # la ruta contiene
    limit: int = 0
    sort: str = "bpm"                                    # bpm | key | energy | artist | added

    @classmethod
    def from_json(cls, s: str | None) -> "Rules":
        r = cls()
        if s:
            try:
                for k, v in json.loads(s).items():
                    if hasattr(r, k):
                        setattr(r, k, v)
            except ValueError:
                pass
        return r

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    def summary(self) -> str:
        parts = []
        if self.bpm_min or self.bpm_max:
            parts.append(f"{self.bpm_min or '…'}–{self.bpm_max or '…'} BPM")
        if self.keys:
            parts.append("tono " + ", ".join(self.keys))
        if self.compatible_with:
            parts.append(f"compatibles con {self.compatible_with}")
        if self.genres:
            parts.append("género: " + ", ".join(self.genres))
        if self.artist:
            parts.append(f"artista contiene «{self.artist}»")
        if self.text:
            parts.append(f"texto «{self.text}»")
        if self.year_min or self.year_max:
            parts.append(f"años {self.year_min or '…'}–{self.year_max or '…'}")
        if self.energy_min or self.energy_max:
            parts.append(f"energía {self.energy_min or 1}–{self.energy_max or 10}")
        if self.formats == "lossless":
            parts.append("solo sin pérdida")
        elif self.formats == "lossy":
            parts.append("solo MP3/AAC")
        if self.added_days:
            parts.append(f"llegados en {self.added_days} días")
        if self.folder:
            parts.append(f"carpeta contiene «{self.folder}»")
        if self.exclude_fakes:
            parts.append("sin falsos")
        return " · ".join(parts) or "todas las canciones"


def info_of(rows: dict[str, dict], t: Track) -> dict:
    return rows.get(os.path.normcase(t.path)) or {}


def matches(t: Track, info: dict, r: Rules, now: float) -> bool:
    bpm = info.get("bpm") or 0
    if r.bpm_min and not (bpm and bpm >= r.bpm_min):
        return False
    if r.bpm_max and not (bpm and bpm <= r.bpm_max + 0.49):
        return False
    cam = info.get("camelot") or ""
    if r.keys and cam not in r.keys:
        return False
    if r.compatible_with and cam not in MI.compatible(r.compatible_with):
        return False
    if r.genres:
        g = N.fold(t.genre)
        if not any(N.fold(x) in g for x in r.genres if x):
            return False
    if r.artist and N.fold(r.artist) not in N.fold(f"{t.artist} {t.albumartist}"):
        return False
    if r.text and N.fold(r.text) not in N.fold(f"{t.title} {t.album} {t.name}"):
        return False
    if r.year_min or r.year_max:
        try:
            y = int((t.year or "0")[:4])
        except ValueError:
            y = 0
        if not y or (r.year_min and y < r.year_min) or (r.year_max and y > r.year_max):
            return False
    e = info.get("energy") or 0
    if r.energy_min and not (e and e >= r.energy_min):
        return False
    if r.energy_max and not (e and e <= r.energy_max):
        return False
    lossless = t.ext.lower() in LOSSLESS_EXT
    if r.formats == "lossless" and not lossless:
        return False
    if r.formats == "lossy" and lossless:
        return False
    if r.exclude_fakes and info.get("level") == "malo":
        return False
    if r.added_days and now - t.mtime > r.added_days * 86400:
        return False
    if r.folder and N.fold(r.folder) not in N.fold(t.dir):
        return False
    return True


def sort_tracks(tracks: list[Track], rows: dict[str, dict], how: str) -> list[Track]:
    def key(t: Track):
        i = info_of(rows, t)
        if how == "key":
            cam = i.get("camelot") or "99Z"
            return (int(cam[:-1]) if cam[:-1].isdigit() else 99, cam[-1], i.get("bpm") or 0)
        if how == "energy":
            return (-(i.get("energy") or 0), i.get("bpm") or 0)
        if how == "artist":
            return ((t.artist or "").lower(), (t.title or t.name).lower())
        if how == "added":
            return (-t.mtime,)
        return (i.get("bpm") or 999, (t.artist or "").lower())
    return sorted(tracks, key=key)


def evaluate(cat: Catalog, rows: dict[str, dict], r: Rules, exclude: list[str] | None = None) -> list[Track]:
    now = time.time()
    excl = [os.path.normcase(e).rstrip("\\/") + os.sep for e in (exclude or []) if e]
    out = [t for t in cat.audio
           if not any(os.path.normcase(t.path).startswith(e) for e in excl) and matches(t, info_of(rows, t), r, now)]
    out = sort_tracks(out, rows, r.sort)
    return out[: r.limit] if r.limit else out


# ---------------------------------------------------------------------------
# Base de datos
# ---------------------------------------------------------------------------
def list_crates(db: DB) -> list[dict]:
    with db.connect() as con:
        rows = con.execute("SELECT * FROM crates ORDER BY folder COLLATE NOCASE, position, name COLLATE NOCASE").fetchall()
    return [dict(r) for r in rows]


def crate_label(c) -> str:
    return f"{c['folder']} › {c['name']}" if c["folder"] else c["name"]


def manual_members(db: DB) -> dict[str, list[str]]:
    """{ruta normalizada: [cajones y sets donde la pusiste tú]}. Es una sola consulta: rápida con cualquier biblioteca."""
    out: dict[str, list[str]] = {}
    with db.connect() as con:
        for r in con.execute("SELECT c.folder, c.name, i.path FROM crate_items i JOIN crates c ON c.id = i.crate_id "
                             "WHERE c.smart = 0 ORDER BY c.folder COLLATE NOCASE, c.position, c.name COLLATE NOCASE"):
            out.setdefault(os.path.normcase(r["path"]), []).append(crate_label(r))
    return out


def smart_members(db: DB, cat: Catalog, rows: dict[str, dict], exclude: list[str] | None = None, cancel=None
                  ) -> dict[str, list[str]]:
    """{ruta normalizada: [cajones inteligentes cuyas reglas cumple]}. Evalúa cada cajón: en segundo plano."""
    out: dict[str, list[str]] = {}
    for c in list_crates(db):
        if cancel is not None and cancel.is_set():
            break
        if c["smart"]:
            for t in crate_tracks(db, cat, rows, c, exclude):
                out.setdefault(os.path.normcase(t.path), []).append(crate_label(c))
    return out


def save_crate(db: DB, name: str, folder: str = "", smart: bool = True, rules: Rules | None = None,
               auto: bool = False, crate_id: int | None = None) -> int:
    with db.connect() as con:
        if crate_id:
            con.execute("UPDATE crates SET name=?, folder=?, smart=?, rules=?, auto=? WHERE id=?",
                        (name, folder, int(smart), rules.to_json() if rules else None, int(auto), crate_id))
            return crate_id
        pos = con.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM crates WHERE folder=?", (folder,)).fetchone()[0]
        cur = con.execute("INSERT INTO crates(name, folder, smart, rules, auto, created, position) VALUES(?,?,?,?,?,?,?)",
                          (name, folder, int(smart), rules.to_json() if rules else None, int(auto), time.time(), pos))
        return int(cur.lastrowid)


def delete_crate(db: DB, crate_id: int) -> None:
    with db.connect() as con:
        con.execute("DELETE FROM crate_items WHERE crate_id=?", (crate_id,))
        con.execute("DELETE FROM crates WHERE id=?", (crate_id,))


def delete_auto(db: DB) -> None:
    with db.connect() as con:
        con.execute("DELETE FROM crates WHERE auto=1")


def crate_paths(db: DB, crate_id: int) -> list[str]:
    with db.connect() as con:
        return [r["path"] for r in con.execute("SELECT path FROM crate_items WHERE crate_id=? ORDER BY pos",
                                               (crate_id,)).fetchall()]


def add_to_crate(db: DB, crate_id: int, paths: list[str]) -> int:
    with db.connect() as con:
        pos = con.execute("SELECT COALESCE(MAX(pos), 0) FROM crate_items WHERE crate_id=?", (crate_id,)).fetchone()[0]
        n = 0
        for p in paths:
            pos += 1
            cur = con.execute("INSERT OR IGNORE INTO crate_items(crate_id, path, pos) VALUES(?,?,?)", (crate_id, p, pos))
            n += cur.rowcount
        return n


def remove_from_crate(db: DB, crate_id: int, paths: list[str]) -> None:
    with db.connect() as con:
        con.executemany("DELETE FROM crate_items WHERE crate_id=? AND path=?", [(crate_id, p) for p in paths])


def crate_tracks(db: DB, cat: Catalog, rows: dict[str, dict], crate: dict, exclude: list[str] | None = None
                 ) -> list[Track]:
    if crate["smart"]:
        return evaluate(cat, rows, Rules.from_json(crate["rules"]), exclude)
    out = []
    for p in crate_paths(db, crate["id"]):
        t = cat.by_path.get(os.path.normcase(p))
        if t is not None:
            out.append(t)
    return out


# ---------------------------------------------------------------------------
# Cajones automáticos
# ---------------------------------------------------------------------------
@dataclass
class AutoOptions:
    by_bpm: bool = True
    by_key: bool = True
    by_genre: bool = True
    specials: bool = True
    min_tracks: int = 3
    replace: bool = True


def auto_crates(cat: Catalog, rows: dict[str, dict], opt: AutoOptions) -> list[tuple[str, str, Rules]]:
    """(carpeta, nombre, reglas) solo para los cajones que tendrían canciones."""
    out: list[tuple[str, str, Rules]] = []
    tracks = cat.audio
    infos = [(t, info_of(rows, t)) for t in tracks]

    def count(r: Rules) -> int:
        now = time.time()
        return sum(1 for t, i in infos if matches(t, i, r, now))

    if opt.by_bpm:
        for lo, hi in BPM_BANDS:
            r = Rules(bpm_min=lo, bpm_max=hi, sort="key")
            if count(r) >= opt.min_tracks:
                out.append(("Por BPM", f"{lo}–{hi} BPM", r))
    if opt.by_key:
        order = [f"{n}{l}" for n in range(1, 13) for l in "AB"]
        present = Counter(i.get("camelot") for _, i in infos if i.get("camelot"))
        for cam in order:
            if present.get(cam, 0) >= opt.min_tracks:
                r = Rules(keys=[cam], sort="bpm")
                if count(r) < opt.min_tracks:  # sin contar los falsos
                    continue
                pk = MI.parse_camelot(cam)
                name = f"{cam} · {MI.key_name(*pk)}" if pk else cam
                out.append(("Por tono", name, r))
    if opt.by_genre:
        genres = Counter()
        label = {}
        for t in tracks:
            for g in (t.genre or "").replace(";", "/").split("/"):
                g = N.clean_spaces(g)
                if g and len(g) <= 40:
                    k = N.fold(g)
                    genres[k] += 1
                    label.setdefault(k, g)
        for k, n in genres.most_common(40):
            if n >= opt.min_tracks:
                out.append(("Por género", label[k], Rules(genres=[label[k]], sort="bpm")))
    if opt.specials:
        specials = [
            ("Recién llegados (7 días)", Rules(added_days=7, sort="added")),
            ("Sin pérdida auténtico", Rules(formats="lossless", sort="bpm")),
            ("Energía alta (8–10)", Rules(energy_min=8, sort="bpm")),
            ("Para calentar (energía 1–4)", Rules(energy_max=4, sort="bpm")),
        ]
        for name, r in specials:
            if count(r) >= opt.min_tracks:
                out.append(("Especiales", name, r))
    return out


def create_auto(db: DB, cat: Catalog, rows: dict[str, dict], opt: AutoOptions) -> int:
    found = auto_crates(cat, rows, opt)
    if opt.replace:
        delete_auto(db)
    existing = {(c["folder"], c["name"]) for c in list_crates(db)}
    n = 0
    for folder, name, r in found:
        full_folder = f"Auto · {folder}"
        if (full_folder, name) in existing:
            continue
        save_crate(db, name, full_folder, True, r, auto=True)
        n += 1
    return n
