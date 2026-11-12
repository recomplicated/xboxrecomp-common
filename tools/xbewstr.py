"""Print the string at each given virtual address of an XBE: UTF-16LE, or ASCII with -a.

usage: xbewstr.py <default.xbe> <analysis.json> [-a] <va> [<va>...]
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # works under python -I too
from xbe import Xbe


def read_string(x, va, ascii_mode):
    o = x.va_to_offset(va)
    if o is None:
        return None
    if ascii_mode:
        return x.data[o:x.data.index(b"\0", o)].decode("ascii", "replace")
    e = o
    while x.data[e:e + 2] != b"\0\0":
        e += 2
    return x.data[o:e].decode("utf-16-le", "replace")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("xbe")
    ap.add_argument("analysis")
    ap.add_argument("-a", dest="ascii", action="store_true", help="ASCII instead of UTF-16LE")
    ap.add_argument("vas", nargs="+", help="virtual addresses, hex")
    a = ap.parse_args()
    x = Xbe(a.xbe, a.analysis)
    for v in a.vas:
        va = int(v, 16)
        print(f"{va:#010x} {read_string(x, va, a.ascii)!r}")


if __name__ == "__main__":
    main()
