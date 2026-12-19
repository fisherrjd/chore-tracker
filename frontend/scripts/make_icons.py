#!/usr/bin/env python3
"""Rasterize the broom from public/favicon.svg into the PWA PNG icons (stdlib only).

Run from anywhere: python frontend/scripts/make_icons.py
"""
import math
import struct
import zlib
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "public"
PURPLE, CREAM, ORANGE, BROWN = "8b5cf6", "fff4e6", "ff8a3d", "3b2a1e"
SS = 4  # supersampling per axis


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def arc(cx, cy, r, a0, a1, n=12):
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def rrect(x, y, w, h, r):
    return (arc(x + w - r, y + r, r, -90, 0) + arc(x + w - r, y + h - r, r, 0, 90)
            + arc(x + r, y + h - r, r, 90, 180) + arc(x + r, y + r, r, 180, 270))


def capsule(p, q, width):
    """Thick line p->q with round caps."""
    a = math.degrees(math.atan2(q[1] - p[1], q[0] - p[0]))
    r = width / 2
    return arc(*q, r, a - 90, a + 90) + arc(*p, r, a + 90, a + 270)


# Broom shapes in 512x512 space, back to front (mirrors favicon.svg).
BROOM = [
    (rrect(240, 56, 32, 230, 16), CREAM),
    ([(204, 306), (308, 306), (372, 456), (140, 456)], ORANGE),
    (rrect(200, 270, 112, 40, 10), BROWN),
    (capsule((226, 330), (196, 444), 10), BROWN),
    (capsule((256, 330), (256, 444), 10), BROWN),
    (capsule((286, 330), (316, 444), 10), BROWN),
]


def inside(poly, x, y):
    c = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            c = not c
    return c


def render(size, rounded, scale):
    k = size / 512
    sin, cos = math.sin(math.radians(30)), math.cos(math.radians(30))

    def xf(p):  # rotate 30deg about center, scale about center, then to output px
        dx, dy = p[0] - 256, p[1] - 256
        return ((256 + scale * (dx * cos - dy * sin)) * k, (256 + scale * (dx * sin + dy * cos)) * k)

    bg = rrect(0, 0, 512, 512, 112) if rounded else [(0, 0), (512, 0), (512, 512), (0, 512)]
    shapes = [([(x * k, y * k) for x, y in bg], PURPLE)]
    shapes += [([xf(p) for p in poly], col) for poly, col in BROOM]

    buf = [[0.0] * 4 for _ in range(size * size)]  # premultiplied RGBA, 0..1
    for poly, col in shapes:
        r, g, b = (v / 255 for v in rgb(col))
        xs, ys = [p[0] for p in poly], [p[1] for p in poly]
        for py in range(max(0, int(min(ys))), min(size, int(max(ys)) + 1)):
            for px in range(max(0, int(min(xs))), min(size, int(max(xs)) + 1)):
                hits = sum(inside(poly, px + (i + .5) / SS, py + (j + .5) / SS)
                           for i in range(SS) for j in range(SS))
                if hits:
                    c, d = hits / SS ** 2, buf[py * size + px]
                    buf[py * size + px] = [r * c + d[0] * (1 - c), g * c + d[1] * (1 - c),
                                           b * c + d[2] * (1 - c), c + d[3] * (1 - c)]
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for r, g, b, a in buf[y * size:(y + 1) * size]:
            rows += bytes([round(v / a * 255) if a else 0 for v in (r, g, b)] + [round(a * 255)])
    return bytes(rows)


def write_png(path, size, raw):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


ICONS = [  # name, size, rounded tile, broom scale
    ("icon-192.png", 192, True, 1.0),
    ("icon-512.png", 512, True, 1.0),
    ("icon-maskable-512.png", 512, False, 0.8),
    ("apple-touch-icon.png", 180, False, 1.0),
]

if __name__ == "__main__":
    for name, size, rounded, scale in ICONS:
        write_png(PUBLIC / name, size, render(size, rounded, scale))
        print("wrote", PUBLIC / name)
