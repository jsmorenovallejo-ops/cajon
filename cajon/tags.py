"""Lectura de etiquetas con mutagen, sea cual sea el formato."""
from __future__ import annotations

import mutagen

from .paths import lp

_FIELDS = ("artist", "albumartist", "composer", "album", "title", "year", "track", "genre")

_VORBIS = {
    "artist": "artist", "albumartist": "albumartist", "album artist": "albumartist",
    "composer": "composer", "album": "album", "title": "title", "date": "year", "year": "year",
    "tracknumber": "track", "genre": "genre",
}
_ID3 = {"TPE1": "artist", "TPE2": "albumartist", "TCOM": "composer", "TALB": "album", "TIT2": "title",
        "TDRC": "year", "TYER": "year", "TRCK": "track", "TCON": "genre"}
_MP4 = {"\xa9ART": "artist", "aART": "albumartist", "\xa9wrt": "composer", "\xa9alb": "album",
        "\xa9nam": "title", "\xa9day": "year", "trkn": "track", "\xa9gen": "genre"}
_ASF = {"Author": "artist", "WM/AlbumArtist": "albumartist", "WM/Composer": "composer",
        "WM/AlbumTitle": "album", "Title": "title", "WM/Year": "year", "WM/TrackNumber": "track",
        "WM/Genre": "genre"}
_APE = {"artist": "artist", "album artist": "albumartist", "albumartist": "albumartist",
        "composer": "composer", "album": "album", "title": "title", "year": "year", "track": "track",
        "genre": "genre"}


def _txt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        vals = [_txt(x) for x in v]
        vals = [x for x in vals if x]
        return " / ".join(vals)
    if isinstance(v, tuple):
        return str(v[0])
    t = getattr(v, "text", None)
    if t is not None and not isinstance(v, str):
        return _txt(t)
    val = getattr(v, "value", None)
    if val is not None and not isinstance(v, str):
        return str(val)
    return str(v).strip()


def read_stream_info(path: str) -> dict:
    """Datos técnicos: frecuencia de muestreo, bits, canales, bitrate (kbps), duración y códec."""
    out = {"sr": 0, "bits": 0, "channels": 0, "bitrate": 0, "length": 0.0, "codec": ""}
    try:
        f = mutagen.File(lp(path))
    except Exception:
        return out
    info = getattr(f, "info", None) if f is not None else None
    if info is None:
        return out
    out["sr"] = int(getattr(info, "sample_rate", 0) or 0)
    out["bits"] = int(getattr(info, "bits_per_sample", 0) or 0)
    out["channels"] = int(getattr(info, "channels", 0) or 0)
    br = getattr(info, "bitrate", 0) or 0
    out["bitrate"] = int(br / 1000) if br > 2000 else int(br)
    out["length"] = float(getattr(info, "length", 0.0) or 0.0)
    out["codec"] = str(getattr(info, "codec", "") or getattr(info, "codec_description", "") or "")
    mode = getattr(info, "bitrate_mode", None)
    if mode is not None:
        out["vbr"] = "VBR" in str(mode)
    return out


def read_tags(path: str) -> dict:
    """Devuelve dict con artist, albumartist, composer, album, title, year, track, genre,
    duration (s) y bitrate (kbps). Nunca lanza excepciones."""
    out = {k: "" for k in _FIELDS}
    out["duration"] = 0.0
    out["bitrate"] = 0
    try:
        f = mutagen.File(lp(path))
    except Exception:
        return out
    if f is None:
        return out
    info = getattr(f, "info", None)
    if info is not None:
        out["duration"] = float(getattr(info, "length", 0.0) or 0.0)
        br = getattr(info, "bitrate", 0) or 0
        out["bitrate"] = int(br / 1000) if br > 2000 else int(br)
    tags = getattr(f, "tags", None)
    if not tags:
        return out
    try:
        cls = type(tags).__name__
        if cls in ("ID3", "EasyID3") or hasattr(tags, "getall"):
            for frame, key in _ID3.items():
                if not out[key]:
                    try:
                        frames = tags.getall(frame)
                    except Exception:
                        frames = []
                    if frames:
                        out[key] = _txt([str(x) for fr in frames for x in getattr(fr, "text", [])])
        elif cls == "MP4Tags":
            for k, key in _MP4.items():
                if k in tags:
                    v = tags[k]
                    if k == "trkn" and v:
                        out[key] = str(v[0][0])
                    else:
                        out[key] = _txt(v)
        elif cls == "ASFTags" or cls == "ASF":
            for k, key in _ASF.items():
                if k in tags:
                    out[key] = _txt(tags[k])
        elif cls == "APEv2":
            low = {k.lower(): v for k, v in tags.items()}
            for k, key in _APE.items():
                if k in low and not out[key]:
                    out[key] = _txt(str(low[k]))
        else:  # Vorbis comments (FLAC, OGG, Opus) y otros dict-like
            for k, v in tags.items() if hasattr(tags, "items") else []:
                key = _VORBIS.get(str(k).lower())
                if key and not out[key]:
                    out[key] = _txt(v)
    except Exception:
        pass
    for k in _FIELDS:
        out[k] = (out[k] or "").replace("\x00", " / ").strip()
    if out["year"]:
        out["year"] = out["year"][:4]
    if out["track"]:
        out["track"] = out["track"].split("/")[0].strip()
    return out
