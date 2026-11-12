"""List the MSVC C++ exception tables of an XBE (read-only).

usage: cxx_eh.py <default.xbe> <analysis.json> [functions.json]

For each function that installs a C++ EH frame (push -1 / push stub / mov eax, fs:[0]) it prints
the FuncInfo, the try blocks, the catch handlers with the continuations they return, and every
unwind action. Given functions.json, it flags handlers and unwind actions that are not function
starts: those need seeds. Prints addresses and type names only.
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # works under python -I too
from xbe import Xbe, load_function_starts

FUNCINFO_MAGIC = (0x19930520, 0x19930521, 0x19930522)
EH_PUSH = bytes.fromhex("6aff68")          # push -1; push <stub>
FS0_LOAD = bytes.fromhex("64a100000000")   # mov eax, fs:[0]
DEFAULT_SPAN = 0x4000                      # function length assumed without functions.json


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("xbe")
    ap.add_argument("analysis")
    ap.add_argument("functions", nargs="?", help="build/xr/disasm/functions.json")
    a = ap.parse_args()
    x = Xbe(a.xbe, a.analysis)
    ends = load_function_starts(a.functions) if a.functions else {}
    starts = set(ends)

    def rd(va, n):
        o = x.va_to_offset(va)
        return None if o is None else x.data[o:o + n]

    def u32(va):
        b = rd(va, 4)
        return None if not b or len(b) < 4 else struct.unpack("<I", b)[0]

    def s32(va):
        v = u32(va)
        return None if v is None else struct.unpack("<i", struct.pack("<I", v))[0]

    def funcinfo_of_stub(stub):
        """The stub is mov eax, FuncInfo; jmp __CxxFrameHandler."""
        b = rd(stub, 10)
        if not b or b[0] != 0xB8 or b[5] != 0xE9:
            return None, None
        fi = struct.unpack("<I", b[1:5])[0]
        frame_handler = stub + 10 + struct.unpack("<i", b[6:10])[0]
        if u32(fi) not in FUNCINFO_MAGIC:
            return None, None
        return fi, frame_handler

    def not_a_function(va):
        return bool(va) and bool(starts) and va not in starts

    # EH frame installs anywhere in the image.
    found = {}
    for s in x.sections:
        blob = x.data[s["raw"]:s["raw"] + s["size"]]
        i = blob.find(EH_PUSH)
        while i != -1:
            if blob[i + 7:i + 13] == FS0_LOAD:
                stub = struct.unpack("<I", blob[i + 3:i + 7])[0]
                fi, fh = funcinfo_of_stub(stub)
                if fi:
                    site = s["va"] + i
                    fstart = site - 3 if blob[i - 3:i] == b"\x55\x8b\xec" else site
                    found[fstart] = (stub, fi, fh, s["name"])
            i = blob.find(EH_PUSH, i + 1)

    handlers = set()
    need = set()
    print(f"{len(found)} C++ EH functions")
    for fstart in sorted(found):
        stub, fi, fh, sec = found[fstart]
        handlers.add(fh)
        max_state, p_unwind, n_try, p_try = u32(fi + 4), u32(fi + 8), u32(fi + 12), u32(fi + 16)
        if None in (max_state, p_unwind, n_try, p_try):
            print(f"\n{sec} sub_{fstart:08X}: FuncInfo {fi:08X} unreadable")
            continue
        fend = ends.get(fstart) or fstart + DEFAULT_SPAN
        print(f"\n{sec} sub_{fstart:08X}  stub {stub:08X} -> FuncInfo {fi:08X}"
              f"  states={max_state} tries={n_try}")
        for st in range(max_state):
            to, act = s32(p_unwind + st * 8), u32(p_unwind + st * 8 + 4)
            flag = "  NOT A FUNCTION" if not_a_function(act) else ""
            if flag:
                need.add(act)
            print(f"   unwind[{st}] -> {to}  action {act:08X}{flag}")
        for t in range(n_try):
            e = p_try + t * 20
            lo, hi, ch, nc, ph = s32(e), s32(e + 4), s32(e + 8), u32(e + 12), u32(e + 16)
            print(f"   try {t}: states {lo}..{hi} catchHigh {ch}, {nc} catches")
            for c in range(nc):
                h = ph + c * 16
                adj, ptype, disp, addr = u32(h), u32(h + 4), s32(h + 8), u32(h + 12)
                name = ""
                if ptype:
                    nb = rd(ptype + 8, 64) or b""
                    name = nb.split(b"\0")[0].decode("ascii", "replace")
                # Continuations: "mov eax, <address in the parent>; ret" in the catch funclet.
                conts = []
                blob = rd(addr, 0x600) or b""
                for k in range(len(blob) - 5):
                    if blob[k] == 0xB8 and blob[k + 5] == 0xC3:
                        v = struct.unpack("<I", blob[k + 1:k + 5])[0]
                        if fstart <= v < fend:
                            conts.append(v)
                flag = "  NOT A FUNCTION" if not_a_function(addr) else ""
                if flag:
                    need.add(addr)
                print(f"     catch {name or '...'} adj={adj:x} disp={disp}"
                      f" handler {addr:08X}{flag}"
                      f" conts {' '.join(f'{v:08X}' for v in sorted(set(conts)))}")

    print("\nframe handlers:", " ".join(f"{h:08X}" for h in sorted(handlers)))
    print("need seeds:", " ".join(f"{a:08X}" for a in sorted(need)) or "none")


if __name__ == "__main__":
    main()
