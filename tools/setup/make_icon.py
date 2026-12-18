"""Draws setup.ico, the setup program's icon: a white arrow into a tray on a
blue tile, the same for every game. Run it again after changing the drawing:

    python make_icon.py        writes setup.ico beside this script
"""

import os
import struct

SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128)
SAMPLES = 4         # per side, per pixel


def inside_rounded(x, y, x0, y0, x1, y1, r):
    if not (x0 <= x <= x1 and y0 <= y <= y1):
        return False
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def shape(x, y):
    """What covers the point (x, y) of a unit square: 'tile', 'mark' or None."""
    if not inside_rounded(x, y, 0.03, 0.03, 0.97, 0.97, 0.2):
        return None
    # The arrow: a shaft and a head pointing down.
    if 0.43 <= x <= 0.57 and 0.15 <= y <= 0.46:
        return "mark"
    if 0.40 <= y <= 0.64 and abs(x - 0.5) <= (0.64 - y) * 0.75:
        return "mark"
    # The tray: a U under the arrow.
    if 0.68 <= y <= 0.80 and 0.2 <= x <= 0.8:
        return "mark"
    if 0.56 <= y <= 0.80 and (0.2 <= x <= 0.31 or 0.69 <= x <= 0.8):
        return "mark"
    return "tile"


def pixels(n):
    """Rows of (b, g, r, a), bottom row first as an icon's bitmap has them."""
    top, bottom = (66, 133, 244), (21, 87, 196)
    rows = []
    for py in range(n - 1, -1, -1):
        row = []
        for px in range(n):
            tile = mark = 0
            for sy in range(SAMPLES):
                for sx in range(SAMPLES):
                    what = shape((px + (sx + 0.5) / SAMPLES) / n, (py + (sy + 0.5) / SAMPLES) / n)
                    tile += what is not None
                    mark += what == "mark"
            total = SAMPLES * SAMPLES
            t = py / max(n - 1, 1)
            base = [round(a + (b - a) * t) for a, b in zip(top, bottom)]
            if tile:
                w = mark / tile
                r, g, b = (round(c + (255 - c) * w) for c in base)
                row.append((b, g, r, round(255 * tile / total)))
            else:
                row.append((0, 0, 0, 0))
        rows.append(row)
    return rows


def bmp_entry(n):
    rows = pixels(n)
    head = struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    colour = b"".join(bytes(p) for row in rows for p in row)
    mask_row = ((n + 31) // 32) * 4
    return head + colour + bytes(mask_row * n)


def main():
    entries = [bmp_entry(n) for n in SIZES]
    out = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    for n, data in zip(SIZES, entries):
        out += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    out += b"".join(entries)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup.ico"), "wb") as f:
        f.write(out)


if __name__ == "__main__":
    main()
