"""Write an XBE's title image ($$XTIMAGE, the picture the dashboard shows) as a Windows icon,
or as a PNG in its own size if the name ends in .png.

    python xbe_icon.py <default.xbe> <out.ico | out.png>

The build runs this from the unpacked disc into the build folder, so the image
(game data) never enters a repository. Pure Python: XPR0 textures in DXT1,
DXT3, DXT5 or swizzled A8R8G8B8/X8R8G8B8, written as 32-bit BMP icon
entries at 128, 64, 48, 32 and 16.
Title images are 128 x 128. No 256 size: one enlarged from the 128 looked no
different from Windows' own enlarging in Explorer's largest view.
"""
import struct
import sys


def find_section(d, wanted):
    base = struct.unpack_from("<I", d, 0x104)[0]
    count = struct.unpack_from("<I", d, 0x11C)[0]
    table = struct.unpack_from("<I", d, 0x120)[0] - base
    for i in range(count):
        _, _, _, raw, size, name_va = struct.unpack_from("<6I", d, table + i * 56)
        n = name_va - base
        if d[n:d.index(b"\0", n)] == wanted:
            return d[raw:raw + size]
    return None


def rgb565(c):
    r, g, b = (c >> 11) & 31, (c >> 5) & 63, c & 31
    return (r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2)


