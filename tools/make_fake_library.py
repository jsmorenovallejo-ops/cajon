"""Crea la biblioteca de prueba (el código vive en cajon/demo.py).

Uso:  python tools/make_fake_library.py [carpeta]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cajon.demo import _file, _flac, _mp3, _wav, default_dir, make  # noqa: E402,F401

if __name__ == "__main__":
    make(sys.argv[1] if len(sys.argv) > 1 else default_dir())
