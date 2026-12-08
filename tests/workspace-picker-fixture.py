#!/usr/bin/env python3
"""Workspace picker gate: drafts, persistence, Start/Configure (private Xvfb)."""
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
CONF = "[zones]\nmain = 0, 0, 1, 1\n"


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private display")
class WorkspacePickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        if not Gtk.init_check()[0]:
            raise unittest.SkipTest("GTK cannot open a display")
        spec = importlib.util.spec_from_file_location(
            "workspace_picker_editor", ROOT / "zone-editor.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "zones.conf"
        self.path.write_text(CONF, encoding="utf-8")
        self.enterContext(patch.object(self.mod, "desktops_count", return_value=3))
        self.enterContext(patch.object(self.mod.zt, "monitor_outputs", return_value=[("TEST-1", (0, 0, 1280, 800))]))
        self.enterContext(patch.object(self.mod.Editor, "workspace_hint", return_value=""))
        self.backend = SimpleNamespace(current=lambda: 0, load=lambda: {0: [
            SimpleNamespace(zone="main", output="TEST-1", app="a.desktop")]})
        self.enterContext(patch.object(self.mod.Editor, "_this_desk_backend", return_value=self.backend))
        self.before = self.xprop()
        self.ed = self.mod.Editor(str(self.path))
        self.addCleanup(self.ed.destroy)
        self.ed.show_all()

    def xprop(self):
        return self.mod.subprocess.check_output(
            ["xprop", "-root", "_NET_CURRENT_DESKTOP"], text=True).strip()

    def test_per_workspace_drafts_persistence_and_actions(self):
        ed = self.ed
        self.assertIsNone(ed.edit_workspace)
        self.assertTrue(ed.this_desk_start_btn.get_sensitive())
        combo = ed.workspace_edit_combo
        for mode in (0, 1, None):
            self.assertTrue(ed.select_edit_workspace(mode))
        active = {m: (ed.select_edit_workspace(m), combo.get_active())[1] for m in (None, 0, 1)}
        self.assertEqual(len(set(active.values())), 3)
        for mode in (0, None, 1):
            combo.set_active(active[mode])
            self.assertEqual(ed.edit_workspace, mode)
        self.assertTrue(ed.select_edit_workspace(0))
        ed.zones[0].w = 0.4
        ed.zones[0].x = 0.25
        ed.set_dirty(True)
        self.assertTrue(ed.on_save())
        name = self.mod.load_workspace_map(str(self.path))[1]
        profile = Path(self.mod.profile_path(name, str(self.path)))
        before = profile.read_bytes()
        self.assertTrue(ed.select_edit_workspace(1))
        if not ed.zones:
            ed.on_add()
        ed.zones[0].w = 0.4
        ed.zones[0].x = 0.5
        ed.set_dirty(True)
        self.assertTrue(ed.on_save())
        after = self.mod.load_workspace_map(str(self.path))
        self.assertEqual((set(after), after[1]), ({1, 2}, name))
        self.assertEqual(profile.read_bytes(), before)
        shared = {z.name: (z.x, z.y, z.w, z.h) for z in self.mod.load_zones(str(self.path))}
        self.assertEqual(shared, {"main": (0.0, 0.0, 1.0, 1.0)})
        ed.zones[0].x = 0.6
        ed.set_dirty(True)
        self.assertFalse(ed.select_edit_workspace(None))
        self.assertEqual(ed.edit_workspace, 1)
        ed.zones[0].x = 0.5
        ed.set_dirty(False)
        self.assertTrue(ed.select_edit_workspace(None)); self.assertEqual(ed.zones[0].x, 0.0)
        self.assertTrue(ed.select_edit_workspace(0)); self.assertEqual(ed.zones[0].x, 0.25)
        self.assertTrue(ed.select_edit_workspace(1)); self.assertEqual(ed.zones[0].x, 0.5)
        self.assertFalse(ed.this_desk_start_btn.get_sensitive())
        calls = []
        ui = SimpleNamespace(show=lambda *a, **k: calls.append((a, k)))
        live = SimpleNamespace(Backend=lambda _conf: self.backend)
        with patch.dict(sys.modules, {"zone_workspace_start_ui": ui,
                                      "zone_workspace_start_live": live}):
            ed.this_desk_configure_btn.clicked()
        self.assertEqual(len(calls), 1)
        args, kwargs = calls[0]
        self.assertEqual(args[3], 0)
        self.assertEqual(kwargs.get("initial_workspace"), 1)
        self.assertEqual(self.xprop(), self.before)


if __name__ == "__main__":
    unittest.main()
