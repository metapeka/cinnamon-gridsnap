"""GTK tests for "Remember this desk" in the workspace startup dialog.

The backend is a dummy: capturing is an in-memory tuple and Save is a spy. These
tests pin the editor contract only — the button's active-desk guard, the worker
result being a preview into the unsaved ``_recipes`` draft, cancellation, the
empty answer and discarding a result after a tab switch or close.
"""

import os
from pathlib import Path
import sys
import threading
import time
import unittest
from dataclasses import replace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import zone_workspace_start as recipes  # noqa: E402

ALL = recipes.Slot("DP-1", "left", "firefox.desktop", "Firefox")
NEW = recipes.Slot("DP-1", "right", "firefox.desktop", "Firefox")


class DummyBackend:
    def __init__(self, loaded):
        self.loaded = loaded
        self.active = 0
        self.capture_calls = []
        self.capture_result = ((), 0)
        self.capture_gate = None

    def load(self):
        return {workspace: list(slots) for workspace, slots in self.loaded.items()}

    def save(self, recipes):
        raise AssertionError("Save spy must be installed by the test")

    def current(self):
        return self.active

    def outputs(self, _workspace):
        return {"DP-1": {"left": (0, 0, 960, 1080), "right": (960, 0, 960, 1080)}}

    def apps(self):
        return [("firefox.desktop", "Firefox", "Firefox")]

    def preview(self, _workspace, slots):
        return ["ready"] * len(slots)

    def open_windows(self, _workspace):
        raise AssertionError("remembering a desk must not rescan open windows")

    def capture(self, workspace):
        self.capture_calls.append(workspace)
        if self.capture_gate is not None:
            self.capture_gate.wait(5)
        return self.capture_result


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private Xvfb display")
class CaptureUITests(unittest.TestCase):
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
        self.backend = DummyBackend({0: [ALL]})
        self.backend.save = mock.Mock()
        self.dialog = self.mod._WorkspaceStartDialog(None, self.backend, 2, 0)
        self.addCleanup(self.dialog.shut_down)
        self.dialog.show_all()
        self.pump()

    def pump(self):
        while self.gtk.events_pending():
            self.gtk.main_iteration()

    def wait_capture(self):
        deadline = time.monotonic() + 5
        while self.dialog._capturing and time.monotonic() < deadline:
            self.pump()
            time.sleep(0.005)
        self.assertFalse(self.dialog._capturing, "capture did not finish")
        self.pump()

    def wait_idle_call(self, calls):
        deadline = time.monotonic() + 5
        while not calls and time.monotonic() < deadline:
            self.pump()
            time.sleep(0.005)
        self.assertTrue(calls, "the capture result was never marshalled")

    def preview(self, response, seen=None):
        def run(dialog):
            if seen is not None:
                seen.update(
                    proposals=dialog.proposals,
                    skipped=dialog.skipped,
                    kept=dialog.kept,
                    rows=list(dialog.rows),
                )
            return response

        return mock.patch.object(self.mod._CapturePreviewDialog, "run", run)

    def test_button_is_named_and_only_live_on_the_active_idle_tab(self):
        button = self.dialog.remember_btn
        self.assertEqual(button.get_label(), "Remember this desk")
        self.assertEqual(button.get_name(), "workspace-start-remember")
        self.assertTrue(button.get_sensitive())

        self.dialog.notebook.set_current_page(1)
        self.pump()
        self.assertFalse(button.get_sensitive())

        self.dialog.notebook.set_current_page(0)
        self.pump()
        self.assertTrue(button.get_sensitive())

        self.dialog._running = True
        self.dialog._update_actions()
        self.assertFalse(button.get_sensitive())
        self.backend.capture_calls = []
        self.dialog.remember_desk()
        self.assertEqual(self.backend.capture_calls, [])

    def test_inactive_tab_refuses_capture_without_touching_the_draft(self):
        self.dialog.notebook.set_current_page(1)
        self.pump()
        self.dialog.remember_desk()
        self.assertEqual(self.backend.capture_calls, [])
        self.assertIn(
            "active workspace only",
            self.dialog._pages[1].result.get_text(),
        )
        self.assertEqual(self.dialog._recipes, {0: [ALL]})
        self.assertFalse(self.dialog._dirty)
        self.backend.save.assert_not_called()

    def test_cancel_shows_the_preview_and_leaves_the_draft_alone(self):
        self.backend.capture_result = ((ALL, NEW), 2)
        seen = {}
        with self.preview(self.gtk.ResponseType.CANCEL, seen):
            self.dialog.remember_btn.clicked()
            self.wait_capture()

        self.assertEqual(seen["proposals"], (NEW,))
        self.assertEqual(seen["skipped"], 2)
        self.assertEqual(seen["kept"], 1)
        self.assertEqual(len(seen["rows"]), 1)
        self.assertEqual(self.dialog._recipes, {0: [ALL]})
        self.assertFalse(self.dialog._dirty)
        self.assertFalse(self.dialog.save_btn.get_sensitive())
        self.backend.save.assert_not_called()

    def test_accept_merges_only_new_targets_and_keeps_unsaved_edits(self):
        edited = replace(ALL, title="Project A", resource="/tmp/project-a")
        self.dialog._recipes[0][0] = edited
        self.dialog._update_dirty()
        self.assertTrue(self.dialog._dirty)

        duplicate = recipes.Slot("dp-1", "left", "firefox.desktop", "Firefox")
        self.backend.capture_result = ((duplicate, NEW), 3)
        seen = {}
        with self.preview(self.gtk.ResponseType.OK, seen):
            self.dialog.remember_btn.clicked()
            self.wait_capture()

        self.assertEqual(seen["proposals"], (NEW,))
        self.assertEqual(seen["skipped"], 3)
        self.assertEqual(seen["kept"], 1)
        self.backend.save.assert_not_called()
        self.assertEqual(
            self.dialog._recipes[0],
            [edited, NEW],
        )
        self.assertTrue(self.dialog._dirty)
        self.assertTrue(self.dialog.save_btn.get_sensitive())
        self.assertEqual(self.dialog.dirty_label.get_text(), "Unsaved changes")
        self.assertEqual(len(self.dialog._pages[0].assignments.get_children()), 2)
        self.assertIn(
            "Remembered 1 assignment(s)",
            self.dialog._pages[0].result.get_text(),
        )

        self.assertTrue(self.dialog.save())
        self.backend.save.assert_called_once_with({0: [edited, NEW]})
        self.assertFalse(self.dialog._dirty)
        self.assertFalse(self.dialog.save_btn.get_sensitive())

    def test_empty_capture_reports_skips_without_a_preview(self):
        self.backend.capture_result = ((), 4)
        with mock.patch.object(
            self.mod._CapturePreviewDialog, "run",
            return_value=self.gtk.ResponseType.OK,
        ) as run:
            self.dialog.remember_btn.clicked()
            self.wait_capture()
            run.assert_not_called()

        result = self.dialog._pages[0].result.get_text()
        self.assertIn("No matching windows were found", result)
        self.assertIn("Skipped windows: 4", result)
        self.assertEqual(self.dialog._recipes, {0: [ALL]})
        self.assertFalse(self.dialog._dirty)
        self.backend.save.assert_not_called()

    def test_switching_tabs_discards_the_worker_answer(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.backend.capture_gate = gate
        self.backend.capture_result = ((NEW,), 0)
        calls = []
        original = self.dialog._capture_done

        def spy(*args):
            calls.append(args)
            return original(*args)

        self.dialog._capture_done = spy
        with mock.patch.object(
            self.mod._CapturePreviewDialog, "run",
            return_value=self.gtk.ResponseType.OK,
        ) as preview:
            self.dialog.remember_btn.clicked()
            self.assertTrue(self.dialog._capturing)
            self.dialog.notebook.set_current_page(1)
            self.pump()
            self.assertFalse(self.dialog._capturing)
            gate.set()
            self.wait_idle_call(calls)
            preview.assert_not_called()

        self.assertEqual(self.dialog._recipes, {0: [ALL]})
        self.backend.save.assert_not_called()

    def test_closing_discards_the_worker_answer(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.backend.capture_gate = gate
        self.backend.capture_result = ((NEW,), 1)
        calls = []
        original = self.dialog._capture_done

        def spy(*args):
            calls.append(args)
            return original(*args)

        self.dialog._capture_done = spy
        with mock.patch.object(
            self.mod._CapturePreviewDialog, "run",
            return_value=self.gtk.ResponseType.OK,
        ) as preview:
            self.dialog.remember_btn.clicked()
            self.assertTrue(self.dialog._capturing)
            self.dialog.destroy()
            self.pump()
            gate.set()
            self.wait_idle_call(calls)
            preview.assert_not_called()

        self.assertEqual(self.dialog._recipes, {0: [ALL]})
        self.backend.save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
