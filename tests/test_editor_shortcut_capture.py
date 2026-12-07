"""Editor-local accelerator regression tests, run on a private Xvfb display."""

import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CONFIG = """[zones]
main = 0, 0, .49, 1
notes = .5, 0, .5, 1

[zones:TEST-2]
main = 0, 0, .60, 1
aux = .60, 0, .4, 1

[zones:OLD]
archive = 0, 0, 1, 1

[keys]
main = <Super><Alt>1
notes = <Super><Alt>2
aux = <Control>8
archive = <Super><Alt>3
"""


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private Xvfb display")
class ShortcutCaptureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import gi

            gi.require_version("Gtk", "3.0")
            from gi.repository import GLib, Gtk
        except (ImportError, ValueError):
            raise unittest.SkipTest("GTK 3 is not available") from None
        ready, _ = Gtk.init_check()
        if not ready:
            raise unittest.SkipTest("GTK cannot open the test display")
        cls.gtk = Gtk
        cls.glib = GLib
        spec = importlib.util.spec_from_file_location("shortcut_test_editor", ROOT / "zone-editor.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.conf = Path(fixture.name) / "zones.conf"
        self.conf.write_text(CONFIG, encoding="utf-8")
        self.enterContext(patch.object(self.mod, "_", lambda text: text))
        self.enterContext(patch.object(self.mod.zt, "monitor_outputs", return_value=[
            ("TEST-1", (0, 0, 1280, 800)), ("TEST-2", (1280, 0, 1280, 800)),
        ]))
        self.enterContext(patch.object(self.mod.Editor, "workspace_hint", return_value=""))
        self.ed = self.mod.Editor(str(self.conf))
        self.addCleanup(self.ed.destroy)
        self.ed.show_all()
        self.ed.select(0)

    def bindings(self, name):
        return [z.binding for zones in self.ed._all_drafts().values() for z in zones if z.name == name]

    def test_parser_rejects_unmodified_or_unknown_keys(self):
        for display in ("banana!", "5", "<Shift>5", "<Control>", "<Control>8>", "<Control><>8", None):
            with self.subTest(display=display):
                self.assertFalse(self.ed.apply_shortcut(display))
        self.assertFalse(self.ed.dirty)
        self.assertEqual(self.bindings("main"), ["<Super><Alt>1"] * 2)

    def test_conflicts_on_selected_and_disconnected_monitor(self):
        for display in ("<Alt><Super>2", "<Alt><Super>3", "<Primary>8"):
            with self.subTest(display=display):
                self.assertFalse(self.ed.apply_shortcut(display))
        self.assertFalse(self.ed.dirty)
        self.assertEqual(self.conf.read_text(encoding="utf-8"), CONFIG)

    def test_same_name_is_not_a_conflict_and_updates_all_copies(self):
        self.assertTrue(self.ed.apply_shortcut("<Alt><Super>1"))
        self.assertTrue(self.ed.apply_shortcut("<Alt><Super>9"))
        self.assertEqual(len(set(self.bindings("main"))), 1)
        self.assertEqual(len(self.bindings("main")), 2)
        self.assertTrue(self.bindings("main")[0].endswith("9"))
        self.assertTrue(self.ed.dirty)
        self.assertEqual(self.conf.read_text(encoding="utf-8"), CONFIG)

    def test_explicit_clear_propagates_only_selected_binding(self):
        self.assertTrue(self.ed.apply_shortcut(""))
        self.assertEqual(self.bindings("main"), ["", ""])
        self.assertEqual(self.bindings("notes"), ["<Super><Alt>2"])
        self.assertEqual(self.bindings("archive"), ["<Super><Alt>3"])
        self.assertEqual(self.conf.read_text(encoding="utf-8"), CONFIG)

    def test_cancel_dialog_does_not_mutate_draft(self):
        seen = []

        def cancel():
            dialogs = [w for w in self.gtk.Window.list_toplevels()
                       if isinstance(w, self.gtk.Dialog) and w.get_visible()]
            if not dialogs:
                return True
            seen.append(dialogs[0].get_title())
            dialogs[0].response(self.gtk.ResponseType.CANCEL)
            return False

        tick = self.glib.timeout_add(35, cancel)
        try:
            self.ed.on_record_shortcut()
        finally:
            if not seen:
                self.glib.source_remove(tick)
        self.assertTrue(seen, "capture must open a modal dialog")
        self.assertFalse(self.ed.dirty)
        self.assertEqual(self.conf.read_text(encoding="utf-8"), CONFIG)

    def test_keyboard_recording_reports_conflict_and_confirms_without_saving(self):
        seen = {}
        gdk = self.mod.Gdk

        def send(dialog, key, mods):
            ev = gdk.Event.new(gdk.EventType.KEY_PRESS)
            ev.window = dialog.get_window()
            ev.keyval = key
            ev.state = mods
            ev.send_event = True
            return dialog.emit("key-press-event", ev)

        def capture():
            dialogs = [w for w in self.gtk.Window.list_toplevels()
                       if isinstance(w, self.gtk.Dialog) and w.get_visible()]
            if not dialogs:
                return True
            dialog = dialogs[0]
            try:
                self.assertFalse(send(dialog, gdk.KEY_Tab, gdk.ModifierType(0)))
                confirm = dialog.get_widget_for_response(self.gtk.ResponseType.OK)
                self.assertFalse(confirm.get_sensitive())
                # An X11 Super press can arrive as Mod4, not as the virtual Super mask.
                mods = gdk.ModifierType.MOD1_MASK | gdk.ModifierType.MOD4_MASK
                self.assertTrue(send(dialog, gdk.KEY_2, mods))
                self.assertFalse(confirm.get_sensitive())
                self.assertTrue(send(dialog, gdk.KEY_9, mods))
                self.assertTrue(confirm.get_sensitive())
                self.assertFalse(self.ed.dirty)
                seen["confirmed"] = True
                dialog.response(self.gtk.ResponseType.OK)
            except Exception as error:
                seen["error"] = error
                dialog.response(self.gtk.ResponseType.CANCEL)
            return False

        tick = self.glib.timeout_add(35, capture)
        try:
            self.ed.on_record_shortcut()
        finally:
            if not seen:
                self.glib.source_remove(tick)
        if "error" in seen:
            raise seen["error"]
        self.assertTrue(seen.get("confirmed"))
        self.assertTrue(self.ed.dirty)
        self.assertTrue(self.bindings("main")[0].endswith("9"))
        self.assertEqual(self.conf.read_text(encoding="utf-8"), CONFIG)
