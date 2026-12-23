"""Normalización de nombres de artista, carpetas y archivos.

Todo lo que se compara pasa por aquí. Reglas:
- casefold y sin tildes latinas (Björk = Bjork), sin tocar japonés, cirílico, etc.
- los nombres de archivo de Soulseek se limpian (guiones bajos, números de pista,
  etiquetas de release tipo -WEB-2019-GRUPO, [320], (FLAC)...).
- un nombre nunca queda vacío: si solo tiene símbolos (!!!, Sunn O))) ) se usa el original.
"""
from __future__ import annotations

import re
import unicodedata

_LATIN_EXTRA = str.maketrans({
    "ø": "o", "Ø": "o", "æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe",
    "ł": "l", "Ł": "l", "đ": "d", "Đ": "d", "ð": "d", "Ð": "d",
    "þ": "th", "Þ": "th", "ı": "i", "$": "s",
    "’": "'", "‘": "'", "`": "'", "´": "'",
    "–": "-", "—": "-", "‐": "-", "‒": "-",
})

_WORD_RE = re.compile(r"\w+", re.UNICODE)


def _is_latin_base(ch: str) -> bool:
    o = ord(ch)
    return o < 0x250 or 0x1E00 <= o <= 0x1EFF


def fold(s: str) -> str:
    """casefold + quita diacríticos solo de letras latinas."""
    if not s:
        return ""
    s = s.translate(_LATIN_EXTRA)
    s = unicodedata.normalize("NFD", s)
    out = []
    prev_latin = False
    for ch in s:
        if unicodedata.combining(ch):
            if prev_latin:
                continue
            out.append(ch)
            continue
        prev_latin = _is_latin_base(ch)
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out)).casefold()


def tokens(s: str) -> list[str]:
    """Palabras normalizadas. Los apóstrofos se eliminan (Don't -> dont)."""
    f = fold(s).replace("'", "").replace("_", " ")
    return _WORD_RE.findall(f)


def norm_artist(s: str) -> str:
    """Forma comparable de un nombre de artista ("The Prodigy" -> "prodigy")."""
    t = tokens(s)
    if len(t) > 1 and t[0] == "the":
        t = t[1:]
    return " ".join(t)


def symbol_form(s: str) -> str:
    """Para nombres hechos solo de símbolos: el original plegado y sin espacios extra."""
    return " ".join(fold(s).split())


def artist_key(s: str) -> str:
    """Clave de igualdad de artista. Nunca vacía si el texto tiene algo."""
    n = norm_artist(s)
    if n:
        return n
    sym = symbol_form(s)
    return "\x00" + sym if sym else ""


def is_symbolic(s: str) -> bool:
    return bool(s.strip()) and not norm_artist(s)


def clean_spaces(s: str) -> str:
    return " ".join(s.split())


# ---------------------------------------------------------------------------
# Créditos: "Burial & Four Tet feat. X" -> [(Burial, main), (Four Tet, with), (X, feat)]
# ---------------------------------------------------------------------------
_FEAT_RE = re.compile(r"\s*[\(\[]?\s*\b(?:feat\.?|ft\.|ft|featuring)\s+", re.I)
_SPLIT_RE = re.compile(
    r"\s*(?:,|;|&|\+|/|\\|\bx\b|\band\b|\by\b|\bvs\.?|\bversus\b|\bw/|\bwith\b|\bmeets\b|\bpres\.|\bpresents\b)\s*",
    re.I,
)
_BRACKET_TAIL = re.compile(r"[\)\]]\s*$")


