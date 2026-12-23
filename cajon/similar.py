"""«Suena parecido a esta»: busca en tu biblioteca las canciones con un sonido parecido.

Cada canción tiene una huella de 47 números (timbre, ritmo, energía, armonía; ver musicinfo.features).
Se normalizan con la media y la desviación de TU biblioteca (así «parecido» es relativo a lo que tienes)
y se comparan por bloques con pesos: lo que más pesa es el timbre (cómo suena), luego el tempo.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np

from . import musicinfo as MI
from . import normalize as N
from .models import Track

W = {"timbre": 0.55, "ritmo": 0.12, "energia": 0.08, "armonia": 0.10}
W_BPM = 0.15


@dataclass
class Match:
    track: Track
    score: int          # 0–100
    reasons: list[str]


class SimilarityIndex:
    def __init__(self, tracks: list[Track], rows: dict[str, dict]):
        keep, feats, bpm, cam, energy, genre, artist = [], [], [], [], [], [], []
        for t in tracks:
            r = rows.get(os.path.normcase(t.path)) or {}
            blob = r.get("features")
            if not blob or r.get("error"):
                continue
            f = np.frombuffer(blob, dtype="<f4")
            if f.size != MI.FEATURE_DIM or not np.isfinite(f).all() or not f[:32].any():
                continue
            if r.get("peak") is not None and r.get("peak") < -60:
                continue  # silencio o casi: no tiene sentido compararlo
            keep.append(t)
            feats.append(f)
            bpm.append(float(r.get("bpm") or 0))
            cam.append(r.get("camelot") or "")
            energy.append(float(r.get("energy") or 0))
            genre.append(N.fold(t.genre or ""))
            artist.append(N.artist_key(N.clean_tag(t.artist) or N.clean_tag(t.albumartist)) or "")
        self.tracks = keep
        self.index = {os.path.normcase(t.path): i for i, t in enumerate(keep)}
        self.bpm = np.array(bpm)
        self.cam = cam
        self.energy = np.array(energy)
        self.genre = genre
        self.artist = artist
        if keep:
            F = np.vstack(feats).astype(np.float64)
            mu, sd = F.mean(axis=0), F.std(axis=0)
            sd[sd < 1e-6] = 1.0
            self.Z = (F - mu) / sd
        else:
            self.Z = np.zeros((0, MI.FEATURE_DIM))

    def __len__(self) -> int:
        return len(self.tracks)

    def _block_dist(self, i: int, name: str) -> np.ndarray:
        sl = MI.BLOCKS[name]
        d = self.Z[:, sl] - self.Z[i, sl]
        return np.sqrt((d ** 2).mean(axis=1))

    def _bpm_dist(self, i: int) -> np.ndarray:
        b0 = self.bpm[i]
        if not b0:
            return np.zeros(len(self.tracks))
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.log2(np.where(self.bpm > 0, self.bpm / b0, 1.0))
        r = np.abs(r - np.round(r))  # doble/mitad de tempo cuenta como igual
        d = r / 0.06  # 6 % de diferencia ≈ 1
        d[self.bpm == 0] = 1.0
        return d

    def similar(self, path: str, n: int = 60, same_artist: bool = False, bpm_window: float = 0.0,
                key_compatible: bool = False, pool: set[str] | None = None) -> list[Match]:
        i = self.index.get(os.path.normcase(path))
        if i is None or len(self.tracks) < 2:
            return []
        blocks = {name: self._block_dist(i, name) for name in W}
        bd = self._bpm_dist(i)
        dist = sum(W[k] * blocks[k] for k in W) + W_BPM * bd
        others = np.arange(len(self.tracks)) != i
        ref = float(np.median(dist[others])) or 1.0
        score = 100 * np.exp(-np.log(2) * (dist / ref) ** 2)  # la distancia típica = 50 %
        mask = others.copy()
        if not same_artist and self.artist[i]:
            mask &= np.array([a != self.artist[i] for a in self.artist])
        if bpm_window and self.bpm[i]:
            mask &= bd * 0.06 <= bpm_window
        if key_compatible and self.cam[i]:
            ok = set(MI.compatible(self.cam[i]))
            mask &= np.array([c in ok for c in self.cam])
        if pool is not None:
            mask &= np.array([os.path.normcase(t.path) in pool for t in self.tracks])
        order = np.argsort(-np.where(mask, score, -1))
        out = []
        tb = {k: float(np.median(v[others])) for k, v in blocks.items()}
        for j in order[:n]:
            if not mask[j] or score[j] < 35:
                break
            out.append(Match(self.tracks[j], int(round(score[j])), self._reasons(i, int(j), blocks, bd, tb)))
        return out

    def _reasons(self, i: int, j: int, blocks: dict, bd: np.ndarray, typical: dict) -> list[str]:
        r = []
        t = blocks["timbre"][j] / (typical["timbre"] or 1)
        if t < 0.45:
            r.append("timbre casi igual")
        elif t < 0.75:
            r.append("timbre muy parecido")
        elif t < 0.95:
            r.append("timbre parecido")
        if self.bpm[i] and self.bpm[j]:
            pct = bd[j] * 6
            if pct < 1.5:
                r.append("mismo tempo")
            elif pct < 6:
                r.append(f"tempo cercano ({pct:.0f} %)".replace(".", ","))
        if self.cam[i] and self.cam[j] in MI.compatible(self.cam[i]):
            r.append("tono compatible")
        if self.energy[i] and self.energy[j] and abs(self.energy[i] - self.energy[j]) <= 1:
            r.append("energía parecida")
        if self.genre[i] and self.genre[i] == self.genre[j]:
            r.append("mismo estilo")
        if blocks["ritmo"][j] / (typical["ritmo"] or 1) < 0.5:
            r.append("ritmo parecido")
        return r or ["parecido en general"]
