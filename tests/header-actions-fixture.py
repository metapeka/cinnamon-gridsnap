#!/usr/bin/env python3
"""Header actions: quick apps, this-desk preview, quick undo (private Xvfb)."""
import importlib.util, os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from zone_workspace_start import Slot  # noqa: E402

CONF = "[zones]\nmain = 0.0, 0.0, 0.5, 0.5\n"


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private display")
class HeaderActionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        if not Gtk.init_check()[0]:
            raise unittest.SkipTest("GTK cannot open a display")
        cls.Gtk = Gtk
        spec = importlib.util.spec_from_file_location("header_actions_editor", ROOT / "zone-editor.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "zones.conf"
        self.path.write_text(CONF, encoding="utf-8")
        self.enterContext(patch.object(self.mod, "desktops_count", return_value=3))
        self.enterContext(patch.object(self.mod.zt, "monitor_outputs", return_value=[("TEST-1", (0, 0, 1280, 800))]))
        self.enterContext(patch.object(self.mod.Editor, "workspace_hint", return_value=""))
        self.slot = Slot("TEST-1", "main", "demo.desktop", "Demo")
        self.backend = SimpleNamespace(
            current=lambda: 0, apps=lambda: [("demo.desktop", "Demo", "Demo")],
            outputs=lambda _workspace: {"TEST-1": {"main": (0, 0, 640, 400)}},
            load=lambda *a, **k: {0: [], 1: [self.slot]},
            launch=lambda *a, **k: self.fail("read-only preview must not launch"),
            save=lambda *a, **k: self.fail("read-only preview must not save"))
        self.enterContext(patch.object(self.mod.Editor, "_this_desk_backend", return_value=self.backend))
        self.before_xprop = self.xprop()
        self.ed = self.mod.Editor(str(self.path))
        self.addCleanup(self.ed.destroy)
        self.ed.show_all()

    def xprop(self):
        return self.mod.subprocess.check_output(["xprop", "-root", "_NET_CURRENT_DESKTOP"], text=True).strip()

    def test_quick_apps_opens_start_for_selected_workspace(self):
        ed = self.ed
        self.assertIsInstance(ed.quick_apps_btn, self.Gtk.Button)
        self.assertTrue(ed.select_edit_workspace(1))
        calls = []
        ui = SimpleNamespace(show=lambda *a, **k: calls.append((a, k)))
        live = SimpleNamespace(Backend=lambda _conf: self.backend)
        with patch.dict(sys.modules, {"zone_workspace_start_ui": ui, "zone_workspace_start_live": live}):
            ed.quick_apps_btn.clicked()
        self.assertEqual(len(calls), 1)
        args, kwargs = calls[0]
        self.assertEqual(args[3], 0)
        self.assertEqual(kwargs.get("initial_workspace"), 1)
        self.assertEqual(self.backend.current(), 0)
        self.assertEqual(self.xprop(), self.before_xprop)

    def test_preview_toggle_is_header_toggle_readonly_and_painted_on_canvas(self):
        ed = self.ed
        self.assertIsInstance(ed.this_desk_preview_btn, self.Gtk.ToggleButton)
        node = ed.this_desk_preview_btn.get_parent()
        while node is not None:
            self.assertIsNot(node, ed.this_desk_pop)
            node = node.get_parent()
        self.assertTrue(ed.select_edit_workspace(1))
        disk = self.path.read_bytes()
        self.assertFalse(ed.this_desk_preview_btn.get_active())
        self.assertEqual(ed.this_desk_preview, {})
        ed.this_desk_preview_btn.set_active(True)
        self.assertEqual(ed.this_desk_preview, {"main": "Demo"})
        ed.this_desk_preview_btn.set_active(False)
        self.assertEqual(ed.this_desk_preview, {})
        self.assertEqual(self.path.read_bytes(), disk)
        empty = SimpleNamespace(current=lambda: 0, apps=lambda: [], outputs=lambda _workspace: {},
                                load=lambda *a, **k: {}, launch=lambda *a, **k: self.fail("launch"),
                                save=lambda *a, **k: self.fail("save"))
        with patch.object(self.mod.Editor, "_this_desk_backend", return_value=empty):
            bar = self.mod.Editor(str(self.path))
            self.addCleanup(bar.destroy)
            bar.show_all()
            self.assertFalse(bar.this_desk_preview_btn.get_sensitive())
            self.assertEqual(bar.this_desk_preview, {})

    def test_quick_undo_restores_x_without_disk_writes(self):
        ed = self.ed
        self.assertEqual(ed.zones[0].w, 0.5)
        disk = self.path.read_bytes()
        self.assertFalse(ed.quick_undo_btn.get_sensitive())
        zone = ed.zones[0]
        before = (zone.x, zone.y, zone.w, zone.h)
        zone.x = round(zone.x + 0.1, 6)
        after = (zone.x, zone.y, zone.w, zone.h)
        self.assertTrue(ed.drag_history.record(ed.zones, zone, before, after))
        self.assertFalse(ed.quick_undo_btn.get_sensitive())
        ed.repaint_canvases()
        self.assertTrue(ed.quick_undo_btn.get_sensitive())
        ed.quick_undo_btn.clicked()
        self.assertEqual((ed.zones[0].x, ed.zones[0].y, ed.zones[0].w, ed.zones[0].h), before)
        self.assertFalse(ed.quick_undo_btn.get_sensitive())
        self.assertEqual(self.path.read_bytes(), disk)


if __name__ == "__main__":
    unittest.main()
