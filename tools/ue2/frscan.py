"""Find UnrealScript statements that step an instance variable by a constant: frame-rate suspects.

usage: frscan.py <common.bin> <level.bin> [<level.bin>...] [-o frscan.json] [--name OFFSET=NAME]

A console title locked to 30 fps can move a value by a fixed step every frame; at 60 fps it moves
twice as fast. This lists every statement of the form `x += c`, `x -= c`, `x *= c`, `x = x + c`,
`x++` ... on an instance variable, in every level's script code.

<common.bin>  a decompressed common.lin (unlin.py): its script packages (those that define
              functions) are found by the package tag and labelled by offset, or by --name.
<level.bin>   decompressed level .lin files, where the script bytecode sits.

Output (JSON, one entry per package, function, variable and operation): the number of level files
it appears in, whether the function reads a DeltaTime parameter near it, nearby variables, and
the offsets udis.py needs (pkgoff, h = function header, hit = statement). A hit is a suspect
only: read its bytecode. Code gated on time, or a variable nothing reads, is fine.
Everything decompressed is game data: keep the inputs and the output out of every repository.
"""
import argparse
import json
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # works under python -I too
from upk import PACKAGE_TAG, Pkg, ci

# Assignment operators with a constant right-hand side, by native token.
OPS = {0xDF: '+=v', 0xE0: '-=v', 0xA1: '+=', 0xA2: '-=', 0x87: '+=', 0x88: '-=', 0xB8: '+=',
       0xB9: '-=', 0xB6: '*=', 0xB7: '/=', 0x9F: '*=', 0xA0: '/='}
INC = {0xA3: '++x', 0xA4: '--x', 0xA5: 'x++', 0xA6: 'x--', 0x89: '++x', 0x8A: '--x',
       0x8B: 'x++', 0x8C: 'x--'}
# Binary operators for `x = x <op> c` (token 0x0F is the assignment).
BIN = {0x92: '+', 0x93: '-', 0xAE: '+', 0xAF: '-', 0x90: '*', 0xAB: '*', 0xAC: '/', 0x91: '/'}
STATEMENT = re.compile(rb'[\xA1\xA2\x87\x88\xB8\xB9\xB6\xB7\x9F\xA0\xA3\xA4\xA5\xA6\x89\x8A\x8B\x8C\x0F]')
PROPS = ('Core.IntProperty', 'Core.FloatProperty', 'Core.ByteProperty', 'Core.StructProperty')
END_OF_ARGS = 0x16
HEADER_SEARCH = 12000   # bytes back from a hit to look for its function's header
DELTA_SEARCH = 400      # bytes past a hit in which a DeltaTime read counts


def script_packages(common, names):
    """[(offset, label, Pkg)] for every package in common that defines functions, in file order."""
    tag = struct.pack('<I', PACKAGE_TAG)
    out = []
    p = common.find(tag)
    while p != -1:
        try:
            k = Pkg(common, p)
        except (IndexError, struct.error, UnicodeDecodeError):
            k = None
        if k and any(k.obj(e['cls']) in ('Core.Function', 'Core.State') for e in k.exps):
            out.append((p, names.get(p, f'pkg@{p}'), k))
        p = common.find(tag, p + 1)
    return out


def const(d, o):
    """A constant expression at o: (value, end) or (None, o)."""
    t = d[o]
    o += 1
    if o < len(d) and d[o] == t:
        o += 1
    if t in (0x2C, 0x24):
        return d[o], o + 1
    if t == 0x1D:
        return struct.unpack_from('<i', d, o)[0], o + 4
    if t == 0x1E:
        return round(struct.unpack_from('<f', d, o)[0], 4), o + 4
    if t == 0x26:
        return 1, o
    if t == 0x25:
        return 0, o
    return None, o


def var(d, o, k):
    """An instance variable (or a struct member of one) at o: ((Class.Var, type), end) or (None, o)."""
    if d[o] == 0x36:                       # struct member: 36 <member> <struct variable>
        m, o1 = ci(d, o + 1)
        if 0 < m <= len(k.exps) and o1 < len(d) and d[o1] == 0x01:
            r, o2 = var(d, o1, k)
            if r:
                return (r[0] + '.' + k.obj(m).split('.')[-1], r[1]), o2
        return None, o
    if d[o] != 0x01:                       # 01 <instance variable>
        return None, o
    v, o2 = ci(d, o + 1)
    if v <= 0 or v > len(k.exps):
        return None, o
    e = k.exps[v - 1]
    if k.obj(e['cls']) not in PROPS:
        return None, o
    n = k.obj(v)
    if n.count('.') != 1:
        return None, o
    return (n, k.obj(e['cls']).split('.')[1][:-8]), o2


def header(d, h, k, fn, cls):
    """The function whose serialized header starts at h (name, line, text pos, script size), or None."""
    for length in (1, 2):
        b = d[h:h + length]
        if not b:
            continue
        if length == 1 and b[0] & 0x40:
            continue
        if length == 2 and not (b[0] & 0x40) or (length == 2 and b[1] & 0x80):
            continue
        n, o = ci(d, h)
        if n <= 0 or n >= len(k.names):
            continue
        nm = k.names[n]
        if nm not in fn or o + 12 > len(d):
            continue
        line, tp, ss = struct.unpack_from('<iii', d, o)
        if 0 < line < 20000 and 0 <= tp < 400000 and 0 < ss < 30000:
            owners = fn[nm]
            pref = [f for f in owners if f.startswith(cls + '.')]
            return (pref or owners)[0], ss
    return None


