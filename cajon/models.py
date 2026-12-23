from __future__ import annotations

from dataclasses import dataclass

AUDIO_EXT = {
    ".mp3", ".flac", ".wav", ".aiff", ".aif", ".aifc", ".m4a", ".alac", ".aac", ".ogg", ".oga",
    ".opus", ".wma", ".ape", ".wv", ".dsf", ".dff", ".mpc",
}
COMPANION_EXT = {
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".cue", ".log", ".nfo",
    ".m3u", ".m3u8", ".txt", ".sfv", ".md5", ".accurip", ".pdf",
}
LOSSLESS_EXT = {".flac", ".wav", ".aiff", ".aif", ".aifc", ".alac", ".ape", ".wv", ".dsf", ".dff"}
JUNK_FILES = {"thumbs.db", "desktop.ini", ".ds_store", "ehthumbs.db"}


@dataclass(slots=True)
class Track:
    id: int
    path: str
    dir: str
    name: str
    ext: str
    size: int = 0
    mtime: float = 0.0
    is_audio: bool = True
    root: str = ""
    artist: str = ""
    albumartist: str = ""
    composer: str = ""
    album: str = ""
    title: str = ""
    year: str = ""
    track: str = ""
    genre: str = ""
    duration: float = 0.0
    bitrate: int = 0  # kbps
    origin: str = ""  # usuario de Soulseek del que vino (si se sabe)

    @property
    def stem(self) -> str:
        n = self.name
        i = n.rfind(".")
        return n[:i] if i > 0 else n

    @property
    def fmt(self) -> str:
        return self.ext.lstrip(".").upper()


def quality_rank(ext: str, bitrate: int) -> int:
    """FLAC > WAV/AIFF > MP3 320 > V0 > resto."""
    ext = ext.lower()
    if ext == ".flac" or ext in (".alac", ".ape", ".wv"):
        return 3000
    if ext in LOSSLESS_EXT:
        return 2900
    return max(0, int(bitrate or 0))
