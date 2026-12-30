"""List what a game can call that the regen gave no function.

Such an address fails only when the game first calls it, maybe hours in: the
call is skipped and returns 0. regen.sh runs this after each translation.

It walks the code of every known function, then looks at each address the XBE
holds that lands in code but is no function start:

  clear     a C++ catch or unwind handler, a __finally block, a pointer in a
            table whose neighbours are known functions, or code no known
            function reaches whose address the title's code or data holds
  doubtful  it starts where a function can (after a ret, a jmp or padding) and
            decodes as code, but known code reaches it too, or only another
            section's code names it

Left out: switch tables and their arms, a catch block's resume point, padding.
Each clear find counts as known for the next round, until none is new.

The functions are those of recomp_dispatch.c, not of functions.json alone: the
translator adds many the disassembler missed.

usage: missing_functions.py <default.xbe> <analysis.json> <functions.json>
                            <recomp_dispatch.c>
                            [--seeds config/seed_functions.json [--write]] [--all]

--seeds leaves out its not_function addresses; --write adds the clear finds to
it. --all prints every doubtful one too, not only their number.
"""
import argparse
import bisect
import json
import os
import re
import struct
import sys

import capstone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # works under python -I too
from xbe import Xbe, num

# Executable in every XBE, but never code.
DATA_SECTIONS = {".data", ".data1", ".rdata", ".idata", ".edata", ".reloc", ".tls"}
# Instructions no compiler emits for a title: decoding one means data.
NOT_CODE = {"in", "out", "insb", "insd", "insw", "outsb", "outsd", "outsw", "arpl", "bound", "into",
            "aam", "aad", "aaa", "aas", "daa", "das", "salc", "les", "lds", "retf", "iretd", "iret",
            "lcall", "ljmp", "hlt", "popal", "lar", "lsl", "enter", "sldt", "str", "int1"}
PADDING = [bytes.fromhex(p) for p in ("8da42400000000", "8d9b00000000", "8d642400", "8d4900", "8bff", "cc", "90")]
FUNCINFO_MAGIC = (0x19930520, 0x19930521, 0x19930522)
HEX = re.compile(r"0x[0-9a-f]+")
SWITCH = re.compile(r"dword ptr \[\w+\*4 ([+-]) (0x[0-9a-f]+)\]")
DISPATCH_ROW = re.compile(r"\{ 0x([0-9A-Fa-f]{8})u,")
WEAK_METHODS = ("tail_jump_alias", "gap_prologue", "imm_ref_target", "jump_table_follower")


class Image:
    """Decoded code, one instruction at a time, and the section bytes."""

    def __init__(self, xbe):
        self.sections = sorted(
            ((s["va"], s["va"] + s["size"], s["name"], xbe.data[s["raw"]:s["raw"] + s["size"]])
             for s in xbe.sections if s["size"]), key=lambda s: s[0])
        flags = {s["va"]: s["executable"] for s in xbe.sections}
        self.code = [s for s in self.sections if flags[s[0]] and s[2] not in DATA_SECTIONS]
        self.starts = [s[0] for s in self.sections]
        self.code_starts = [s[0] for s in self.code]
        self.md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
        self.cache = {}

    def code_section(self, va):
        i = bisect.bisect_right(self.code_starts, va) - 1
        return self.code[i] if i >= 0 and va < self.code[i][1] else None

    def read(self, va, n):
        i = bisect.bisect_right(self.starts, va) - 1
        if i < 0 or va + n > self.sections[i][1]:
            return b""
        o = va - self.sections[i][0]
        return self.sections[i][3][o:o + n]

    def u32(self, va):
        b = self.read(va, 4)
        return struct.unpack("<I", b)[0] if b else None

    def insn(self, va):
        """(size, mnemonic, operands, direct target, other numbers), or None for no code."""
        if va in self.cache:
            return self.cache[va]
        s = self.code_section(va)
        if s:
            o = va - s[0]
            for a, size, m, ops in self.md.disasm_lite(s[3][o:o + 96], va, 24):
                if a in self.cache:
                    break
                if m in NOT_CODE or ops in ("es", "ss", "ds") or s[3][a - s[0]:a - s[0] + 2] == b"\0\0":
                    self.cache[a] = None
                    break
                jump = m == "call" or m[0] == "j" or m == "loop"
                target = int(ops, 16) if jump and ops.startswith("0x") else None
                nums = tuple(int(x, 16) for x in HEX.findall(ops)) if target is None else ()
                self.cache[a] = (size, m, ops, target, nums)
                if m in ("ret", "jmp", "int3"):
                    break
        return self.cache.setdefault(va, None)

    def is_padding(self, va):
        b = self.read(va, 7) or self.read(va, 1)
        return any(b.startswith(p) for p in PADDING)


