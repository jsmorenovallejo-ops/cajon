"""Etiquetas automáticas desde Discogs (con token personal) o MusicBrainz (sin cuenta).

Flujo: agrupar por disco (carpeta) → buscar candidatos → elegir el mejor (y dejar cambiarlo) →
emparejar cada archivo con su pista → propuesta de cambios → escribir (con copia de lo anterior para
poder deshacer desde el Historial).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

from rapidfuzz import fuzz

from . import VERSION
from . import normalize as N
from .db import DB
from .models import Track
from .paths import lp

USER_AGENT = f"Cajon/{VERSION} (organizador de musica)"
FIELDS = ("title", "artist", "album", "albumartist", "year", "track", "genre", "label", "catalog")
FIELD_LABEL = {"title": "Título", "artist": "Artista", "album": "Álbum", "albumartist": "Artista del álbum",
               "year": "Año", "track": "Pista", "genre": "Género", "label": "Sello", "catalog": "Catálogo"}

Fetch = Callable[[str, dict], object]


# ---------------------------------------------------------------------------
# HTTP con caché y límite de peticiones
# ---------------------------------------------------------------------------
class Web:
    def __init__(self, db: DB | None = None, discogs_token: str = ""):
        self.db = db
        self.token = discogs_token.strip()
        self._last: dict[str, float] = {}
        if db is not None:
            with db.connect() as con:
                con.execute("CREATE TABLE IF NOT EXISTS web_cache(url TEXT PRIMARY KEY, body TEXT, ts REAL)")

    def _wait(self, host: str) -> None:
        gap = 1.1  # Discogs: 60/min con token · MusicBrainz: 1/s
        last = self._last.get(host, 0)
        d = time.time() - last
        if d < gap:
            time.sleep(gap - d)
        self._last[host] = time.time()

    def get_json(self, url: str, max_age: float = 30 * 86400) -> object:
        if self.db is not None:
            with self.db.connect() as con:
                r = con.execute("SELECT body, ts FROM web_cache WHERE url=?", (url,)).fetchone()
            if r and time.time() - r["ts"] < max_age:
                return json.loads(r["body"])
        body = self.get_bytes(url).decode("utf-8")
        if self.db is not None:
            with self.db.connect() as con:
                con.execute("INSERT OR REPLACE INTO web_cache(url, body, ts) VALUES(?,?,?)", (url, body, time.time()))
        return json.loads(body)

    def get_bytes(self, url: str) -> bytes:
        host = urllib.parse.urlparse(url).netloc
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if "discogs.com" in host and self.token:
            headers["Authorization"] = f"Discogs token={self.token}"
        for attempt in range(5):
            self._wait(host)
            req = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    return resp.read()
            except urllib.error.HTTPError as e:
                if e.code in (429, 502, 503) and attempt < 4:
                    time.sleep(2 + attempt * 3)  # el servidor pide calma: esperar y reintentar
                    continue
                if e.code == 401:
                    raise PermissionError("Discogs rechaza el token: revísalo en Ajustes") from e
                raise
        raise RuntimeError("sin respuesta")


# ---------------------------------------------------------------------------
# Modelo común
# ---------------------------------------------------------------------------
@dataclass
class RemoteTrack:
    position: str
    title: str
    artist: str
    duration: float


@dataclass
class Candidate:
    source: str          # discogs | musicbrainz
    id: str
    title: str
    artist: str
    year: str = ""
    label: str = ""
    catalog: str = ""
    country: str = ""
    format: str = ""
    genre: str = ""
    thumb: str = ""
    cover_url: str = ""
    tracks: list[RemoteTrack] = field(default_factory=list)
    detailed: bool = False

    def describe(self) -> str:
        parts = [f"{self.artist} – {self.title}"]
        parts += [x for x in (self.label + (f" {self.catalog}" if self.catalog else ""), self.year, self.format,
                              self.country) if x]
        return " · ".join(parts)


def _clean_artist(name: str) -> str:
    return re.sub(r"\s*\(\d+\)$", "", name or "").replace("*", "").strip()


def _dur(s: str | int | None) -> float:
    if not s:
        return 0.0
    if isinstance(s, (int, float)):
        return float(s) / (1000 if s > 10000 else 1)
    try:
        parts = [int(p) for p in str(s).split(":")]
    except ValueError:
        return 0.0
    v = 0
    for p in parts:
        v = v * 60 + p
    return float(v)


# ---------------------------------------------------------------------------
# Discogs
# ---------------------------------------------------------------------------
class Discogs:
    BASE = "https://api.discogs.com"

    def __init__(self, web: Web):
        self.web = web

    def search(self, artist: str, album: str = "", track: str = "", limit: int = 6) -> list[Candidate]:
        if not self.web.token:
            raise PermissionError("Discogs necesita tu token personal (Ajustes → General)")
        q = {"type": "release", "per_page": str(limit)}
        if artist:
            q["artist"] = artist
        if album:
            q["release_title"] = album
        if track:
            q["track"] = track
        data = self.web.get_json(f"{self.BASE}/database/search?{urllib.parse.urlencode(q)}")
        out = []
        for r in data.get("results", [])[:limit]:
            title = r.get("title", "")
            art, _, alb = title.partition(" - ")
            labels = r.get("label") or []
            out.append(Candidate(
                "discogs", str(r.get("id")), alb or title, _clean_artist(art), str(r.get("year") or ""),
                labels[0] if labels else "", r.get("catno", "") if r.get("catno") != "none" else "",
                r.get("country", ""), ", ".join((r.get("format") or [])[:2]),
                ", ".join(r.get("style") or r.get("genre") or []), r.get("thumb", ""), r.get("cover_image", "")))
        return out

    def details(self, c: Candidate) -> Candidate:
        d = self.web.get_json(f"{self.BASE}/releases/{c.id}")
        artists = d.get("artists") or []
        c.artist = _join_discogs(artists) or c.artist
        c.title = d.get("title") or c.title
        c.year = str(d.get("year") or c.year or "")
        labels = d.get("labels") or []
        if labels:
            c.label = _clean_artist(labels[0].get("name", ""))
            cat = labels[0].get("catno", "")
            c.catalog = "" if cat.lower() == "none" else cat
        styles = d.get("styles") or d.get("genres") or []
        c.genre = styles[0] if styles else c.genre
        imgs = d.get("images") or []
        prim = next((i for i in imgs if i.get("type") == "primary"), imgs[0] if imgs else None)
        if prim:
            c.cover_url = prim.get("uri") or c.cover_url
        c.tracks = []
        for t in d.get("tracklist") or []:
            if t.get("type_", "track") != "track":
                continue
            c.tracks.append(RemoteTrack(t.get("position", ""), t.get("title", ""),
                                        _join_discogs(t.get("artists") or []) or c.artist, _dur(t.get("duration"))))
        c.detailed = True
        return c


def _join_discogs(artists: list[dict]) -> str:
    out = ""
    for a in artists:
        out += _clean_artist(a.get("anv") or a.get("name", ""))
        j = (a.get("join") or "").strip()
        if j:
            out += f" {j} " if j not in (",",) else ", "
    return N.clean_spaces(out.rstrip(" ,&"))


# ---------------------------------------------------------------------------
# MusicBrainz (+ Cover Art Archive)
# ---------------------------------------------------------------------------
class MusicBrainz:
    BASE = "https://musicbrainz.org/ws/2"

    def __init__(self, web: Web):
        self.web = web

    @staticmethod
    def _q(s: str) -> str:
        return '"' + s.replace('"', " ").replace("\\", " ") + '"'

    def search(self, artist: str, album: str = "", track: str = "", limit: int = 6) -> list[Candidate]:
        parts = []
        if artist:
            parts.append(f"artist:{self._q(artist)}")
        if album:
            parts.append(f"release:{self._q(album)}")
        if track and not album:
            # buscar la grabación y quedarse con sus discos
            q = " AND ".join(parts + [f"recording:{self._q(track)}"])
            data = self.web.get_json(f"{self.BASE}/recording/?query={urllib.parse.quote(q)}&fmt=json&limit={limit}")
            out = []
            for rec in data.get("recordings", []):
                for rel in (rec.get("releases") or [])[:2]:
                    out.append(self._cand(rel, rec.get("artist-credit")))
            return out[:limit]
        q = " AND ".join(parts)
        data = self.web.get_json(f"{self.BASE}/release/?query={urllib.parse.quote(q)}&fmt=json&limit={limit}")
        return [self._cand(r, r.get("artist-credit")) for r in data.get("releases", [])[:limit]]

    def _cand(self, r: dict, credit) -> Candidate:
        li = (r.get("label-info") or [{}])[0] if r.get("label-info") else {}
        media = r.get("media") or []
        return Candidate("musicbrainz", r.get("id", ""), r.get("title", ""), _credit(credit),
                         (r.get("date") or "")[:4], ((li.get("label") or {}).get("name") or ""),
                         li.get("catalog-number") or "", r.get("country") or "",
                         media[0].get("format", "") if media else "")

    def details(self, c: Candidate) -> Candidate:
        d = self.web.get_json(f"{self.BASE}/release/{c.id}?inc=recordings+artist-credits+labels+genres+release-groups"
                              "&fmt=json")
        c.title = d.get("title") or c.title
        c.artist = _credit(d.get("artist-credit")) or c.artist
        c.year = (d.get("date") or c.year or "")[:4]
        li = (d.get("label-info") or [{}])[0] if d.get("label-info") else {}
        c.label = ((li.get("label") or {}).get("name") or c.label)
        c.catalog = li.get("catalog-number") or c.catalog
        genres = sorted((d.get("genres") or (d.get("release-group") or {}).get("genres") or []),
                        key=lambda g: -g.get("count", 0))
        if genres:
            c.genre = genres[0].get("name", "").title()
        if (d.get("cover-art-archive") or {}).get("front"):
            c.cover_url = f"https://coverartarchive.org/release/{c.id}/front-500"
        c.tracks = []
        for m in d.get("media") or []:
            for t in m.get("tracks") or []:
                c.tracks.append(RemoteTrack(str(t.get("number") or t.get("position") or ""), t.get("title", ""),
                                            _credit(t.get("artist-credit")) or c.artist, _dur(t.get("length"))))
        c.detailed = True
        return c


def _credit(credit) -> str:
    if not credit:
        return ""
    out = ""
    for a in credit:
        if isinstance(a, str):
            out += a
        else:
            out += a.get("name") or (a.get("artist") or {}).get("name", "")
            out += a.get("joinphrase", "")
    return N.clean_spaces(out)


# ---------------------------------------------------------------------------
# Agrupar, buscar y emparejar
# ---------------------------------------------------------------------------
@dataclass
class Group:
    key: str
    folder: str
    tracks: list[Track]
    artist: str
    album: str
    single: bool
    candidates: list[Candidate] = field(default_factory=list)
    chosen: int = 0
    confidence: int = 0
    error: str = ""
    status: str = "pendiente"      # pendiente | encontrado | dudoso | sin resultados | aplicado | error
    mapping: dict[int, int] = field(default_factory=dict)  # track.id -> índice de la pista remota

    @property
    def candidate(self) -> Candidate | None:
        return self.candidates[self.chosen] if 0 <= self.chosen < len(self.candidates) else None

    def label(self) -> str:
        if self.single:
            return f"{self.artist} – {self.album}" if self.artist else self.album
        return f"{self.artist} – {self.album}" if self.artist else os.path.basename(self.folder)


_YEAR = re.compile(r"[\(\[]\s*\d{4}\s*[\)\]]|\b(19|20)\d{2}\b")
_JUNK = re.compile(r"[\(\[][^\)\]]*(flac|320|v0|web|vinyl|cd|mp3|24bit|16bit|lossless)[^\)\]]*[\)\]]", re.I)


def _album_from_folder(name: str, artist: str) -> str:
    ap, cleaned = N.parse_folder(name)
    s = name.replace("_", " ")
    if ap and " - " in s:
        s = s.split(" - ", 1)[1]
    s = re.sub(r"-(WEB|VINYL|VLS|CD|CDM|FLAC|EP|LP)-.*$", "", s, flags=re.I)  # cola scene: -WEB-2007-GRUPO
    s = _JUNK.sub("", s)
    s = re.sub(r"[\(\[\{][^\)\]\}]*[\)\]\}]", " ", s)  # (HDB013), [FLAC], (2007)...
    s = _YEAR.sub("", s)
    return N.clean_spaces(s.replace("_", " ").strip(" -_"))


def make_groups(tracks: list[Track]) -> list[Group]:
    by_dir: dict[str, list[Track]] = {}
    for t in tracks:
        d = t.dir
        if N.is_disc_folder(os.path.basename(d)):
            d = os.path.dirname(d)
        by_dir.setdefault(d, []).append(t)
    out = []
    for d, ts in by_dir.items():
        arts = Counter((N.clean_tag(t.albumartist) or N.clean_tag(t.artist) or
                        (N.parse_artist_title(t.stem)[0] or "")) for t in ts)
        albums = Counter(t.album for t in ts if t.album)
        folder_artist, _ = N.parse_folder(os.path.basename(d))
        mixed = len([a for a in arts if a]) >= 3 and not albums
        if mixed or (len(ts) == 1 and not albums and not folder_artist):
            for t in ts:  # archivos sueltos: buscar canción por canción
                art = N.clean_tag(t.artist) or (N.parse_artist_title(t.stem)[0] or "")
                title = t.title or N.parse_artist_title(t.stem)[1]
                out.append(Group(t.path, d, [t], art, N.clean_spaces(title), True))
            continue
        artist = (arts.most_common(1)[0][0] if arts else "") or folder_artist or ""
        album = albums.most_common(1)[0][0] if albums else _album_from_folder(os.path.basename(d), artist)
        ts.sort(key=lambda t: (int(t.track) if t.track.isdigit() else 999, t.name.lower()))
        out.append(Group(d, d, ts, artist, album, False))
    out.sort(key=lambda g: g.label().lower())
    return out


def _track_no(t: Track) -> int:
    if t.track and t.track.isdigit():
        return int(t.track)
    m = re.match(r"^\s*(?:[a-d])?(\d{1,3})", t.stem, re.I)
    return int(m.group(1)) if m else 0


def match_tracks(g: Group, c: Candidate) -> tuple[dict[int, int], float]:
    """Empareja cada archivo con una pista del disco. Devuelve (mapa, calidad 0–1)."""
    rem = c.tracks
    if not rem:
        return {}, 0.0
    local = g.tracks
    mapping: dict[int, int] = {}
    scores = []
    if g.single:
        t = local[0]
        title = N.norm_artist(t.title or N.parse_artist_title(t.stem)[1])
        best, bi = 0.0, -1
        for i, r in enumerate(rem):
            s = fuzz.token_set_ratio(title, N.norm_artist(r.title)) / 100
            if s > best:
                best, bi = s, i
        if bi >= 0 and best >= 0.6:
            mapping[t.id] = bi
            scores.append(best)
        return mapping, (sum(scores) / len(scores) if scores else 0.0)
    used: set[int] = set()
    same_count = len(local) == len(rem)
    for k, t in enumerate(local):
        title = N.norm_artist(t.title or N.parse_artist_title(t.stem)[1])
        no = _track_no(t)
        best, bi = -1.0, -1
        for i, r in enumerate(rem):
            if i in used:
                continue
            s = fuzz.token_set_ratio(title, N.norm_artist(r.title)) / 100 if title else 0.0
            if no and (i + 1) == no:
                s += 0.35
            elif same_count and i == k:
                s += 0.25
            if t.duration and r.duration:
                s += 0.25 * max(0.0, 1 - abs(t.duration - r.duration) / 20)
            if s > best:
                best, bi = s, i
        if bi >= 0 and best >= 0.45:
            mapping[t.id] = bi
            used.add(bi)
            scores.append(min(1.0, best))
    cover = len(mapping) / max(1, len(local))
    return mapping, (sum(scores) / len(scores) if scores else 0.0) * cover


def rank(g: Group, cands: list[Candidate]) -> list[tuple[float, Candidate]]:
    out = []
    for c in cands:
        a = fuzz.token_set_ratio(N.norm_artist(g.artist), N.norm_artist(c.artist)) / 100 if g.artist else 0.6
        b = fuzz.token_set_ratio(N.norm_artist(g.album), N.norm_artist(c.title)) / 100 if g.album else 0.6
        s = 0.5 * a + 0.5 * b
        if g.single:
            s = 0.6 * a + 0.4 * (1.0 if c.tracks else 0.7)
        out.append((s, c))
    out.sort(key=lambda x: -x[0])
    return out


_MIXY = re.compile(r"\b(mix|mixed|fabric|dj-kicks|live at|essential|compilation|various|sampler|presents|"
                   r"anthology|best of|greatest)\b", re.I)


def lookup(g: Group, client, progress=None) -> Group:
    """Busca candidatos, pide el detalle de los mejores y elige el que mejor encaja."""
    try:
        if g.single:
            cands = client.search(g.artist, "", g.album)
        else:
            cands = client.search(g.artist, g.album)
            if not cands and g.album:
                cands = client.search("", g.album)
        if not cands:
            g.status = "sin resultados"
            return g
        best: list[tuple[float, Candidate, dict]] = []
        for _pre, c in rank(g, cands)[: (4 if g.single else 3)]:
            client.details(c)
            pre = rank(g, [c])[0][0]  # con el artista del disco, no solo el de la canción
            mapping, q = match_tracks(g, c)
            total = 0.45 * pre + 0.55 * q
            if g.single and _MIXY.search(c.title or ""):
                total *= 0.75  # sesiones de DJ y recopilatorios: mejor el disco original
            if not g.single and c.tracks and abs(len(c.tracks) - len(g.tracks)) > max(2, len(g.tracks) // 2):
                total *= 0.7
            best.append((total, c, mapping))
        best.sort(key=lambda x: -x[0])
        g.candidates = [c for _s, c, _m in best] + [c for _p, c in rank(g, cands)[3:]]
        g.chosen = 0
        g.mapping = best[0][2]
        g.confidence = int(round(best[0][0] * 100))
        g.status = "encontrado" if g.confidence >= 75 and g.mapping else "dudoso"
    except PermissionError as e:
        g.status, g.error = "error", str(e)
    except Exception as e:  # red caída, respuesta rara...
        g.status, g.error = "error", str(e)[:200]
    return g


def choose(g: Group, index: int, client) -> Group:
    g.chosen = index
    c = g.candidate
    if c is not None and not c.detailed:
        client.details(c)
    if c is not None:
        g.mapping, q = match_tracks(g, c)
        g.confidence = int(round((0.45 * rank(g, [c])[0][0] + 0.55 * q) * 100))
        g.status = "encontrado" if g.confidence >= 75 and g.mapping else "dudoso"
    return g


def proposal(g: Group, t: Track) -> dict:
    """Campos nuevos para un archivo (solo los que tienen valor)."""
    c = g.candidate
    if c is None or t.id not in g.mapping:
        return {}
    i = g.mapping[t.id]
    r = c.tracks[i]
    n = len(c.tracks)
    new = {"title": r.title, "artist": r.artist or c.artist, "album": c.title,
           "albumartist": c.artist if not g.single else "", "year": c.year, "track": f"{i + 1}/{n}" if not g.single else "",
           "genre": c.genre, "label": c.label, "catalog": c.catalog}
    return {k: v for k, v in new.items() if v}


def current(t: Track) -> dict:
    return {"title": t.title, "artist": t.artist, "album": t.album, "albumartist": t.albumartist, "year": t.year,
            "track": t.track, "genre": t.genre, "label": "", "catalog": ""}


def changes(g: Group, t: Track) -> list[tuple[str, str, str]]:
    old = current(t)
    out = []
    for k, v in proposal(g, t).items():
        o = old.get(k) or ""
        if k == "track" and o and v.split("/")[0] == o.split("/")[0]:
            continue
        if N.clean_spaces(o) != N.clean_spaces(v):
            out.append((k, o, v))
    return out


# ---------------------------------------------------------------------------
# Escribir etiquetas (con copia para deshacer)
# ---------------------------------------------------------------------------
_ID3 = {"title": "TIT2", "artist": "TPE1", "album": "TALB", "albumartist": "TPE2", "year": "TDRC", "track": "TRCK",
        "genre": "TCON", "label": "TPUB", "composer": "TCOM", "disc": "TPOS", "bpm": "TBPM", "key": "TKEY"}
_VORBIS = {"title": "title", "artist": "artist", "album": "album", "albumartist": "albumartist", "year": "date",
           "track": "tracknumber", "genre": "genre", "label": "label", "catalog": "catalognumber",
           "composer": "composer", "disc": "discnumber", "bpm": "bpm", "key": "initialkey", "comment": "comment",
           "tracktotal": "tracktotal", "disctotal": "disctotal"}
_MP4 = {"title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "albumartist": "aART", "year": "\xa9day",
        "genre": "\xa9gen", "composer": "\xa9wrt", "comment": "\xa9cmt"}
_MP4_FREE = {"label": "----:com.apple.iTunes:LABEL", "catalog": "----:com.apple.iTunes:CATALOGNUMBER",
             "key": "----:com.apple.iTunes:initialkey"}
_MP4_PAIRS = {"track": "trkn", "disc": "disk"}


def _open(path: str):
    import mutagen
    f = mutagen.File(lp(path))
    if f is None:
        raise ValueError("formato no compatible para etiquetas")
    if f.tags is None:
        try:
            f.add_tags()
        except Exception:
            pass
    return f


def _kind(f) -> str:
    if f.tags is None:
        raise ValueError("este archivo no admite etiquetas")
    if hasattr(f.tags, "getall"):
        return "id3"          # MP3, WAV, AIFF
    if type(f.tags).__name__ == "MP4Tags":
        return "mp4"          # M4A, ALAC, AAC en MP4
    from mutagen._vorbis import VComment
    if isinstance(f.tags, VComment):
        return "vorbis"       # FLAC, OGG, Opus
    raise ValueError("Cajón no sabe escribir etiquetas en este formato")


def editable(path: str) -> bool:
    try:
        _kind(_open(path))
        return True
    except Exception:
        return False


# -- carátula ---------------------------------------------------------------
def _pic_mime(data: bytes) -> str:
    return "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"


def get_cover(f, kind: str) -> tuple[str, bytes] | None:
    """La carátula del archivo (la frontal si hay varias)."""
    tags = f.tags
    if kind == "id3":
        pics = tags.getall("APIC")
        if not pics:
            return None
        p = next((x for x in pics if x.type == 3), pics[0])
        return (p.mime or _pic_mime(p.data), bytes(p.data))
    if kind == "mp4":
        if "covr" not in tags or not tags["covr"]:
            return None
        data = bytes(tags["covr"][0])
        return (_pic_mime(data), data)
    pics = list(getattr(f, "pictures", None) or [])
    if not pics and "metadata_block_picture" in tags:  # OGG / Opus
        import base64
        from mutagen.flac import Picture
        for b in tags["metadata_block_picture"]:
            try:
                pics.append(Picture(base64.b64decode(b)))
            except Exception:
                pass
    if not pics:
        return None
    p = next((x for x in pics if x.type == 3), pics[0])
    return (p.mime or _pic_mime(p.data), bytes(p.data))


def _del_cover(f, kind: str) -> None:
    tags = f.tags
    if kind == "id3":
        tags.delall("APIC")
    elif kind == "mp4":
        if "covr" in tags:
            del tags["covr"]
    else:
        if hasattr(f, "clear_pictures"):
            f.clear_pictures()
        if "metadata_block_picture" in tags:
            del tags["metadata_block_picture"]


def _set_cover(f, kind: str, cover: tuple[str, bytes]) -> None:
    mime, data = cover
    tags = f.tags
    if kind == "id3":
        from mutagen.id3 import APIC
        tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))
    elif kind == "mp4":
        from mutagen.mp4 import MP4Cover
        tags["covr"] = [MP4Cover(data, MP4Cover.FORMAT_PNG if "png" in mime else MP4Cover.FORMAT_JPEG)]
    else:
        from mutagen.flac import Picture
        pic = Picture()
        pic.type, pic.mime, pic.desc, pic.data = 3, mime, "Cover", data
        if hasattr(f, "add_picture"):
            f.add_picture(pic)
        else:
            import base64
            tags["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]


# -- campos especiales ----------------------------------------------------------
def _id3_comment(tags) -> list[str] | None:
    for fr in tags.getall("COMM"):
        if not fr.desc:
            return [str(x) for x in fr.text]
    return None


def _id3_set_comment(tags, v) -> None:
    from mutagen.id3 import COMM
    keep = [fr for fr in tags.getall("COMM") if fr.desc]  # iTunNORM y similares se quedan
    tags.delall("COMM")
    for fr in keep:
        tags.add(fr)
    vals = v if isinstance(v, list) else [v] if v else []
    if vals:
        tags.add(COMM(encoding=3, lang="eng", desc="", text=vals))


def _pair(v: str) -> tuple[int, int]:
    a, _, b = str(v).partition("/")
    a, b = a.strip(), b.strip()
    return (int(a) if a.isdigit() else 0, int(b) if b.isdigit() else 0)


def snapshot(path: str, with_cover: bool = False) -> dict:
    """Valores actuales de los campos que Cajón puede cambiar (None = no existía).
    with_cover: guarda también la carátula (para poder deshacer si se cambia o se quita)."""
    import base64
    f = _open(path)
    k = _kind(f)
    out: dict = {"_kind": k, "_had_cover": False}
    tags = f.tags
    if k == "id3":
        for fld, fr in _ID3.items():
            v = tags.getall(fr)
            out[fld] = [str(x) for x in v[0].text] if v else None
        cat = tags.getall("TXXX:CATALOGNUMBER")
        out["catalog"] = [str(x) for x in cat[0].text] if cat else None
        out["comment"] = _id3_comment(tags)
        out["_had_cover"] = bool(tags.getall("APIC"))
    elif k == "mp4":
        for fld, key in _MP4.items():
            out[fld] = [str(x) for x in tags[key]] if key in tags else None
        for fld, key in _MP4_PAIRS.items():
            out[fld] = [list(tags[key][0])] if key in tags and tags[key] else None
        out["bpm"] = [str(x) for x in tags["tmpo"]] if "tmpo" in tags else None
        for fld, key in _MP4_FREE.items():
            out[fld] = [bytes(x).decode("utf-8", "ignore") for x in tags[key]] if key in tags else None
        out["_had_cover"] = "covr" in tags
    else:
        for fld, key in _VORBIS.items():
            out[fld] = list(tags[key]) if key in tags else None
        out["_had_cover"] = bool(getattr(f, "pictures", None)) or "metadata_block_picture" in tags
    if with_cover:
        c = get_cover(f, k)
        out["_cover"] = [c[0], base64.b64encode(c[1]).decode("ascii")] if c else None
    return out


def write(path: str, values: dict, cover: tuple[str, bytes] | None = None, cover_mode: str = "add") -> None:
    """Escribe los campos dados. Un valor vacío borra ese campo.
    cover_mode: «add» (solo si no tiene), «replace» (la cambia) o «remove» (la quita)."""
    from mutagen.id3 import TXXX, Frames
    from mutagen.mp4 import MP4FreeForm
    f = _open(path)
    k = _kind(f)
    tags = f.tags
    if k == "id3":
        for fld, v in values.items():
            if fld == "comment":
                _id3_set_comment(tags, v)
            elif fld == "catalog":
                tags.delall("TXXX:CATALOGNUMBER")
                if v:
                    tags.add(TXXX(encoding=3, desc="CATALOGNUMBER", text=[v]))
            elif fld in _ID3:
                fr = _ID3[fld]
                tags.delall(fr)
                if v:
                    tags.add(Frames[fr](encoding=3, text=[v]))
    elif k == "mp4":
        for fld, v in values.items():
            if fld in _MP4:
                key = _MP4[fld]
            elif fld in _MP4_PAIRS:
                key = _MP4_PAIRS[fld]
            elif fld == "bpm":
                key = "tmpo"
            elif fld in _MP4_FREE:
                key = _MP4_FREE[fld]
            else:
                continue
            if key in tags:
                del tags[key]
            if not v:
                continue
            if fld in _MP4_PAIRS:
                tags[key] = [_pair(v)]
            elif key == "tmpo":
                try:
                    tags[key] = [int(round(float(str(v).replace(",", "."))))]
                except ValueError:
                    pass
            elif key.startswith("----"):
                tags[key] = [MP4FreeForm(str(v).encode())]
            else:
                tags[key] = [v]
    else:
        for fld, v in values.items():
            key = _VORBIS.get(fld)
            if not key:
                continue
            if key in tags:
                del tags[key]
            if v:
                tags[key] = [v]
    if cover_mode == "remove":
        _del_cover(f, k)
    elif cover is not None:
        if cover_mode == "replace":
            _del_cover(f, k)
            _set_cover(f, k, cover)
        elif get_cover(f, k) is None:
            _set_cover(f, k, cover)
    f.save()


def restore(path: str, snap: dict) -> None:
    """Deja los campos como estaban antes. La carátula vuelve a la guardada (o se quita si la puso Cajón)."""
    import base64
    from mutagen.id3 import TXXX, Frames
    f = _open(path)
    k = snap.get("_kind") or _kind(f)
    tags = f.tags
    fields = [x for x in snap if not x.startswith("_")]
    if k == "id3":
        for fld in fields:
            v = snap[fld]
            if fld == "comment":
                _id3_set_comment(tags, v or [])
                continue
            fr = "TXXX:CATALOGNUMBER" if fld == "catalog" else _ID3.get(fld)
            if not fr:
                continue
            tags.delall(fr)
            if v:
                tags.add(TXXX(encoding=3, desc="CATALOGNUMBER", text=v) if fld == "catalog"
                         else Frames[fr](encoding=3, text=v))
    elif k == "mp4":
        from mutagen.mp4 import MP4FreeForm
        for fld in fields:
            key = (_MP4.get(fld) or _MP4_FREE.get(fld) or _MP4_PAIRS.get(fld) or ("tmpo" if fld == "bpm" else None))
            if not key:
                continue
            if key in tags:
                del tags[key]
            v = snap[fld]
            if v:
                if key in ("trkn", "disk"):
                    tags[key] = [tuple(v[0])]
                elif key == "tmpo":
                    tags[key] = [int(float(x)) for x in v]
                elif key.startswith("----"):
                    tags[key] = [MP4FreeForm(x.encode()) for x in v]
                else:
                    tags[key] = v
    else:
        for fld in fields:
            key = _VORBIS.get(fld)
            if not key:
                continue
            if key in tags:
                del tags[key]
            if snap[fld]:
                tags[key] = snap[fld]
    if "_cover" in snap:
        _del_cover(f, k)
        if snap["_cover"]:
            _set_cover(f, k, (snap["_cover"][0], base64.b64decode(snap["_cover"][1])))
    elif not snap.get("_had_cover"):
        _del_cover(f, k)
    f.save()


def update_index(con, path: str) -> None:
    """Tras cambiar etiquetas: el índice y el análisis siguen valiendo (el audio no cambia), solo se refrescan."""
    from .tags import read_tags
    tg = read_tags(path)
    st = os.stat(lp(path))
    con.execute("UPDATE files SET artist=?, albumartist=?, composer=?, album=?, title=?, year=?, track=?, genre=?, "
                "size=?, mtime=? WHERE path=?",
                (tg["artist"], tg["albumartist"], tg["composer"], tg["album"], tg["title"], tg["year"], tg["track"],
                 tg["genre"], st.st_size, st.st_mtime, path))
    con.execute("UPDATE quality SET size=?, mtime=? WHERE path=?", (st.st_size, st.st_mtime, path))


@dataclass
class ApplyResult:
    batch_id: int = 0
    written: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)


def apply(db: DB, groups: list[Group], web: Web | None = None, with_cover: bool = True,
          progress=None, cancel: threading.Event | None = None, only_ids: set[int] | None = None) -> ApplyResult:
    res = ApplyResult()
    work = [(g, t) for g in groups for t in g.tracks if (only_ids is None or t.id in only_ids) and changes(g, t)]
    if not work:
        return res
    res.batch_id = db.create_batch("Etiquetas", groups[0].candidate.source.title() if groups[0].candidate else "",
                                   "tags")
    covers: dict[str, tuple[str, bytes] | None] = {}
    con = db.connect()
    seq = 0
    try:
        for n, (g, t) in enumerate(work, 1):
            if cancel is not None and cancel.is_set():
                break
            if progress:
                progress(f"Etiquetando {t.name}", n - 1, len(work))
            try:
                values = {k: v for k, _o, v in changes(g, t)}
                cover = None
                c = g.candidate
                if with_cover and c is not None and c.cover_url and web is not None:
                    if c.cover_url not in covers:
                        try:
                            data = web.get_bytes(c.cover_url)
                            covers[c.cover_url] = ("image/png" if data[:4] == b"\x89PNG" else "image/jpeg", data)
                        except Exception:
                            covers[c.cover_url] = None
                    cover = covers[c.cover_url]
                snap = snapshot(t.path)
                write(t.path, values, cover)
                seq += 1
                db.add_op(con, res.batch_id, seq, "retag", t.path, json.dumps(snap, ensure_ascii=False))
                update_index(con, t.path)
                res.written += 1
            except Exception as e:
                res.errors.append((t.path, str(e)[:200]))
            if n % 20 == 0:
                con.commit()
        con.commit()
    finally:
        con.close()
    db.finish_batch(res.batch_id, res.written, 0, "hecho" if not res.errors else "parcial",
                    f"{len(res.errors)} errores" if res.errors else "")
    for g in groups:
        if any(t.id in {x.id for _g, x in work} for t in g.tracks):
            g.status = "aplicado"
    return res
