"""Draw the parent app's PNG icons (192, 512 and a maskable 512) from the same shapes as web/icon.svg.

No image library needed: the shapes are filled with numpy (4x4 samples per pixel) and saved with zlib.
Run again after changing icon.svg:  python scripts/make_app_icons.py
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np

WEB = Path(__file__).resolve().parents[1] / "src" / "doll_server" / "web"
SS = 4  # samples per pixel side


def hex_rgb(h: str) -> np.ndarray:
    return np.array([int(h[i : i + 2], 16) for i in (1, 3, 5)], dtype=float)


def cubic(p0, p1, p2, p3, n=24):
    t = np.linspace(0, 1, n)[:, None]
    return (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t**2 * p2 + t**3 * p3


def inside_polygon(x, y, poly):
    """Even-odd rule, vectorized over the samples."""
    inside = np.zeros(x.shape, dtype=bool)
    xs, ys = poly[:, 0], poly[:, 1]
    for i in range(len(poly)):
        x1, y1, x2, y2 = xs[i - 1], ys[i - 1], xs[i], ys[i]
        if y1 == y2:
            continue
        crosses = (y1 > y) != (y2 > y)
        xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
        inside ^= crosses & (x < xi)
    return inside


def render(size: int, maskable: bool) -> np.ndarray:
    n = size * SS
    # sample centres in the 512 design space; maskable: face shrunk into the 80 % safe zone
    c = (np.arange(n) + 0.5) / n * 512
    x, y = np.meshgrid(c, c)
    if maskable:
        x, y = (x - 256) / 0.8 + 256, (y - 256) / 0.8 + 256
    img = np.zeros((n, n, 3))
    alpha = np.zeros((n, n))

    def paint(mask, color, opacity=1.0):
        nonlocal img, alpha
        col = hex_rgb(color)
        m = mask.astype(float) * opacity
        img = img * (1 - m[..., None]) + col * m[..., None]
        alpha = np.maximum(alpha, mask.astype(float))

    if maskable:
        paint(np.ones_like(x, dtype=bool), "#3355e0")
    else:  # rounded square, radius 112 (in unscaled space)
        cx, cy = np.clip(x, 112, 400), np.clip(y, 112, 400)
        paint((x - cx) ** 2 + (y - cy) ** 2 <= 112**2, "#3355e0")
    circle = lambda px, py, r: (x - px) ** 2 + (y - py) ** 2 <= r * r
    paint(circle(256, 276, 160), "#ffdcc9")
    p = lambda a, b: np.array([a, b], float)
    hair = np.vstack([
        cubic(p(104, 252), p(104, 134), p(188, 100), p(256, 100)),
        cubic(p(256, 100), p(324, 100), p(408, 134), p(408, 252)),
        cubic(p(408, 252), p(374, 194), p(316, 168), p(256, 168)),
        cubic(p(256, 168), p(196, 168), p(138, 194), p(104, 252)),
    ])  # fmt: skip
    paint(inside_polygon(x, y, hair), "#d63f73")
    paint(circle(172, 150, 38), "#f2a900")
    paint(circle(172, 150, 13), "#d63f73")
    for ex in (204, 308):
        paint(circle(ex, 276, 24), "#1e1b3a")
        paint(circle(ex - 8, 268, 7), "#ffffff")
    t = np.linspace(0, 1, 40)[:, None]
    smile = (1 - t) ** 2 * p(222, 342) + 2 * (1 - t) * t * p(256, 372) + t**2 * p(290, 342)
    near = np.zeros(x.shape, dtype=bool)
    for sx, sy in smile:
        near |= (x - sx) ** 2 + (y - sy) ** 2 <= 6.5**2
    paint(near, "#1e1b3a")
    for ex in (160, 352):
        paint(((x - ex) / 24) ** 2 + ((y - 330) / 16) ** 2 <= 1, "#d63f73", 0.3)
    # average the samples into pixels
    rgb = img.reshape(size, SS, size, SS, 3).mean(axis=(1, 3))
    a = alpha.reshape(size, SS, size, SS).mean(axis=(1, 3))
    rgb = np.where(a[..., None] > 0, rgb / np.maximum(a[..., None], 1e-6), 0)  # un-premultiply the edge
    return np.dstack([np.clip(rgb, 0, 255), a * 255]).round().astype(np.uint8)


def save_png(path: Path, rgba: np.ndarray) -> None:
    h, w, _ = rgba.shape
    raw = b"".join(b"\x00" + rgba[row].tobytes() for row in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)


if __name__ == "__main__":
    for name, size, maskable in (("icon-192.png", 192, False), ("icon-512.png", 512, False), ("icon-maskable-512.png", 512, True)):
        save_png(WEB / name, render(size, maskable))
        print("wrote", name)
