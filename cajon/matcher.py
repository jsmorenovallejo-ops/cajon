"""Motor de coincidencias: dado un artista, encuentra todo lo suyo en la biblioteca.

Fuentes de evidencia (de más a menos fiable): etiquetas -> carpetas -> nombre de archivo.
Cada archivo recibe una puntuación 0-100, un motivo legible y una "variante"
(la forma concreta del nombre que coincidió: "Burial & Four Tet", "Burrial"...).
"""
from __future__ import annotations

import os
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

from . import normalize as N
from .models import Track

_LEADING_NUM = re.compile(r"^\d{1,3}\s+")

SAFE = 90
PROBABLE = 70
MINIMUM = 50

KIND_LABEL = {
    "exact": "principal",
    "main_collab": "colaboración",
    "with": "colaboración",
    "feat": "invitado (feat.)",
    "remix": "remix",
    "fuzzy": "parecido",
    "leading": "en el nombre",
    "anywhere": "en el nombre",
    "contains": "¿otro artista?",
    "composer": "compositor",
}
COLLAB_KINDS = {"main_collab", "with", "feat", "remix"}

SCORES = {
    "tag": {"exact": 100, "main_collab": 90, "with": 85, "feat": 80, "contains": 55, "remix": 68},
    "folder": {"exact": 85, "main_collab": 80, "with": 78, "feat": 75, "contains": 55,
               "leading": 72, "anywhere": 55, "remix": 62},
    "file": {"exact": 82, "main_collab": 78, "with": 76, "feat": 74, "contains": 52,
             "leading": 70, "anywhere": 55, "remix": 62},
}
FUZZY_RANGE = {"tag": (75, 90), "folder": (66, 80), "file": (64, 80)}


def bucket_of(score: int) -> str:
    if score >= SAFE:
        return "seguro"
    if score >= PROBABLE:
        return "probable"
    return "dudoso"


@dataclass(slots=True)
class QName:
    display: str
    key: str
    norm: str
    toks: list[str]
    is_alias: bool
    symbolic: bool
    short: bool


@dataclass(slots=True)
class Hit:
    kind: str
    qn: QName
    ratio: float = 100.0
    pos: int = 0


@dataclass(slots=True)
class Evidence:
    source: str
    kind: str
    score: int
    reason: str
    variant: str
    qn: QName


@dataclass(slots=True)
class FileMatch:
    track: Track
    score: int
    kind: str
    source: str
    variant: str
    label: str
    reasons: list[str]
    is_alias: bool

    @property
    def collab(self) -> bool:
        return self.kind in COLLAB_KINDS

    @property
    def bucket(self) -> str:
        return bucket_of(self.score)

    @property
    def variant_key(self) -> tuple[str, str]:
        return (self.variant, self.label)


@dataclass
class Variant:
    text: str
    label: str
    count: int
    best: int
    default_on: bool

    @property
    def key(self) -> tuple[str, str]:
        return (self.text, self.label)


@dataclass
class SweepResult:
    query: "Query"
    matches: list[FileMatch]
    variants: list[Variant]
    elapsed: float
    candidates: int = 0

    def counts(self) -> Counter:
        return Counter(m.bucket for m in self.matches)


