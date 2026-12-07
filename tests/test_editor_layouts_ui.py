"""Regression tests for the layout chooser, on a disposable X11 display."""

import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
CONFIG = "[zones]\nmain = 0, 0, .49, 1\nnotes = .5, 0, .5, 1\n[keys]\nmain = <Super><Alt>1\n"


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private Xvfb display")
class LayoutsUITests(unittest.TestCase):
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
        spec = importlib.util.spec_from_file_location("layouts_test_editor", ROOT / "zone-editor.py")
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def setUp(self):
        previous = self.gtk.Settings.get_default().get_property("gtk-enable-animations")
        settings = self.gtk.Settings.get_default()
        settings.set_property("gtk-enable-animations", False)
        self.addCleanup(settings.set_property, "gtk-enable-animations", previous)
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.conf = Path(fixture.name) / "zones.conf"
        self.conf.write_text(CONFIG, encoding="utf-8")
        self.enterContext(patch.object(self.mod, "_", lambda text: text))
        self.enterContext(patch.object(self.mod.zt, "monitor_outputs", return_value=[
            ("TEST-1", (0, 0, 1280, 800)),
        ]))
        self.enterContext(patch.object(self.mod.Editor, "workspace_hint", return_value=""))
        self.ed = self.mod.Editor(str(self.conf))
        self.addCleanup(self.close)
        self.ed.show_all()
        self.pump()

    def close(self):
        self.ed.destroy()
        self.pump()

    def pump(self):
        while self.gtk.events_pending():
            self.gtk.main_iteration()

    def descendants(self, widget):
        yield widget
        if isinstance(widget, self.gtk.Container):
            for child in widget.get_children():
                yield from self.descendants(child)

    def choose_tab(self, index):
        self.ed.layouts_btn.set_active(True)
        self.ed.layouts_book.set_current_page(index)
        self.pump()

    def test_single_chooser_with_three_pages(self):
        self.assertEqual(self.ed.layouts_btn.get_label(), "Layouts")
        self.assertIs(self.ed.layouts_btn.get_popover(), self.ed.layouts_pop)
        self.assertFalse(self.ed.save_btn.get_sensitive())
        book = self.ed.layouts_book
        self.assertEqual(
            [book.get_tab_label_text(book.get_nth_page(i)) for i in range(book.get_n_pages())],
            ["Templates", "Profiles", "Gallery"],
        )
        self.choose_tab(0)
        self.assertTrue(self.ed.layouts_pop.get_mapped())

    def test_template_changes_draft_not_file(self):
        self.choose_tab(0)
        page = self.ed.layouts_book.get_nth_page(0)
        tiles = [w for w in self.descendants(page) if isinstance(w, self.gtk.Button)]
        self.assertEqual(len(tiles), 6)
        tile = next(w for w in tiles if any(
            isinstance(child, self.gtk.Label) and child.get_label() == "2 × 2"
            for child in self.descendants(w)
        ))
        tile.clicked()
        self.pump()
        self.assertEqual(len(self.ed.zones), 4)
        self.assertTrue(self.ed.save_btn.get_sensitive())
        self.assertFalse(self.ed.layouts_pop.get_visible())
        self.assertEqual(self.conf.read_text(encoding="utf-8"), CONFIG)

    def test_profile_bindings_appear_only_in_profiles(self):
        self.choose_tab(1)
        profile_names = {w.get_label() for w in self.descendants(self.ed.prof_box)
                         if isinstance(w, self.gtk.Label)}
        more_names = {w.get_label() for w in self.descendants(self.ed.more_pop)
                      if isinstance(w, self.gtk.Label)}
        self.assertTrue({"Workspace profiles…", "Monitor profiles…"} <= profile_names)
        self.assertFalse({"Workspace profiles…", "Monitor profiles…", "From the gallery…"} & more_names)

    def test_gallery_opens_original_dialog_after_closing_popover(self):
        self.choose_tab(2)
        visible = []
        with patch.object(self.ed, "gallery_dialog",
                          side_effect=lambda: visible.append(self.ed.layouts_pop.get_visible())):
            self.ed.gallery_btn.clicked()
        self.assertEqual(visible, [False])
        self.assertEqual(self.conf.read_text(encoding="utf-8"), CONFIG)
