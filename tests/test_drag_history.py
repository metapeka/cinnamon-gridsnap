"""Identity and transaction invariants of the per-draft gesture history."""

from types import SimpleNamespace
import unittest

from zone_geom import DragHistory


def zone(x):
    return SimpleNamespace(x=x, y=0., w=.2, h=.5)


def frame(x):
    return x, 0., .2, .5


class DragHistoryTests(unittest.TestCase):
    def test_lifo_steps_do_not_mutate_until_caller_applies(self):
        z = zone(.4)
        draft = [z]
        h = DragHistory()
        self.assertTrue(h.record(draft, z, frame(.0), frame(.2)))
        self.assertTrue(h.record(draft, z, frame(.2), frame(.4)))
        self.assertEqual(h.undo(draft), (z, frame(.2)))
        self.assertEqual(z.x, .4)
        z.x = .2
        self.assertEqual(h.undo(draft), (z, frame(.0)))
        self.assertIsNone(h.undo(draft))

    def test_equal_drafts_never_share_history(self):
        z1, z2 = zone(.3), zone(.3)
        first, second = [z1], [z2]
        h = DragHistory()
        h.record(second, z2, frame(.1), frame(.3))
        self.assertIsNone(h.undo(first))
        self.assertIs(h.undo(second)[0], z2)

    def test_stale_and_removed_items_do_not_tamper_with_current_frame(self):
        z = zone(.4)
        draft = [z]
        h = DragHistory()
        h.record(draft, z, frame(.0), frame(.2))
        self.assertIsNone(h.undo(draft))  # changed through a different UI action
        h.record(draft, z, frame(.2), frame(.4))
        draft[:] = [zone(.4)]  # replacement with equal geometry but not the same zone
        self.assertIsNone(h.undo(draft))

    def test_click_or_nonmember_not_recorded_and_history_is_bounded(self):
        z = zone(.4)
        draft = [z]
        h = DragHistory(limit=1)
        self.assertFalse(h.record(draft, z, frame(.4), frame(.4)))
        self.assertFalse(h.record(draft, zone(.4), frame(.1), frame(.4)))
        h.record(draft, z, frame(.0), frame(.2))
        h.record(draft, z, frame(.2), frame(.4))
        self.assertEqual(h.undo(draft), (z, frame(.2)))
        z.x = .2
        self.assertIsNone(h.undo(draft))
        self.assertFalse(DragHistory(limit=0).record(draft, z, frame(.1), frame(.2)))

    def test_clearing_one_monitor_does_not_clear_another(self):
        z1, z2 = zone(.2), zone(.4)
        first, second = [z1], [z2]
        h = DragHistory()
        h.record(first, z1, frame(.1), frame(.2))
        h.record(second, z2, frame(.3), frame(.4))
        h.clear(first)
        self.assertIsNone(h.undo(first))
        self.assertIs(h.undo(second)[0], z2)
