#!/usr/bin/env python3
"""Saved application labels on the editor canvas (private Xvfb).

Two workspaces and two monitors stand in for the saved recipes: the canvas must
show the assigned app of the selected workspace and output without a Preview
click, without borrowing a label from another desk, output, or window title.
Applications are never launched and the config is never saved.
"""
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from zone_workspace_start import Slot  # noqa: E402

CONF = "[zones]\nleft = 0, 0, 0.5, 1\nright = 0.5, 0, 0.5, 1\n"


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private display")
class EditorAssignmentLabelsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        if not Gtk.init_check()[0]:
            raise unittest.SkipTest("GTK cannot open a display")
        cls.Gtk = Gtk
        spec = importlib.util.spec_from_file_location(
            "assignment_labels_editor", ROOT / "zone-editor.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "zones.conf"
        self.path.write_text(CONF, encoding="utf-8")
        self.enterContext(patch.object(self.mod, "desktops_count", return_value=2))
        self.enterContext(patch.object(
            self.mod.zt, "monitor_outputs",
            return_value=[("MON-A", (0, 0, 1280, 800)),
                          ("MON-B", (1280, 0, 1280, 800))]))
        self.enterContext(patch.object(self.mod.Editor, "workspace_hint", return_value=""))
        output = {
            "MON-A": {"left": (0, 0, 640, 800), "right": (640, 0, 640, 800)},
            "MON-B": {"left": (1280, 0, 640, 800), "right": (1920, 0, 640, 800)},
        }
        self.recipes = {
            0: [
                Slot("MON-A", "left", "demo.desktop", "Demo"),
                Slot("MON-A", "right", "editor.desktop", "TextEditor"),
                Slot("MON-B", "right", "mail.desktop", "Mail"),
            ],
            1: [
                Slot("MON-A", "right", "mail.desktop", "Mail"),
                Slot("MON-B", "left", "unknown.desktop", "Unknown"),
            ],
        }
        self.backend = SimpleNamespace(
            current=lambda: 0,
            apps=lambda: [("demo.desktop", "Demo", "Demo"),
                          ("editor.desktop", "Text Editor", "TextEditor"),
                          ("mail.desktop", "Mail", "Mail")],
            outputs=lambda _workspace: output,
            load=lambda *a, **k: self.recipes,
            launch=lambda *a, **k: self.fail("labels must not launch apps"),
            save=lambda *a, **k: self.fail("labels must not save"))
        self.enterContext(patch.object(
            self.mod.Editor, "_this_desk_backend", return_value=self.backend))
        self.disk = self.path.read_bytes()
        self.ed = self.mod.Editor(str(self.path))
        self.addCleanup(self.ed.destroy)
        self.ed.show_all()

    def test_selected_desk_and_monitor_scope_the_saved_names(self):
        ed = self.ed
        self.assertIsNone(ed.edit_workspace)
        self.assertEqual(ed.current_monitor, "MON-A")
        self.assertEqual(
            ed.this_desk_assignment_labels(),
            {"left": "Demo", "right": "Text Editor"},
        )

        ed.show_monitor("MON-B")
        self.assertEqual(ed.this_desk_assignment_labels(), {"right": "Mail"})

        self.assertTrue(ed.select_edit_workspace(1))
        self.assertEqual(ed.current_monitor, "MON-B")
        self.assertEqual(
            ed.this_desk_assignment_labels(), {"left": "unknown.desktop"})

        ed.show_monitor("MON-A")
        self.assertEqual(ed.this_desk_assignment_labels(), {"right": "Mail"})
        self.assertEqual(self.path.read_bytes(), self.disk)

    def test_applications_sync_updates_the_labels_without_saving(self):
        ed = self.ed
        self.assertEqual(ed.this_desk_assignment_labels(), {"left": "Demo", "right": "Text Editor"})
        ui = SimpleNamespace(show=lambda *a, **k: self.recipes.__setitem__(0, [
            Slot("MON-A", "left", "mail.desktop", "Mail"),
            Slot("MON-A", "right", "editor.desktop", "TextEditor"),
            Slot("MON-B", "right", "demo.desktop", "Demo"),
        ]))
        live = SimpleNamespace(Backend=lambda _conf: self.backend)
        with patch.dict(sys.modules, {
                "zone_workspace_start_ui": ui,
                "zone_workspace_start_live": live,
        }):
            ed.on_workspace_start()
        self.assertEqual(
            ed.this_desk_assignment_labels(),
            {"left": "Mail", "right": "Text Editor"},
        )
        self.assertEqual(self.path.read_bytes(), self.disk)

    def test_preview_stays_extra_while_base_labels_need_no_toggle(self):
        ed = self.ed
        self.assertFalse(ed.this_desk_preview_btn.get_active())
        self.assertEqual(ed.this_desk_preview, {})
        base = ed.this_desk_assignment_labels()
        self.assertEqual(base, {"left": "Demo", "right": "Text Editor"})
        self.assertEqual(ed.canvas.zone_apps(), base)

        ed.this_desk_preview_btn.set_active(True)
        self.assertEqual(ed.this_desk_preview, base)
        ed.this_desk_preview = {"left": "Live detail"}
        self.assertEqual(
            ed.canvas.zone_apps(),
            {"left": "Live detail", "right": "Text Editor"},
        )
        ed.this_desk_preview_btn.set_active(False)
        self.assertEqual(ed.this_desk_preview, {})
        self.assertEqual(ed.canvas.zone_apps(), base)
        self.assertEqual(self.path.read_bytes(), self.disk)

    def test_desktop_overlay_gets_no_assignment_labels(self):
        ed = self.ed
        self.assertEqual(ed.canvas.zone_apps(), {"left": "Demo", "right": "Text Editor"})
        desktop = self.mod.Canvas(ed, desktop=True)
        self.addCleanup(desktop.destroy)
        self.assertEqual(desktop.zone_apps(), {})

    def test_draft_geometry_survives_monitor_switches(self):
        ed = self.ed
        zone = ed.zones[0]
        before = (zone.x, zone.y, zone.w, zone.h)
        ed.show_monitor("MON-B")
        ed.show_monitor("MON-A")
        after = (ed.zones[0].x, ed.zones[0].y, ed.zones[0].w, ed.zones[0].h)
        self.assertEqual(after, before)
        self.assertEqual(
            ed.this_desk_assignment_labels(),
            {"left": "Demo", "right": "Text Editor"},
        )
        self.assertEqual(self.path.read_bytes(), self.disk)

    def test_narrow_zone_ellipsizes_the_assigned_name(self):
        if self.mod.cairo is None:
            self.skipTest("pycairo is not installed")
        ed = self.ed
        surface = self.mod.cairo.ImageSurface(
            self.mod.cairo.FORMAT_ARGB32, 80, 80)
        cr = self.mod.cairo.Context(surface)
        layouts = []
        fake_pango_cairo = SimpleNamespace(
            show_layout=lambda _cr, layout: layouts.append(layout))
        with patch.object(self.mod, "PangoCairo", fake_pango_cairo):
            ed.canvas.draw_label(
                cr, ed.zones[0], 0, 0, 60, 60, "A very long application name")
        self.assertEqual(
            [layout.get_text() for layout in layouts],
            [ed.zones[0].name, "A very long application name"],
        )
        app_layout = layouts[1]
        self.assertEqual(
            app_layout.get_ellipsize(), self.mod.Pango.EllipsizeMode.END)
        self.assertLessEqual(
            app_layout.get_width(), 48 * self.mod.Pango.SCALE)


if __name__ == "__main__":
    unittest.main()
