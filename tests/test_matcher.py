import os

import pytest

from cajon import normalize as N
from cajon.matcher import Catalog, Query
from cajon.models import Track

ROOT = r"C:\Musica"
_next_id = [0]


def T(rel: str, **tags) -> Track:
    _next_id[0] += 1
    path = os.path.join(ROOT, rel)
    d, name = os.path.split(path)
    return Track(id=_next_id[0], path=path, dir=d, name=name, ext=os.path.splitext(name)[1].lower(),
                 root=ROOT, **tags)


def score(track: Track, artist: str, aliases=(), **kw) -> int:
    cat = Catalog([track], [ROOT])
    res = cat.sweep(Query(artist, aliases, **kw))
    return res.matches[0].score if res.matches else 0


def match(track: Track, artist: str, aliases=(), **kw):
    cat = Catalog([track], [ROOT])
    res = cat.sweep(Query(artist, aliases, **kw))
    return res.matches[0] if res.matches else None


# --- Tabla del prompt -------------------------------------------------------------
def test_numero_artista_titulo():
    assert score(T(r"Descargas\01 - Burial - Archangel.mp3"), "Burial") >= 80


def test_carpeta_scene_y_archivo_scene():
    t = T(r"Burial_-_Untrue-(HDB013)-WEB-2007-XXX\02-burial-archangel.flac")
    assert score(t, "Burial") >= 90


def test_colaboracion():
    m = match(T(r"Descargas\burial & four tet - moth.mp3"), "Burial")
    assert m and m.score >= 70 and m.collab


def test_burial_hex_no_es_burial():
    assert score(T(r"Descargas\Burial Hex - Initiation.mp3"), "Burial") < 70


def test_solo_etiqueta():
    assert score(T(r"Mezclas\track01.mp3", artist="Daft Punk"), "Daft Punk") >= 90


def test_low_no_es_yellow():
    assert score(T(r"Descargas\Coldplay - Yellow.mp3"), "Low") == 0


def test_simbolos():
    assert score(T(r"Descargas\!!! - Me and Giuliani.mp3"), "!!!") >= 80


def test_acdc():
    assert score(T(r"Descargas\AC_DC - Thunderstruck.mp3"), "AC/DC") >= 80


def test_tildes():
    assert score(T(r"Descargas\Bjork - Joga.flac"), "Björk") >= 80


def test_alias():
    m = match(T(r"Descargas\Viktor Vaughn - Raedawn.mp3"), "MF DOOM",
              aliases=["Viktor Vaughn", "King Geedorah", "Metal Fingers"])
    assert m and m.score >= 70 and m.is_alias


# --- Casos extra --------------------------------------------------------------------
def test_errata_fuzzy():
    m = match(T(r"Descargas\Burrial - Archangel.mp3"), "Burial")
    assert m and m.label == "parecido" and m.score >= 60


def test_the_prodigy():
    assert score(T(r"x\Firestarter.mp3", artist="The Prodigy"), "Prodigy") == 100
    assert score(T(r"x\Firestarter.mp3", artist="Prodigy"), "The Prodigy") == 100


def test_etiqueta_contradice_nombre():
    # El archivo dice Burial pero la etiqueta dice otro artista: como mucho dudoso.
    assert score(T(r"Descargas\Burial - Archangel.mp3", artist="Four Tet"), "Burial") <= 65


def test_remix():
    m = match(T(r"Four Tet\Four Tet - Moth (Burial Remix).mp3"), "Burial")
    assert m and m.kind == "remix"


def test_air_no_es_airplane():
    assert score(T(r"Descargas\Airplane Mode - Song.mp3"), "Air") == 0
    assert score(T(r"Descargas\Air - La Femme d'Argent.mp3"), "Air") >= 80


def test_japones_alias():
    m = match(T(r"Descargas\坂本龍一 - 戦場のメリークリスマス.flac"), "Ryuichi Sakamoto", aliases=["坂本龍一"])
    assert m and m.score >= 70


def test_japones_no_pierde_dakuten():
    assert N.fold("ド") != N.fold("ト")


def test_808_state_no_es_numero_de_pista():
    assert score(T(r"Descargas\808 State - Pacific.mp3"), "808 State") >= 80


def test_carpeta_artista():
    assert score(T(r"Burial\Untrue\03 Near Dark.flac"), "Burial") >= 80


def test_feat():
    m = match(T(r"x\a.mp3", artist="Four Tet feat. Burial"), "Burial")
    assert m and m.kind == "feat"


def test_etiqueta_basura_se_ignora():
    assert score(T(r"Descargas\Burial - Archangel.mp3", artist="Unknown Artist"), "Burial") >= 80


@pytest.mark.parametrize("stem,artist", [
    ("01 - Burial - Archangel", "Burial"),
    ("02-burial-archangel", "burial"),
    ("A1. Burial - Archangel", "Burial"),
    ("01 Burial - Archangel", "Burial"),
    ("Burial - Archangel", "Burial"),
    ("50 Cent - In Da Club", "50 Cent"),
    ("01-four_tet-moth", "four tet"),
])
def test_parse_artist_title(stem, artist):
    assert N.parse_artist_title(stem)[0] == artist


@pytest.mark.parametrize("name,artist", [
    ("Burial - Untrue (2007) [FLAC]", "Burial"),
    ("Burial_-_Untrue-(HDB013)-WEB-2007-XXX", "Burial"),
    ("(2007) Burial - Untrue", "Burial"),
    ("Burial-Untrue-WEB-2007-XXX", "Burial"),
    ("Untrue", None),
])
def test_parse_folder(name, artist):
    assert N.parse_folder(name)[0] == artist


def test_safe_filename():
    assert N.safe_filename('AC/DC: "Live"?') == "AC_DC_ _Live__"
    assert N.safe_filename("CON") == "CON_"
    assert N.safe_filename("disco. ") == "disco"


def test_variantes():
    tracks = [
        T(r"a\1.mp3", artist="Burial"), T(r"a\2.mp3", artist="Burial"),
        T(r"b\1.mp3", artist="Burial & Four Tet"),
        T(r"c\1.mp3", artist="Burial Hex"),
    ]
    res = Catalog(tracks, [ROOT]).sweep(Query("Burial"))
    v = {x.text: x for x in res.variants}
    assert v["Burial"].count == 2 and v["Burial"].default_on
    assert v["Burial & Four Tet"].default_on
    assert not v["Burial Hex"].default_on