class Coverage:
    """What the known functions' code reaches."""

    def __init__(self, image):
        self.im = image
        self.owner = {}         # byte -> start of its instruction
        self.ends = set()       # right after a ret or a jmp
        self.arms = set()       # switch arms
        self.tables = {}        # switch table -> its end
        self.held = {}          # number an instruction holds -> [(site, mnemonic, operands)]

    def switch_arms(self, site, ops):
        m = SWITCH.fullmatch(ops)
        if not m or m.group(1) == "-":
            return []
        table, sec, arms = int(m.group(2), 16), self.im.code_section(site), []
        end = table
        for n in range(512):
            v = self.im.u32(table + 4 * n)
            if v is None or (n and table + 4 * n in self.arms):
                break
            if v and not (sec[0] <= v < sec[1] and abs(v - site) < 0x20000):
                if n:
                    break
                continue        # a table indexed from 1 has no slot 0
            if v:
                arms.append(v)
                end = table + 4 * n + 4
        self.tables[table] = max(end, table + 4)
        self.arms.update(arms)
        return arms

    def walk(self, start, guess=False):
        """Take in the code reached from `start`. A guess is taken whole or not at all."""
        im, owner = self.im, self.owner
        new, todo, ends, held, switches, calls = {}, [start], [], [], [], 0
        while todo:
            a = todo.pop()
            while a not in owner and a not in new:
                d = im.insn(a)
                if d is None or any(x in owner or x in new for x in range(a + 1, a + d[0])):
                    if guess:
                        return False
                    break
                size, m, ops, target, nums = d
                for x in range(a, a + size):
                    new[x] = a
                calls += m == "call"
                held += [(v, (a, m, ops)) for v in nums]
                if target is not None and not im.code_section(target):
                    if guess:
                        return False
                elif target is not None and m != "call":
                    todo.append(target)
                if m == "jmp" and target is None:
                    switches.append((a, ops))
                    if not guess:
                        todo += self.switch_arms(a, ops)
                a += size
                if m in ("ret", "jmp"):
                    ends.append(a)
                    break
                if m == "int3" or m == "call" and im.read(a, 1) == b"\xcc":
                    break
            else:
                if owner.get(a, new.get(a)) != a and guess:
                    return False
        if guess and not ends and not calls:
            return False            # only an int3 stops it: table bytes
        owner.update(new)
        self.ends.update(ends)
        for v, ref in held:
            self.held.setdefault(v, []).append(ref)
        if guess:
            for a, ops in switches:
                for t in self.switch_arms(a, ops):
                    self.walk(t)
        return True

    def can_start(self, va):
        """Does something end right before `va`?"""
        if self.owner.get(va, va) != va or va in self.arms or va in self.tables or self.im.is_padding(va):
            return False
        if va in self.ends:
            return True
        if va - 1 in self.owner:
            return False
        before = self.im.read(va - 7, 7)
        if before[2:3] == b"\xe9":       # a jmp nothing reaches yet
            step = struct.unpack("<i", before[3:])[0]
            if abs(step) < 0x10000 and self.im.code_section(va + step):
                return True
        return any(before.endswith(p) for p in PADDING) or before.endswith(b"\xc3") or before[-3:-2] == b"\xc2"


def cxx_handlers(im):
    """{address: why} from every C++ FuncInfo, however its function installs it."""
    out = {}
    for lo, _, _, blob in im.sections:
        for magic in FUNCINFO_MAGIC:
            pat = struct.pack("<I", magic)
            i = blob.find(pat)
            while i >= 0:
                info = lo + i
                i = blob.find(pat, i + 1)
                states, unwind, tries, trymap = (im.u32(info + 4 * k) for k in range(1, 5))
                if None in (states, unwind, tries, trymap) or states > 5000 or tries > 500:
                    continue
                for k in range(states):
                    out[im.u32(unwind + 8 * k + 4)] = "C++ unwind handler"
                for k in range(tries):
                    count, first = im.u32(trymap + 20 * k + 12), im.u32(trymap + 20 * k + 16)
                    for c in range(count if count and count < 100 else 0):
                        out[im.u32(first + 16 * c + 12)] = "C++ catch handler"
    return {a: why for a, why in out.items() if a and im.code_section(a)}


