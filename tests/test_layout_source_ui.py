import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,os.getcwd())
ROOT = Path(__file__).resolve().parents[1]
BASE="[zones]\na=0,0,.5,1\nb=.5,0,.5,1\n[zones:OLD]\na=0,0,1,1\n[workspaces]\n1=desk\n[monitors]\nHDMI-1=screen\n"
PROFILE="[zones]\na=0,0,1,1\n"


@unittest.skipUnless(os.environ.get("DISPLAY"), "run with private Xvfb")
class GtkSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import gi
            gi.require_version("Gtk", "3.0")
            from gi.repository import Gtk
        except (ImportError, ValueError):
            raise unittest.SkipTest("GTK3 is not available") from None
        ready, _ = Gtk.init_check()
        if not ready:
            raise unittest.SkipTest("GTK cannot open the display")
        sp = importlib.util.spec_from_file_location("source_editor", ROOT / "zone-editor.py")
        cls.module = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(cls.module)
        cls.gtk = Gtk

    def setUp(self):
        f=tempfile.TemporaryDirectory()
        self.addCleanup(f.cleanup)
        r=Path(f.name)
        (r/"templates").mkdir()
        for name in ("screen","desk"):
            (r/"templates"/(name+".conf")).write_text(PROFILE)
        self.path=r/"zones.conf"
        self.path.write_text(BASE)
        self.enterContext(patch.object(self.module.zt,"monitor_outputs",return_value=[
            ("HDMI-1",(0,0,1280,800)),("eDP-1",(1280,0,1280,800))]))
        self.enterContext(patch.object(self.module.zt,"current_workspace",return_value=0))
        self.enterContext(patch.object(self.module.zt,"current_workspace_or_first",return_value=0))
        self.e=self.module.Editor(str(self.path))
        self.addCleanup(self.e.destroy)
        self.e.show_all()
        while self.gtk.events_pending():
            self.gtk.main_iteration()

    def test_visible_and_persistent_saved_source_and_independent_draft_marker(self):
        e=self.e
        self.assertTrue(e.saved_layout_label.get_visible())
        self.assertIn("screen",e.saved_layout_label.get_text())
        self.assertFalse(e.draft_label.get_visible())
        e.set_dirty(True)
        e.set_status("Independent status message")
        self.assertIn("screen",e.saved_layout_label.get_text())
        self.assertTrue(e.draft_label.get_visible())
        self.assertEqual(self.path.read_text(),BASE)

    def test_monitor_switch_reads_workspace_source(self):
        self.e.show_monitor("eDP-1")
        self.assertIn("desk",self.e.saved_layout_label.get_text())
        self.assertNotIn("screen",self.e.saved_layout_label.get_text())

    def test_offline_output_does_not_claim_profile_applied(self):
        self.e.show_monitor("OLD")
        self.assertNotIn("desk",self.e.saved_layout_label.get_text())

if __name__=="__main__":
    unittest.main(verbosity=2)