class Query:
    def __init__(self, name: str, aliases: list[str] | tuple[str, ...] = (), fuzzy_threshold: int = 85,
                 include_composer: bool = False, include_collabs: bool = True):
        self.display = N.clean_spaces(name)
        self.fuzzy_threshold = int(fuzzy_threshold)
        self.include_composer = include_composer
        self.include_collabs = include_collabs
        self.names: list[QName] = []
        seen: set[str] = set()
        for i, n in enumerate([name, *aliases]):
            n = N.clean_spaces(n)
            k = N.artist_key(n)
            if not k or k in seen:
                continue
            seen.add(k)
            norm = N.norm_artist(n)
            sym = not norm
            short = sym or len(norm.replace(" ", "")) <= 4
            self.names.append(QName(n, k, norm, norm.split() if norm else [], i > 0, sym, short))
        self.keys = {q.key: q for q in self.names}
        self.long_names = [q for q in self.names if not q.short]

    @property
    def primary(self) -> QName:
        return self.names[0]

    # -- comparación contra un "texto de créditos" (tag, parte de artista de carpeta/archivo)
    def match_credit(self, s: str) -> Hit | None:
        k = N.artist_key(s)
        if not k:
            return None
        qn = self.keys.get(k)
        if qn:
            return Hit("exact", qn)
        parts = N.split_credits(s)
        if len(parts) > 1:
            for i, (name, role) in enumerate(parts):
                qn = self.keys.get(N.artist_key(name))
                if qn:
                    kind = "main_collab" if i == 0 else ("feat" if role == "feat" else "with")
                    return Hit(kind, qn)
        if self.long_names:
            st = N.tokens(s)
            for qn in self.long_names:
                pos = N.contains_seq(st, qn.toks)
                if pos >= 0:
                    return Hit("contains", qn, pos=pos)
            cands = {N.norm_artist(s)}
            if len(parts) > 1:
                cands.update(N.norm_artist(n) for n, _ in parts)
            best: Hit | None = None
            for qn in self.long_names:
                for c in cands:
                    if len(c) < 5:
                        continue
                    r = fuzz.ratio(qn.norm, c)
                    if r >= self.fuzzy_threshold and (best is None or r > best.ratio):
                        best = Hit("fuzzy", qn, ratio=r)
            if best:
                return best
        return None

    def remix_in(self, text: str) -> QName | None:
        if not text or "(" not in text and "[" not in text:
            return None
        for qn in self.names:
            if qn.toks and N.remix_context(text, qn.toks):
                return qn
        return None


@dataclass(slots=True)
class FolderInfo:
    depth: int
    path: str
    name: str
    artist_part: str | None
    cleaned: str


def _fuzzy_score(source: str, ratio: float, thr: int) -> int:
    lo, hi = FUZZY_RANGE[source]
    span = max(1, 100 - thr)
    return int(round(lo + (hi - lo) * (ratio - thr) / span))


def _alias_note(qn: QName) -> str:
    return f"alias «{qn.display}»: " if qn.is_alias else ""


