"""Notas de una versión para GitHub, sacadas de NOVEDADES.md. Falla si la etiqueta no cuadra con el código.

Uso:  python tools/release_notes.py v1.2.0
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cajon import VERSION  # noqa: E402

FOOTER = """
**Cómo actualizar:** desde la 1.1.0, Cajón te avisa al abrirse y se actualiza con un clic. Si vienes de una anterior, \
descarga `Cajon.exe` y ponlo en el sitio del que tenías. Tus cajones, sets y ajustes se conservan.

Es un solo archivo para Windows de 64 bits y no hay que instalar nada. Como no está firmado, Windows puede avisar la \
primera vez («Windows protegió su PC»): pulsa *Más información → Ejecutar de todas formas*.
"""


def notes(version: str) -> str:
    with open(os.path.join(ROOT, "NOVEDADES.md"), encoding="utf-8") as fh:
        m = re.search(rf"^## {re.escape(version)}\s*\n(.*?)(?=^## |\Z)", fh.read(), re.M | re.S)
    body = m.group(1).strip() if m else ""
    if not body.startswith("- "):
        sys.exit(f"Falta el apartado «## {version}» con sus novedades en NOVEDADES.md")
    return f"**Novedades**\n\n{body}\n{FOOTER}"


if __name__ == "__main__":
    tag = sys.argv[1]
    if tag != f"v{VERSION}":
        sys.exit(f"La etiqueta es {tag} y cajon/__init__.py dice {VERSION}: tienen que coincidir")
    sys.stdout.reconfigure(encoding="utf-8")
    print(notes(VERSION))
