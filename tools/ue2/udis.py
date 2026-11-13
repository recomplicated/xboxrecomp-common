"""Disassemble UnrealScript bytecode as serialized in a decompressed linker file.

usage: udis.py <common.bin> <package offset> <code offset> <size> [<code.bin>]

Object and name references resolve against the package whose tag is at <package offset> in
<common.bin>; the bytecode is read from <code.bin> (a decompressed level) when given, else from
<common.bin>. frscan.py's output has the offsets (pkgoff, h, hit).
Linker files repeat some tokens (0f 0f, 19 19, 93 93): a token followed by itself is read once.
That rule holds for most code; a few operator chains still decode wrongly.
"""

import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # works under python -I too
from upk import Pkg, ci

if len(sys.argv) not in (5, 6):
    sys.exit(__doc__)
with open(sys.argv[1], 'rb') as f:
    k = Pkg(f.read(), int(sys.argv[2], 0))
if len(sys.argv) > 5:
    with open(sys.argv[5], 'rb') as f:
        d = f.read()
else:
    d = k.d
start = int(sys.argv[3], 0)
size = int(sys.argv[4], 0)
CAST = {
    0x3A: 'byte->int',
    0x3B: 'byte->bool',
    0x3C: 'byte->float',
    0x3D: 'int->byte',
    0x3E: 'int->bool',
    0x3F: 'int->float',
    0x40: 'bool->byte',
    0x41: 'bool->int',
    0x42: 'bool->float',
    0x43: 'float->byte',
    0x44: 'float->int',
    0x45: 'float->bool',
    0x46: 'obj->bool',
    0x47: 'name->bool',
    0x48: 'str->byte',
    0x49: 'str->int',
    0x4A: 'str->bool',
    0x4B: 'str->float',
    0x52: 'byte->str',
    0x53: 'int->str',
    0x54: 'bool->str',
    0x55: 'float->str',
}


class R:
    def __init__(s, o):
        s.o = o

    def u8(s):
        v = d[s.o]
        s.o += 1
        return v

    def u16(s):
        v = struct.unpack_from('<H', d, s.o)[0]
        s.o += 2
        return v

    def i32(s):
        v = struct.unpack_from('<i', d, s.o)[0]
        s.o += 4
        return v

    def f32(s):
        v = struct.unpack_from('<f', d, s.o)[0]
        s.o += 4
        return v

    def ci(s):
        v, s.o = ci(d, s.o)
        return v

    def obj(s):
        return k.obj(s.ci()).split('.')[-1]

    def name(s):
        return k.names[s.ci()]


def args(r):
    a = []
    while d[r.o] != 0x16:
        a.append(expr(r))
    r.o += 1
    return a


def expr(r):
    t = r.u8()
    if DUP and r.o < len(d) and d[r.o] == t:
        r.o += 1
    if t == 0x00:
        return 'L:' + r.obj()
    if t == 0x01:
        return r.obj()
    if t == 0x02:
        return 'default.' + r.obj()
    if t == 0x53:
        return 'END'
    if t == 0x04:
        return 'return ' + expr(r)
    if t == 0x06:
        return f'goto {r.u16()}'
    if t == 0x07:
        o = r.u16()
        return f'if !({expr(r)}) goto {o}'
    if t == 0x0A:
        o = r.u16()
        return 'default:' if o == 0xFFFF else f'case {expr(r)}: (next {o})'
    if t == 0x05:
        r.u8()
        return f'switch({expr(r)})'
    if t == 0x0B:
        return 'nothing'
    if t == 0x0F:
        a = expr(r)
        return f'{a} = {expr(r)}'
    if t == 0x14:
        a = expr(r)
        return f'{a} = {expr(r)}'
    if t == 0x16:
        return ')'
    if t == 0x17:
        return 'self'
    if t == 0x18:
        r.u16()
        return expr(r)
    if t in (0x19, 0x12):
        a = expr(r)
        r.u16()
        r.u8()
        return f'{a}.{expr(r)}'
    if t == 0x1A:
        a = expr(r)
        return f'{a}[{expr(r)}]'
    if t == 0x10:
        a = expr(r)
        return f'{a}[{expr(r)}]'
    if t == 0x1B:
        n = r.name()
        return f'{n}({", ".join(args(r))})'
    if t == 0x1C:
        n = r.obj()
        return f'{n}({", ".join(args(r))})'
    if t == 0x1D:
        return str(r.i32())
    if t == 0x1E:
        return repr(r.f32())
    if t == 0x1F:
        e = d.index(b'\0', r.o)
        v = d[r.o : e]
        r.o = e + 1
        return repr(v.decode('latin1'))
    if t == 0x20:
        return 'obj:' + r.obj()
    if t == 0x21:
        return 'name:' + r.name()
    if t == 0x22:
        return f'rot({r.i32()},{r.i32()},{r.i32()})'
    if t == 0x23:
        return f'vect({r.f32()},{r.f32()},{r.f32()})'
    if t == 0x24:
        return str(r.u8())
    if t == 0x25:
        return '0'
    if t == 0x26:
        return '1'
    if t == 0x27:
        return 'true'
    if t == 0x28:
        return 'false'
    if t == 0x2A:
        return 'None'
    if t == 0x2C:
        return str(r.u8())
    if t == 0x2D:
        return expr(r)
    if t == 0x2E:
        c = r.obj()
        return f'{c}({expr(r)})'
    if t == 0x36:
        m = r.obj()
        return f'{expr(r)}.{m}'
    if t == 0x37:
        return f'arr37({", ".join(args(r))})'
    if t == 0x39:
        c = r.u8()
        return f'{CAST.get(c,hex(c))}({expr(r)})'
    if t == 0x38:
        n = r.name()
        return f'global.{n}({", ".join(args(r))})'
    if 0x60 <= t <= 0x6F:
        n = ((t & 0xF) << 8) | r.u8()
        return f'native{n}({", ".join(args(r))})'
    if t >= 0x70:
        return f'native{t}({", ".join(args(r))})'
    raise Exception(f'unknown token {t:02X} at {r.o-1-start}')


DUP = 1
r = R(start)
while r.o < start + size:
    at = r.o - start
    try:
        print(f'{at:4d}: {expr(r)}')
    except Exception as ex:
        print('!!', ex, d[r.o - 1 : r.o + 16].hex(' '))
        break
