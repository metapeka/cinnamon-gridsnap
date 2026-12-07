"""Feedback accompanies the real snap without changing the draft geometry math."""

import random
import unittest

from zone_geom import drag_feedback, drag_rect


class DragFeedbackTests(unittest.TestCase):
    def check_guide(self, rect, axis, value):
        x, y, w, h = rect
        edges = (x, x + w) if axis == "x" else (y, y + h)
        self.assertLess(min(abs(edge - value) for edge in edges), 1e-8)

    def test_show_only_axis_that_snapped(self):
        s = (.10, .10, .20, .20)
        rect, guides = drag_feedback(s, "move", set(), (0., 0.), (.39, 0.), [s], .02, .02, skip=0)
        self.assertEqual(guides, (("x", .5),))
        self.check_guide(rect, *guides[0])

    def test_unsnapped_and_no_motion(self):
        s = (.10, .10, .20, .20)
        for end in ((.121, 0), (0, 0)):
            _, guides = drag_feedback(s, "move", set(), (0, 0), end, [s], .01, .01, skip=0)
            self.assertEqual(guides, ())

    def test_resize_uses_dragged_edge_not_fixed_opposite_edge(self):
        s = (.23, .14, .27, .24)
        rect, guides = drag_feedback(s, "resize", {"l"}, (0, 0), (.025, .4), [s], .02, .02, skip=0)
        self.assertEqual(guides, (("x", .25),))
        self.assertAlmostEqual(rect[0] + rect[2], .5)

    def test_exact_left_guide_is_not_shown_if_right_snap_moves_it_away(self):
        s = (.2, .10, .247, .20)
        rect, guides = drag_feedback(s, "move", set(), (0, 0), (.05, 0), [s], .01, .01, skip=0)
        self.assertEqual(guides, (("x", .5),))
        self.check_guide(rect, *guides[0])

    def test_overshooting_workarea_is_not_a_snap_on_its_own(self):
        s = (.2, .10, .30, .20)
        _, guides = drag_feedback(s, "move", set(), (0, 0), (-.9, 0), [s], .02, .02, skip=0)
        self.assertEqual(guides, ())

    def test_minimum_clamp_is_not_a_snap(self):
        s = (.32, .20, .20, .20)
        _, guides = drag_feedback(s, "resize", {"r"}, (0, 0), (-.186, 0), [s], .02, .02, skip=0)
        self.assertEqual(guides, ())

    def test_exact_alignment_and_neighbour(self):
        s = (.10, .10, .18, .20)
        n = (.57, .65, .20, .20)
        for end in ((.466, 0), (.47, 0)):
            rect, guides = drag_feedback(s, "move", set(), (0, 0), end, [s, n], .01, .01, skip=0)
            self.assertEqual(guides, (("x", .57),))
            self.check_guide(rect, *guides[0])

    def test_seeded_results_are_identical_to_previous_algorithm(self):
        rng = random.Random(29)
        neighbour = (.59, .43, .27, .46)
        for i in range(360):
            w, h = rng.uniform(.12, .55), rng.uniform(.12, .55)
            rect = (rng.uniform(0, 1-w), rng.uniform(0, 1-h), w, h)
            modes = ["move", "resize"]
            mode = modes[i % 2]
            edges = rng.choice([{"l"}, {"t"}, {"r"}, {"b"}, {"l", "b"}, {"r", "t"}])
            args = (rect, mode, edges, (.25,.25), (rng.random(), rng.random()),
                    [rect, neighbour], .015, .015)
            legacy = drag_rect(*args, skip=0)
            actual, guides = drag_feedback(*args, skip=0)
            self.assertEqual(actual, legacy)
            axes = [axis for axis, _ in guides]
            self.assertEqual(axes, sorted(set(axes)))
            for axis, value in guides:
                self.check_guide(actual, axis, value)
