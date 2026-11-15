"""Disassemble UnrealScript bytecode as serialized in a decompressed linker file.

usage: udis.py <common.bin> <package offset> <code offset> <size> [<code.bin>]

Object and name references resolve against the package whose tag is at <package offset> in
<common.bin>; the bytecode is read from <code.bin> (a decompressed level) when given, else from
<common.bin>. frscan.py's output has the offsets (pkgoff, h, hit).

Linker files repeat some tokens (0f 0f, 19 19, 93 93): a token followed by itself is read once.
That rule holds for most code; a few operator chains still decode wrongly. Decoding stops at the
first token it does not know, printing the bytes from there.
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # works under python -I too
from upk import Pkg, ci

CAST = {
    0x3A: 'byte->int', 0x3B: 'byte->bool', 0x3C: 'byte->float', 0x3D: 'int->byte',
    0x3E: 'int->bool', 0x3F: 'int->float', 0x40: 'bool->byte', 0x41: 'bool->int',
    0x42: 'bool->float', 0x43: 'float->byte', 0x44: 'float->int', 0x45: 'float->bool',
    0x46: 'obj->bool', 0x47: 'name->bool', 0x48: 'str->byte', 0x49: 'str->int',
    0x4A: 'str->bool', 0x4B: 'str->float', 0x52: 'byte->str', 0x53: 'int->str',
    0x54: 'bool->str', 0x55: 'float->str',
}
END_OF_ARGS = 0x16

# Tokens whose whole meaning is a fixed string.
CONSTANTS = {0x0B: 'nothing', 0x16: ')', 0x17: 'self', 0x25: '0', 0x26: '1', 0x27: 'true',
             0x28: 'false', 0x2A: 'None', 0x53: 'END'}


class Disassembler:
    def __init__(self, pkg, code, start, skip_doubled=True):
        self.k = pkg
        self.d = code
        self.start = start
        self.o = start
        self.skip_doubled = skip_doubled

    # Operands
    def u8(self):
        v = self.d[self.o]
        self.o += 1
        return v

    def unpack(self, fmt, size):
        v = struct.unpack_from(fmt, self.d, self.o)[0]
        self.o += size
        return v

    def u16(self):
        return self.unpack('<H', 2)

    def i32(self):
        return self.unpack('<i', 4)

    def f32(self):
        return self.unpack('<f', 4)

    def index(self):
        v, self.o = ci(self.d, self.o)
        return v

    def obj(self):
        """An object reference, as its last name component."""
        return self.k.obj(self.index()).split('.')[-1]

    def name(self):
        return self.k.names[self.index()]

    def args(self):
        out = []
        while self.d[self.o] != END_OF_ARGS:
            out.append(self.expr())
        self.o += 1
        return out

    def call(self, name):
        return f'{name}({", ".join(self.args())})'

    def expr(self):
        """One expression or statement, as text."""
        t = self.u8()
        if self.skip_doubled and self.o < len(self.d) and self.d[self.o] == t:
            self.o += 1
        if t in CONSTANTS:
            return CONSTANTS[t]
        if t == 0x00:
            return 'L:' + self.obj()
        if t == 0x01:
            return self.obj()
        if t == 0x02:
            return 'default.' + self.obj()
        if t == 0x04:
            return 'return ' + self.expr()
        if t == 0x05:
            self.u8()
            return f'switch({self.expr()})'
        if t == 0x06:
            return f'goto {self.u16()}'
        if t == 0x07:
            target = self.u16()
            return f'if !({self.expr()}) goto {target}'
        if t == 0x0A:
            nxt = self.u16()
            return 'default:' if nxt == 0xFFFF else f'case {self.expr()}: (next {nxt})'
        if t in (0x0F, 0x14):
            lhs = self.expr()
            return f'{lhs} = {self.expr()}'
        if t in (0x10, 0x1A):
            arr = self.expr()
            return f'{arr}[{self.expr()}]'
        if t == 0x18:
            self.u16()
            return self.expr()
        if t in (0x12, 0x19):
            ctx = self.expr()
            self.u16()
            self.u8()
            return f'{ctx}.{self.expr()}'
        if t == 0x1B:
            return self.call(self.name())
        if t == 0x1C:
            return self.call(self.obj())
        if t == 0x1D:
            return str(self.i32())
        if t == 0x1E:
            return repr(self.f32())
        if t == 0x1F:
            end = self.d.index(b'\0', self.o)
            s = self.d[self.o:end]
            self.o = end + 1
            return repr(s.decode('latin1'))
        if t == 0x20:
            return 'obj:' + self.obj()
        if t == 0x21:
            return 'name:' + self.name()
        if t == 0x22:
            return f'rot({self.i32()},{self.i32()},{self.i32()})'
        if t == 0x23:
            return f'vect({self.f32()},{self.f32()},{self.f32()})'
        if t in (0x24, 0x2C):
            return str(self.u8())
        if t == 0x2D:
            return self.expr()
        if t == 0x2E:
            cls = self.obj()
            return f'{cls}({self.expr()})'
        if t == 0x36:
            member = self.obj()
            return f'{self.expr()}.{member}'
        if t == 0x37:
            return f'arr37({", ".join(self.args())})'
        if t == 0x38:
            return 'global.' + self.call(self.name())
        if t == 0x39:
            c = self.u8()
            return f'{CAST.get(c, hex(c))}({self.expr()})'
        if 0x60 <= t <= 0x6F:
            return self.call(f'native{((t & 0xF) << 8) | self.u8()}')
        if t >= 0x70:
            return self.call(f'native{t}')
        raise ValueError(f'unknown token {t:02X} at {self.o - 1 - self.start}')

    def run(self, size):
        while self.o < self.start + size:
            at = self.o - self.start
            try:
                print(f'{at:4d}: {self.expr()}')
            except Exception as ex:   # stop at anything undecodable, showing where
                print('!!', ex, self.d[self.o - 1:self.o + 16].hex(' '))
                break


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('common', help='decompressed common.lin')
    ap.add_argument('package', type=lambda v: int(v, 0), help='offset of the package tag')
    ap.add_argument('start', type=lambda v: int(v, 0), help='offset of the bytecode')
    ap.add_argument('size', type=lambda v: int(v, 0))
    ap.add_argument('code', nargs='?', help='decompressed level holding the bytecode')
    a = ap.parse_args()
    with open(a.common, 'rb') as f:
        pkg = Pkg(f.read(), a.package)
    code = pkg.d
    if a.code:
        with open(a.code, 'rb') as f:
            code = f.read()
    Disassembler(pkg, code, a.start).run(a.size)


if __name__ == '__main__':
    main()
