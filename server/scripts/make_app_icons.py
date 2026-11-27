"""Draw the parent app's icons (the doll's face) as PNG files. No image library needed: numpy and a tiny PNG writer.

    server\\.venv\\Scripts\\python.exe server\\scripts\\make_app_icons.py

Writes icon-192.png and icon-512.png into server/src/doll_server/web/. The face sits inside the "safe zone" so
Android can crop the icon into a circle or a rounded square without cutting it.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np

WEB = Path(__file__).resolve().parents[1] / "src" / "doll_server" / "web"
BACKGROUND = (79, 107, 237)  # the Math blue
SKIN, HAIR, BOW, INK = (255, 220, 201), (238, 95, 137), (247, 185, 40), (36, 36, 74)


def render(size: int) -> np.ndarray:
    scale = 2
    n = size * scale
    y, x = np.mgrid[0:n, 0:n] / n
    img = np.zeros((n, n, 3), dtype=np.float64)
    img[:] = BACKGROUND

    def paint(mask: np.ndarray, color: tuple[int, int, int], alpha: float = 1.0) -> None:
        img[mask] = img[mask] * (1 - alpha) + np.array(color) * alpha

    def disc(cx: float, cy: float, r: float) -> np.ndarray:
        return (x - cx) ** 2 + (y - cy) ** 2 < r**2

    paint(disc(0.5, 0.52, 0.30), SKIN)
    paint(disc(0.5, 0.52, 0.31) & (y < 0.41), HAIR)  # hair: the top of a slightly larger disc
    paint(disc(0.34, 0.32, 0.065), BOW)
    paint(disc(0.34, 0.32, 0.022), HAIR)
    paint(disc(0.40, 0.55, 0.036), INK)
    paint(disc(0.60, 0.55, 0.036), INK)
    paint(disc(0.385, 0.535, 0.011), (255, 255, 255))
    paint(disc(0.585, 0.535, 0.011), (255, 255, 255))
    paint(disc(0.33, 0.65, 0.045), HAIR, 0.35)
    paint(disc(0.67, 0.65, 0.045), HAIR, 0.35)
    ring = np.sqrt((x - 0.5) ** 2 + (y - 0.60) ** 2)
    paint((ring > 0.095) & (ring < 0.12) & (y > 0.64) & (abs(x - 0.5) < 0.1), INK)  # the smile
    small = img.reshape(size, scale, size, scale, 3).mean(axis=(1, 3))
    return small.astype(np.uint8)


def write_png(path: Path, rgb: np.ndarray) -> None:
    height, width, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[row].tobytes() for row in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def main() -> None:
    for size in (192, 512):
        write_png(WEB / f"icon-{size}.png", render(size))
        print(f"wrote icon-{size}.png")


if __name__ == "__main__":
    main()
