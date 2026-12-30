"""missing_functions.py on small synthetic images (no game data).

Run from the repository root: python -m unittest discover -s tests
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools', 'missing_functions.py')
TEXT, DATA, SIZE = 0x11000, 0x13000, 0x2000
HIGH = 0x616000                            # code whose addresses read as text
BODY = b'\x33\xc0\xc3'                     # xor eax, eax; ret


def u32(*values):
    return struct.pack(f'<{len(values)}I', *values)


class MissingFunctionsTest(unittest.TestCase):
    def check(self, code, data, known, *args, seeds=()):
        """{address: line} of the finds for {va: bytes} and the known starts."""
        image = bytearray(b'\xcc' * SIZE + b'\0' * SIZE + b'\xcc' * SIZE)
        for va, blob in {**code, **data}.items():
            raw = va - HIGH + 2 * SIZE if va >= HIGH else va - TEXT
            image[raw:raw + len(blob)] = blob
        with tempfile.TemporaryDirectory() as d:
            path = {n: os.path.join(d, n) for n in ('xbe', 'analysis', 'functions', 'dispatch', 'seeds')}
            with open(path['xbe'], 'wb') as f:
                f.write(image)
            text = {
                'analysis': json.dumps({'sections': [
                    {'name': n, 'virtual_addr': va, 'raw_addr': raw, 'raw_size': SIZE, 'executable': True}
                    for n, va, raw in (('.text', TEXT, 0), ('.data', DATA, SIZE), ('XONLINE', HIGH, 2 * SIZE))]}),
                'functions': json.dumps([{'start': hex(k), 'detection_method': 'call_target'} for k in known]),
                'dispatch': ''.join(f'    {{ 0x{k:08X}u, (recomp_func_t)sub_{k:08X} }},\n' for k in known),
                'seeds': json.dumps(list(seeds)),
            }
            for n, t in text.items():
                with open(path[n], 'w') as f:
                    f.write(t)
            r = subprocess.run([sys.executable, '-I', TOOL, path['xbe'], path['analysis'], path['functions'],
                                path['dispatch'], '--seeds', path['seeds'], *args],
                               capture_output=True, text=True, check=True)
            with open(path['seeds']) as f:
                self.seeds = json.load(f)
        return {int(line[:10], 16): line[11:] for line in r.stdout.splitlines() if line.startswith('0x')}

    def test_stored_address(self):
        # mov dword ptr [eax + 8], 0x11200
        code = {0x11100: b'\xc7\x40\x08' + u32(0x11200) + b'\xc3', 0x11200: BODY}
        self.assertEqual(self.check(code, {}, [0x11100]), {0x11200: 'address taken at 0x00011100'})

    def test_unaligned_pointer_and_what_it_leads_to(self):
        # 0x11200 stores the address of 0x11300: found in the second round.
        code = {0x11100: BODY, 0x11200: b'\xc7\x00' + u32(0x11300) + b'\xc3', 0x11300: BODY}
        found = self.check(code, {DATA + 0x101: u32(0x11200)}, [0x11100])
        self.assertEqual(sorted(found), [0x11200, 0x11300])

    def test_handler_after_a_tail_call_to_it(self):
        # mov dword ptr [eax], 0x1110B; jmp 0x1110B: reached, and still a function.
        code = {0x11100: b'\xc7\x00' + u32(0x1110B) + b'\xe9' + u32(0) + BODY}
        self.assertEqual(list(self.check(code, {}, [0x11100])), [0x1110B])

    def test_catch_handler_but_not_its_resume_point(self):
        code = {0x11100: BODY, 0x11200: b'\xb8' + u32(0x11206) + b'\xc3' + BODY}
        data = {DATA + 0x400: u32(0x19930520, 0, 0, 1, DATA + 0x440),
                DATA + 0x440: u32(0, 0, 1, 1, DATA + 0x460), DATA + 0x460: u32(0, 0, 0, 0x11200)}
        self.assertEqual(self.check(code, data, [0x11100], '--all'), {0x11200: 'C++ catch handler'})

    def test_switch_table_and_arms_are_left_out(self):
        # jmp dword ptr [eax*4 + 0x11110], its table, two arms
        code = {0x11100: b'\xff\x24\x85' + u32(0x11110), 0x11110: u32(0x11120, 0x11130),
                0x11120: BODY, 0x11130: BODY}
        self.assertEqual(self.check(code, {}, [0x11100], '--all'), {})

    def test_pointer_into_reached_code_is_doubtful(self):
        # test eax, eax; je 0x11107; xor eax, eax; ret; then the branch's target
        code = {0x11100: b'\x85\xc0\x74\x03' + BODY + BODY}
        data = {DATA + 0x100: u32(0x11107)}
        self.assertEqual(self.check(code, data, [0x11100]), {})
        self.assertIn('doubtful', self.check(code, data, [0x11100], '--all')[0x11107])

    def test_data_padding_and_not_function_are_left_out(self):
        code = {0x11100: BODY, 0x11200: b'\xff\x04\x00', 0x11300: BODY}
        data = {DATA + 0x100: u32(0x11200, 0, 0x11280, 0, 0x11300)}
        self.assertEqual(self.check(code, data, [0x11100], '--all',
                                    seeds=[{'start': '0x11300', 'not_function': True}]), {})

    def test_the_end_of_a_string_is_no_pointer(self):
        code = {0x11100: BODY, 0x617461: BODY}
        self.assertEqual(self.check(code, {DATA + 0x100: b'GameData\0'}, [0x11100], '--all'), {})
        self.assertEqual(list(self.check(code, {DATA + 0x100: u32(1, 0x617461)}, [0x11100])), [0x617461])

    def test_write_adds_the_clear_finds(self):
        code = {0x11100: BODY, 0x11200: BODY}
        old = {'start': '0x00011100', 'note': 'kept'}
        self.check(code, {DATA + 0x100: u32(0x11200)}, [0x11100], '--write', seeds=[old])
        self.assertEqual(self.seeds[0], old)
        self.assertEqual([s['start'] for s in self.seeds], ['0x00011100', '0x00011200'])


if __name__ == '__main__':
    unittest.main()
