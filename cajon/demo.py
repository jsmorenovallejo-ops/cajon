"""Crea una biblioteca de prueba con nombres feos tipo Soulseek (archivos de audio pequeños pero válidos).

Se guarda en %LOCALAPPDATA%\\Cajon\\demo (dentro de AppData, así «indexar todo el ordenador» no la mezcla
con tu música). Algunos .wav llevan música sintética de verdad para probar la onda y el espectrograma,
incluido un «sin pérdida» falso cortado a 16 kHz.
"""
from __future__ import annotations

import math
import os
import random
import shutil
import struct
import sys
import wave

import numpy as np
from mutagen.flac import FLAC
from mutagen.id3 import ID3, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TRCK
from mutagen.wave import WAVE


def demo_root() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Cajon", "demo")


def default_dir() -> str:
    return os.path.join(demo_root(), "biblioteca")

_MP3_FRAME = bytes([0xFF, 0xFB, 0x90, 0x00]) + bytes(413)  # MPEG1 L3 128 kbps 44.1 kHz


def _mp3(path: str, n_frames: int = 80, **tags) -> None:
    with open(path, "wb") as fh:
        fh.write(_MP3_FRAME * n_frames)
    if tags:
        id3 = ID3()
        _id3_fill(id3, tags)
        id3.save(path)


def _id3_fill(id3, tags: dict) -> None:
    m = {"artist": TPE1, "albumartist": TPE2, "album": TALB, "title": TIT2, "year": TDRC, "track": TRCK,
         "genre": TCON}
    for k, v in tags.items():
        if v and k in m:
            id3.add(m[k](encoding=3, text=[str(v)]))


def _flac(path: str, seconds: int = 240, **tags) -> None:
    sr, ch, bps, total = 44100, 2, 16, 44100 * seconds
    packed = (sr << 44) | ((ch - 1) << 41) | ((bps - 1) << 36) | total
    info = struct.pack(">HH", 4096, 4096) + b"\x00\x00\x00" + b"\x00\x00\x00" + packed.to_bytes(8, "big") + bytes(16)
    header = bytes([0x80]) + len(info).to_bytes(3, "big")  # último bloque = STREAMINFO
    with open(path, "wb") as fh:
        fh.write(b"fLaC" + header + info)
    if tags:
        f = FLAC(path)
        for k, v in tags.items():
            if v:
                f[{"year": "date", "track": "tracknumber"}.get(k, k)] = str(v)
        f.save()


