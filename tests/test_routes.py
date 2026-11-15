"""The route player's pictures and route files, on synthetic pictures (no game data).

Run from the repository root: python -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools', 'routes'))
import route  # noqa: E402


def flat(w, h, v):
    return route.Pic(w, h, bytes([v]) * (w * h))


class PictureTest(unittest.TestCase):
    def test_pgm_round_trip_with_the_renderers_comment(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 't.pgm')
            pic = route.Pic(4, 2, bytes(range(8)))
            route.write_pgm(p, pic, 'present 12 pid 34 scale 3')
            got = route.read_pgm(p)
        self.assertEqual((got.w, got.h, got.px), (4, 2, pic.px))
        self.assertEqual(got.info, {'present': 12, 'pid': 34, 'scale': 3})

    def test_a_highlight_moving_is_another_screen(self):
        w, h = 160, 120
        a = bytearray([30]) * (w * h)
        b = bytearray(a)
        for y in range(40, 48):   # a menu bar lit at one row, then at the next
            a[y * w + 20:y * w + 140] = bytes([200]) * 120
        for y in range(56, 64):
            b[y * w + 20:y * w + 140] = bytes([200]) * 120
        pa, pb = route.Pic(w, h, bytes(a)), route.Pic(w, h, bytes(b))
        self.assertEqual(route.distance(pa, None, pa), 0.0)
        self.assertGreater(route.distance(pa, None, pb), route.MATCH)

    def test_what_moved_before_the_press_is_not_compared(self):
        w, h = 8, 8
        frames = [flat(w, h, 50) for _ in range(3)]
        moving = bytearray(frames[1].px)
        moving[0:4] = bytes([250]) * 4   # a corner that animates
        frames[1] = route.Pic(w, h, bytes(moving))
        mask = route.steady_mask(frames, w, h)
        self.assertEqual(mask[0], 0)
        self.assertEqual(mask[w * h - 1], 255)
        other = bytearray(frames[0].px)
        other[0:4] = bytes([0]) * 4
        self.assertEqual(route.distance(frames[0], mask, route.Pic(w, h, bytes(other))), 0.0)

    def test_another_size_never_matches(self):
        self.assertEqual(route.distance(flat(4, 4, 0), None, flat(8, 8, 0)), 1.0)


class RouteFileTest(unittest.TestCase):
    def test_steps_in_order_with_notes(self):
        with tempfile.TemporaryDirectory() as d:
            route.write_pgm(os.path.join(d, '001.pgm'), flat(4, 4, 9))
            with open(os.path.join(d, 'route.txt'), 'w') as f:
                f.write('# a route\nscale 2\n'
                        'step 2 a hold=120 gap=900\n'
                        'step 1 start hold=150 gap=0 screen=001.pgm  # title screen\n'
                        'end screen=missing.pgm\n')
            steps, end, scale = route.read_route(d)
        self.assertEqual(scale, 2)
        self.assertEqual([(s.n, s.button) for s in steps], [(1, 'start'), (2, 'a')])
        self.assertEqual(steps[0].note, 'title screen')
        self.assertEqual(steps[0].pic.px, bytes([9]) * 16)
        self.assertIsNone(steps[1].pic)
        self.assertIsNone(end.pic)

    def test_script_timeline(self):
        self.assertEqual(route.parse_script('12000:a,8000:start:300'), [(8.0, 'start', 300), (12.0, 'a', 150)])


if __name__ == '__main__':
    unittest.main()
