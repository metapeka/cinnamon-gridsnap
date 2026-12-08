"""Mocked tests for ``Backend.capture``: remember the active X11 workspace, read-only.

No X server, GTK or desktop entries are touched: outputs, windows, installed
applications, the active workspace and every per-window read are injected.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import zone_workspace_start as recipes  # noqa: E402
import zone_workspace_start_live as live  # noqa: E402

NORMAL = frozenset({"_NET_WM_WINDOW_TYPE_NORMAL"})
LEFT = (0, 0, 960, 1080)
RIGHT = (960, 0, 960, 1080)


def window(xid, wm_class, workspace=0):
    return recipes.Window(xid, workspace, wm_class)


class Capture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.backend = live.Backend(Path(self.tmp.name) / "zones.conf")
        self.outputs = {"DP-1": {"left": LEFT, "right": RIGHT}}
        self.apps = [
            ("firefox.desktop", "Firefox", "Firefox"),
            ("org.gnome.Nautilus.desktop", "Files", ""),
        ]
        self.windows = []
        self.frames = {}
        self.iconic = set()
        self.sticky = {}
        self.types = {}
        self.pids = {}
        self.active = [0]
        patches = (
            mock.patch.object(self.backend, "outputs",
                              side_effect=lambda _workspace: self.outputs),
            mock.patch.object(self.backend, "apps",
                              side_effect=lambda: list(self.apps)),
            mock.patch.object(self.backend, "open_windows",
                              side_effect=lambda _workspace, **_kwargs: list(self.windows)),
            mock.patch.object(self.backend, "current", side_effect=self.current),
            mock.patch.object(live, "_capture_xprop", side_effect=self.xprop),
            mock.patch.object(live, "_window_pid",
                              side_effect=lambda xid, **_kwargs:
                              self.pids.get(xid, os.getpid() + 1)),
            mock.patch.object(live, "_resize_tolerance", return_value=(4, 4)),
            mock.patch.object(live, "_capture_frame", side_effect=self.read_frame),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def current(self):
        return self.active.pop(0) if len(self.active) > 1 else self.active[0]

    def xprop(self, xid, *props, **_kwargs):
        if props == ("WM_STATE", "_NET_WM_STATE"):
            return "Iconic" if xid in self.iconic else "Normal"
        if props == ("_NET_WM_DESKTOP",):
            return f"_NET_WM_DESKTOP(CARDINAL) = {self.sticky.get(xid, 0)}"
        if props == ("_NET_WM_WINDOW_TYPE",):
            return " ".join(self.types.get(xid, NORMAL))
        raise AssertionError(f"unexpected xprop read: {props}")

    def read_frame(self, xid, **_kwargs):
        if xid not in self.frames:
            raise OSError("window disappeared")
        return self.frames[xid]

    def capture(self, workspace=0):
        return self.backend.capture(workspace)

    def test_records_one_app_and_zone_without_title_or_resource(self):
        self.windows = [recipes.Window(7, 0, "Firefox", "Private title")]
        self.frames[7] = (1, 2, 960, 1080)
        with mock.patch.object(live.wb, "window_class_title") as title:
            slots, skipped = self.capture()
        self.assertEqual(
            slots, (recipes.Slot("DP-1", "left", "firefox.desktop", "Firefox"),))
        self.assertEqual((slots[0].title, slots[0].resource), ("", ""))
        self.assertEqual(skipped, 0)
        title.assert_not_called()

    def test_startup_wm_class_is_exact_and_casefolded(self):
        self.apps = [("browser.desktop", "Browser", "FiReFoX")]
        self.windows = [window(1, "firefox")]
        self.frames[1] = LEFT
        self.assertEqual(
            self.capture()[0],
            (recipes.Slot("DP-1", "left", "browser.desktop", "firefox"),))

    def test_startup_wm_class_never_matches_a_substring(self):
        self.apps = [("fire.desktop", "Fire", "Fire")]
        self.windows = [window(1, "Firefox")]
        self.frames[1] = LEFT
        self.assertEqual(self.capture(), ((), 1))

    def test_desktop_id_stem_matches_only_without_startup_class(self):
        self.apps = [("org.gnome.Nautilus.desktop", "Files", "")]
        self.windows = [window(1, "ORG.GNOME.NAUTILUS")]
        self.frames[1] = LEFT
        self.assertEqual(
            self.capture()[0],
            (recipes.Slot("DP-1", "left", "org.gnome.Nautilus.desktop",
                          "ORG.GNOME.NAUTILUS"),))

        self.apps = [("files.desktop", "Files", "Nautilus")]
        self.windows = [window(2, "files")]
        self.frames[2] = LEFT
        self.assertEqual(self.capture(), ((), 1))

    def test_ambiguous_application_is_skipped(self):
        self.apps = [("a.desktop", "A", "Shared"), ("b.desktop", "B", "Shared")]
        self.windows = [window(1, "shared")]
        self.frames[1] = LEFT
        self.assertEqual(self.capture(), ((), 1))

    def test_geometry_must_name_exactly_one_output_and_zone(self):
        self.outputs = {"DP-1": {"left": LEFT, "same": LEFT}}
        self.windows = [window(1, "Firefox")]
        self.frames[1] = LEFT
        self.assertEqual(self.capture(), ((), 1))

    def test_unknown_geometry_is_skipped(self):
        self.windows = [window(1, "Firefox")]
        self.frames[1] = (2000, 0, 100, 100)
        self.assertEqual(self.capture(), ((), 1))

    def test_frame_tolerance_is_four_pixels(self):
        self.windows = [window(1, "Firefox"), window(2, "Firefox")]
        self.frames[1] = (4, 4, 960, 1080)
        self.frames[2] = (5, 0, 960, 1080)
        slots, skipped = self.capture()
        self.assertEqual(
            slots, (recipes.Slot("DP-1", "left", "firefox.desktop", "Firefox"),))
        self.assertEqual(skipped, 1)

    def test_duplicate_windows_for_one_zone_are_all_skipped(self):
        self.windows = [window(1, "Firefox"), window(2, "Firefox")]
        self.frames[1] = LEFT
        self.frames[2] = LEFT
        self.assertEqual(self.capture(), ((), 2))

    def test_skips_minimized_window(self):
        self.windows = [window(1, "Firefox")]
        self.frames[1] = LEFT
        self.iconic.add(1)
        self.assertEqual(self.capture(), ((), 1))

    def test_skips_window_from_another_workspace(self):
        self.windows = [window(1, "Firefox", workspace=1)]
        self.frames[1] = LEFT
        self.assertEqual(self.capture(), ((), 1))

    def test_skips_sticky_window(self):
        self.windows = [window(1, "Firefox")]
        self.frames[1] = LEFT
        self.sticky[1] = 4294967295
        self.assertEqual(self.capture(), ((), 1))

    def test_skips_special_window(self):
        self.windows = [window(1, "Firefox")]
        self.frames[1] = LEFT
        self.types[1] = frozenset({"_NET_WM_WINDOW_TYPE_DIALOG"})
        self.assertEqual(self.capture(), ((), 1))

    def test_skips_the_editors_own_window_by_pid(self):
        self.windows = [window(1, "Firefox")]
        self.frames[1] = LEFT
        self.pids[1] = os.getpid()
        self.assertEqual(self.capture(), ((), 1))

    def test_skips_a_window_with_a_missing_pid(self):
        self.windows = [window(1, "Firefox")]
        self.frames[1] = LEFT
        self.pids[1] = None
        self.assertEqual(self.capture(), ((), 1))

    def test_skips_unknown_application(self):
        self.windows = [window(1, "NotInstalled")]
        self.frames[1] = LEFT
        self.assertEqual(self.capture(), ((), 1))

    def test_skips_a_window_that_disappears(self):
        self.windows = [window(1, "Firefox")]
        self.frames.pop(1, None)
        self.assertEqual(self.capture(), ((), 1))

    def test_wrong_active_workspace_is_refused(self):
        self.active = [1]
        with self.assertRaises(RuntimeError):
            self.capture(0)

    def test_unsupported_session_is_refused(self):
        self.active = [None]
        with self.assertRaises(RuntimeError):
            self.capture(0)

    def test_active_workspace_change_after_reads_is_refused(self):
        self.active = [0, 1]
        self.windows = [window(1, "Firefox")]
        self.frames[1] = LEFT
        with self.assertRaises(RuntimeError):
            self.capture(0)

    def test_capture_never_saves_launches_or_moves(self):
        self.windows = [window(1, "Firefox")]
        self.frames[1] = LEFT
        with mock.patch.object(live.recipes, "save") as save, \
                mock.patch.object(self.backend, "execute") as execute, \
                mock.patch.object(self.backend, "start") as start, \
                mock.patch.object(self.backend, "retry") as retry, \
                mock.patch.object(self.backend, "_place") as place, \
                mock.patch.object(live, "_run_lock",
                                   side_effect=AssertionError("write lock")):
            slots, skipped = self.capture()
        self.assertEqual((len(slots), skipped), (1, 0))
        for called in (save, execute, start, retry, place):
            called.assert_not_called()


if __name__ == "__main__":
    unittest.main()