def enc(v):
    """Compact-index encoding of v."""
    out = bytearray()
    a = abs(v)
    b = a & 0x3f
    a >>= 6
    if a:
        b |= 0x40
    out.append(b)
    while a:
        b = a & 0x7f
        a >>= 7
        if a:
            b |= 0x80
        out.append(b)
    return bytes(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('common', help='decompressed common.lin')
    ap.add_argument('levels', nargs='+', help='decompressed level .lin files')
    ap.add_argument('-o', '--out', default='frscan.json')
    ap.add_argument('--name', action='append', default=[], metavar='OFFSET=NAME',
                    help='label the package at OFFSET in common.bin')
    a = ap.parse_args()
    names = {int(off, 0): name for off, name in (s.split('=', 1) for s in a.name)}
    with open(a.common, 'rb') as f:
        pkgs = script_packages(f.read(), names)

    # Per package: function and state names -> their full paths.
    info = []
    for off, label, k in pkgs:
        fn = {}
        for i, e in enumerate(k.exps):
            if k.obj(e['cls']) in ('Core.Function', 'Core.State'):
                fn.setdefault(e['name'], []).append(k.obj(i + 1))
        info.append((off, label, k, fn))

    # Class -> superclass, to tell a class's own functions from unrelated ones.
    sup = {}
    for _, _, k, _ in info:
        for i, e in enumerate(k.exps):
            if e['cls'] == 0 and e['sup']:
                sup[k.obj(i + 1)] = k.obj(e['sup']).split('.')[-1]

    def related(fc, vc):
        seen = 0
        while fc and seen < 40:
            if fc == vc:
                return True
            fc = sup.get(fc)
            seen += 1
        return False

    res = {}
    ctx_of = {}
    for path in sorted(a.levels):
        with open(path, 'rb') as f:
            d = f.read()
        for m in STATEMENT.finditer(d):
            o = m.start()
            t = d[o]
            o += 1
            if o < len(d) and d[o] == t:
                o += 1
            for off, label, k, fn in info:
                v, o2 = var(d, o, k)
                if not v:
                    continue
                if t in OPS:
                    c, o3 = const(d, o2)
                    if c is None or o3 >= len(d) or d[o3] != END_OF_ARGS:
                        continue
                    kind = f'{OPS[t]} {c}'
                elif t in INC:
                    if d[o2] != END_OF_ARGS and not (d[o2] == d[o2 - 1]):
                        continue
                    kind = INC[t]
                elif t == 0x0F:
                    b = d[o2]
                    o3 = o2 + 1
                    if b not in BIN:
                        continue
                    if d[o3] == b:
                        o3 += 1
                    v2, o4 = var(d, o3, k)
                    if not v2 or v2[0] != v[0]:
                        continue
                    c, o5 = const(d, o4)
                    if c is None or o5 >= len(d) or d[o5] != END_OF_ARGS:
                        continue
                    kind = f'= self {BIN[b]} {c}'
                else:
                    continue
                cls = v[0].split('.')[0]
                func = None
                for h in range(m.start() - 1, max(0, m.start() - HEADER_SEARCH), -1):
                    r = header(d, h, k, fn, cls)
                    if r:
                        func = r[0]
                        hpos = h
                        break
                if not func or not related(func.split('.')[0], cls):
                    continue
                key = (label, func, v[0], kind)
                if key not in res:
                    # Does the function read its DeltaTime parameter between its header and just past the hit?
                    dts = [i + 1 for i, e in enumerate(k.exps) if k.obj(i + 1) == func + '.DeltaTime']
                    uses = None
                    if dts:
                        uses = d.find(bytes([0x00]) + enc(dts[0]), hpos, m.start() + DELTA_SEARCH) >= 0
                    near = []
                    q = max(hpos, m.start() - 60)
                    while q < m.start() + 60:
                        if d[q] in (0, 1):
                            vv, q2 = ci(d, q + 1)
                            if 0 < vv <= len(k.exps) and k.obj(k.exps[vv - 1]['cls']).endswith('Property'):
                                near.append(('L:' if d[q] == 0 else '') + k.obj(vv).split('.')[-1])
                                q = q2
                                continue
                        q += 1
                    ctx_of[key] = (uses, near, os.path.basename(path), hpos, m.start(), off)
                res.setdefault(key, set()).add(os.path.basename(path))
                break

    out = []
    for key, files in res.items():
        uses, near, file, hpos, hit, off = ctx_of[key]
        out.append({'pkg': key[0], 'func': key[1], 'var': key[2], 'op': key[3], 'files': len(files),
                    'dt': uses, 'ctx': near, 'file': file, 'h': hpos, 'hit': hit, 'pkgoff': off})
    with open(a.out, 'w') as f:
        json.dump(out, f, indent=0)
    print(f'{len(out)} suspects -> {a.out}')


if __name__ == '__main__':
    main()
