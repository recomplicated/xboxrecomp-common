"""tools/mods.py: a game's config/mods.ini read and written as C.

Run from the repository root: python -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools')
sys.path.insert(0, TOOLS)
import mods  # noqa: E402

GOOD = r"""
; a comment
[no_checks]
name   = No traffic checking in races
text   = Hitting traffic from behind wrecks you.
credit = Idea: someone's PS2 patch
kind   = code
value  = scale float 1 3 0.5 10 | Distance | Times the game's. From the next race.
value  = count int 2 4 0 8 | Count | How many.

[cheap]
name   = Cheaper checks
text   = Two "values" changed: 100\% sure.
credit = Found again on the Xbox
kind   = data
patch  = D:\Data\My Files\x.bin 0x20FC 00009642 00C05A45
patch  = d:\data\y.bin 16 AB CD
saves  = yes
default = on
"""


class Parse(unittest.TestCase):
    def test_good(self):
        got = mods.parse(GOOD)
        self.assertEqual([m['id'] for m in got], ['no_checks', 'cheap'])
        self.assertEqual(got[0]['kind'], 'code')
        self.assertFalse(got[0]['saves'])
        self.assertFalse(got[0]['default'])
        self.assertTrue(got[1]['default'])
        self.assertEqual(got[0]['patches'], [])
        self.assertTrue(got[1]['saves'])
        first, second = got[1]['patches']
        self.assertEqual(first['file'], r'D:\Data\My Files\x.bin')     # spaces in the path
        self.assertEqual(first['offset'], 0x20FC)
        self.assertEqual(first['original'], bytes.fromhex('00009642'))
        self.assertEqual(first['new'], bytes.fromhex('00C05A45'))
        self.assertEqual(second['offset'], 16)
        self.assertEqual(second['original'], b'\xAB')
        scale, count = got[0]['values']
        self.assertEqual(scale, {'name': 'scale', 'whole': False, 'game': 1.0, 'mod': 3.0,
                                 'lowest': 0.5, 'highest': 10.0, 'label': 'Distance',
                                 'help': "Times the game's. From the next race."})
        self.assertTrue(count['whole'])
        self.assertEqual(got[1]['values'], [])

    def test_empty(self):
        self.assertEqual(mods.parse(''), [])
        self.assertEqual(mods.parse('; nothing\n\n'), [])

    def refused(self, text, words):
        with self.assertRaises(mods.ModsError) as e:
            mods.parse(text)
        self.assertIn(words, str(e.exception))

    def test_refused(self):
        self.refused('name = x\n', 'before the first [id]')
        self.refused('[a b]\n', 'letters, digits and _')
        self.refused('[a]\nname=N\ntext=T\ncredit=C\nkind=code\n[A]\n', 'twice')
        self.refused('[a]\nname=N\nname=M\n', 'name twice')
        self.refused('[a]\ncolour = red\n', 'expected one of')
        self.refused('[a]\nname=N\ntext=T\nkind=code\n', 'no credit')
        self.refused('[a]\nname=N\ntext=T\ncredit=C\nkind=other\n', 'code or data')
        self.refused('[a]\nname=N\ntext=T\ncredit=C\nkind=data\n', 'needs a patch')
        self.refused('[a]\nname=N\ntext=T\ncredit=C\nkind=code\npatch=D:\\x 0 00 01\n',
                     'no patch lines')
        self.refused('[a]\nname=N\ntext=T\ncredit=C\nkind=code\nsaves=maybe\n', 'yes or no')
        self.refused('[a]\nname=N\ttab\n', 'no tabs')
        self.refused('[a]\nname=N\ntext=T\ncredit=C\nkind=code\ndefault=yes\n', 'on or off')

    def test_patch_refused(self):
        def bad(patch, words):
            self.refused('[a]\nname=N\ntext=T\ncredit=C\nkind=data\npatch=' + patch + '\n', words)
        bad(r'Z:\cache.bin 0 00 01', 'file of the disc')
        bad(r'D:\x.bin 0 00', '<disc path> <offset>')
        bad(r'D:\x.bin zero 00 01', 'not a number')
        bad(r'D:\x.bin 0 0 01', 'pairs of hex digits')
        bad(r'D:\x.bin 0 0001 01', 'differ in length')
        bad(r'D:\x.bin 0 ' + '00' * 4097 + ' ' + '01' * 4097, 'more than 4096')

    def test_value_refused(self):
        def bad(value, words, kind='code'):
            self.refused('[a]\nname=N\ntext=T\ncredit=C\nkind=' + kind + '\nvalue=' + value
                         + '\n', words)
        bad('x float 1 3 1 10 Distance', '| <label> | <help>')
        bad('x float 1 3 1 | L | H', '| <label> | <help>')
        bad('x-y float 1 3 1 10 | L | H', "value's name")
        bad('x double 1 3 1 10 | L | H', 'int or float')
        bad('x int 1 2.5 1 10 | L | H', 'is not an int')
        bad('x float 1 nan 1 10 | L | H', 'not a number')
        bad('x float 1 3 10 1 | L | H', 'lowest is above highest')
        bad('x float 1 30 1 10 | L | H', 'mod value is outside')
        bad('x float 0 3 1 10 | L | H', 'game value is outside')
        bad('x float 1 3 1 10 | L |', 'a label and a help')
        bad('x float 1 3 1 10 | L | H', 'only a code mod', kind='data\npatch=D:\\x 0 00 01')
        self.refused('[a]\nname=N\ntext=T\ncredit=C\nkind=code\nvalue=x int 1 1 1 1 | L | H\n'
                     'value=X int 1 1 1 1 | L | H\n', 'value X twice')
        self.refused('[a]\nname=N\ntext=T\ncredit=C\nkind=code\n'
                     + ''.join(f'value=v{i} int 1 1 1 1 | L | H\n' for i in range(17)),
                     'more than 16')


class Write(unittest.TestCase):
    def test_c(self):
        code = mods.to_c(mods.parse(GOOD))
        self.assertIn('const int xr_mod_count = 2;', code)
        self.assertIn('"Two \\"values\\" changed: 100\\\\% sure."', code)
        self.assertIn('"D:\\\\Data\\\\My Files\\\\x.bin", 0x20FCull, 4, m1p0o, m1p0n', code)
        self.assertIn('{ 0x00, 0x00, 0x96, 0x42 }', code)
        self.assertIn('"Idea: someone\'s PS2 patch", 1, 0, 0, 0, 0, m0v, 2 }', code)
        self.assertIn('"Found again on the Xbox", 0, 1, 1, m1p, 2, 0, 0 }', code)
        self.assertIn('{ "scale", "Distance", "Times the game\'s. From the next race.", 0, '
                      '1.0, 3.0, 0.5, 10.0 }', code)
        self.assertIn('{ "count", "Count", "How many.", 1, 2.0, 4.0, 0.0, 8.0 }', code)

    def test_no_mods(self):
        code = mods.to_c([])
        self.assertIn('const XrMod xr_mod_table[1] = { { 0 } };', code)
        self.assertIn('const int xr_mod_count = 0;', code)

    def test_utf8(self):
        code = mods.to_c(mods.parse('[m]\nname = Café\ntext = T\ncredit = C\nkind = code\n'))
        self.assertIn('"Caf\\303\\251"', code)

    def test_main(self):
        with tempfile.TemporaryDirectory() as d:
            ini, out = os.path.join(d, 'mods.ini'), os.path.join(d, 'out.c')
            self.assertEqual(mods.main(['mods.py', ini, out]), 0)          # no file: no mods
            with open(out) as f:
                self.assertIn('xr_mod_count = 0', f.read())
            with open(ini, 'w', encoding='utf-8') as f:
                f.write(GOOD)
            self.assertEqual(mods.main(['mods.py', ini, out]), 0)
            stamp = os.path.getmtime(out)
            os.utime(out, (stamp - 100, stamp - 100))
            self.assertEqual(mods.main(['mods.py', ini, out]), 0)          # unchanged: not rewritten
            self.assertEqual(os.path.getmtime(out), stamp - 100)
            with open(ini, 'a', encoding='utf-8') as f:
                f.write('[broken\n')
            self.assertEqual(mods.main(['mods.py', ini, out]), 1)
            with open(out, 'rb') as f:
                self.assertNotIn(b'\r', f.read())


if __name__ == '__main__':
    unittest.main()
