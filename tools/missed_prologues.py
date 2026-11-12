"""List likely function starts the disassembler missed.

A candidate is an address in an executable section that
  * some aligned dword anywhere in the XBE points to, and
  * begins with the push ebp / mov ebp,esp prologue (55 8B EC), and
  * is not already a known function start.

Prints one address per line, its section, and the known function it falls inside, if any.
Seed each hit (config/seed_functions.json) and regenerate.

usage: missed_prologues.py <default.xbe> <analysis.json> <functions.json>
"""
import argparse
import bisect
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # works under python -I too
from xbe import Xbe, load_function_starts

PROLOGUE = b"\x55\x8b\xec"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("xbe")
    ap.add_argument("analysis")
    ap.add_argument("functions", help="build/xr/disasm/functions.json")
    a = ap.parse_args()
    x = Xbe(a.xbe, a.analysis)
    ends = load_function_starts(a.functions)
    starts = sorted(ends)
    exe = [s for s in x.sections if s["executable"]]

    def code_at(va):
        for s in exe:
            if s["va"] <= va and va + len(PROLOGUE) <= s["va"] + s["size"]:
                o = s["raw"] + va - s["va"]
                return x.data[o:o + len(PROLOGUE)], s["name"]
        return None, None

    cands = {}
    for off in range(0, len(x.data) - 3, 4):
        v = struct.unpack_from("<I", x.data, off)[0]
        if v in ends or v in cands:
            continue
        b, name = code_at(v)
        if b == PROLOGUE:
            cands[v] = name

    for v in sorted(cands):
        i = bisect.bisect_right(starts, v) - 1
        inside = ""
        if i >= 0 and starts[i] < v < (ends[starts[i]] or 0):
            inside = f" inside sub_{starts[i]:08X}"
        print(f"0x{v:08X} {cands[v]}{inside}")


if __name__ == "__main__":
    main()