def music(seconds: float, sr: int = 44100, freq: float = 110.0, cutoff: float | None = None,
          seed: int = 0) -> np.ndarray:
    """Música sintética: bombo, acordes, platos (agudos hasta 22 kHz) y algo de ruido de vinilo."""
    rnd = np.random.default_rng(seed)
    n = int(sr * seconds)
    t = np.arange(n) / sr
    x = np.zeros(n, dtype=np.float64)
    beat = 60 / 132
    for k in range(int(seconds / beat) + 1):
        s = int(k * beat * sr)
        if s >= n:
            break
        L = min(n - s, int(0.35 * sr))
        tt = np.arange(L) / sr
        x[s:s + L] += 0.9 * np.sin(2 * np.pi * (50 + 90 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 9)
        if k % 2 == 1:
            L2 = min(n - s - int(beat * sr / 2), int(0.08 * sr))
            if L2 > 0:
                h = s + int(beat * sr / 2)
                hat = rnd.standard_normal(L2) * np.exp(-np.arange(L2) / sr * 60)
                x[h:h + L2] += 0.25 * np.diff(np.concatenate(([0], hat)))
    chord = sum(np.sin(2 * np.pi * freq * r * t) / (i + 1) for i, r in enumerate((1, 1.25, 1.5, 2, 3)))
    x += 0.18 * chord * (0.6 + 0.4 * np.sin(2 * np.pi * t / (beat * 8)))
    x += 0.01 * rnd.standard_normal(n)
    if cutoff:
        X = np.fft.rfft(x)
        X[np.fft.rfftfreq(n, 1 / sr) > cutoff] = 0
        x = np.fft.irfft(X, n=n)
    return (x / (np.max(np.abs(x)) + 1e-9) * 0.85).astype(np.float32)


def _wav(path: str, seconds: float = 3.0, freq: float = 220.0, cutoff: float | None = None, **tags) -> None:
    sr = 44100
    data = (music(seconds, sr, freq / 2, cutoff, seed=int(freq)) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())
    if tags:
        f = WAVE(path)
        f.add_tags()
        _id3_fill(f.tags, tags)
        f.save()


def _file(path: str, content: bytes = b"") -> None:
    with open(path, "wb") as fh:
        fh.write(content or b"\x89PNG fake cover")


def make(target: str) -> None:
    if os.path.exists(target):
        shutil.rmtree(target)
    rnd = random.Random(7)

    def mk(*parts) -> str:
        p = os.path.join(target, *parts)
        os.makedirs(p, exist_ok=True)
        return p

    # --- Biblioteca "ordenada" a medias ---------------------------------------------
    d = mk("Musica", "Electronic", "Burial", "Untrue (2007)")
    for i, t in enumerate(["Untitled", "Archangel", "Near Dark", "Ghost Hardware", "Endorphin"], 1):
        _flac(os.path.join(d, f"{i:02d} {t}.flac"), artist="Burial", albumartist="Burial", album="Untrue",
              title=t, year=2007, track=i, genre="Dubstep")
    _file(os.path.join(d, "cover.jpg"))
    _file(os.path.join(d, "Untrue.cue"), b"REM fake cue")

    d = mk("Musica", "Electronic", "Burial", "Kindred EP (2012) [FLAC]")
    for i, t in enumerate(["Kindred", "Loner", "Ashtray Wasp"], 1):
        _flac(os.path.join(d, f"{i:02d}. Burial - {t}.flac"), artist="Burial", album="Kindred", title=t,
              year=2012, track=i)
    _file(os.path.join(d, "folder.jpg"))

    d = mk("Musica", "Electronic", "Four Tet - Rounds (2003)")
    for i, t in enumerate(["Hands", "She Moves She", "My Angel Rocks Back and Forth"], 1):
        _mp3(os.path.join(d, f"{i:02d} - Four Tet - {t}.mp3"), artist="Four Tet", album="Rounds", title=t,
             year=2003, track=i)

    d = mk("Musica", "Mezclas")
    _mp3(os.path.join(d, "track01.mp3"), artist="Daft Punk", title="Revolution 909", album="Homework")
    _mp3(os.path.join(d, "track02.mp3"), artist="Daft Punk", title="Da Funk", album="Homework")
    _mp3(os.path.join(d, "track03.mp3"), artist="Unknown Artist", title="Pista 3")
    _wav(os.path.join(d, "sin titulo.wav"))

    d = mk("Musica", "Rap", "MF DOOM - Mm..Food (2004) [V0]")
    for i, t in enumerate(["Beef Rapp", "Hoe Cakes", "Rapp Snitch Knishes"], 1):
        _mp3(os.path.join(d, f"{i:02d} - {t}.mp3"), artist="MF DOOM", album="Mm..Food", title=t, year=2004, track=i)
    _file(os.path.join(d, "cover.png"))
    d = mk("Musica", "Rap", "Viktor Vaughn - Vaudeville Villain")
    for i, t in enumerate(["Raedawn", "Lickupon"], 1):
        _mp3(os.path.join(d, f"{i:02d} Viktor Vaughn - {t}.mp3"))
    d = mk("Musica", "Rap", "Mos Def - Black on Both Sides")
    _mp3(os.path.join(d, "01 Fear Not of Man.mp3"), artist="Mos Def", title="Fear Not of Man")

    # relleno para que la biblioteca parezca real
    fill_artists = ["Aphex Twin", "Boards of Canada", "Autechre", "Portishead", "Massive Attack", "Moodymann",
                    "Theo Parrish", "Kerri Chandler", "Floating Points", "Pinch", "Shackleton", "Kode9",
                    "Andy Stott", "Demdike Stare", "Actress", "Pépé Bradock", "Dj Koze", "Lone", "Joy Orbison"]
    for a in fill_artists:
        album = rnd.choice(["Selected Works", "Live Tapes", "EP", "Remixes", "Dubplates", "Sessions"])
        year = rnd.randint(1994, 2022)
        d = mk("Musica", "Varios", f"{a} - {album} ({year})")
        for i in range(1, rnd.randint(4, 9)):
            _mp3(os.path.join(d, f"{i:02d} - {a} - Track {i}.mp3"), artist=a, album=album, title=f"Track {i}",
                 year=year, track=i, n_frames=rnd.randint(40, 120))
        _file(os.path.join(d, "cover.jpg"))

    # --- Descargas de Soulseek: el caos ---------------------------------------------------
    c = mk("Soulseek Downloads", "complete")
    d = mk("Soulseek Downloads", "complete", "dubstepfan", "Burial_-_Untrue-(HDB013)-WEB-2007-XXX")
    for i, t in enumerate(["untitled", "archangel", "near_dark", "ghost_hardware"], 1):
        _mp3(os.path.join(d, f"{i:02d}-burial-{t}.mp3"))
    _file(os.path.join(d, "00-burial-untrue-web-2007-xxx.nfo"), b"fake nfo")
    d = mk("Soulseek Downloads", "complete", "wolfcub", "Burial & Four Tet - Moth-Wolf Cub (2009)")
    _mp3(os.path.join(d, "burial & four tet - moth.mp3"), artist="Burial & Four Tet", title="Moth")
    _mp3(os.path.join(d, "burial & four tet - wolf cub.mp3"), artist="Burial & Four Tet", title="Wolf Cub")
    d = mk("Soulseek Downloads", "complete", "randomuser")
    _mp3(os.path.join(d, "01 - Burial - Archangel.mp3"))
    _mp3(os.path.join(d, "Burrial - Etched Headplate.mp3"))
    _mp3(os.path.join(d, "Burial Hex - Initiation.mp3"), artist="Burial Hex", title="Initiation")
    _mp3(os.path.join(d, "Four Tet - Moth (Burial Remix).mp3"), artist="Four Tet", title="Moth (Burial Remix)")
    _mp3(os.path.join(d, "AC_DC - Thunderstruck.mp3"))
    _mp3(os.path.join(d, "!!! - Me and Giuliani Down by the School Yard.mp3"))
    _mp3(os.path.join(d, "Coldplay - Yellow.mp3"), artist="Coldplay", title="Yellow")
    _mp3(os.path.join(d, "Low - Words.mp3"), artist="Low", title="Words")
    _mp3(os.path.join(d, "Air - La Femme d'Argent.mp3"))
    _mp3(os.path.join(d, "Bjork - Joga.mp3"))
    _flac(os.path.join(d, "坂本龍一 - Merry Christmas Mr. Lawrence.flac"), artist="坂本龍一")
    _mp3(os.path.join(d, "Yasiin Bey - Umi Says (live).mp3"))
    d = mk("Soulseek Downloads", "complete", "nordic", "Björk - Homogenic (1997)")
    for i, t in enumerate(["Hunter", "Jóga", "Unravel"], 1):
        _flac(os.path.join(d, f"{i:02d} {t}.flac"), artist="Björk", album="Homogenic", title=t, year=1997, track=i)
    _file(os.path.join(d, "cover.jpg"))
    d = mk("Soulseek Downloads", "complete", "nordic", "Burial - Rival Dealer (2013)", "CD1")
    for i, t in enumerate(["Rival Dealer", "Hiders"], 1):
        _wav(os.path.join(d, f"{i:02d} {t}.wav"), seconds=20, artist="Burial", title=t, album="Rival Dealer",
             track=i, freq=180 + 40 * i)
    d = mk("Soulseek Downloads", "complete", "nordic", "Burial - Rival Dealer (2013)", "CD2")
    _wav(os.path.join(d, "01 Come Down to Us.wav"), seconds=20, artist="Burial", title="Come Down to Us",
         album="Rival Dealer", freq=330)
    # «sin pérdida» falso: un MP3 de 128 kbps convertido a WAV (corte en 16 kHz)
    d = mk("Soulseek Downloads", "complete", "randomuser")
    _wav(os.path.join(d, "Burial - Archangel [LOSSLESS].wav"), seconds=20, cutoff=16000, artist="Burial",
         title="Archangel", freq=250)
    _real_encodes(mk)
    print("Biblioteca de prueba creada en", target)


def _tag(path: str, **tags) -> None:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".flac":
        f = FLAC(path)
        for k, v in tags.items():
            f[k] = str(v)
        f.save()
    else:
        id3 = ID3()
        _id3_fill(id3, tags)
        id3.save(path)


def _real_encodes(mk) -> None:
    """MP3/FLAC codificados de verdad: FLAC y 320 falsos, y la misma canción repetida con otros nombres."""
    try:
        from .decode import available, decode, encode
    except Exception:
        return
    if not available():
        return
    import tempfile
    sr = 44100
    song = music(30, sr, 98, seed=21)
    other = music(30, sr, 131, seed=33)
    tmp = os.path.join(tempfile.gettempdir(), "cajon_demo_128.mp3")
    encode(tmp, song, sr, "libmp3lame", 128)
    song128, _ = decode(tmp)
    encode(tmp, other, sr, "libmp3lame", 128)
    other128, _ = decode(tmp)
    os.remove(tmp)
    d = mk("Soulseek Downloads", "complete", "flacfaker", "Burial - Archangel (WEB FLAC)")
    p = os.path.join(d, "01 Archangel.flac")
    encode(p, song128, sr, "flac")
    _tag(p, artist="Burial", title="Archangel", album="Archangel")
    p = os.path.join(mk("Soulseek Downloads", "complete", "flacfaker"), "Four Tet - Angel Echoes 320.mp3")
    encode(p, other128, sr, "libmp3lame", 320)
    _tag(p, artist="Four Tet", title="Angel Echoes")
    d = mk("Soulseek Downloads", "complete", "goodripper", "Burial - Archangel")
    p = os.path.join(d, "01 - Archangel.mp3")
    encode(p, song, sr, "libmp3lame", 320)
    _tag(p, artist="Burial", title="Archangel")
    p = os.path.join(mk("Musica", "Mezclas"), "archangel_final_v2.mp3")
    encode(p, song, sr, "libmp3lame", 192)
    p = os.path.join(mk("Musica", "Electronic", "Four Tet - There Is Love in You (2010)"), "01 Angel Echoes.flac")
    encode(p, other, sr, "flac")
    _tag(p, artist="Four Tet", title="Angel Echoes", album="There Is Love in You")

    d = mk("Soulseek Downloads", "incomplete", "dubstepfan")
    _mp3(os.path.join(d, "INCOMPLETE~Burial - Street Halo.mp3"))


if __name__ == "__main__":
    make(sys.argv[1] if len(sys.argv) > 1 else default_dir())
