"""Desktop draft editing in GTK; use a disposable Xvfb display.

The desktop edit is the editor's own window and canvas: it works on the
unsaved draft and must not save, spawn the passive live grid, or outlive a
monitor switch.
"""

import importlib.util
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private Xvfb display")
class DesktopDraftUITests(unittest.TestCase):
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
        spec = importlib.util.spec_from_file_location(
            "desktop_test_editor", ROOT / "zone-editor.py"
        )
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.gtk = Gtk

    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.path = Path(fixture.name) / "zones.conf"
        self.fixture = (
            "[zones]\nmain = .10,.10,.20,.20\nnotes = .50,0,.49,1\n"
            "[zones:OLD]\narchive = 0,0,1,1\n"
        )
        self.path.write_text(self.fixture, encoding="utf-8")
        self.original = self.path.read_bytes()
        # The desktop edit must stay in this process: no picker, gsettings or
        # other external command may run.
        self.popen = self.enterContext(patch.object(self.mod.subprocess, "Popen"))
        self.enterContext(patch.object(self.mod.zt, "monitor_outputs", return_value=[
            ("TEST-1", (0, 0, 1600, 1000)), ("TEST-2", (1600, 0, 1280, 800)),
        ]))
        self.enterContext(patch.object(self.mod.Editor, "workspace_hint", return_value=""))
        self.enterContext(patch.object(self.mod, "desktops_count", return_value=2))
        self.ed = self.mod.Editor(str(self.path))
        self.addCleanup(self.close)
        self.ed.show_all()
        self.ed.select(0)
        self.pump()
        self.canvas = self.ed.canvas

    def close(self):
        self.close_desktop()
        self.ed.destroy()
        self.pump()

    def close_desktop(self):
        window = getattr(self.ed, "desktop_window", None)
        close = getattr(self.ed, "close_desktop_edit", None)
        if window is not None and callable(close):
            close()
            self.pump()

    def pump(self):
        while self.gtk.events_pending():
            self.gtk.main_iteration()

    def assert_file_untouched(self):
        self.assertEqual(self.path.read_bytes(), self.original)

    @staticmethod
    def geom(zone):
        return zone.x, zone.y, zone.w, zone.h

    def test_opens_one_window_on_the_shared_unsaved_draft(self):
        self.ed.on_edit_desktop()
        self.pump()
        window = self.ed.desktop_window
        canvas = self.ed.desktop_canvas
        self.assertIsInstance(window, self.gtk.Window)
        self.assertTrue(window.get_visible())
        self.assertIsInstance(canvas, self.mod.Canvas)
        self.assertIs(canvas.editor, self.ed)
        self.assertIs(canvas.editor.zones, self.ed.zones)
        # Asking again reuses the one open window instead of stacking another.
        self.ed.on_edit_desktop()
        self.pump()
        self.assertIs(self.ed.desktop_window, window)
        self.assert_file_untouched()

    def test_close_clears_the_window_and_canvas(self):
        self.ed.on_edit_desktop()
        self.pump()
        self.assertIsNotNone(self.ed.desktop_window)
        self.assertIsNotNone(self.ed.desktop_canvas)
        self.ed.close_desktop_edit()
        self.pump()
        self.assertIsNone(self.ed.desktop_window)
        self.assertIsNone(self.ed.desktop_canvas)
        self.assert_file_untouched()

    def test_header_on_screen_button_opens_overlay_and_overlay_closes_it(self):
        self.assertFalse(self.ed.on_screen_btn.get_active())
        self.ed.on_screen_btn.clicked()
        self.pump()
        self.assertIsNotNone(self.ed.desktop_window)
        self.assertTrue(self.ed.on_screen_btn.get_active())
        before = len(self.ed.zones)
        self.ed.on_add()
        self.pump()
        self.assertTrue(self.ed.dirty)
        self.assertIs(self.ed.desktop_canvas.editor.zones, self.ed.zones)
        # The modal overlay carries the same switch, and it only closes the view.
        self.assertTrue(self.ed.desktop_on_screen_btn.get_active())
        self.ed.desktop_on_screen_btn.clicked()
        self.pump()
        self.assertIsNone(self.ed.desktop_window)
        self.assertFalse(self.ed.on_screen_btn.get_active())
        self.assertEqual(len(self.ed.zones), before + 1)
        self.assertTrue(self.ed.dirty)
        self.assertIs(self.ed.canvas.editor.zones, self.ed.zones)
        self.assert_file_untouched()

    def test_desktop_menu_still_opens_the_window_and_syncs_the_header(self):
        self.ed.desktop_edit_item.clicked()
        self.pump()
        window = self.ed.desktop_window
        self.assertIsNotNone(window)
        self.assertTrue(self.ed.on_screen_btn.get_active())
        self.ed.on_edit_desktop()
        self.pump()
        self.assertIs(self.ed.desktop_window, window)
        self.ed.on_screen_btn.clicked()
        self.pump()
        self.assertIsNone(self.ed.desktop_window)
        self.assertFalse(self.ed.on_screen_btn.get_active())
        self.assert_file_untouched()

    def test_add_zone_to_desktop_draft_does_not_save(self):
        self.ed.on_edit_desktop()
        self.pump()
        before = len(self.ed.zones)
        self.ed.on_add()
        self.pump()
        self.assertEqual(len(self.ed.zones), before + 1)
        self.assertTrue(self.ed.dirty)
        self.assertIs(self.ed.zones, self.ed.desktop_canvas.editor.zones)
        self.assert_file_untouched()

    def test_desktop_canvas_drag_edits_the_draft_without_saving(self):
        self.ed.on_edit_desktop()
        self.pump()
        canvas = self.ed.desktop_canvas
        before = self.ed.zones[0].copy()
        canvas.begin_drag(0, "move", set(), 0, 0)
        canvas.drag_to(.397, 0)
        canvas.end_drag()
        self.assertNotEqual(self.geom(self.ed.zones[0]), self.geom(before))
        self.assertTrue(self.ed.dirty)
        self.assertIs(self.ed.zones[0], canvas.editor.zones[0])
        self.assert_file_untouched()

    def test_undo_drag_restores_the_last_completed_gesture(self):
        self.ed.on_edit_desktop()
        self.pump()
        canvas = self.ed.desktop_canvas
        before = self.ed.zones[0].copy()
        canvas.begin_drag(0, "move", set(), 0, 0)
        canvas.drag_to(.397, 0)
        canvas.end_drag()
        self.assertNotEqual(self.geom(self.ed.zones[0]), self.geom(before))
        self.assertIs(self.ed.undo_drag(), True)
        self.assertEqual(self.geom(self.ed.zones[0]), self.geom(before))
        self.assert_file_untouched()
        self.assertIs(self.ed.undo_drag(), False)

    def test_show_saved_grid_stays_usable_for_the_active_desktop(self):
        # A workspace layout on the canvas (workspace 2) must not disable the passive
        # grid, and the grid must not start using that selected workspace.
        self.assertTrue(self.ed.select_edit_workspace(1))
        self.assertEqual(self.ed.edit_workspace, 1)
        self.assertEqual(self.ed.workspace_edit_combo.get_active(), 2)
        self.assertTrue(self.ed.desktop_grid_item.get_sensitive())
        self.assertEqual(
            self.ed.desktop_grid_item.get_tooltip_text(),
            self.mod._("Shows the saved grid on the active desktop, not the canvas workspace"),
        )
        zones_before = [(zone.name, self.geom(zone)) for zone in self.ed.zones]
        self.popen.reset_mock()
        self.ed.desktop_grid_item.clicked()
        self.pump()
        self.popen.assert_called_once()
        command = self.popen.call_args[0][0]
        self.assertIn("--toggle", command)
        self.assertEqual(command[command.index("--conf") + 1], os.path.abspath(self.path))
        self.assertNotIn("--workspace", command)
        # The selection stays on workspace 2, the canvas and the disk stay untouched.
        self.assertEqual(self.ed.edit_workspace, 1)
        self.assertEqual(self.ed.workspace_edit_combo.get_active(), 2)
        self.assertEqual(
            [(zone.name, self.geom(zone)) for zone in self.ed.zones], zones_before
        )
        self.assert_file_untouched()
        # Controls that do act on the live desktop remain off in workspace editing.
        for name in ("desktop_edit_item", "target_item", "test_item", "hotkeys_item"):
            self.assertFalse(getattr(self.ed, name).get_sensitive(), name)

    def passive_grid_spawns(self):
        """`Popen` calls that toggle the live grid: `zone-picker.py --toggle`.

        Read-only X queries (xprop/xrandr) may legitimately run while the window
        maps — the editor itself asks for the active desktop on focus. Only a
        spawn of the picker would put the saved grid on the desktop.
        """
        spawns = []
        for call in self.popen.call_args_list:
            argv = call.args[0] if call.args else call.kwargs.get("args")
            if not isinstance(argv, (list, tuple)):
                continue
            parts = [str(part) for part in argv]
            if "--toggle" in parts and any(
                part.endswith("zone-picker.py") for part in parts
            ):
                spawns.append(parts)
        return spawns

    def test_desktop_mode_does_not_toggle_the_passive_live_grid(self):
        self.popen.reset_mock()
        self.ed.on_edit_desktop()
        self.pump()
        self.assertEqual(self.passive_grid_spawns(), [])
        self.assert_file_untouched()

    def test_switching_monitor_closes_the_desktop_edit(self):
        self.ed.on_edit_desktop()
        self.pump()
        self.assertIsNotNone(self.ed.desktop_window)
        self.ed.show_monitor("TEST-2")
        self.pump()
        self.assertIsNone(self.ed.desktop_window)
        self.assertIsNone(self.ed.desktop_canvas)
        self.assert_file_untouched()

    def test_escape_cancels_a_gesture_in_progress(self):
        gdk = self.mod.Gdk
        self.ed.on_edit_desktop()
        self.pump()
        canvas = self.ed.desktop_canvas
        before = self.geom(self.ed.zones[0])
        canvas.begin_drag(0, "move", set(), 0, 0)
        canvas.drag_to(.397, 0)
        self.assertNotEqual(self.geom(self.ed.zones[0]), before)
        self.assertTrue(self.ed.on_desktop_key(
            self.ed.desktop_window, SimpleNamespace(keyval=gdk.KEY_Escape, state=0),
        ))
        self.assertIsNone(self.ed.desktop_window)
        self.assertEqual(self.geom(self.ed.zones[0]), before)
        self.assertFalse(self.ed.dirty)
        self.assert_file_untouched()

    def test_ctrl_z_undoes_one_gesture_despite_many_motion_events(self):
        gdk = self.mod.Gdk
        self.ed.on_edit_desktop()
        self.pump()
        before = self.geom(self.ed.zones[0])
        canvas = self.ed.desktop_canvas
        canvas.begin_drag(0, "move", set(), 0, 0)
        for x in (.08, .17, .23, .397):
            canvas.drag_to(x, 0)
        canvas.end_drag()
        self.assertTrue(self.ed.on_desktop_key(
            self.ed.desktop_window,
            SimpleNamespace(keyval=gdk.KEY_z, state=gdk.ModifierType.CONTROL_MASK),
        ))
        self.assertFalse(self.ed.undo_drag())
        self.assertEqual(self.geom(self.ed.zones[0]), before)
        self.assert_file_untouched()

    def test_ctrl_z_in_name_entry_is_not_taken_by_canvas(self):
        gdk = self.mod.Gdk
        self.ed.name_entry.grab_focus()
        with patch.object(self.ed, "get_focus", return_value=self.ed.name_entry):
            with patch.object(self.ed, "undo_drag") as undo:
                self.assertFalse(self.ed.on_key(
                    self.ed, SimpleNamespace(keyval=gdk.KEY_z, state=gdk.ModifierType.CONTROL_MASK),
                ))
                undo.assert_not_called()

    def test_disconnected_output_cannot_open_edit_mode(self):
        self.ed.show_monitor("OLD")
        self.ed.on_edit_desktop()
        self.assertIsNone(self.ed.desktop_window)
        self.assert_file_untouched()

    def test_display_topology_signal_closes_overlay(self):
        self.ed.on_edit_desktop()
        self.pump()
        self.ed.desktop_window.get_screen().emit("monitors-changed")
        self.assertIsNone(self.ed.desktop_window)
        self.assertIsNone(self.ed._desktop_screen_handler)

    def test_second_monitor_uses_its_logical_size(self):
        self.ed.show_monitor("TEST-2")
        with patch.object(self.mod.zt, "monitor_scales", return_value=[1, 2]):
            self.ed.on_edit_desktop()
        self.assertEqual(self.ed.desktop_window.get_default_size(), (640, 400))
        self.assert_file_untouched()
