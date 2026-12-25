import random
import unittest

from castiel.ui.shimeji_motion import Motion, Rect, WindowEdge, physical_to_logical


class DpiTest(unittest.TestCase):
    def test_scale_125_percent_with_nonzero_monitor_origin(self):
        monitor = Rect(1920, 0, 1600, 900)
        logical = Rect(1920, 0, 1280, 720)
        window = Rect(2120, 125, 1000, 500)
        self.assertEqual(physical_to_logical(window, monitor, logical),
                         Rect(2080, 100, 800, 400))

    def test_scale_150_percent_with_negative_coordinates(self):
        monitor = Rect(-1920, -180, 1920, 1080)
        logical = Rect(-1920, -180, 1280, 720)
        window = Rect(-1770, -30, 900, 600)
        result = physical_to_logical(window, monitor, logical)
        self.assertEqual(result, Rect(-1820, -80, 600, 400))

    def test_invalid_monitor_geometry(self):
        with self.assertRaises(ValueError):
            physical_to_logical(Rect(0, 0, 3, 5), Rect(0, 0, 0, 5), Rect(0, 0, 3, 5))


class MotionTest(unittest.TestCase):
    bounds = Rect(0, 0, 1280, 720)
    window = WindowEdge(100, Rect(300, 235, 600, 360), "DISPLAY1")

    def motion(self, x=100, y=450):
        return Motion(x, y, 160, {"sit": (128, 176), "climb": (232, 92)}, random.Random(7))

    def run_until(self, avatar, states, window=None, maximum=1500):
        for _ in range(maximum):
            avatar.tick(0.033, self.bounds, window)
            if avatar.state in states:
                return
        self.fail(f"never reached {states}; state={avatar.state}")

    def assert_on_screen(self, a):
        self.assertGreaterEqual(a.x, self.bounds.x)
        self.assertGreaterEqual(a.y, self.bounds.y)
        self.assertLessEqual(a.x + a.size, self.bounds.right + 0.01)
        self.assertLessEqual(a.y + a.size, self.bounds.bottom + 0.01)

    def test_grab_tracks_cursor_release_falls_and_lands(self):
        a = self.motion()
        a.begin_grab((400, 100), self.bounds)
        self.assertEqual(a.state, "grab")
        self.assertAlmostEqual(a.x + a.anchor()[0], 400)
        self.assertAlmostEqual(a.y + a.anchor()[1], 100)
        a.drag((500, 140), self.bounds)
        self.assertAlmostEqual(a.x + a.anchor()[0], 500)
        old_y = a.y
        a.release(self.bounds)
        self.assertEqual(a.state, "fall")
        a.tick(0.1, self.bounds)
        self.assertGreater(a.y, old_y)
        self.run_until(a, {"land"})
        self.assertEqual(a.y, self.bounds.bottom - a.size)
        self.assert_on_screen(a)
        self.run_until(a, {"idle"})

    def test_grab_clamps_at_screen_edge(self):
        a = self.motion()
        a.begin_grab((-10, -5), self.bounds)
        self.assert_on_screen(a)
        a.drag((1900, 1500), self.bounds)
        self.assert_on_screen(a)

    def test_sleep_thinking_and_pause_take_priority(self):
        a = self.motion()
        a._walk()
        a.set_thinking(True)
        self.assertEqual(a.state, "thinking")
        a.begin_grab((500, 500), self.bounds)
        self.assertEqual(a.state, "thinking")
        a.set_sleeping(True)
        self.assertEqual(a.state, "sleep")
        a.set_thinking(False)
        self.assertEqual(a.state, "sleep")
        a.set_sleeping(False)
        self.assertEqual(a.state, "idle")
        a.set_paused(True)
        a.remaining = -1
        a.tick(1.0, self.bounds, self.window)
        self.assertEqual(a.state, "idle")
        a.set_paused(False)
        self.assertGreater(a.remaining, 0)

    def test_disable_autonomous_behavior_but_keep_manual_drag(self):
        a = self.motion()
        a.set_enabled(False)
        a.remaining = -1
        a.tick(1, self.bounds, self.window)
        self.assertEqual(a.state, "idle")
        self.assertFalse(a.start_window(self.window, self.bounds))
        a.begin_grab((400, 250), self.bounds)
        self.assertEqual(a.state, "grab")
        a.release(self.bounds)
        self.assertEqual(a.state, "idle")

    def test_window_climb_peek_sit_and_platform_anchor(self):
        a = self.motion()
        self.assertTrue(a.start_window(self.window, self.bounds))
        self.run_until(a, {"climb"}, self.window)
        self.assertAlmostEqual(a.x + a.anchor()[0], self.window.rect.x)
        self.run_until(a, {"peek"}, self.window)
        self.assertAlmostEqual(a.x + a.anchor()[0], self.window.rect.x)
        self.run_until(a, {"window_stand"}, self.window)
        self.assertAlmostEqual(a.y + a.anchor()[1], self.window.rect.y)
        self.run_until(a, {"sit"}, self.window)
        self.assertAlmostEqual(a.y + a.anchor()[1], self.window.rect.y)
        self.assert_on_screen(a)
        self.run_until(a, {"fall"}, self.window)
        self.run_until(a, {"land"}, self.window)
        self.assertEqual(a.y, self.bounds.bottom - a.size)

    def test_other_window_side_mirrors_contact_anchor(self):
        a = self.motion(1000, 430)
        self.assertTrue(a.start_window(self.window, self.bounds))
        self.assertEqual(a.facing, -1)
        self.run_until(a, {"climb"}, self.window)
        self.assertAlmostEqual(a.x + a.anchor()[0], self.window.rect.right)
        self.assertAlmostEqual(a.anchor()[0], (256 - 232) * a.size / 256)

    def test_moving_window_keeps_sit_anchor_then_minimize_detaches(self):
        a = self.motion()
        self.assertTrue(a.start_window(self.window, self.bounds))
        self.run_until(a, {"sit"}, self.window)
        old_x = a.x
        moved = WindowEdge(100, Rect(350, 260, 600, 360), "DISPLAY1")
        a.tick(0.033, self.bounds, moved)
        self.assertEqual(a.state, "sit")
        self.assertAlmostEqual(a.x, old_x + 50)
        self.assertAlmostEqual(a.y + a.anchor()[1], moved.rect.y)
        a.tick(0.033, self.bounds, None)
        self.assertEqual(a.state, "fall")
        self.assertIsNone(a.window)

    def test_different_foreground_detaches(self):
        a = self.motion()
        self.assertTrue(a.start_window(self.window, self.bounds))
        other = WindowEdge(432, self.window.rect, "DISPLAY1")
        a.tick(0.033, self.bounds, other)
        self.assertEqual(a.state, "fall")

    def test_fullscreen_window_and_no_space_fallback(self):
        a = self.motion()
        full = WindowEdge(10, self.bounds, "DISPLAY1")
        self.assertFalse(a.start_window(full, self.bounds))
        self.assertEqual(a.state, "idle")

    def test_fall_lands_on_foreground_top_edge(self):
        a = self.motion()
        a.begin_grab((500, 60), self.bounds)
        a.release(self.bounds)
        self.run_until(a, {"land"}, self.window)
        self.assertEqual(a.window, self.window)
        self.assertAlmostEqual(a.y + a.anchor()[1], self.window.rect.y)

    def test_disabling_window_interactions_detaches(self):
        a = self.motion()
        self.assertTrue(a.start_window(self.window, self.bounds))
        self.run_until(a, {"climb"}, self.window)
        a.set_windows_enabled(False)
        self.assertEqual(a.state, "fall")
        self.assertFalse(a.start_window(self.window, self.bounds))

    def test_walk_fractional_progress_and_screen_boundaries(self):
        a = self.motion(0, 0)
        a.state = "walk"
        a.vector = (1, 0)
        a.remaining = 5
        a.tick(0.033, self.bounds)
        self.assertAlmostEqual(a.x, 2.97)
        a.x = self.bounds.right - a.size - 1
        a.tick(0.033, self.bounds)
        self.assertEqual(a.x, self.bounds.right - a.size)
        self.assertLess(a.vector[0], 0)
        self.assert_on_screen(a)


if __name__ == "__main__":
    unittest.main()
