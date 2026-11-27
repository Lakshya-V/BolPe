"""Regenerate the PWA PNG icons using only the Python standard library.

    python frontend/scripts/make_icons.py

Ledger-green full-bleed background with a cream khata (ledger book) carrying a green mic.
The emblem stays inside the central 80% circle, so the same files work as maskable icons.
"""

import math
import struct
import zlib
from pathlib import Path

GREEN = (0x34, 0x4B, 0x38)
CREAM = (0xF3, 0xEE, 0xDF)
SUPERSAMPLE = 4
OUT_DIR = Path(__file__).resolve().parents[1] / "public" / "icons"


def rounded_rect(x, y, left, top, right, bottom, radius):
    if not (left <= x <= right and top <= y <= bottom):
        return False
    dx = max(left + radius - x, 0, x - (right - radius))
    dy = max(top + radius - y, 0, y - (bottom - radius))
    return dx * dx + dy * dy <= radius * radius


def colour_at(x, y):
    """Colour of a point on a 512x512 design grid."""
    if not rounded_rect(x, y, 140, 108, 372, 404, 26):
        return GREEN
    # Khata binding line and stitches.
    if 172 <= x <= 180:
        return GREEN
    if 148 <= x <= 164 and any(abs(y - row) <= 4 for row in (156, 206, 256, 306, 356)):
        return GREEN
    # Mic capsule.
    cx = 276
    if rounded_rect(x, y, cx - 32, 150, cx + 32, 262, 32):
        return GREEN
    # Mic cradle: lower half ring with round ends.
    distance = math.hypot(x - cx, y - 232)
    if y >= 232 and 52 <= distance <= 68:
        return GREEN
    if any(math.hypot(x - end, y - 232) <= 8 for end in (cx - 60, cx + 60)):
        return GREEN
    # Stem and base.
    if rounded_rect(x, y, cx - 8, 294, cx + 8, 340, 0) or rounded_rect(x, y, cx - 40, 332, cx + 40, 348, 8):
        return GREEN
    return CREAM


def render(size):
    scale = 512 / (size * SUPERSAMPLE)
    samples = SUPERSAMPLE * SUPERSAMPLE
    rows = bytearray()
    for py in range(size):
        rows.append(0)  # PNG filter type: none
        for px in range(size):
            totals = [0, 0, 0]
            for sy in range(SUPERSAMPLE):
                for sx in range(SUPERSAMPLE):
                    colour = colour_at((px * SUPERSAMPLE + sx + 0.5) * scale, (py * SUPERSAMPLE + sy + 0.5) * scale)
                    for channel in range(3):
                        totals[channel] += colour[channel]
            rows.extend(round(total / samples) for total in totals)
    return bytes(rows)


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def write_png(path, size):
    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)  # 8-bit RGB
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(render(size), 9))
        + chunk(b"IEND", b"")
    )


if __name__ == "__main__":
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for size in (192, 512):
        target = OUT_DIR / f"icon-{size}.png"
        write_png(target, size)
        print(f"wrote {target.name} ({target.stat().st_size} bytes)")