def colour_block(blk, dxt1):
    c0, c1, bits = struct.unpack_from("<HHI", blk)
    p0, p1 = rgb565(c0), rgb565(c1)
    if c0 > c1 or not dxt1:
        pal = [p0 + (255,), p1 + (255,),
               tuple((2 * a + b) // 3 for a, b in zip(p0, p1)) + (255,),
               tuple((a + 2 * b) // 3 for a, b in zip(p0, p1)) + (255,)]
    else:
        pal = [p0 + (255,), p1 + (255,),
               tuple((a + b) // 2 for a, b in zip(p0, p1)) + (255,), (0, 0, 0, 0)]
    return [pal[(bits >> (2 * i)) & 3] for i in range(16)]


def alpha_dxt3(blk):
    v = int.from_bytes(blk[:8], "little")
    return [((v >> (4 * i)) & 15) * 17 for i in range(16)]


def alpha_dxt5(blk):
    a0, a1 = blk[0], blk[1]
    v = int.from_bytes(blk[2:8], "little")
    if a0 > a1:
        pal = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
    else:
        pal = [a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] + [0, 255]
    return [pal[(v >> (3 * i)) & 7] for i in range(16)]


def swizzle(x, y, w, h):
    """A pixel's place in a swizzled texture: the bits of x and y interleaved,
    x first, while both still have bits left."""
    i, bit, xm, ym = 0, 1, w >> 1, h >> 1
    while xm or ym:
        if xm:
            i |= bit if x & 1 else 0
            x >>= 1; xm >>= 1; bit <<= 1
        if ym:
            i |= bit if y & 1 else 0
            y >>= 1; ym >>= 1; bit <<= 1
    return i


def decode_xpr(x):
    if x[:4] != b"XPR0":
        sys.exit("title image is not XPR0")
    header_size = struct.unpack_from("<I", x, 8)[0]
    _, data, _, fmt = struct.unpack_from("<4I", x, 12)
    kind = (fmt >> 8) & 0xFF
    w, h = 1 << ((fmt >> 20) & 15), 1 << ((fmt >> 24) & 15)
    src = x[header_size + data:]
    if kind in (0x06, 0x07):     # A8R8G8B8, X8R8G8B8: 32 bits a pixel, swizzled (Burnout)
        px = [(0, 0, 0, 0)] * (w * h)
        for y in range(h):
            for xx in range(w):
                b, g, r, a = src[4 * swizzle(xx, y, w, h):][:4]
                px[y * w + xx] = (r, g, b, a if kind == 0x06 else 255)
        return w, h, px
    blocks = {0x0C: 8, 0x0E: 16, 0x0F: 16}   # DXT1, DXT3, DXT5
    if kind not in blocks:
        sys.exit("title image format 0x%02X is not A8R8G8B8, X8R8G8B8 or DXT1/3/5" % kind)
    step = blocks[kind]
    px = [(0, 0, 0, 0)] * (w * h)
    o = 0
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            blk = src[o:o + step]
            o += step
            if kind == 0x0C:
                cols = colour_block(blk, True)
            else:
                alpha = alpha_dxt3(blk) if kind == 0x0E else alpha_dxt5(blk)
                cols = [c[:3] + (a,) for c, a in zip(colour_block(blk[8:], False), alpha)]
            for i, c in enumerate(cols):
                px[(by + i // 4) * w + bx + i % 4] = c
    return w, h, px


def scale(w, h, px, n):
    """Box filter down to n x n (premultiplied, so clear pixels add no colour)."""
    out = []
    for y in range(n):
        y0, y1 = y * h // n, max((y + 1) * h // n, y * h // n + 1)
        for x in range(n):
            x0, x1 = x * w // n, max((x + 1) * w // n, x * w // n + 1)
            s = [0, 0, 0, 0]
            for yy in range(y0, y1):
                for xx in range(x0, x1):
                    r, g, b, a = px[yy * w + xx]
                    s[0] += r * a; s[1] += g * a; s[2] += b * a; s[3] += a
            cnt = (y1 - y0) * (x1 - x0)
            a = s[3]
            out.append((s[0] // a, s[1] // a, s[2] // a, a // cnt) if a else (0, 0, 0, 0))
    return out


def bmp_entry(n, px):
    hdr = struct.pack("<IiiHHIIiiII", 40, n, 2 * n, 1, 32, 0, 0, 0, 0, 0, 0)
    rows = b"".join(bytes(v for p in px[y * n:(y + 1) * n] for v in (p[2], p[1], p[0], p[3]))
                    for y in reversed(range(n)))
    mask_row = ((n + 31) // 32) * 4
    return hdr + rows + bytes(mask_row * n)   # AND mask unused: alpha decides


def crc32(data):
    c = 0xFFFFFFFF
    for b in data:
        c ^= b
        for _ in range(8):
            c = c >> 1 ^ (0xEDB88320 if c & 1 else 0)
    return c ^ 0xFFFFFFFF


def png(w, h, px):
    """Not compressed: the Python setup runs this with has no zlib."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc32(kind + data))
    rows = b"".join(b"\0" + bytes(v for p in px[y * w:(y + 1) * w] for v in p) for y in range(h))
    out, a, b = b"\x78\x01", 1, 0
    for o in range(0, len(rows), 65535):
        part = rows[o:o + 65535]
        out += struct.pack("<BHH", o + 65535 >= len(rows), len(part), len(part) ^ 0xFFFF) + part
    for v in rows:
        a = (a + v) % 65521
        b = (b + a) % 65521
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", out + struct.pack(">I", b << 16 | a)) + chunk(b"IEND", b""))


def main():
    args = sys.argv[1:]
    if len(args) != 2:
        sys.exit(__doc__)
    with open(args[0], "rb") as f:
        d = f.read()
    x = find_section(d, b"$$XTIMAGE")
    if x is None:
        sys.exit("no $$XTIMAGE section in " + args[0])
    w, h, px = decode_xpr(x)
    if args[1].lower().endswith(".png"):
        with open(args[1], "wb") as f:
            f.write(png(w, h, px))
        return
    sizes = [s for s in (128, 64, 48, 32, 16) if s <= min(w, h)]
    entries = [bmp_entry(s, px if s == w == h else scale(w, h, px, s)) for s in sizes]
    out = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    for s, e in zip(sizes, entries):
        out += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(e), offset)
        offset += len(e)
    with open(args[1], "wb") as f:
        f.write(out + b"".join(entries))


if __name__ == "__main__":
    main()