def split_credits(s: str) -> list[tuple[str, str]]:
    """Separa colaboraciones. Rol: 'main' (primer artista), 'with' (resto), 'feat'."""
    s = clean_spaces(s)
    if not s:
        return []
    main_part, feat_part = s, ""
    m = _FEAT_RE.search(s)
    if m and m.start() > 0:
        main_part, feat_part = s[: m.start()], s[m.end():]
        feat_part = _BRACKET_TAIL.sub("", feat_part)
    out: list[tuple[str, str]] = []
    for i, name in enumerate(p for p in _SPLIT_RE.split(main_part) if p and p.strip()):
        out.append((name.strip(" -()[]"), "main" if i == 0 else "with"))
    if feat_part:
        for name in _SPLIT_RE.split(feat_part):
            if name and name.strip():
                out.append((name.strip(" -()[]"), "feat"))
    return [(n, r) for n, r in out if n]


# ---------------------------------------------------------------------------
# Nombres de archivo y carpetas
# ---------------------------------------------------------------------------
_DASH_SPLIT = re.compile(r"\s+[-–—~]\s+|\s*_-_\s*")
# Número de pista al principio. Estricto para no comerse "808 State" o "50 Cent":
# 1-03 / 2.05, con cero delante (01, 007), lado de vinilo (A1, B2) o seguido de separador (1. / 12 -).
_TRACKNUM_RE = re.compile(
    r"^\s*(?:(?:cd|disc|disk)\s*\d+\s*[-_.]?\s*)?[\(\[]?"
    r"(?:\d{1,2}[-.]\d{2}(?=[\s_])|0\d{1,2}|[a-dA-D]\d{1,2}(?=[\s._\-)])|\d{1,3}(?=\s*[-_.)\]]))"
    r"[\)\]]?(?:\s*[-_.)]+\s*|\s+)"
)
_ONLY_NUM = re.compile(r"^\s*[\(\[]?(?:[a-dA-D]\d{1,2}|\d{1,3}(?:[-.]\d{1,3})?)[\)\]]?\.?\s*$")
_LEADING_YEAR = re.compile(r"^\s*(?:[\(\[]\s*\d{4}\s*[\)\]]|\d{4}\s+[-–—]\s+)\s*")
_BRACKETS = re.compile(r"[\(\[\{][^\)\]\}]*[\)\]\}]")
_SCENE_TAIL = re.compile(
    r"[-_\s](?:web|vinyl|vls|cd|cdm|cdr|cds|ep|lp|flac|mp3|320|v0|v2|16bit|24bit|retail|promo|bootleg|bd|dvd|sat|line|fm|\d{4})(?:[-_\s].*)?$",
    re.I,
)
_REMIX_WORDS = r"(?:remix|rmx|mix|edit|rework|re-?edit|version|dub|bootleg|refix|flip|vip)"


def strip_track_number(stem: str) -> str:
    s = _TRACKNUM_RE.sub("", stem, count=1)
    return s if s.strip() else stem


def _is_scene_style(stem: str) -> bool:
    return " " not in stem.strip() and "-" in stem


def parse_artist_title(stem: str) -> tuple[str | None, str]:
    """Intenta separar 'Artista - Título' de un nombre de archivo (sin extensión).

    Devuelve (artista | None, resto).
    """
    raw = stem.strip()
    if _is_scene_style(raw):
        fields = [f for f in raw.split("-") if f != ""]
        while fields and _ONLY_NUM.match(fields[0].replace("_", " ")):
            fields.pop(0)
        if len(fields) >= 2:
            return fields[0].replace("_", " ").strip(), " ".join(f.replace("_", " ") for f in fields[1:]).strip()
        return None, " ".join(f.replace("_", " ") for f in fields).strip()
    s = raw.replace("_", " ")
    parts = [p for p in _DASH_SPLIT.split(s) if p.strip()]
    while len(parts) > 2 and _ONLY_NUM.match(parts[0]):
        parts.pop(0)
    if len(parts) >= 2:
        artist = strip_track_number(parts[0]).strip()
        if artist and not _ONLY_NUM.match(artist):
            return artist, " - ".join(parts[1:]).strip()
    rest = strip_track_number(parts[0] if parts else s).strip()
    return None, rest


