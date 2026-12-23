"""Graba un GIF corto con las animaciones de la interfaz (sobre una biblioteca de prueba).

Uso:  QT_QPA_PLATFORM=offscreen python tools/motion_demo.py <carpeta_trabajo> <salida.gif>
"""
from __future__ import annotations

import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from cajon import paths  # noqa: E402
from cajon.demo import make  # noqa: E402

work = os.path.abspath(sys.argv[1])
out_gif = os.path.abspath(sys.argv[2])
if os.path.exists(work):
    shutil.rmtree(work)
lib = os.path.join(work, "lib")
make(lib)
paths.set_data_dir(os.path.join(work, "datos"))

from cajon.db import DB  # noqa: E402
from cajon.settings import Settings  # noqa: E402
from cajon.ui import fonts, motion, theme  # noqa: E402

app = QApplication(sys.argv[:1])
app.setStyle("Fusion")
fonts.load_fonts()
s = Settings.load()
s.roots = [os.path.join(lib, "Musica")]
s.inbox_dir = os.path.join(lib, "Soulseek Downloads", "complete")
s.stable_seconds = 0
s.min_audio_kb = 0
s.min_song_seconds = 0
s.save()
db = DB(paths.db_path())
theme.apply_theme(app, "aqua", True)
motion.set_enabled(True)
from cajon.ui.main_window import MainWindow  # noqa: E402

w = MainWindow(s, db)
w.resize(1280, 780)
w.show()
frames = []
recording = {"on": False}


def grab():
    if recording["on"]:
        img = w.grab().toImage().scaled(800, 487, Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation)
        frames.append(img)


rec = QTimer()
rec.timeout.connect(grab)
rec.start(45)

real = os.path.join(lib, "Soulseek Downloads", "complete", "nordic", "Burial - Rival Dealer (2013)", "CD1",
                    "01 Rival Dealer.wav")
script = [
    (2500, lambda: w.sweep("Burial")),
    (1200, lambda: recording.update(on=True)),
    (900, lambda: w.go("library")),
    (900, lambda: w.go("crates")),
    (900, lambda: w.go("quality")),
    (900, lambda: w.go("sweep")),
    (700, lambda: w.lcd.set_message("Rival Dealer", "Burial · Rival Dealer")),
    (900, lambda: w.play(real)),
    (2200, lambda: w.preview.show_spectrum(True) or w.preview._toggle_spec(True)),
    (1400, lambda: w.lcd.set_message("Un título muy largo que no cabe en la pantalla LCD de Cajón",
                                     "se desplaza como en iTunes")),
    (2600, lambda: w.player.stop()),
    (300, lambda: w.preview._close()),
    (900, lambda: recording.update(on=False)),
]


def run(i=0):
    if i >= len(script):
        save()
        return
    delay, fn = script[i]

    def go():
        fn()
        run(i + 1)
    QTimer.singleShot(delay, go)


def save():
    from PIL import Image
    imgs = []
    for qi in frames:
        qi = qi.convertToFormat(qi.Format.Format_RGB888)
        b = qi.constBits().tobytes() if hasattr(qi.constBits(), "tobytes") else bytes(qi.constBits())
        im = Image.frombuffer("RGB", (qi.width(), qi.height()), b, "raw", "RGB", qi.bytesPerLine())
        imgs.append(im.convert("P", palette=Image.ADAPTIVE, colors=128))
    imgs[0].save(out_gif, save_all=True, append_images=imgs[1:], duration=45, loop=0, optimize=True)
    print("GIF:", out_gif, len(imgs), "fotogramas")
    app.quit()


run()
QTimer.singleShot(60_000, app.quit)
app.exec()
