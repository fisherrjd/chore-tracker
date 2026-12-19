"""Checks on the committed icon files in frontend/public/."""
import json
import struct
import zlib
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "frontend" / "public"
SIG = b"\x89PNG\r\n\x1a\n"


def _chunks(data):
    pos = 8
    while pos < len(data):
        n, typ = struct.unpack(">I4s", data[pos:pos + 8])
        yield typ, data[pos + 8:pos + 8 + n]
        pos += 12 + n


def decode_png(path):
    """Decode an 8-bit RGBA PNG -> (width, height, rows of bytearray)."""
    data = path.read_bytes()
    assert data[:8] == SIG
    idat = b""
    w = h = 0
    for typ, body in _chunks(data):
        if typ == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", body[:10])
            assert depth == 8 and ctype == 6, "only RGBA 8-bit supported"
        elif typ == b"IDAT":
            idat += body
    raw = zlib.decompress(idat)
    stride = w * 4
    rows, prev, pos = [], bytearray(stride), 0
    for _ in range(h):
        ft = raw[pos]
        cur = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        for i in range(stride):
            a = cur[i - 4] if i >= 4 else 0
            b = prev[i]
            c = prev[i - 4] if i >= 4 else 0
            if ft == 1:
                cur[i] = (cur[i] + a) & 255
            elif ft == 2:
                cur[i] = (cur[i] + b) & 255
            elif ft == 3:
                cur[i] = (cur[i] + (a + b) // 2) & 255
            elif ft == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                cur[i] = (cur[i] + pr) & 255
            else:
                assert ft == 0, f"bad filter {ft}"
        rows.append(cur)
        prev = cur
    return w, h, rows


def px(img, x, y):
    return tuple(img[2][y][x * 4:x * 4 + 4])


def near_purple(p, tol=24):
    return all(abs(p[i] - c) <= tol for i, c in enumerate((0x8B, 0x5C, 0xF6)))


def test_manifest():
    m = json.loads((PUBLIC / "manifest.webmanifest").read_text())
    assert m["name"] == "Chore Tracker"
    assert m["short_name"] == "Chores"
    assert m["display"] == "standalone"
    assert m["icons"]
    for icon in m["icons"]:
        assert (PUBLIC / icon["src"].lstrip("/")).is_file(), icon["src"]


def test_png_signature_and_size():
    for name, size in (("icon-192.png", 192), ("icon-512.png", 512),
                       ("icon-maskable-512.png", 512), ("apple-touch-icon.png", 180)):
        data = (PUBLIC / name).read_bytes()
        assert data[:8] == SIG, name
        w, h = struct.unpack(">II", data[16:24])
        assert (w, h) == (size, size), name


def test_favicon_svg():
    svg = (PUBLIC / "favicon.svg").read_text()
    assert "#8b5cf6" in svg.lower()
    assert "placeholder" not in svg.lower()


def test_icon_art():
    icon = decode_png(PUBLIC / "icon-512.png")
    assert not near_purple(px(icon, 256, 256))
    assert not near_purple(px(icon, 324, 138))
    assert px(icon, 2, 2)[3] == 0
    mask = decode_png(PUBLIC / "icon-maskable-512.png")
    p = px(mask, 2, 2)
    assert p[3] == 255 and near_purple(p)