def parse_folder(name: str) -> tuple[str | None, str]:
    """Para carpetas: ('Artista' | None, nombre limpio).

    'Burial - Untrue (2007) [FLAC]'               -> ('Burial', 'Burial - Untrue')
    'Burial_-_Untrue-(HDB013)-WEB-2007-XXX'       -> ('Burial', ...)
    '(2007) Burial - Untrue'                      -> ('Burial', ...)
    'Burial'                                      -> (None, 'Burial')
    """
    if _is_scene_style(name.strip()):
        # Convención scene: Artista-Titulo-Fuente-Año-Grupo
        fields = [f.replace("_", " ").strip() for f in name.strip().split("-") if f.strip("_ ")]
        cleaned = clean_spaces(_SCENE_TAIL.sub("", name.strip().replace("_", " ")).strip(" -")) or name
        if len(fields) >= 2 and not _ONLY_NUM.match(fields[0]):
            return _BRACKETS.sub("", fields[0]).strip() or None, cleaned
        return None, cleaned
    s = name.replace("_", " ").strip()
    s = _LEADING_YEAR.sub("", s)
    parts = [p for p in _DASH_SPLIT.split(s) if p.strip()]
    if len(parts) >= 2:
        artist = _BRACKETS.sub("", parts[0]).strip()
        if artist and not _ONLY_NUM.match(artist):
            return artist, clean_spaces(_BRACKETS.sub("", s))
    cleaned = clean_spaces(_BRACKETS.sub(" ", s))
    return None, cleaned or s


_DISC_RE = re.compile(r"^\s*(?:cd|disc|disk|disco|side|cara|lado|vinyl|vinilo)\s*[\dA-Da-d]{1,2}\b", re.I)


def is_disc_folder(name: str) -> bool:
    return bool(_DISC_RE.match(name))


def contains_seq(hay: list[str], needle: list[str]) -> int:
    """Posición de needle como secuencia contigua de palabras en hay (-1 si no está)."""
    n = len(needle)
    if not n or n > len(hay):
        return -1
    first = needle[0]
    for i in range(len(hay) - n + 1):
        if hay[i] == first and hay[i: i + n] == needle:
            return i
    return -1


def remix_context(text: str, name_tokens: list[str]) -> bool:
    """¿Aparece el nombre como remixer? ('Moth (Burial Remix)')."""
    if not name_tokens:
        return False
    for m in _BRACKETS.finditer(text):
        inner = m.group(0)[1:-1]
        t = tokens(inner)
        pos = contains_seq(t, name_tokens)
        if pos >= 0 and re.search(_REMIX_WORDS, fold(inner), re.I):
            return True
    return False


_JUNK = {
    "unknown artist", "unknown", "artista desconocido", "desconocido", "various artists",
    "various", "va", "v a", "varios artistas", "varios", "track", "pista", "artist", "artista",
    "untitled", "sin titulo", "no artist", "none", "null",
}


def clean_tag(value: str | None) -> str:
    """Devuelve el tag limpio o '' si es basura (Unknown Artist, VA, URLs...)."""
    if not value:
        return ""
    v = clean_spaces(str(value).replace("\x00", " / "))
    if not v:
        return ""
    f = " ".join(tokens(v))
    if f in _JUNK or "www." in v.lower() or ".com" in v.lower() or ".net" in v.lower():
        return ""
    return v


_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}


def safe_filename(name: str, fallback: str = "Sin nombre") -> str:
    """Nombre válido para Windows (sin <>:"/\\|?*, sin puntos/espacios finales, sin CON/NUL...)."""
    n = unicodedata.normalize("NFC", name)
    n = _ILLEGAL.sub("_", n)
    n = clean_spaces(n).rstrip(". ")
    if not n:
        n = fallback
    if n.split(".")[0].lower() in _RESERVED:
        n = n + "_"
    return n[:180]
