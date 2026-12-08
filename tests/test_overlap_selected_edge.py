#!/usr/bin/env python3
"""Selected-zone edges win over a top zone that covers them — no X and no GTK.

GS-25: two partially overlapping zones. The lower one is selected; its edge can
lie under the interior of the top one. `zone_geom.hit_test(..., selected=...)`
must then prefer the selected edge, while all old z-order behaviour stays the
same without a selection or away from the selected edges.

Pixel positions are derived with `zone_geom.to_px`, so the tests do not repeat
the screen conversion; only the edge/slack offsets are spelled out.

Running:
    python3 tests/test_overlap_selected_edge.py
"""

import os
import sys
import unittest
from types import SimpleNamespace

try:
    import i18n_env  # noqa: F401  (the tests run in the source language)
except ImportError:  # run as `python3 -m unittest tests.<module>`
    from tests import i18n_env  # noqa: F401

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import zone_geom as geom  # noqa: E402


SCREEN = (0, 0, 1000, 1000)
LOWER = SimpleNamespace(name="lower", x=0.1, y=0.1, w=0.5, h=0.5)  # px: 100,100 500x500
TOP = SimpleNamespace(name="top", x=0.3, y=0.3, w=0.5, h=0.5)      # px: 300,300 500x500
ZONES = [LOWER, TOP]  # the top zone is drawn last, so z-order finds it first


class TestSelectedEdgeUnderTopZone(unittest.TestCase):
    def setUp(self):
        self.lx, self.ly, self.lw, self.lh = geom.to_px(SCREEN, LOWER)
        self.tx, self.ty, self.tw, self.th = geom.to_px(SCREEN, TOP)

    def hit(self, px, py, selected=None):
        return geom.hit_test(px, py, SCREEN, ZONES, selected=selected)

    def test_selected_right_edge_under_top_interior_resizes_lower(self):
        # x = lower right edge, y is inside both the lower zone and the top zone.
        self.assertEqual(self.hit(self.lx + self.lw, self.ty + 50, selected=0),
                         (0, "resize", {"r"}))

    def test_without_selection_the_same_point_moves_top(self):
        self.assertEqual(self.hit(self.lx + self.lw, self.ty + 50),
                         (1, "move", set()))

    def test_selected_interior_does_not_steal_the_top_hit(self):
        # Well inside the lower zone but away from every lower edge; the top
        # zone is still the normal hit there.
        self.assertEqual(self.hit(self.lx + 250, self.ly + 250, selected=0),
                         (1, "move", set()))

    def test_selected_bottom_right_corner_returns_both_edges(self):
        self.assertEqual(self.hit(self.lx + self.lw, self.ly + self.lh, selected=0),
                         (0, "resize", {"r", "b"}))

    def test_selected_edge_just_outside_is_still_a_resize(self):
        # 3 px outside the selected right edge is inside its edge/slack allowance.
        self.assertEqual(self.hit(self.lx + self.lw + 3, self.ty + 50, selected=0),
                         (0, "resize", {"r"}))

    def test_selected_horizontal_edge_requires_vertical_range(self):
        # On the selected right-edge line but far above/below its vertical
        # range: the top zone keeps the normal hit.
        self.assertEqual(self.hit(self.lx + self.lw, self.ty + 400, selected=0),
                         (1, "move", set()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
