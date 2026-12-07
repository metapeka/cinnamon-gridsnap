"""Drag feedback lifecycle in GTK; use a disposable Xvfb display."""

import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private Xvfb display")
class DragUITests(unittest.TestCase):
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
            raise unittest.SkipTest("GTK cannot open a display")
        spec = importlib.util.spec_from_file_location("drag_test_editor", ROOT / "zone-editor.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.gtk = Gtk

    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.path = Path(fixture.name) / "zones.conf"
        self.fixture = "[zones]\nmain = .10,.10,.20,.20\nnotes = .50,0,.49,1\n"
        self.path.write_text(self.fixture, encoding="utf-8")
        self.enterContext(patch.object(self.mod.zt, "monitor_outputs", return_value=[
            ("TEST-1", (0, 0, 1600, 1000)), ("TEST-2", (1600, 0, 1280, 800)),
        ]))
        self.enterContext(patch.object(self.mod.Editor, "workspace_hint", return_value=""))
        self.ed = self.mod.Editor(str(self.path))
        self.addCleanup(self.close)
        self.ed.show_all()
        self.ed.select(0)
        self.pump()
        self.canvas = self.ed.canvas

    def close(self):
        self.ed.destroy()
        self.pump()

    def pump(self):
        while self.gtk.events_pending():
            self.gtk.main_iteration()

    def test_feedback_only_while_dragging_and_file_unchanged(self):
        self.canvas.begin_drag(0, "move", set(), 0, 0)
        self.assertIsNone(self.canvas.drag_feedback)
        self.canvas.drag_to(.397, 0)
        guides, _pointer, size = self.canvas.drag_feedback
        self.assertEqual(guides, (("x", .5),))
        self.assertEqual(size, (320, 200))
        self.assertFalse(self.ed.dirty)
        self.canvas.end_drag()
        self.assertIsNone(self.canvas.drag_feedback)
        self.assertTrue(self.ed.dirty)
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.fixture)

    def test_click_and_release_does_not_mark_dirty(self):
        self.canvas.begin_drag(0, "move", set(), 0, 0)
        self.canvas.drag_to(0, 0)
        self.canvas.end_drag()
        self.assertIsNone(self.canvas.drag_feedback)
        self.assertFalse(self.ed.dirty)

    def test_switch_monitor_clears_active_feedback(self):
        self.canvas.begin_drag(0, "move", set(), 0, 0)
        self.canvas.drag_to(.397, 0)
        self.ed.show_monitor("TEST-2")
        self.assertIsNone(self.canvas.drag)
        self.assertIsNone(self.canvas.drag_feedback)

    def test_broken_grab_clears_feedback(self):
        self.canvas.begin_drag(0, "move", set(), 0, 0)
        self.canvas.drag_to(.397, 0)
        self.assertFalse(self.canvas.on_drag_grab_broken(None, None))
        self.assertIsNone(self.canvas.drag_feedback)
