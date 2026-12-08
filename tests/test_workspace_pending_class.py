#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Saved assignments that still need a window class.

An installed application without StartupWMClass (MAX is the real case) must be
assignable and savable at once, as a Slot with ``wm_class=""``. Such a pending
slot is shown as needing a class, survives save/reload, and is never launched,
matched, moved or retried; other valid slots keep being processed normally.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import i18n_env  # noqa: F401  (the tests run in the source language)
except ImportError:  # a run of the form `python3 -m unittest tests.<module>`
    from tests import i18n_env  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import zone_workspace_start as recipes  # noqa: E402
from zone_workspace_start import Slot, Window  # noqa: E402

RECT = (10, 20, 300, 250)
TARGETS = {("DP-1", "left"): RECT, ("DP-1", "right"): RECT}
PENDING = Slot("DP-1", "left", "maxvm.desktop", "")
READY = Slot("DP-1", "right", "editor.desktop", "Editor")


class PendingCore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conf = Path(self.tmp.name) / "zones.conf"

    def test_pending_slot_is_valid_and_survives_reload(self):
        recipes.save(self.conf, {1: [PENDING, READY]})
        self.assertEqual(recipes.load(self.conf), {1: [PENDING, READY]})
        raw = json.loads(Path(recipes.sidecar_path(self.conf)).read_text(encoding="utf-8"))
        self.assertEqual(raw["recipes"]["1"][0]["wm_class"], "")

    def test_preview_marks_pending_without_matching_a_window(self):
        window = Window(1, 0, "MaxVm", "MAX")
        self.assertEqual(
            recipes.preview(0, [PENDING, READY], TARGETS, [window],
                            lambda _app: True),
            ["pending-class", "ready"],
        )

    def test_run_never_launches_or_moves_pending(self):
        window = Window(1, 0, "MaxVm", "MAX")
        launch = mock.Mock()
        place = mock.Mock()
        statuses = recipes.run(
            0, [PENDING], TARGETS,
            windows=lambda: [window], available=lambda _app: True,
            launch=launch, place=place, current=lambda: 0, timeout=0,
        )
        self.assertEqual(statuses, ["pending-class"])
        launch.assert_not_called()
        place.assert_not_called()

        statuses = recipes.run(
            0, [PENDING], TARGETS,
            windows=lambda: [window], available=lambda _app: True,
            launch=launch, place=place, current=lambda: 0, timeout=0,
            restore=True,
        )
        self.assertEqual(statuses, ["pending-class"])
        launch.assert_not_called()
        place.assert_not_called()

    def test_retry_refuses_pending(self):
        place = mock.Mock()
        window = Window(1, 0, "MaxVm", "MAX")
        self.assertEqual(
            recipes.retry_existing(
                0, PENDING, (PENDING,), TARGETS,
                windows=lambda: [window], place=place, current=lambda: 0,
            ),
            "pending-class",
        )
        place.assert_not_called()

    def test_other_valid_slots_are_processed_normally(self):
        window = Window(1, 0, "Editor")
        launch = mock.Mock()
        place = mock.Mock(return_value=True)
        statuses = recipes.run(
            0, [PENDING, READY], TARGETS,
            windows=lambda: [window], available=lambda _app: True,
            launch=launch, place=place, current=lambda: 0, timeout=0,
            restore=True,
        )
        self.assertEqual(statuses, ["pending-class", "placed"])
        launch.assert_not_called()
        place.assert_called_once_with(window, READY, RECT)

    def test_pending_is_distinct_in_reports(self):
        self.assertEqual(recipes.attention_groups(["pending-class"]), (("app", 1),))
        self.assertEqual(recipes.remediation_key("pending-class"), "class")
        self.assertNotIn("pending-class", recipes.RETRYABLE)

    def test_classed_assignment_unchanged(self):
        window = Window(1, 0, "editor")
        self.assertEqual(
            recipes.preview(0, [READY], TARGETS, [window], lambda _app: True),
            ["existing"],
        )


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private X11 display")
@unittest.skipIf("wayland" in os.environ.get("GDK_BACKEND", ""), "X11 only")
class PendingGtk(unittest.TestCase):
    """A private GTK save/reopen fixture for a MAX-like desktop entry."""

    @classmethod
    def setUpClass(cls):
        try:
            import gi

            gi.require_version("Gtk", "3.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            raise unittest.SkipTest("GTK 3 is not available") from None
        ready, _ = Gtk.init_check()
        if not ready:
            raise unittest.SkipTest("GTK cannot open the test display")
        cls.gtk = Gtk
        import zone_workspace_start_ui

        cls.mod = zone_workspace_start_ui

    def setUp(self):
        translate = mock.patch.object(self.mod, "_", lambda text: text)
        translate.start()
        self.addCleanup(translate.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conf = Path(self.tmp.name) / "zones.conf"
        recipes.save(self.conf, {})

    def backend(self):
        return _SyntheticMaxBackend(self.conf)

    def open_dialog(self):
        dialog = self.mod._WorkspaceStartDialog(None, self.backend(), 2, 0)
        self.addCleanup(dialog.shut_down)
        dialog.show_all()
        return dialog

    def pump(self):
        while self.gtk.events_pending():
            self.gtk.main_iteration()

    def page(self, dialog):
        page = dialog._pages[0]
        dialog.select_zone(page, "left")
        self.pump()
        return page

    def class_controls(self, page):
        return page.class_entry, page.class_apply_btn

    def test_choose_save_reopen_apply_and_clear(self):
        dialog = self.open_dialog()
        page = self.page(dialog)

        page.app_combo.set_active_id("maxvm.desktop")
        self.pump()
        expected = Slot("DP-1", "left", "maxvm.desktop", "")
        self.assertEqual(dialog._recipes, {0: [expected]})
        self.assertTrue(dialog._dirty)
        self.assertTrue(dialog.save_btn.get_sensitive())
        self.assertEqual(dialog.dirty_label.get_text(), "Unsaved changes")
        entry, apply_btn = self.class_controls(page)
        self.assertTrue(entry.is_visible())
        self.assertTrue(page.class_row.get_visible())
        self.assertIn("Needs a window class", page.editor_note.get_text())
        self.assertIn(
            "Needs a window class", page.assignments.get_children()[0].get_children()[0]
            .get_children()[2].get_text(),
        )

        self.assertTrue(dialog.save())
        self.assertEqual(recipes.load(self.conf), {0: [expected]})
        self.assertFalse(dialog.save_btn.get_sensitive())
        self.assertEqual(dialog.dirty_label.get_text(), "All changes saved")
        dialog.shut_down()

        # Reopen the saved sidecar: the incomplete row is still editable.
        reopened = self.open_dialog()
        page = self.page(reopened)
        entry, apply_btn = self.class_controls(page)
        self.assertTrue(page.class_row.get_visible())
        self.assertEqual(
            reopened._recipes[0][0], Slot("DP-1", "left", "maxvm.desktop", "")
        )
        title = page.title_entry
        resource = page.resource_entry
        self.assertTrue(title.get_sensitive())
        self.assertTrue(resource.get_sensitive())
        folder = str(Path(self.tmp.name))
        title.set_text("MAX window")
        resource.set_text(folder)
        self.pump()
        self.assertEqual(reopened._recipes[0][0].title, "MAX window")
        self.assertEqual(reopened._recipes[0][0].resource, folder)

        entry.set_text("MaxVm")
        self.assertTrue(apply_btn.get_sensitive())
        entry.emit("activate")
        self.pump()
        applied = reopened._recipes[0][0]
        self.assertEqual(applied.wm_class, "MaxVm")
        self.assertEqual(applied.title, "MAX window")
        self.assertEqual(applied.resource, folder)
        self.assertFalse(page.class_row.get_visible())
        self.assertIn("Ready to open", page.zone_status_label.get_text())

        self.assertTrue(reopened.save())
        self.assertEqual(
            recipes.load(self.conf),
            {0: [Slot("DP-1", "left", "maxvm.desktop", "MaxVm",
                      "MAX window", folder)]},
        )
        reopened.shut_down()

        # A reloaded ready assignment is unchanged by the pending feature.
        final = self.open_dialog()
        page = self.page(final)
        self.assertEqual(final._recipes[0][0].wm_class, "MaxVm")
        self.assertFalse(page.class_row.get_visible())
        final.shut_down()

    def test_use_open_window_applies_to_the_saved_pending_slot(self):
        recipes.save(self.conf, {0: [PENDING]})
        dialog = self.open_dialog()
        page = self.page(dialog)
        window = Window(1, 0, "MaxVm", "MAX")
        dialog.backend.open_windows = lambda _workspace: [window]
        dialog._choose_window = lambda _windows, _preferred: window

        page.use_window_btn.clicked()
        self.pump()
        self.assertEqual(
            dialog._recipes,
            {0: [Slot("DP-1", "left", "maxvm.desktop", "MaxVm")]},
        )
        entry, _apply_btn = self.class_controls(page)
        self.assertFalse(page.class_row.get_visible())
        self.assertTrue(dialog._dirty)

    def test_switch_and_clear_keep_a_pending_slot(self):
        recipes.save(self.conf, {0: [PENDING]})
        dialog = self.open_dialog()
        page = self.page(dialog)
        self.assertTrue(page.class_row.get_visible())

        dialog.select_zone(page, "right")
        self.pump()
        self.assertEqual(page.app_combo.get_active_id(), self.mod.NO_APP)
        self.assertFalse(page.class_row.get_visible())
        dialog.select_zone(page, "left")
        self.pump()
        self.assertEqual(dialog._recipes[0][0].wm_class, "")
        self.assertTrue(page.class_row.get_visible())

        page.clear_btn.clicked()
        self.pump()
        self.assertEqual(dialog._recipes, {})
        self.assertTrue(dialog._dirty)
        self.assertTrue(dialog.save_btn.get_sensitive())
        self.assertTrue(dialog.save())
        self.assertEqual(recipes.load(self.conf), {})


class _SyntheticMaxBackend:
    """Local catalogue: MAX has no StartupWMClass, the editor does."""

    def __init__(self, conf):
        self.conf = conf
        self.writes = []

    def load(self):
        return recipes.load(self.conf)

    def save(self, data):
        recipes.save(self.conf, data)
        self.writes.append(data)

    def current(self):
        return 0

    def outputs(self, _workspace):
        return {"DP-1": {"left": (0, 0, 960, 1080), "right": (960, 0, 960, 1080)}}

    def apps(self):
        return [
            ("editor.desktop", "Editor", "Editor"),
            ("maxvm.desktop", "MAX", ""),
        ]

    def preview(self, workspace, slots):
        targets = {
            ("DP-1", zone): rect
            for zone, rect in self.outputs(workspace)["DP-1"].items()
        }
        return recipes.preview(
            workspace, slots, targets, [], lambda app: app == "maxvm.desktop",
        )

    def open_windows(self, _workspace):
        return []


if __name__ == "__main__":
    unittest.main()
