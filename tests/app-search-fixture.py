#!/usr/bin/env python3
"""GS-26 private GTK gate: application search filters without touching recipes."""
import os, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

class Fake:
    def __init__(self, mod):
        self.mod, self.saved, self.started = mod, False, False
    def load(self):
        return {0: [self.mod.workspace_start.Slot("screen", "main", "other.desktop", "Other")]}
    def apps(self):
        return [("org.mozilla.firefox", "Firefox", "Firefox"),
                ("alpha.desktop", "Alpha Firefox", "Alpha"),
                ("other.desktop", "Other", "Other"),
                ("wide.desktop", "Straße", "Straße")]
    def current(self): return 0
    def outputs(self, _workspace): return {"screen": {"main": (0.0, 0.0, 1.0, 1.0)}}
    def open_windows(self, _workspace): return []
    def preview(self, _workspace, slots): return ["ready" for _ in slots]
    def save(self, _recipes):
        self.saved = True
        raise AssertionError("save must not fire")
    def start(self, _workspace, _done, *, restore):
        self.started = True
        raise AssertionError("start must not fire")

@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private display")
class AppSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        if not Gtk.init_check()[0]:
            raise unittest.SkipTest("GTK cannot open a display")
        import zone_workspace_start_ui
        cls.Gtk, cls.mod = Gtk, zone_workspace_start_ui
    def setUp(self):
        self.backend = Fake(self.mod)
        self.dialog = self.mod._WorkspaceStartDialog(None, self.backend, 3, 0)
        self.addCleanup(self.dialog.shut_down)
        self.dialog.show_all()
        self.pump()
        self.page = self.dialog._pages[0]
        self.dialog.select_zone(self.page, "main")
        self.pump()
    def pump(self):
        while self.Gtk.events_pending(): self.Gtk.main_iteration()
    def ids(self):
        return [row[1] for row in self.page.app_combo.get_model()]
    def test_search_ranks_hides_and_preserves_recipe(self):
        page, recipe = self.page, tuple(self.dialog._recipes[0])
        saved, before = tuple(self.dialog._saved[0]), self.ids()
        self.assertEqual(page.app_combo.get_active_id(), "other.desktop")
        page.app_search.set_text("firefox")
        self.pump()
        shown = self.ids()
        self.assertEqual(
            [app for app in shown if app in ("org.mozilla.firefox", "alpha.desktop")],
            ["org.mozilla.firefox", "alpha.desktop"],
        )
        self.assertIn(self.mod.NO_APP, shown)
        self.assertIn("other.desktop", shown)
        self.assertNotIn("wide.desktop", shown)
        self.assertEqual(tuple(self.dialog._recipes[0]), recipe)

        page.app_search.set_text("zzz")
        self.pump()
        shown = set(self.ids())
        self.assertTrue({self.mod.NO_APP, "other.desktop", self.mod.NO_MATCH} <= shown)
        self.assertFalse({"org.mozilla.firefox", "alpha.desktop", "wide.desktop"} & shown)
        self.assertEqual(page.app_combo.get_active_id(), "other.desktop")
        self.assertEqual(tuple(self.dialog._recipes[0]), recipe)
        self.assertEqual(tuple(self.dialog._saved[0]), saved)
        self.assertFalse(self.dialog._dirty)

        page.app_search.set_text("")
        self.pump()
        self.assertEqual(self.ids(), before)
        self.assertEqual(page.app_combo.get_active_id(), "other.desktop")

        page.app_search.set_text("STRASSE")
        self.pump()
        self.assertIn("wide.desktop", self.ids())
        self.assertNotIn("org.mozilla.firefox", self.ids())

        page.app_search.set_text("firefox")
        self.pump()
        page.app_combo.set_active_id("alpha.desktop")
        self.pump()
        self.assertEqual([s.app for s in self.dialog._recipes[0] if s.zone == "main"],
                         ["alpha.desktop"])
        self.assertEqual(tuple(self.dialog._saved[0]), saved)
        self.assertFalse(self.backend.saved or self.backend.started)

if __name__ == "__main__":
    unittest.main()
