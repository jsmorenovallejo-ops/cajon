from __future__ import annotations

import os

from PySide6.QtGui import QFont, QFontDatabase

from ..paths import assets_dir

DISPLAY = "Michroma"
DEFAULT_UI = "Saira Semi Condensed"
_ui_family = DEFAULT_UI


def load_fonts() -> set[str]:
    d = os.path.join(assets_dir(), "fonts")
    fams: set[str] = set()
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.lower().endswith((".ttf", ".otf")):
                fid = QFontDatabase.addApplicationFont(os.path.join(d, f))
                if fid >= 0:
                    fams.update(QFontDatabase.applicationFontFamilies(fid))
    return fams


def eurostile_families() -> list[str]:
    return [f for f in QFontDatabase.families() if "eurostile" in f.lower() or "microgramma" in f.lower()]


def set_ui_family(name: str) -> str:
    global _ui_family
    if name and name in QFontDatabase.families():
        _ui_family = name
    else:
        _ui_family = DEFAULT_UI
    return _ui_family


def ui_family() -> str:
    return _ui_family


def ui_font(px: int = 12, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont(_ui_family)
    f.setPixelSize(px)
    f.setWeight(weight)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def display_font(px: int = 10, spacing: float = 1.4) -> QFont:
    f = QFont(DISPLAY)
    f.setPixelSize(px)
    f.setCapitalization(QFont.Capitalization.AllUppercase)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f