def finally_handlers(im, cov):
    """{address: why} from __try scope tables: `push <table>` before _SEH_prolog or _except_handler3.

    Only __finally: leaving its block early calls it. The toolkit does not
    run __except blocks, so a function for one would never be called.
    """
    sites, uses = [], {}
    for v, refs in cov.held.items():
        for site, m, ops in refs:
            nxt = im.insn(site + 5) if m == "push" and v % 4 == 0 else None
            if nxt and nxt[1] in ("push", "call"):
                helper = nxt[3] if nxt[1] == "call" else (nxt[4] or (None,))[0]
                sites.append((v, helper))
                if im.u32(v) == 0xFFFFFFFF:
                    uses[helper] = uses.get(helper, 0) + 1
    out = {}
    for table, helper in sites:
        if uses.get(helper, 0) < 3 or helper is None or not im.code_section(helper):
            continue
        for k in range(64):
            outer, filt, handler = (im.u32(table + 12 * k + 4 * j) for j in range(3))
            if handler is None or not (outer == 0xFFFFFFFF or k and outer < k):
                break
            if not im.code_section(handler) or filt and not im.code_section(filt):
                break
            if not filt:
                out[handler] = "__finally handler"
    return out


def pointers(im):
    """{address in code: [where the XBE holds it]}, at every byte."""
    out = {}
    lo, hi = im.code[0][0], im.code[-1][1]
    for start, _, _, blob in im.sections:
        for phase in range(4):
            whole = (len(blob) - phase) // 4 * 4
            for n, (v,) in enumerate(struct.iter_unpack("<I", blob[phase:phase + whole])):
                if lo <= v < hi and im.code_section(v):
                    out.setdefault(v, []).append(start + phase + 4 * n)
    return out


def in_table(im, known, site, need):
    """Is the pointer at `site` one of a table's: `need` known functions beside it at one step, two different?"""
    for step in range(4, 17):
        near = [v for v in (im.u32(site + step * k) for k in (-3, -2, -1, 1, 2, 3)) if v in known]
        if len(near) >= need and len(set(near)) >= 2:
            return True
    return False


def find(im, known, not_functions, order):
    cov = Coverage(im)
    for va in order:
        cov.walk(va)
    held_in_data = pointers(im)
    cxx = cxx_handlers(im)
    known = set(known)
    clear, doubtful = {}, {}

    def not_called(va):
        """A catch block's resume point, or an __except block (`mov esp, [ebp - 0x18]`)."""
        return (im.read(va - 6, 6) == b"\xb8" + struct.pack("<I", va) + b"\xc3"
                or im.read(va, 3) == b"\x8b\x65\xe8")

    def is_data(site):
        """No instruction, switch table or text holds the dword at `site`."""
        if site in cov.owner or site + 3 in cov.owner:
            return False
        if all(0x20 <= c < 0x7F for c in im.read(site - 2, 5) or b"\0"):
            return False            # the end of a string
        i = bisect.bisect_right(tables, (site, 1 << 40)) - 1
        return not (i >= 0 and site < tables[i][1])

    while True:
        tables = sorted(cov.tables.items())
        found = {}
        for va, why in {**finally_handlers(im, cov), **cxx}.items():
            if va not in known and va not in not_functions and cov.owner.get(va, va) == va:
                found[va] = why
        doubtful = {}
        for va in set(held_in_data) | set(cov.held):
            if va in known or va in found or va in not_functions or not im.code_section(va):
                continue
            if not cov.can_start(va) or not_called(va):
                continue
            data = [s for s in held_in_data.get(va, ()) if is_data(s)]
            code = [(site, m, ops) for site, m, ops in cov.held.get(va, ())
                    if m in ("mov", "push") and ops.endswith(hex(va))]
            if not data and not code:
                continue
            if va not in cov.owner and not decodes(cov, va):
                continue
            # A number is seldom by chance the start of code nothing reaches,
            # often one of the many places after a jmp inside a function.
            reached = va in cov.owner
            table = next((s for s in data if in_table(im, known, s, 4 if reached else 2)), None)
            # The XDK's graphics code is full of commands that look like
            # addresses in .text; only a section's own code names its functions.
            own = [r for r in code if im.code_section(r[0]) == im.code_section(va)]
            # In a code section's own tables only an aligned word counts.
            named = [s for s in data if s % 4 == 0 or not im.code_section(s)]
            # `mov ebx, <a few instructions on>` keeps a label to jump back to.
            label = any(0 < va - s < 0x40 for s in [r[0] for r in code] + data)
            alone = not reached and not label and va & 0xFFFF > 0xFF
            if table is not None and va & 0xFFFF > 0xFF and im.insn(va)[1] != "ret":
                found[va] = f"in a table of functions, at 0x{table:08X}"
            elif own and im.read(va - 5, 5) == b"\xe9\0\0\0\0":
                # `jmp` to the next instruction: a last call to the function right behind.
                found[va] = f"address taken at 0x{own[0][0]:08X}, right after a tail call to it"
            elif alone and own:
                found[va] = f"address taken at 0x{own[0][0]:08X}"
            elif alone and named:
                found[va] = f"pointer at 0x{named[0]:08X}"
            elif code:
                doubtful[va] = "0x{:08X}: {} {}".format(*code[0])
            else:
                doubtful[va] = f"pointer at 0x{data[0]:08X}"
        if not any(va not in cov.arms for va in found):
            return clear, doubtful
        for va, why in sorted(found.items()):
            if va in cov.arms:
                continue            # the switch of one found just before
            clear[va] = why
            known.add(va)
            cov.walk(va)


