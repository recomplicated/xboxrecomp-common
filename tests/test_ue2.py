"""The Unreal Engine 2 tools on a small synthetic package (no game data).

Run from the repository root: python -m unittest discover -s tests
"""
import contextlib
import io
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

UE2 = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools', 'ue2')
sys.path.insert(0, UE2)
from frscan import enc, script_packages  # noqa: E402
from udis import Disassembler  # noqa: E402
from upk import PACKAGE_TAG, Pkg, ci  # noqa: E402

NAMES = ['Core', 'Package', 'Class', 'Function', 'MyActor', 'Tick']


def compact(v):
    """Compact index with its sign bit (frscan.enc writes magnitudes only)."""
    b = bytearray(enc(v))
    if v < 0:
        b[0] |= 0x80
    return bytes(b)


def build_package(at=0):
    """A package at offset `at`: a class MyActor with a function Tick.

    Imports: -1 Core (a Package), -2 Core.Function (a Class).
    Exports:  1 MyActor (a class), 2 MyActor.Tick (a Core.Function).
    """
    c = compact

    def i32(v):
        return struct.pack('<i', v)

    def u32(v):
        return struct.pack('<I', v)

    names = b''.join(c(len(n) + 1) + n.encode('latin1') + b'\0' + u32(0) for n in NAMES)
    imports = (c(0) + c(NAMES.index('Package')) + i32(0) + c(NAMES.index('Core'))
               + c(0) + c(NAMES.index('Class')) + i32(-1) + c(NAMES.index('Function')))
    exports = (c(0) + c(0) + i32(0) + c(NAMES.index('MyActor')) + u32(0) + c(0)
               + c(-2) + c(0) + i32(1) + c(NAMES.index('Tick')) + u32(0) + c(0))
    header_size = 4 + struct.calcsize('<HHIIIIIII')
    header = struct.pack('<I', PACKAGE_TAG) + struct.pack(
        '<HHIIIIIII', 100, 0, 0, len(NAMES), header_size, 2, 0, 2, 0)
    return b'\xAA' * at + header + names + imports + exports


class CompactIndexTest(unittest.TestCase):
    def test_round_trip(self):
        for v in (0, 1, 5, 63, 64, 1000, 8191, 100000, -7, -64, -100000):
            b = compact(v)
            self.assertEqual(ci(b, 0), (v, len(b)), v)


class PackageTest(unittest.TestCase):
    def test_tables(self):
        k = Pkg(build_package(), 0)
        self.assertEqual(k.names, NAMES)
        self.assertEqual(k.obj(-1), 'Core')
        self.assertEqual(k.obj(-2), 'Core.Function')
        self.assertEqual(k.obj(1), 'MyActor')
        self.assertEqual(k.obj(2), 'MyActor.Tick')
        self.assertEqual(k.obj(0), 'None')
        self.assertEqual(k.obj(k.exps[1]['cls']), 'Core.Function')

    def test_script_packages_found_by_tag(self):
        data = build_package(at=37)
        found = script_packages(data, {})
        self.assertEqual([(off, label) for off, label, _ in found], [(37, 'pkg@37')])
        found = script_packages(data, {37: 'Engine'})
        self.assertEqual(found[0][1], 'Engine')


class DisassemblerTest(unittest.TestCase):
    def test_statements(self):
        k = Pkg(build_package(), 0)
        code = bytes([
            0x1B, NAMES.index('Tick'), 0x16,     # Tick()
            0x04, 0x27,                          # return true
            0x06, 0x10, 0x00,                    # goto 16
            0x1D, 0x07, 0x00, 0x00, 0x00,        # 7
            0x08,                                # unknown
        ])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            Disassembler(k, code, 0).run(len(code))
        self.assertEqual(out.getvalue().splitlines(), [
            '   0: Tick()',
            '   3: return true',
            '   5: goto 16',
            '   8: 7',
            '!! unknown token 08 at 13 08',
        ])


class UnlinTest(unittest.TestCase):
    def test_chunks(self):
        parts = [b'first chunk ' * 50, b'second' * 10]
        lin = b''.join(struct.pack('<II', len(p), len(z)) + z
                       for p, z in ((p, zlib.compress(p)) for p in parts))
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = os.path.join(tmp, 'a.lin'), os.path.join(tmp, 'a.bin')
            with open(src, 'wb') as f:
                f.write(lin)
            subprocess.run([sys.executable, '-I', os.path.join(UE2, 'unlin.py'), src, dst],
                           capture_output=True, check=True)
            with open(dst, 'rb') as f:
                self.assertEqual(f.read(), b''.join(parts))


if __name__ == '__main__':
    unittest.main()
