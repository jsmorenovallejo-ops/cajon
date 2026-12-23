from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields

from .paths import settings_path

DEFAULT_TEMPLATE = "{artista}/{año} - {álbum}/{pista} - {título}"


@dataclass
class Settings:
    roots: list[str] = field(default_factory=list)
    work_dirs: list[str] = field(default_factory=list)   # carpetas elegidas en «Ordenar una carpeta» (recientes)
    inbox_dir: str = ""
    incomplete_dir: str = ""
    shared_dirs: list[str] = field(default_factory=list)
    auto_apply_rules: bool = False
    stable_seconds: int = 60
    add_dest_to_library: bool = True
    rescan_on_start: bool = True
    mode: str = "move"              # move | copy
    conflict: str = "ask"           # ask | keep_best | rename | skip
    clean_empty: bool = False
    simulate: bool = True
    include_collabs: bool = True
    include_composer: bool = False
    fuzzy_threshold: int = 85
    structure: str = "keep"         # keep | template
    template: str = DEFAULT_TEMPLATE
    theme: str = "aqua"             # aqua | graphite
    pinstripes: bool = True
    font_family: str = "Saira Semi Condensed"
    native_frame: bool = False
    show_spectrum: bool = True
    whole_pc: bool = False
    min_audio_kb: int = 100
    min_song_seconds: int = 60         # menos que esto = sample / one-shot, no se indexa
    quarantine_dir: str = ""
    logo_opacity: int = 7              # % del logo de fondo (0 = sin logo)
    animations: bool = True            # movimiento suave en la interfaz
    check_updates: bool = True         # avisar al abrir si hay una versión nueva en GitHub
    volume: int = 80                   # volumen del reproductor (0–100)
    autoplay_next: bool = True         # al acabar una canción, pasa a la siguiente de la lista
    dump_dest: str = ""                # último destino de «Volcar a carpetas»
    export_dir: str = ""               # última carpeta de exportación (XML, NML, M3U)
    discogs_token: str = ""            # token personal de Discogs (solo se guarda en este ordenador)
    tag_source: str = "discogs"
    tag_cover: bool = True
    usb_dest: str = ""                 # USB para los CDJ
    usb_profile: str = "nxs2"
    usb_target: str = "aiff"
    usb_prefix: bool = True
    usb_crates: list[int] = field(default_factory=list)
    check_inbox_quality: bool = True   # analizar lo que llega de Soulseek
    block_fakes: bool = True           # las reglas automáticas no mueven archivos falsos

    def quarantine(self) -> str:
        return self.quarantine_dir or os.path.join(os.path.expanduser("~"), "Music", "Cajón - Cuarentena")
    last_dest: str = ""
    dest_parent: str = ""
    geometry: str = ""
    splitter: str = ""

    @classmethod
    def load(cls) -> "Settings":
        p = settings_path()
        s = cls()
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as fh:
                    data = json.load(fh)
                names = {f.name for f in fields(cls)}
                for k, v in data.items():
                    if k in names:
                        setattr(s, k, v)
            except (OSError, ValueError):
                pass
        return s

    def save(self) -> None:
        p = settings_path()
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(asdict(self), fh, ensure_ascii=False, indent=2)
        os.replace(tmp, p)

    def scan_roots(self) -> list[str]:
        """Raíces a indexar: biblioteca + bandeja de Soulseek (sin duplicados ni anidadas)."""
        cands = [r for r in self.roots if r] + [w for w in self.work_dirs if w and os.path.isdir(w)]
        if self.whole_pc:
            from .index import list_drives
            cands = list_drives() + cands
        if self.inbox_dir:
            cands.append(self.inbox_dir)
        norm = []
        for r in cands:
            n = os.path.normcase(os.path.normpath(os.path.abspath(r)))
            if n not in [x[0] for x in norm]:
                norm.append((n, os.path.normpath(os.path.abspath(r))))
        out = []
        for n, r in norm:
            if not any(n != m and n.startswith(m.rstrip("\\/") + os.sep) for m, _ in norm):
                out.append(r)
        return out
