"""hostprof's own rules: what counts as the renderer, where the flip counter is, a sample's category."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))


@unittest.skipUnless(sys.platform == 'win32', 'hostprof attaches to a Windows process')
class HostProf(unittest.TestCase):
    def setUp(self):
        import hostprof
        self.h = hostprof

    def test_renderer_is_the_nv2a_vk_folder(self):
        self.assertTrue(self.h.in_renderer(r'C:\w\xboxrecomp\src\nv2a_vk\nv2a_vk.c'))
        self.assertTrue(self.h.in_renderer('/w/xboxrecomp/src/NV2A_VK/nv2a_vk_present.c'))
        self.assertFalse(self.h.in_renderer(r'C:\w\xboxrecomp\src\kernel\nv2a_pb_exec.c'))
        self.assertFalse(self.h.in_renderer(r'C:\w\game\src\nv2a_vk'))     # a file of that name
        self.assertFalse(self.h.in_renderer(None))

    def test_flip_counter_from_the_function_code(self):
        code = bytes.fromhex('8b0586b56c00c3')
        self.assertEqual(self.h.flip_counter_va(0x141B63FD0, code), 0x141B63FD0 + 6 + 0x6CB586)
        back = bytes.fromhex('8b05f0ffffffc3')
        self.assertEqual(self.h.flip_counter_va(0x1000, back), 0x1000 + 6 - 16)
        self.assertEqual(self.h.flip_counter_va(0x1000, bytes.fromhex('488b0586b56c00')), 0)
        self.assertEqual(self.h.flip_counter_va(0x1000, b'\x8b\x05'), 0)

    def test_category(self):
        renderer = {'game!vk_draw'}
        cat = self.h.category
        self.assertEqual(cat(('ntdll!ZwWaitForSingleObject', 'game!vk_draw'), renderer), 'waiting')
        self.assertEqual(cat(('nvoglv64!0x1', 'game!vk_draw', 'game!draw'), renderer), 'renderer+driver')
        self.assertEqual(cat(('nvoglv64!0x1', 'game!draw'), renderer), 'driver')
        self.assertEqual(cat(('game!sub_00011000', 'game!main'), renderer), 'game code')
        self.assertEqual(cat(('game!memcpy', 'game!main'), renderer), 'runtime/other')


if __name__ == '__main__':
    unittest.main()