def decodes(cov, va):
    """Does code no function reaches decode from `va` to its ends? Changes nothing."""
    trial = Coverage(cov.im)
    trial.owner = _Layer(cov.owner)
    return trial.walk(va, guess=True)


class _Layer(dict):
    """A dict over another that is never written."""

    def __init__(self, under):
        super().__init__()
        self.under = under

    def __contains__(self, k):
        return dict.__contains__(self, k) or k in self.under

    def get(self, k, default=None):
        return dict.get(self, k, self.under.get(k, default))


def add_seeds(path, finds):
    """Add {address: why} to the seed file's list, leaving its other lines as they are."""
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    json.loads(text)
    lines = [f' {{"start": "0x{va:08X}", "note": "{why} (missing_functions.py)"}}' for va, why in sorted(finds.items())]
    body = text.rstrip()
    assert body.endswith("]"), f"{path} is not a list"
    body = body[:-1].rstrip()
    text = body + ("\n" if body.endswith("[") else ",\n") + ",\n".join(lines) + "\n]\n"
    json.loads(text)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("xbe")
    ap.add_argument("analysis")
    ap.add_argument("functions", help="build/xr/disasm/functions.json")
    ap.add_argument("dispatch", help="src/recomp/gen/recomp_dispatch.c")
    ap.add_argument("--seeds", help="config/seed_functions.json")
    ap.add_argument("--write", action="store_true", help="add the clear finds to --seeds")
    ap.add_argument("--all", action="store_true", help="print the doubtful ones")
    a = ap.parse_args()
    if a.write and not a.seeds:
        ap.error("--write needs --seeds")
    not_functions = set()
    if a.seeds:
        with open(a.seeds, encoding="utf-8") as f:
            not_functions = {num(s["start"]) for s in json.load(f) if s.get("not_function")}
    with open(a.functions) as f:
        method = {num(fn["start"]): fn.get("detection_method") for fn in json.load(f)}
    with open(a.dispatch) as f:
        known = {int(va, 16) for va in DISPATCH_ROW.findall(f.read())}
    if not known:
        sys.exit(f"no functions in {a.dispatch}")
    # The surest starts first: a false one then cannot claim their bytes.
    order = sorted(known, key=lambda va: (method.get(va, WEAK_METHODS[0]) in WEAK_METHODS, va))
    clear, doubtful = find(Image(Xbe(a.xbe, a.analysis)), known, not_functions, order)

    for va, why in sorted(clear.items()):
        print(f"0x{va:08X} {why}")
    if a.all:
        for va, why in sorted(doubtful.items()):
            print(f"0x{va:08X} doubtful, {why}")
    print(f"{len(clear)} callable without a function, {len(doubtful)} doubtful")
    if a.write and clear:
        add_seeds(a.seeds, clear)
        print(f"added to {a.seeds}: regenerate")


if __name__ == "__main__":
    main()
