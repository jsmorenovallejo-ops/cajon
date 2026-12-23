"""Genera dist/Cajon.exe (un solo archivo, portable).

Uso:  .venv\\Scripts\\python.exe tools\\build_exe.py
"""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def make_icon(path: str) -> None:
    from PIL import Image
    from PySide6.QtWidgets import QApplication

    from cajon.ui import icons

    app = QApplication.instance() or QApplication([])
    tmp = path + ".png"
    icons.logo_square(256, 1, margin=0.02).save(tmp)
    img = Image.open(tmp)
    img.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    os.remove(tmp)
    del app


VERSION_FILE = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({v}, 0), prodvers=({v}, 0), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040A04B0', [
    StringStruct('CompanyName', 'corsa'),
    StringStruct('FileDescription', 'Cajón · organizador de música para diggers · by corsa'),
    StringStruct('FileVersion', '{s}'),
    StringStruct('InternalName', 'Cajon'),
    StringStruct('LegalCopyright', '© corsa'),
    StringStruct('OriginalFilename', 'Cajon.exe'),
    StringStruct('ProductName', 'Cajón'),
    StringStruct('ProductVersion', '{s}')])]),
    VarFileInfo([VarStruct('Translation', [1034, 1200])])]
)
"""


def make_version_file(path: str) -> None:
    from cajon import VERSION
    nums = ", ".join((VERSION.split(".") + ["0", "0", "0"])[:3])
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(VERSION_FILE.replace("{v}", nums).replace("{s}", VERSION))


def main() -> None:
    ico = os.path.join(ROOT, "cajon", "assets", "cajon.ico")
    make_icon(ico)
    os.makedirs(os.path.join(ROOT, "build"), exist_ok=True)
    ver = os.path.join(ROOT, "build", "version.txt")
    make_version_file(ver)
    sep = ";" if os.name == "nt" else ":"
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", "Cajon", "--icon", ico, "--version-file", ver,
        "--add-data", f"{os.path.join(ROOT, 'cajon', 'assets')}{sep}cajon/assets",
        "--exclude-module", "tkinter", "--exclude-module", "PySide6.QtWebEngineCore",
        "--exclude-module", "PySide6.QtWebEngineWidgets", "--exclude-module", "PySide6.QtQml",
        "--exclude-module", "PySide6.QtQuick", "--exclude-module", "PySide6.Qt3DCore",
        "--exclude-module", "PySide6.QtPdf", "--exclude-module", "PIL", "--exclude-module", "pytest",
        "--distpath", os.path.join(ROOT, "dist"), "--workpath", os.path.join(ROOT, "build"),
        "--specpath", os.path.join(ROOT, "build"),
        os.path.join(ROOT, "run_cajon.py"),
    ]
    subprocess.check_call(cmd, cwd=ROOT)
    print("Listo:", os.path.join(ROOT, "dist", "Cajon.exe"))


if __name__ == "__main__":
    main()
