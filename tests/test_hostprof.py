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

    def test_guest_code_is_generated_code_outside_kernel_calls_and_waits(self):
        on = self.h.on_guest_cpu
        base = ('game!bridge_thread_main', 'KERNEL32!BaseThreadInitThunk')
        self.assertTrue(on(('game!sub_00011000',) + base))
        # a trapped device access: host code, reached without a kernel call
        self.assertTrue(on(('game!apu_write', 'ntdll!KiUserExceptionDispatcher', 'game!sub_00011000') + base))
        self.assertFalse(on(('game!bridge_NtReadFile', 'game!kernel_thunk_dispatch', 'game!sub_00011000') + base))
        self.assertFalse(on(('ntdll!ZwWaitForSingleObject', 'game!sub_00011000') + base))
        # a DPC a kernel call drains is guest code again
        self.assertTrue(on(('game!sub_00022000', 'game!xbox_DpcDrainHere', 'game!kernel_thunk_dispatch',
                            'game!sub_00011000') + base))
        self.assertFalse(on(('game!vk_draw', 'game!present_thread')))

    def test_thread_root_skips_the_system_frames(self):
        root = self.h.thread_root
        self.assertEqual(root(('game!sub_1', 'game!kernel_timer_thread', 'KERNEL32!BaseThreadInitThunk',
                               'ntdll!RtlUserThreadStart')), 'kernel_timer_thread')
        self.assertEqual(root(('ntdll!RtlUserThreadStart',)), '')

    def test_guest_code_lines_sum_the_threads_and_count_overlap(self):
        rows = [[1], [1, 2], [], [1, 2, 3, 4]]
        lines = self.h.guest_cpu_lines(rows, {1: '1 main'})
        self.assertEqual(lines[0], 'guest code: 1.75 of one core, summed over threads')
        self.assertEqual(lines[1], '  per thread: 1 main 75%, 2 50%, 3 25%, 4 25%')
        self.assertEqual(lines[2], '  threads in it in the same round: none 25%, one 25%, two 25%, '
                                   'three or more 25%')
        self.assertEqual(self.h.guest_cpu_lines([]), [])


if __name__ == '__main__':
    unittest.main()