class Catalog:
    """Vista en memoria del índice, optimizada para barrer artistas en milisegundos."""

    def __init__(self, tracks: list[Track], roots: list[str] | None = None):
        self.tracks = tracks
        self.by_id = {t.id: t for t in tracks}
        self.by_path = {os.path.normcase(t.path): t for t in tracks}
        self.audio = [t for t in tracks if t.is_audio]
        self.audio_index = {t.id: i for i, t in enumerate(self.audio)}
        self.roots = sorted({os.path.normcase(os.path.normpath(r)) for r in (roots or [])}, key=len, reverse=True)
        self._folder_cache: dict[str, list[FolderInfo]] = {}
        self._folder_tokens: dict[str, str] = {}
        self._hay: list[str] | None = None
        self._artist_index: dict[str, list[int]] | None = None
        self._artist_keys: list[str] = []
        self.dir_audio: Counter = Counter()
        self.subtree_audio: Counter = Counter()
        self.files_by_dir: dict[str, list[Track]] = defaultdict(list)
        for t in tracks:
            self.files_by_dir[os.path.normcase(t.dir)].append(t)
        for t in self.audio:
            d = os.path.normcase(t.dir)
            self.dir_audio[d] += 1
            for a in self.ancestors(t):
                self.subtree_audio[a] += 1

    # -- estructura de carpetas ------------------------------------------------
    def root_of(self, t: Track) -> str:
        if t.root:
            return os.path.normcase(os.path.normpath(t.root))
        d = os.path.normcase(t.dir)
        for r in self.roots:
            if d == r or d.startswith(r.rstrip("\\/") + os.sep):
                return r
        return os.path.normcase(os.path.splitdrive(t.dir)[0] + os.sep)

    def ancestors(self, t: Track):
        """Carpetas desde la del archivo hasta la raíz (incluida), en normcase."""
        d = os.path.normcase(os.path.normpath(t.dir))
        root = self.root_of(t)
        for _ in range(64):
            yield d
            if d == root or len(d) <= len(root):
                return
            nd = os.path.dirname(d)
            if nd == d:
                return
            d = nd

    def folder_chain(self, t: Track) -> list[FolderInfo]:
        key = os.path.normcase(t.dir)
        hit = self._folder_cache.get(key)
        if hit is not None:
            return hit
        root = self.root_of(t)
        chain: list[FolderInfo] = []
        d = os.path.normpath(t.dir)
        for depth in range(3):
            nd = os.path.normcase(d)
            if nd == root or len(nd) <= len(root):
                break
            name = os.path.basename(d)
            if not name:
                break
            ap, cleaned = N.parse_folder(name)
            chain.append(FolderInfo(depth, d, name, ap, cleaned))
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
        self._folder_cache[key] = chain
        return chain

    def _dir_tokens(self, t: Track) -> str:
        key = os.path.normcase(t.dir)
        s = self._folder_tokens.get(key)
        if s is None:
            s = " ".join(N.tokens(" ".join(f.name for f in self.folder_chain(t))))
            self._folder_tokens[key] = s
        return s

    # -- índices de búsqueda ---------------------------------------------------
    def warm(self) -> None:
        self._build_hay()
        self._build_artist_index()

    def _build_hay(self) -> None:
        if self._hay is not None:
            return
        hay = []
        for t in self.audio:
            own = " ".join(N.tokens(f"{t.artist} {t.albumartist} {t.composer} {t.title} {t.stem}"))
            hay.append(f" {own} {self._dir_tokens(t)} ")
        self._hay = hay

    def _build_artist_index(self) -> None:
        if self._artist_index is not None:
            return
        idx: dict[str, set[int]] = defaultdict(set)

        def add(s: str | None, tid: int) -> None:
            if not s:
                return
            n = N.norm_artist(s)
            if len(n) >= 5:
                idx[n].add(tid)
            parts = N.split_credits(s)
            if len(parts) > 1:
                for p, _ in parts:
                    pn = N.norm_artist(p)
                    if len(pn) >= 5:
                        idx[pn].add(tid)

        dir_seen: dict[str, list[str]] = {}
        for i, t in enumerate(self.audio):
            add(N.clean_tag(t.artist), i)
            add(N.clean_tag(t.albumartist), i)
            ap, _ = N.parse_artist_title(t.stem)
            add(ap, i)
            dk = os.path.normcase(t.dir)
            names = dir_seen.get(dk)
            if names is None:
                names = []
                for f in self.folder_chain(t):
                    names.append(f.artist_part or (f.cleaned if len(f.cleaned.split()) <= 4 else ""))
                dir_seen[dk] = names
            for n in names:
                add(n, i)
        self._artist_index = {k: sorted(v) for k, v in idx.items()}
        self._artist_keys = list(self._artist_index.keys())

    def artist_names(self) -> Counter:
        """Nombres de artista presentes (etiquetas y, si no hay, carpeta/archivo) con su número de pistas."""
        if getattr(self, "_names", None) is not None:
            return self._names
        c: Counter = Counter()
        for t in self.audio:
            a = N.clean_tag(t.artist) or N.clean_tag(t.albumartist)
            if not a:
                a, _ = N.parse_artist_title(t.stem)
                if not a:
                    for f in self.folder_chain(t):
                        if f.artist_part:
                            a = f.artist_part
                            break
            if a:
                c[N.clean_spaces(a)] += 1
        self._names = c
        return c

    def suggest(self, name: str, limit: int = 5) -> list[tuple[str, int]]:
        names = self.artist_names()
        if not names:
            return []
        keys = list(names.keys())
        q = N.norm_artist(name) or name
        out = process.extract(q, [N.norm_artist(k) or k for k in keys], scorer=fuzz.WRatio, limit=limit * 3,
                              score_cutoff=60)
        seen, res = set(), []
        for _choice, _score, ix in out:
            k = keys[ix]
            if N.artist_key(k) in seen:
                continue
            seen.add(N.artist_key(k))
            res.append((k, names[k]))
            if len(res) >= limit:
                break
        return res

    # -- barrido -----------------------------------------------------------------
    def candidates(self, q: Query, restrict: set[int] | None = None) -> list[int]:
        self._build_hay()
        assert self._hay is not None
        out: set[int] = set()
        hay = self._hay
        if restrict is not None:
            pool = [self.audio_index[i] for i in restrict if i in self.audio_index]
        else:
            pool = range(len(self.audio))
        for qn in q.names:
            if qn.symbolic:
                needle = N.symbol_form(qn.display)
                for i in pool:
                    t = self.audio[i]
                    blob = N.fold(f"{t.artist}\n{t.albumartist}\n{t.title}\n{t.name}\n{t.dir}")
                    if needle in blob:
                        out.add(i)
            else:
                needle = f" {qn.norm} "
                for i in pool:
                    if needle in hay[i]:
                        out.add(i)
        if q.long_names:
            self._build_artist_index()
            assert self._artist_index is not None
            for qn in q.long_names:
                for choice, _score, _ix in process.extract(
                    qn.norm, self._artist_keys, scorer=fuzz.ratio,
                    score_cutoff=q.fuzzy_threshold, limit=None,
                ):
                    out.update(self._artist_index[choice])
        if restrict is not None:
            out = {i for i in out if self.audio[i].id in restrict}
        return sorted(out)

    def evaluate(self, t: Track, q: Query) -> FileMatch | None:
        evs: dict[str, Evidence] = {}

        def add(src: str, kind: str, score: int, reason: str, variant: str, qn: QName) -> None:
            if qn.is_alias:
                score -= 2
            e = evs.get(src)
            if e is None or score > e.score:
                evs[src] = Evidence(src, kind, score, _alias_note(qn) + reason, N.clean_spaces(variant), qn)

        # 1) Etiquetas
        artist = N.clean_tag(t.artist)
        albumartist = N.clean_tag(t.albumartist)
        tag_present = bool(artist or albumartist)
        for fld, val in (("artist", artist), ("albumartist", albumartist)):
            if not val:
                continue
            h = q.match_credit(val)
            if not h:
                continue
            if h.kind == "fuzzy":
                sc = _fuzzy_score("tag", h.ratio, q.fuzzy_threshold)
                reason = f"parecido {int(h.ratio)} % a «{val}» (etiqueta)"
            else:
                sc = SCORES["tag"][h.kind]
                if fld == "albumartist" and h.kind == "exact":
                    sc = 95
                reason = {
                    "exact": "etiqueta de artista exacta" if fld == "artist" else "etiqueta de álbum-artista",
                    "main_collab": f"colaboración en la etiqueta («{val}»)",
                    "with": f"colaboración en la etiqueta («{val}»)",
                    "feat": f"invitado en la etiqueta («{val}»)",
                    "contains": f"la etiqueta dice «{val}»",
                }[h.kind]
            add("tag", h.kind, sc, reason, val, h.qn)
        if q.include_composer:
            comp = N.clean_tag(t.composer)
            if comp:
                h = q.match_credit(comp)
                if h and h.kind in ("exact", "main_collab", "with", "feat"):
                    add("tag", "composer", 75 if h.kind == "exact" else 70, "compositor en la etiqueta", comp, h.qn)
        if t.title:
            qn = q.remix_in(t.title)
            if qn:
                add("tag", "remix", SCORES["tag"]["remix"], f"remix en el título («{t.title}»)", qn.display, qn)

        # 2) Carpetas (la del archivo y hasta dos por encima, sin salir de la raíz)
        for fi in self.folder_chain(t):
            pen = 2 * fi.depth
            where = "nombre de la carpeta" if fi.depth == 0 else "carpeta superior"
            if fi.artist_part:
                h = q.match_credit(fi.artist_part)
                if h:
                    if h.kind == "fuzzy":
                        add("folder", "fuzzy", _fuzzy_score("folder", h.ratio, q.fuzzy_threshold) - pen,
                            f"parecido {int(h.ratio)} % a «{fi.artist_part}» ({where})", fi.artist_part, h.qn)
                    else:
                        reason = {
                            "exact": where,
                            "main_collab": f"colaboración ({where})",
                            "with": f"colaboración ({where})",
                            "feat": f"invitado ({where})",
                            "contains": f"la carpeta es de «{fi.artist_part}»",
                        }[h.kind]
                        add("folder", h.kind, SCORES["folder"][h.kind] - pen, reason, fi.artist_part, h.qn)
                    continue
            h = q.match_credit(fi.cleaned)
            if h:
                if h.kind == "contains":
                    kind = "leading" if h.pos == 0 else "anywhere"
                    reason = f"inicio del {where}" if h.pos == 0 else f"aparece en el {where}"
                    add("folder", kind, SCORES["folder"][kind] - pen, reason, h.qn.display, h.qn)
                elif h.kind == "fuzzy":
                    if len(fi.cleaned.split()) <= 4:
                        add("folder", "fuzzy", _fuzzy_score("folder", h.ratio, q.fuzzy_threshold) - pen,
                            f"parecido {int(h.ratio)} % a «{fi.cleaned}» ({where})", fi.cleaned, h.qn)
                else:
                    reason = where if h.kind == "exact" else f"colaboración ({where})"
                    add("folder", h.kind, SCORES["folder"][h.kind] - pen, reason, fi.cleaned, h.qn)

        # 3) Nombre de archivo
        stem = t.stem
        ap, rest = N.parse_artist_title(stem)
        file_hit = False
        if ap:
            h = q.match_credit(ap)
            if not h:
                loose = N.clean_spaces(_LEADING_NUM.sub("", ap))
                if loose != ap:
                    h = q.match_credit(loose)
                    ap = loose if h else ap
            if h:
                file_hit = True
                if h.kind == "fuzzy":
                    add("file", "fuzzy", _fuzzy_score("file", h.ratio, q.fuzzy_threshold),
                        f"parecido {int(h.ratio)} % a «{ap}» (nombre del archivo)", ap, h.qn)
                else:
                    reason = {
                        "exact": "nombre del archivo",
                        "main_collab": "colaboración (nombre del archivo)",
                        "with": "colaboración (nombre del archivo)",
                        "feat": "invitado (nombre del archivo)",
                        "contains": f"el archivo es de «{ap}»",
                    }[h.kind]
                    add("file", h.kind, SCORES["file"][h.kind], reason, ap, h.qn)
        qn = q.remix_in(stem)
        if qn:
            add("file", "remix", SCORES["file"]["remix"], "remix en el nombre del archivo", qn.display, qn)
            file_hit = True
        if not file_hit and q.long_names:
            st = N.tokens(rest if ap is None else stem)
            for qn in q.long_names:
                pos = N.contains_seq(st, qn.toks)
                if pos < 0:
                    continue
                if pos == 0 and ap is None:
                    add("file", "leading", SCORES["file"]["leading"], "inicio del nombre del archivo", qn.display, qn)
                else:
                    add("file", "anywhere", SCORES["file"]["anywhere"], "aparece en el nombre del archivo", qn.display, qn)
                break

        if not evs:
            return None
        best = max(evs.values(), key=lambda e: e.score)
        others = [e for e in evs.values() if e is not best]
        support = sum(1 for e in others if e.score >= 70 and e.kind not in ("contains",))
        score = min(100, best.score + 5 * min(support, 2))
        reasons = [best.reason] + [e.reason for e in sorted(others, key=lambda e: -e.score)]
        tag_ev = evs.get("tag")
        if tag_present and tag_ev is None:
            score = min(score, 65)
            reasons.append(f"pero la etiqueta dice «{artist or albumartist}»")
        elif tag_ev is not None and tag_ev.kind == "contains":
            score = min(score, 60)
        if score < MINIMUM:
            return None
        label = "alias" if best.qn.is_alias and best.kind == "exact" else KIND_LABEL.get(best.kind, best.kind)
        variant = best.variant
        if best.kind in ("leading", "anywhere"):
            variant = best.qn.display
        return FileMatch(t, int(score), best.kind, best.source, variant, label, reasons, best.qn.is_alias)

    def sweep(self, q: Query, restrict: set[int] | None = None) -> SweepResult:
        t0 = time.perf_counter()
        cand = self.candidates(q, restrict)
        matches: list[FileMatch] = []
        for i in cand:
            m = self.evaluate(self.audio[i], q)
            if m:
                matches.append(m)
        matches.sort(key=lambda m: (-m.score, m.track.path.lower()))
        variants = self._variants(matches, q)
        return SweepResult(q, matches, variants, time.perf_counter() - t0, len(cand))

    @staticmethod
    def _variants(matches: list[FileMatch], q: Query) -> list[Variant]:
        agg: dict[tuple[str, str], list[int]] = defaultdict(list)
        for m in matches:
            agg[m.variant_key].append(m.score)
        out = []
        for (text, label), scores in agg.items():
            best = max(scores)
            on = label != "¿otro artista?" and best >= PROBABLE
            if not q.include_collabs and label in ("colaboración", "invitado (feat.)", "remix"):
                on = False
            out.append(Variant(text, label, len(scores), best, on))
        out.sort(key=lambda v: (-v.count, -v.best, v.text.lower()))
        return out
