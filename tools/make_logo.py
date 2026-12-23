"""Quita el fondo blanco del logo y deja la sombra como transparencia real.

Uso:  python tools/make_logo.py [origen.png]   (por defecto cajon/assets/logo_original.png)
Escribe cajon/assets/logo.png (recortado, con canal alfa).

Cómo: se rellena desde los bordes todo lo claro que toca el exterior (el blanco y el halo de la sombra).
Ahí el color se convierte en negro con alfa = 1 - brillo, así la sombra sigue siendo sombra sobre
cualquier fondo. Lo que queda dentro del contorno oscuro (el cromo, con sus brillos) se queda opaco.
"""
from __future__ import annotations

import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "cajon", "assets")


def _dilate(m: np.ndarray, r: int) -> np.ndarray:
    out = m.copy()
    for _ in range(r):
        g = out.copy()
        g[1:, :] |= out[:-1, :]
        g[:-1, :] |= out[1:, :]
        g[:, 1:] |= out[:, :-1]
        g[:, :-1] |= out[:, 1:]
        out = g
    return out


def remove_white(src: str, dst: str, threshold: float = 0.88, dark: float = 0.2, seal: int = 2) -> None:
    im = Image.open(src).convert("RGB")
    rgb = np.asarray(im).astype(np.float32) / 255.0
    lum = rgb.mean(axis=2)
    h, w = lum.shape
    # 1) contorno oscuro engordado: tapa los huecos por donde el relleno se colaría al cromo
    barrier = _dilate(lum < dark, seal)
    passable = (lum > threshold) & ~barrier
    mask = Image.fromarray(np.where(passable, 255, 0).astype(np.uint8), "L").copy()  # copia editable
    for seed in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if mask.getpixel(seed) == 255:
            ImageDraw.floodfill(mask, seed, 128, thresh=0)
    outside = np.asarray(mask) == 128
    # 2) recuperar el borde de la sombra que tapó el engorde, sin cruzar el contorno
    for _ in range(seal + 1):
        grow = _dilate(outside, 1) & (lum > threshold) & ~(lum < dark)
        if (grow == outside).all():
            break
        outside = grow | outside
    alpha = np.ones((h, w), dtype=np.float32)
    alpha[outside] = np.clip(1.0 - lum[outside], 0, 1)
    color = rgb.copy()
    color[outside] = 0.0  # sombra = negro semitransparente
    out = np.dstack([color, alpha])
    ys, xs = np.nonzero(alpha > 0.02)
    pad = 8
    y0, y1 = max(0, ys.min() - pad), min(h, ys.max() + pad + 1)
    x0, x1 = max(0, xs.min() - pad), min(w, xs.max() + pad + 1)
    out = out[y0:y1, x0:x1]
    Image.fromarray((out * 255 + 0.5).astype(np.uint8), "RGBA").save(dst)
    print("Logo sin fondo:", dst, f"{x1 - x0}x{y1 - y0}")


def make_icon_tile(logo_path: str, dst: str, size: int = 512) -> None:
    """Icono cuadrado: el logo cromado sobre una baldosa oscura con brillo Aqua (se lee bien a 16–32 px)."""
    lg = Image.open(logo_path).convert("RGBA")
    s = size
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], int(s * 0.22), fill=255)
    t = np.linspace(0, 1, s)[:, None, None]
    top, bot = np.array([70, 74, 80], np.float32), np.array([18, 19, 22], np.float32)
    rgb = (top * (1 - t) + bot * t).repeat(s, axis=1)
    tile = Image.fromarray(np.dstack([rgb, np.full((s, s, 1), 255, np.float32)]).astype(np.uint8), "RGBA")
    out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    out.paste(tile, (0, 0), mask)
    gloss = Image.new("L", (s, s), 0)
    ImageDraw.Draw(gloss).ellipse([-s * 0.3, -s * 0.75, s * 1.3, s * 0.45], fill=70)
    gl = Image.new("RGBA", (s, s), (255, 255, 255, 0))
    gl.putalpha(Image.fromarray(np.minimum(np.asarray(gloss), np.asarray(mask))))
    out = Image.alpha_composite(out, gl)
    w = int(s * 0.92)
    h = int(w * lg.height / lg.width)
    out.alpha_composite(lg.resize((w, h), Image.LANCZOS), ((s - w) // 2, (s - h) // 2))
    edge = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(edge).rounded_rectangle([1, 1, s - 2, s - 2], int(s * 0.22), outline=(0, 0, 0, 150), width=max(2, s // 128))
    out = Image.alpha_composite(out, edge)
    out.save(dst)
    print("Icono cuadrado:", dst)


if __name__ == "__main__":
    remove_white(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ASSETS, "logo_original.png"),
                 os.path.join(ASSETS, "logo.png"))
    make_icon_tile(os.path.join(ASSETS, "logo.png"), os.path.join(ASSETS, "icon.png"))
