"""Decompress an Unreal Engine 2 Xbox linker file (.lin): repeated u32 size, u32 packed size, zlib chunk.

usage: unlin.py <in.lin> <out.bin>

The output is game data: write it outside every repository.
"""
import argparse
import struct
import zlib


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('src')
    ap.add_argument('dst')
    a = ap.parse_args()
    with open(a.src, 'rb') as f:
        d = f.read()
    o = 0
    out = bytearray()
    while o + 8 <= len(d):
        _, csz = struct.unpack_from('<II', d, o)
        o += 8
        out += zlib.decompress(d[o:o + csz])
        o += csz
    with open(a.dst, 'wb') as f:
        f.write(out)
    print(a.dst, len(out))


if __name__ == '__main__':
    main()
