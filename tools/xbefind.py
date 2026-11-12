"""Find strings in an XBE, as UTF-16LE and as ASCII, and print where each occurrence sits.

usage: xbefind.py <default.xbe> <analysis.json> <pattern> [<pattern>...]

For each match (up to six per pattern and encoding) it prints the virtual address of the whole
string containing it, its section and the string. Unreal Engine titles keep most text as UTF-16.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # works under python -I too
from xbe import Xbe

MAX_HITS = 6


def string_around(data, i, enc):
    """Start offset and text of the NUL-terminated string that contains offset i."""
    if enc == "utf-16-le":
        st = i
        while st >= 2 and data[st - 2:st] != b"\0\0":
            st -= 2
        return st, data[st:st + 120].decode(enc, "replace").split("\0")[0]
    st = i
    while st >= 1 and data[st - 1] != 0:
        st -= 1
    return st, data[st:st + 80].split(b"\0")[0].decode("ascii", "replace")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("xbe")
    ap.add_argument("analysis")
    ap.add_argument("patterns", nargs="+")
    a = ap.parse_args()
    x = Xbe(a.xbe, a.analysis)
    for pat in a.patterns:
        for enc in ("utf-16-le", "ascii"):
            needle = pat.encode(enc)
            i = x.data.find(needle)
            n = 0
            while i != -1 and n < MAX_HITS:
                _, sec = x.offset_to_va(i)
                st, ctx = string_around(x.data, i, enc)
                sva, _ = x.offset_to_va(st)
                if sva:
                    print(f"{enc:9} {pat!r:14} str@{sva:#010x} {sec:8} {ctx!r}")
                else:
                    print(f"{enc} {pat!r} off={i:#x} (not in a section)")
                i = x.data.find(needle, i + 1)
                n += 1


if __name__ == "__main__":
    main()
