"""The XBE tools on a small synthetic image (no game data).

Run from the repository root: python -m unittest discover -s tests
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools')
sys.path.insert(0, TOOLS)
from xbe import Xbe, load_function_starts, num  # noqa: E402

TEXT_VA, TEXT_RAW = 0x11000, 0x1000
DATA_VA, DATA_RAW = 0x12000, 0x2000
PROLOGUE = b'\x55\x8b\xec'


def build_image():
    """An image with two sections:

    .text  0x11000 known function     0x11100 missed function (pointed to from .data)
           0x11200 known function, with a missed one at 0x11250 inside it
           0x11400 a function with a C++ EH frame; its stub, frame handler,
                   unwind action and catch handler at 0x11500..0x11800
    .data  pointers, an ASCII and a UTF-16 string, the EH tables at 0x12400
    """
    d = bytearray(0x3000)

    def put(va, data):
        raw = va - TEXT_VA + TEXT_RAW if va < DATA_VA else va - DATA_VA + DATA_RAW
        d[raw:raw + len(data)] = data

    for va in (0x11000, 0x11100, 0x11200, 0x11250):
        put(va, PROLOGUE + b'\xc3')
    put(DATA_VA + 0x000, struct.pack('<II', 0x11100, 0x11250))
    put(DATA_VA + 0x100, b'\0Hello World\0')
    put(DATA_VA + 0x200, b'\0\0' + 'Engine'.encode('utf-16-le') + b'\0\0')

    # C++ EH: push -1; push stub; mov eax, fs:[0] after the prologue.
    put(0x11400, PROLOGUE + b'\x6a\xff\x68' + struct.pack('<I', 0x11500) + bytes.fromhex('64a100000000') + b'\xc3')
    # stub: mov eax, FuncInfo; jmp frame handler (0x11600)
    put(0x11500, b'\xb8' + struct.pack('<I', 0x12400) + b'\xe9' + struct.pack('<i', 0x11600 - (0x11500 + 10)))
    # catch handler: mov eax, continuation (0x11420); ret
    put(0x11800, b'\xb8' + struct.pack('<I', 0x11420) + b'\xc3')
    # FuncInfo: magic, 1 state, unwind map, 1 try block, try map
    put(0x12400, struct.pack('<IIIII', 0x19930520, 1, 0x12420, 1, 0x12440))
    put(0x12420, struct.pack('<iI', -1, 0x11700))                   # unwind[0]
    put(0x12440, struct.pack('<iiiII', 0, 0, 1, 1, 0x12460))         # try block
    put(0x12460, struct.pack('<IIiI', 0, 0, 0, 0x11800))             # catch
    return bytes(d)


ANALYSIS = {'sections': [
    {'name': '.text', 'virtual_addr': hex(TEXT_VA), 'raw_addr': hex(TEXT_RAW), 'raw_size': '0x1000',
     'executable': True},
    {'name': '.data', 'virtual_addr': DATA_VA, 'raw_addr': DATA_RAW, 'raw_size': 0x1000,
     'executable': False},
]}
FUNCTIONS = {'functions': [
    {'start': '0x11000', 'end': '0x11004'},
    {'start': '0x11200', 'end': '0x11300'},
    {'start': '0x11400', 'end': '0x11480'},
]}


class XbeToolsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.xbe = os.path.join(cls.tmp.name, 'default.xbe')
        cls.analysis = os.path.join(cls.tmp.name, 'analysis.json')
        cls.functions = os.path.join(cls.tmp.name, 'functions.json')
        with open(cls.xbe, 'wb') as f:
            f.write(build_image())
        with open(cls.analysis, 'w') as f:
            json.dump(ANALYSIS, f)
        with open(cls.functions, 'w') as f:
            json.dump(FUNCTIONS, f)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_tool(self, name, *args):
        r = subprocess.run([sys.executable, '-I', os.path.join(TOOLS, name), *args],
                           capture_output=True, text=True, check=True)
        return r.stdout.splitlines()

    def test_section_mapping(self):
        x = Xbe(self.xbe, self.analysis)
        self.assertEqual(x.va_to_offset(0x11100), 0x1100)
        self.assertEqual(x.offset_to_va(0x2101), (0x12101, '.data'))
        self.assertEqual(x.offset_to_va(0x10), (None, None))
        self.assertEqual(x.read(0x11000, 3), PROLOGUE)
        self.assertIsNone(x.read(0x11FFE, 4))          # runs past the section
        self.assertEqual(num('0x10'), 16)

    def test_function_starts(self):
        self.assertEqual(load_function_starts(self.functions),
                         {0x11000: 0x11004, 0x11200: 0x11300, 0x11400: 0x11480})

    def test_xbefind(self):
        out = self.run_tool('xbefind.py', self.xbe, self.analysis, 'World', 'Engine')
        self.assertEqual(len(out), 2)
        self.assertIn("ascii", out[0])
        self.assertIn("str@0x00012101 .data", out[0])
        self.assertIn("'Hello World'", out[0])
        self.assertIn("utf-16-le", out[1])
        self.assertIn("str@0x00012202", out[1])
        self.assertIn("'Engine'", out[1])

    def test_xbewstr(self):
        self.assertEqual(self.run_tool('xbewstr.py', self.xbe, self.analysis, '12202'),
                         ["0x00012202 'Engine'"])
        self.assertEqual(self.run_tool('xbewstr.py', self.xbe, self.analysis, '-a', '12101'),
                         ["0x00012101 'Hello World'"])

    def test_missed_prologues(self):
        out = self.run_tool('missed_prologues.py', self.xbe, self.analysis, self.functions)
        self.assertEqual(out, ['0x00011100 .text', '0x00011250 .text inside sub_00011200'])

    def test_cxx_eh(self):
        out = self.run_tool('cxx_eh.py', self.xbe, self.analysis, self.functions)
        text = '\n'.join(out)
        self.assertEqual(out[0], '1 C++ EH functions')
        self.assertIn('.text sub_00011400  stub 00011500 -> FuncInfo 00012400  states=1 tries=1', text)
        self.assertIn('unwind[0] -> -1  action 00011700  NOT A FUNCTION', text)
        self.assertIn('handler 00011800  NOT A FUNCTION conts 00011420', text)
        self.assertEqual(out[-2], 'frame handlers: 00011600')
        self.assertEqual(out[-1], 'need seeds: 00011700 00011800')

    def test_cxx_eh_without_functions(self):
        out = self.run_tool('cxx_eh.py', self.xbe, self.analysis)
        self.assertEqual(out[-1], 'need seeds: none')


if __name__ == '__main__':
    unittest.main()
