"""Draw the NQ DJ app icon (a deck platter: amber ring, cyan centre) as icon.png and icon.ico.

No image library needed: numpy for the pixels, zlib for the PNG.
    backend/.venv/Scripts/python desktop/make_icon.py
"""

import struct
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def draw(size: int) -> np.ndarray:
    ss = 4  # supersample for smooth edges
    n = size * ss
    y, x = np.mgrid[0:n, 0:n].astype(np.float32)
    x = (x + 0.5) / n - 0.5
    y = (y + 0.5) / n - 0.5
    img = np.zeros((n, n, 4), np.float32)

    def paint(mask: np.ndarray, rgb: tuple[int, int, int], alpha: float = 1.0) -> None:
        a = mask.astype(np.float32)[..., None] * alpha
        img[..., :3] = img[..., :3] * (1 - a) + np.array(rgb, np.float32) / 255 * a
        img[..., 3:] = np.maximum(img[..., 3:], a)

    # rounded-square plate
    r = 0.19
    dx, dy = np.abs(x) - (0.5 - r), np.abs(y) - (0.5 - r)
    plate = (np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) + np.minimum(np.maximum(dx, dy), 0)) <= r
    paint(plate, (11, 14, 18))
    d = np.hypot(x, y)
    paint(plate & (d <= 0.40), (7, 9, 12))
    for radius in (0.20, 0.25, 0.30):  # record grooves
        paint(plate & (np.abs(d - radius) <= 0.004), (33, 41, 52))
    ang = np.arctan2(y, x)
    ring = np.abs(d - 0.36) <= 0.035
    paint(ring & (ang > -2.6) & (ang < 1.2), (255, 176, 0))  # amber arc
    paint(ring & ~((ang > -2.6) & (ang < 1.2)), (0, 229, 255))  # cyan arc
    paint(d <= 0.115, (0, 229, 255))
    paint(d <= 0.045, (7, 9, 12))
    # tone-arm tick
    paint((np.abs(x) <= 0.012) & (y < -0.20) & (y > -0.33), (232, 237, 242))

    img = img.reshape(size, ss, size, ss, 4).mean(axis=(1, 3))
    return (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)


def png(rgba: np.ndarray) -> bytes:
    h, w, _ = rgba.shape
    raw = b"".join(b"\x00" + rgba[i].tobytes() for i in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico(sizes: list[int]) -> bytes:
    images = [png(draw(s)) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = b""
    for s, data in zip(sizes, images):
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return header + entries + b"".join(images)


if __name__ == "__main__":
    (HERE / "icon.png").write_bytes(png(draw(256)))
    (HERE / "icon.ico").write_bytes(ico([16, 24, 32, 48, 64, 128, 256]))
    print("wrote", HERE / "icon.png", "and", HERE / "icon.ico")
