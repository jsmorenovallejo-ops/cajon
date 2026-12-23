"""Grid y cues para DJs de electrónica: BPM exacto, dónde cae el «1», estructura (breaks, drops, outro)
y cues automáticos (memory cues y hot cues A–H), guardados en la base de datos y exportables a
rekordbox (XML) y Traktor (NML).

El análisis escucha la canción entera a 11 kHz:
- envolvente de ataques con más peso en los graves (el bombo marca el grid en la electrónica);
- BPM fino por coherencia de fase en toda la canción (y preferencia por BPM enteros, como casi todo
  lo que sale de un DAW);
- el «1» del compás: donde más cambia la energía de un tiempo al siguiente (los elementos entran en el 1);
- secciones por compases según haya bombo/bajo o no, ajustadas a frases de 8 compases.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field

import numpy as np

from . import musicinfo as MI
from .db import DB
from .paths import data_dir, lp

SR = 11025
N_FFT = 512
HOP = 64
FPS = SR / HOP                      # ≈ 172 fotogramas por segundo (5,8 ms)
LATENCY = (N_FFT / 2) / SR + 0.005  # el ataque cae hacia el centro de la ventana (+5 ms medidos con bombos)
WAVE_VERSION = 4

HOT = "ABCDEFGH"
# los colores de los hot cues de rekordbox / CDJ
PALETTE = {"Verde": "#28E214", "Aguamarina": "#10B176", "Azul": "#305AFF", "Morado": "#9032FF",
           "Rosa": "#DE44CF", "Rojo": "#E62828", "Naranja": "#E0641B", "Amarillo": "#B4BE04"}
KIND_COLOR = {"Inicio": "#28E214", "Groove": "#10B176", "Break": "#305AFF", "Drop": "#E62828", "Outro": "#9032FF",
              "Mix out": "#E0641B", "Frase": "#B4BE04"}


# ---------------------------------------------------------------------------
# Datos
# ---------------------------------------------------------------------------
@dataclass
class Grid:
    bpm: float
    offset: float          # segundos de un «1» (primer tiempo de un compás); el grid sigue a ambos lados
    locked: bool = False
    beats_per_bar: int = 4

    @property
    def beat(self) -> float:
        return 60.0 / self.bpm if self.bpm > 0 else 0.5

    @property
    def bar(self) -> float:
        return self.beat * self.beats_per_bar

    def index(self, t: float) -> float:
        """Tiempos (beats) desde el «1» de referencia (puede ser negativo)."""
        return (t - self.offset) / self.beat

    def time(self, i: float) -> float:
        return self.offset + i * self.beat

    def snap(self, t: float, step: float = 1.0) -> float:
        """El tiempo (o compás, con step=4) más cercano."""
        return self.time(round(self.index(t) / step) * step)

    def bar_beat(self, t: float) -> tuple[int, int]:
        i = int(np.floor(self.index(t) + 2e-3))  # medio milisegundo de margen (redondeos)
        return i // self.beats_per_bar + 1, i % self.beats_per_bar + 1

    def label(self, t: float) -> str:
        b, k = self.bar_beat(t)
        return f"{b}.{k}"

    def normalized(self) -> "Grid":
        """El «1» de referencia dentro del primer compás (0 ≤ offset < bar)."""
        return Grid(self.bpm, float(self.offset % self.bar), self.locked, self.beats_per_bar)

    def first_downbeat(self, after: float = 0.0) -> float:
        return self.time(np.ceil((after - self.offset) / self.bar - 1e-6) * self.beats_per_bar)


@dataclass
class Cue:
    pos: float
    name: str = ""
    color: str = ""
    slot: int = -1         # -1 = memory cue; 0–7 = hot cue A–H
    auto: bool = False
    id: int | None = None

    @property
    def is_hot(self) -> bool:
        return 0 <= self.slot < 8

    @property
    def letter(self) -> str:
        return HOT[self.slot] if self.is_hot else ""


@dataclass
class Section:
    start: float
    end: float
    kind: str              # intro | main | break | outro


@dataclass
class Analysis:
    duration: float
    grid: Grid | None
    confidence: float
    sections: list[Section] = field(default_factory=list)
    cues: list[Cue] = field(default_factory=list)
    start: float = 0.0     # donde empieza a sonar
    end: float = 0.0       # donde deja de sonar
    bands: np.ndarray | None = None   # (3, n) uint8: graves, medios, agudos (para dibujar la onda)
    wave_fps: float = FPS


# ---------------------------------------------------------------------------
# Análisis
# ---------------------------------------------------------------------------
def _frames(x: np.ndarray, progress=None, cancel=None):
    """Bandas por fotograma y envolvente de ataques del bombo."""
    n = (x.size - N_FFT) // HOP + 1
    if n < FPS * 4:
        raise ValueError("la canción es demasiado corta para hacer un grid")
    win = np.hanning(N_FFT).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(x, N_FFT)[::HOP][:n]
    low = np.empty(n, np.float32)
    mid = np.empty(n, np.float32)
    high = np.empty(n, np.float32)
    fl = np.empty(n, np.float32)
    prev = None
    step = 4096
    for i in range(0, n, step):
        if cancel is not None and cancel.is_set():
            raise InterruptedError
        mag = np.abs(np.fft.rfft(frames[i:i + step] * win, axis=1)).astype(np.float32)
        low[i:i + step] = np.sqrt((mag[:, 1:8] ** 2).mean(axis=1))       # ≈ 20–150 Hz
        mid[i:i + step] = np.sqrt((mag[:, 8:94] ** 2).mean(axis=1))      # ≈ 150 Hz–2 kHz
        high[i:i + step] = np.sqrt((mag[:, 94:] ** 2).mean(axis=1))      # ≈ 2–5,5 kHz
        # flujo LINEAL en graves: el bombo es el golpe grave más fuerte (el bajo a contratiempo y los
        # charles no deben arrastrar el grid, y en escala logarítmica sí lo hacen)
        lowsum = mag[:, 1:7].sum(axis=1)
        if prev is not None:
            lowsum = np.concatenate([[prev], lowsum])
        d = np.maximum(np.diff(lowsum), 0)
        if prev is None:
            d = np.concatenate([[0.0], d])
        fl[i:i + step] = d
        prev = lowsum[-1]
        if progress:
            progress(min(1.0, (i + step) / n))
    return low, mid, high, fl


def _detrend(o: np.ndarray, seconds: float = 0.4) -> np.ndarray:
    k = max(1, int(FPS * seconds))
    trend = np.convolve(o, np.ones(k) / k, mode="same")
    o = np.maximum(o - trend, 0)
    s = o.std()
    return o / s if s > 0 else o


BINS = 96


def _comb(t: np.ndarray, w: np.ndarray, bpm: float) -> np.ndarray:
    """Histograma de la fase de los ataques dentro del tiempo (96 casillas). Con el tempo bueno sale un pico
    afilado en el bombo; el contratiempo (charles, bajo) hace su propio pico en vez de restar."""
    ph = (t * (bpm / 60.0)) % 1.0
    h = np.bincount((ph * BINS).astype(int) % BINS, weights=w, minlength=BINS)
    return h + 0.5 * (np.roll(h, 1) + np.roll(h, -1))


def _sharp(h: np.ndarray) -> float:
    return float(h.max() / (h.mean() + 1e-9))


def _peak_phase(h: np.ndarray) -> float:
    """Fase (0–1) del pico, afinada con la media circular de las casillas vecinas."""
    k = int(np.argmax(h))
    idx = np.arange(k - 4, k + 5)
    z = (h[idx % BINS] * np.exp(2j * np.pi * idx / BINS)).sum()
    return (np.angle(z) / (2 * np.pi)) % 1.0


def find_grid(onset: np.ndarray, low: np.ndarray, high: np.ndarray, bpm_hint: float) -> tuple[Grid, float]:
    t = np.arange(onset.size) / FPS + LATENCY
    thr = np.percentile(onset, 80)
    sel = onset > thr
    tt, ww = t[sel], onset[sel] - thr
    # BPM fino alrededor de la pista, y luego todavía más fino
    bpms = np.arange(bpm_hint - 1.5, bpm_hint + 1.5 + 1e-9, 0.02)
    sc = np.array([_sharp(_comb(tt, ww, b)) for b in bpms])
    best = float(bpms[int(np.argmax(sc))])
    fine = np.arange(best - 0.03, best + 0.03 + 1e-9, 0.004)
    sc2 = np.array([_sharp(_comb(tt, ww, b)) for b in fine])
    bpm = float(fine[int(np.argmax(sc2))])
    top = float(sc2.max())
    # los DAW exportan casi siempre BPM enteros (o con .5): si encaja igual de bien, ese
    for cand in (float(round(bpm)), round(bpm * 2) / 2):
        if abs(cand - bpm) <= 0.08 and _sharp(_comb(tt, ww, cand)) >= 0.97 * top:
            bpm = cand
            break
    else:
        bpm = round(bpm, 2)
    h = _comb(tt, ww, bpm)
    conf = float(np.clip((_sharp(h) - 1.0) / 6.0, 0, 1))
    beat = 60.0 / bpm
    b0 = _peak_phase(h) * beat   # un tiempo cualquiera (el bombo)
    # el «1»: el tiempo del compás donde más cambia la energía (graves y agudos) respecto al anterior
    nb = int((onset.size / FPS - b0) / beat)
    if nb >= 16:
        idx = np.clip(((b0 + np.arange(nb + 1) * beat - LATENCY) * FPS).astype(int), 0, onset.size - 1)

        def per_beat(e):
            c = np.concatenate([[0.0], np.cumsum(e, dtype=np.float64)])
            s = (c[idx[1:]] - c[idx[:-1]]) / np.maximum(1, idx[1:] - idx[:-1])
            return 20 * np.log10(s + 1e-6)
        L, H = per_beat(low), per_beat(high)
        nov = np.abs(np.diff(L, prepend=L[0])) + 0.6 * np.abs(np.diff(H, prepend=H[0]))
        score = [nov[p::4].sum() for p in range(4)]
        b0 += int(np.argmax(score)) * beat
    return Grid(bpm, b0).normalized(), conf


def _bars(e: np.ndarray, g: Grid, first: float, n: int) -> np.ndarray:
    c = np.concatenate([[0.0], np.cumsum(e, dtype=np.float64)])
    edges = np.clip(((first + np.arange(n + 1) * g.bar - LATENCY) * FPS).astype(int), 0, e.size)
    s = (c[edges[1:]] - c[edges[:-1]]) / np.maximum(1, edges[1:] - edges[:-1])
    return 20 * np.log10(s + 1e-6)


def _two_levels(v: np.ndarray) -> float | None:
    """Umbral entre «ligero» y «lleno» (2 grupos); None si no hay dos niveles claros (≥ 3 dB)."""
    if v.size < 8:
        return None
    lo, hi = np.percentile(v, 20), np.percentile(v, 85)
    for _ in range(12):
        cut = (lo + hi) / 2
        a, b = v[v <= cut], v[v > cut]
        if not a.size or not b.size:
            return None
        lo, hi = a.mean(), b.mean()
    return (lo + hi) / 2 if hi - lo >= 3.0 else None


def find_sections(low: np.ndarray, mid: np.ndarray, high: np.ndarray, g: Grid, start: float, end: float
                  ) -> list[Section]:
    """Secciones por compases: 2 = lleno (bombo y todo), 1 = ligero (bombo con poco más), 0 = sin bombo."""
    first = g.first_downbeat(start - g.beat * 0.25)
    n = int((end - first) / g.bar)
    if n < 8:
        return [Section(start, end, "main")]
    L = _bars(low, g, first, n)
    T = _bars(low + mid + high, g, first, n)
    kick = L > np.percentile(L, 85) - 9.0
    cut = _two_levels(T[kick]) if kick.sum() >= 8 else None
    full = kick & (T > cut) if cut is not None else kick.copy()
    state = np.where(full, 2, np.where(kick, 1, 0))
    st = state.copy()
    for i in range(1, n - 1):  # un compás suelto no cambia la sección
        if state[i - 1] == state[i + 1] != state[i]:
            st[i] = state[i - 1]
    # tramos seguidos, con las fronteras ajustadas a frases de 8 compases (o 4 si no cuadra)
    edges = [i for i in range(1, n) if st[i] != st[i - 1]]
    cuts = [0]
    for e in edges:
        s8, s4 = int(round(e / 8) * 8), int(round(e / 4) * 4)
        e2 = s8 if abs(s8 - e) <= 2 else s4
        if cuts[-1] < e2 < n:
            cuts.append(e2)
    cuts.append(n)
    segs: list[list] = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        v = int(np.bincount(st[a:b], minlength=3).argmax())
        if segs and (segs[-1][2] == v or b - a < 4):
            segs[-1][1] = b
        else:
            segs.append([a, b, v])
    fulls = [i for i, s in enumerate(segs) if s[2] == 2]
    if not fulls:
        return [Section(start, end, "main")]
    labels = []
    for i, (_a, _b, v) in enumerate(segs):
        if i < fulls[0]:
            labels.append("intro")
        elif i > fulls[-1]:
            labels.append("outro")
        else:
            labels.append("break" if v == 0 else "main")
    out: list[Section] = []
    t = lambda b: first + b * g.bar  # noqa: E731
    for (a, b, _v), lab in zip(segs, labels):
        if out and out[-1].kind == lab:
            out[-1].end = min(end, t(b))
        else:
            out.append(Section(t(a), min(end, t(b)), lab))
    if out[0].start > start + 0.5 and out[0].kind != "intro":
        out.insert(0, Section(start, out[0].start, "intro"))
    return out


def auto_cues(g: Grid, sections: list[Section], start: float, end: float) -> list[Cue]:
    """Los puntos que usa un DJ de electrónica: inicio, breaks, drops, outro y mix out.
    Se crean como memory cues y, por orden, como hot cues A–H."""
    pts: list[tuple[float, str]] = []
    first = g.first_downbeat(start - g.beat * 0.25)
    pts.append((first, "Inicio"))
    nb = nd = 0
    seen_main = False
    for s in sections:
        if s.kind == "main":
            if seen_main or nb:
                nd += 1
                pts.append((s.start, "Drop" if nd == 1 else f"Drop {nd}"))
            elif s.start - first >= 8 * g.bar:
                pts.append((s.start, "Groove"))  # donde arranca el tema tras el intro
            seen_main = True
        elif s.kind == "break":
            nb += 1
            pts.append((s.start, "Break" if nb == 1 else f"Break {nb}"))
        elif s.kind == "outro":
            pts.append((s.start, "Outro"))
    if not any(n == "Drop" for _, n in pts):
        # sin estructura clara (techno de bucle): una marca cada 32 compases para mezclar por frases
        k = 1
        while first + k * 32 * g.bar < end - 16 * g.bar and k <= 4:
            pts.append((first + k * 32 * g.bar, f"Compás {k * 32 + 1}"))
            k += 1
    last_main = max((s.end for s in sections if s.kind in ("main", "break")), default=end)
    mix_out = g.snap(min(last_main, end) - 32 * g.bar, 4)
    if mix_out > first + 32 * g.bar and all(abs(mix_out - p) > 8 * g.bar for p, _ in pts):
        pts.append((mix_out, "Mix out"))
    pts = sorted({round(p, 4): n for p, n in pts if 0 <= p < end}.items())
    cues = []
    for i, (p, n) in enumerate(pts):
        base = n.split(" ")[0] if not n.startswith("Compás") else "Frase"
        color = KIND_COLOR.get(base, KIND_COLOR["Frase"])
        cues.append(Cue(p, n, color, -1, True))
        if i < 8:
            cues.append(Cue(p, n, color, i, True))
    return cues


def analyze(path: str, bpm_hint: float = 0.0, progress=None, cancel: threading.Event | None = None) -> Analysis:
    from .decode import decode
    x, sr = decode(path, 0.0, None, rate=SR)
    dur = x.size / SR
    low, mid, high, fl = _frames(x, progress, cancel)
    peak = np.percentile(low + mid + high, 99) or 1.0
    loud = np.nonzero((low + mid + high) > peak * 0.04)[0]
    start = float(loud[0] / FPS) if loud.size else 0.0
    end = float(loud[-1] / FPS + LATENCY) if loud.size else dur
    bands = np.vstack([low, mid * 1.6, high * 2.4])  # los agudos tienen menos energía: un poco de ayuda para verlos
    ref = float(np.percentile(bands.max(axis=0), 99.5)) + 1e-9  # la misma escala para las tres (como en los CDJ)
    bands = np.clip(bands / ref * 255, 0, 255).astype(np.uint8)
    onset = _detrend(fl)  # el grid lo marca el bombo
    hint = bpm_hint if 60 <= (bpm_hint or 0) <= 200 else 0.0
    if not hint:
        a = int(max(0, dur / 2 - 45) * SR)
        hint, _c = MI.estimate_bpm(x[a:a + 90 * SR], SR)
    if not hint:
        return Analysis(dur, None, 0.0, [], [], start, end, bands)
    g, conf = find_grid(onset, low, high, hint)
    secs = find_sections(low, mid, high, g, start, end)
    return Analysis(dur, g, conf, secs, auto_cues(g, secs, start, end), start, end, bands)


# ---------------------------------------------------------------------------
# Onda en caché (para abrir al instante la segunda vez)
# ---------------------------------------------------------------------------
def _cache_file(path: str) -> str:
    try:
        st = os.stat(lp(path))
        key = f"{os.path.normcase(path)}|{st.st_size}|{int(st.st_mtime)}"
    except OSError:
        key = os.path.normcase(path)
    d = os.path.join(data_dir(), "ondas")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, hashlib.sha1(key.encode("utf-8")).hexdigest() + ".npz")


def save_cache(path: str, a: Analysis) -> None:
    meta = {"v": WAVE_VERSION, "duration": a.duration, "confidence": a.confidence, "start": a.start, "end": a.end,
            "grid": asdict(a.grid) if a.grid else None, "sections": [asdict(s) for s in a.sections],
            "cues": [asdict(c) for c in a.cues]}
    try:
        np.savez_compressed(_cache_file(path), bands=a.bands if a.bands is not None else np.zeros((3, 0), np.uint8),
                            meta=np.frombuffer(json.dumps(meta).encode("utf-8"), dtype=np.uint8))
    except OSError:
        pass


def load_cache(path: str) -> Analysis | None:
    f = _cache_file(path)
    if not os.path.exists(f):
        return None
    try:
        z = np.load(f)
        meta = json.loads(bytes(z["meta"]).decode("utf-8"))
        if meta.get("v") != WAVE_VERSION:
            return None
        g = Grid(**meta["grid"]) if meta.get("grid") else None
        return Analysis(meta["duration"], g, meta["confidence"], [Section(**s) for s in meta["sections"]],
                        [Cue(**c) for c in meta["cues"]], meta["start"], meta["end"], z["bands"])
    except Exception:
        return None


def get_analysis(path: str, bpm_hint: float = 0.0, progress=None, cancel=None) -> Analysis:
    a = load_cache(path)
    if a is None:
        a = analyze(path, bpm_hint, progress, cancel)
        save_cache(path, a)
    return a


# ---------------------------------------------------------------------------
# Base de datos
# ---------------------------------------------------------------------------
def load(db: DB, path: str) -> tuple[Grid | None, list[Cue]]:
    with db.connect() as con:
        g = con.execute("SELECT bpm, offset, locked FROM grids WHERE path=?", (path,)).fetchone()
        rows = con.execute("SELECT id, slot, pos, name, color, auto FROM cues WHERE path=? ORDER BY pos, slot",
                           (path,)).fetchall()
    grid = Grid(g["bpm"], g["offset"], bool(g["locked"])) if g else None
    return grid, [Cue(r["pos"], r["name"] or "", r["color"] or "", r["slot"], bool(r["auto"]), r["id"]) for r in rows]


def save_grid(db: DB, path: str, g: Grid | None, source: str = "manual", con=None) -> None:
    own = con is None
    con = con or db.connect()
    try:
        if g is None:
            con.execute("DELETE FROM grids WHERE path=?", (path,))
        else:
            g = g.normalized()
            con.execute("INSERT OR REPLACE INTO grids(path, bpm, offset, locked, source, updated) VALUES(?,?,?,?,?,?)",
                        (path, round(g.bpm, 3), round(g.offset, 5), int(g.locked), source, time.time()))
            # el BPM del grid es más fino que el del análisis rápido: que lo use toda la app
            con.execute("UPDATE quality SET bpm=? WHERE path=?", (round(g.bpm, 2), path))
        if own:
            con.commit()
    finally:
        if own:
            con.close()


def save_cues(db: DB, path: str, cues: list[Cue], con=None) -> None:
    own = con is None
    con = con or db.connect()
    try:
        con.execute("DELETE FROM cues WHERE path=?", (path,))
        con.executemany("INSERT INTO cues(path, slot, pos, name, color, auto) VALUES(?,?,?,?,?,?)",
                        [(path, c.slot, round(c.pos, 5), c.name, c.color, int(c.auto)) for c in cues])
        if own:
            con.commit()
    finally:
        if own:
            con.close()


def load_marks(db: DB, paths: list[str]) -> dict[str, tuple[Grid | None, list[Cue]]]:
    """{ruta normalizada: (grid, cues)} para exportar."""
    want = {os.path.normcase(p): p for p in paths}
    out: dict[str, tuple[Grid | None, list[Cue]]] = {}
    with db.connect() as con:
        for r in con.execute("SELECT path, bpm, offset, locked FROM grids"):
            k = os.path.normcase(r["path"])
            if k in want:
                out[k] = (Grid(r["bpm"], r["offset"], bool(r["locked"])), [])
        for r in con.execute("SELECT path, slot, pos, name, color, auto FROM cues ORDER BY pos, slot"):
            k = os.path.normcase(r["path"])
            if k in want:
                out.setdefault(k, (None, []))[1].append(Cue(r["pos"], r["name"] or "", r["color"] or "", r["slot"],
                                                            bool(r["auto"])))
    return out


def summary(db: DB) -> dict[str, tuple[bool, int]]:
    """{ruta normalizada: (tiene grid, nº de cues)} para la lista de canciones."""
    out: dict[str, tuple[bool, int]] = {}
    with db.connect() as con:
        for r in con.execute("SELECT path FROM grids"):
            out[os.path.normcase(r["path"])] = (True, 0)
        for r in con.execute("SELECT path, COUNT(*) AS n FROM cues WHERE slot >= 0 OR slot = -1 GROUP BY path"):
            k = os.path.normcase(r["path"])
            out[k] = (out.get(k, (False, 0))[0], r["n"])
    return out


def merge_auto(existing: list[Cue], auto: list[Cue]) -> list[Cue]:
    """Cues automáticos nuevos sin pisar los que pusiste tú (los hot cues ocupados se respetan)."""
    manual = [c for c in existing if not c.auto]
    used = {c.slot for c in manual if c.is_hot}
    out = list(manual)
    free = [s for s in range(8) if s not in used]
    hot_auto = [c for c in auto if c.is_hot]
    for c in auto:
        if c.is_hot:
            continue
        if any(abs(m.pos - c.pos) < 0.05 and not m.is_hot for m in manual):
            continue
        out.append(c)
    for c in hot_auto:
        if not free:
            break
        if any(abs(m.pos - c.pos) < 0.05 and m.is_hot for m in manual):
            continue
        out.append(Cue(c.pos, c.name, c.color, free.pop(0), True))
    return sorted(out, key=lambda c: (c.pos, c.slot))


@dataclass
class PrepareResult:
    done: int = 0
    skipped: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)


def prepare(db: DB, paths: list[str], bpms: dict[str, float] | None = None, overwrite: bool = False,
            progress=None, cancel: threading.Event | None = None) -> PrepareResult:
    """Grid y cues automáticos para muchas canciones (lo que ya tenga grid se salta, salvo overwrite).
    Nunca toca un grid bloqueado ni los cues que pusiste a mano."""
    res = PrepareResult()
    bpms = bpms or {}
    for n, p in enumerate(paths, 1):
        if cancel is not None and cancel.is_set():
            break
        if progress:
            progress(f"Preparando {os.path.basename(p)}", n - 1, len(paths))
        try:
            g0, cues0 = load(db, p)
            if g0 is not None and not overwrite:
                res.skipped += 1
                continue
            a = get_analysis(p, bpms.get(os.path.normcase(p), 0.0), cancel=cancel)
            if a.grid is None:
                res.errors.append((p, "no tiene un ritmo claro para hacer un grid"))
                continue
            con = db.connect()
            try:
                if g0 is None or not g0.locked:
                    save_grid(db, p, a.grid, "auto", con)
                    grid = a.grid
                else:
                    grid = g0
                auto = a.cues if grid is a.grid else auto_cues(grid, a.sections, a.start, a.end)
                save_cues(db, p, merge_auto([c for c in cues0 if not c.auto], auto), con)
                con.commit()
            finally:
                con.close()
            res.done += 1
        except InterruptedError:
            break
        except Exception as e:
            res.errors.append((p, str(e)[:200]))
    return res
