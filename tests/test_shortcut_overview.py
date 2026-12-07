"""The saved-shortcuts overview and the read-only `setup-hotkeys.py --list`.

Two promises are held here:

* `--list` may read the saved plan and muffin's native bindings, but it must never
  reset an entry, rewrite `custom-list` or otherwise mutate Cinnamon — the
  mutation belongs to the apply path alone;
* the editor's overview under More > Shortcuts describes the **saved** file (never
  the canvas draft), shows names and bindings without commands, and reports only
  duplicate GridSnap bindings and muffin's native `push-tile-*` move collisions,
  without claiming that the conflict list is exhaustive.

The overview widget tests run on a private Xvfb display; the `--list` and data
tests need neither GTK nor a desktop.

Running:
    python3 tests/test_shortcut_overview.py
    python3 -m unittest discover -s tests -v
"""

import importlib.util
import io
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

try:
    import i18n_env  # noqa: F401  (tests run in the source language)
except ImportError:  # launched as `python3 -m unittest tests.<module>`
    from tests import i18n_env  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
SETUP_HOTKEYS = ROOT / "setup-hotkeys.py"

CONFIG = """[zones]
main = 0, 0, .49, 1
notes = .5, 0, .5, 1

[keys]
main = <Super><Alt>1
notes = <Super><Alt>1
"""


def load_setup_hotkeys(name="setup_hotkeys_overview_test"):
    spec = importlib.util.spec_from_file_location(name, SETUP_HOTKEYS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DuplicateBindingsTest(unittest.TestCase):
    """`duplicate_bindings` is read-only data, not a second planner."""

    def setUp(self):
        self.mod = load_setup_hotkeys()

    def test_reports_bindings_shared_by_several_shortcuts(self):
        items = [
            ("main", "<Super><Alt>1", "cmd-main"),
            ("notes", "<Super><Alt>1", "cmd-notes"),
            ("move left", "<Super>Left", "cmd-left"),
        ]
        self.assertEqual(
            self.mod.duplicate_bindings(items),
            [("<Super><Alt>1", ["main", "notes"])],
        )

    def test_unique_or_empty_bindings_are_not_duplicates(self):
        items = [
            ("main", "<Super><Alt>1", "cmd-main"),
            ("notes", "", "cmd-notes"),
            ("empty too", "", "cmd-empty"),
        ]
        self.assertEqual(self.mod.duplicate_bindings(items), [])


class ListIsReadOnlyTest(unittest.TestCase):
    """`--list` shows the plan and cannot reach a mutating code path."""

    def setUp(self):
        self.mod = load_setup_hotkeys()
        self.items = [
            ("main", "<Super><Alt>1", "python3 zone-tiler.py apply main --quiet"),
        ]

    def test_list_never_drops_entries_or_writes_settings(self):
        mod = self.mod
        with mock.patch.object(mod, "planned", return_value=self.items), \
                mock.patch.object(
                    mod, "drop_owned",
                    side_effect=AssertionError("--list called drop_owned"),
                ), \
                mock.patch.object(
                    mod, "conflicts_with_push_tile", return_value=[],
                ), \
                mock.patch.object(
                    mod, "gs",
                    side_effect=AssertionError("--list wrote a gsettings key"),
                ), \
                mock.patch.object(
                    mod, "gs_reset",
                    side_effect=AssertionError("--list reset a gsettings key"),
                ), \
                mock.patch.object(
                    mod.subprocess, "run",
                    side_effect=AssertionError("--list ran a command"),
                ), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out, \
                mock.patch("sys.stderr", new_callable=io.StringIO), \
                mock.patch.object(sys, "argv", ["setup-hotkeys.py", "--list"]):
            self.assertIsNone(mod.main())
        text = out.getvalue()
        self.assertIn("<Super><Alt>1", text)
        self.assertIn("main", text)

    def test_apply_path_still_drops_our_entries(self):
        mod = self.mod
        dropped = []

        def drop(ids):
            dropped.append(list(ids))
            return ["custom1"]

        with mock.patch.object(mod, "planned", return_value=self.items), \
                mock.patch.object(
                    mod, "custom_ids", return_value=["custom0", "foreign"],
                ), \
                mock.patch.object(mod, "drop_owned", side_effect=drop), \
                mock.patch.object(mod, "next_ids", return_value=["custom1"]), \
                mock.patch.object(mod, "gs"), \
                mock.patch.object(mod, "set_custom_list"), \
                mock.patch.object(
                    mod, "conflicts_with_push_tile", return_value=[],
                ), \
                mock.patch("sys.stdout", new_callable=io.StringIO), \
                mock.patch("sys.stderr", new_callable=io.StringIO), \
                mock.patch.object(sys, "argv", ["setup-hotkeys.py"]):
            self.assertEqual(mod.main(), 0)
        self.assertEqual(dropped, [["custom0", "foreign"]])


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private Xvfb display")
class ShortcutsOverviewUITest(unittest.TestCase):
    """The dialog under More > Shortcuts, built without opening a modal loop."""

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
        spec = importlib.util.spec_from_file_location(
            "shortcut_overview_test_editor", ROOT / "zone-editor.py"
        )
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def setUp(self):
        settings = self.gtk.Settings.get_default()
        previous = settings.get_property("gtk-enable-animations")
        settings.set_property("gtk-enable-animations", False)
        self.addCleanup(settings.set_property, "gtk-enable-animations", previous)
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.conf = Path(fixture.name) / "zones.conf"
        self.conf.write_text(CONFIG, encoding="utf-8")
        self.enterContext(mock.patch.object(self.mod, "_", lambda text: text))
        self.enterContext(mock.patch.object(
            self.mod.zt, "monitor_outputs",
            return_value=[("TEST-1", (0, 0, 1280, 800))],
        ))
        self.enterContext(mock.patch.object(
            self.mod.Editor, "workspace_hint", return_value="",
        ))
        self.ed = self.mod.Editor(str(self.conf))
        self.addCleanup(self.ed.destroy)
        self.ed.show_all()
        self.pump()
        # The real plan from the saved file; only muffin's native read is substituted
        # so the test does not depend on a live gsettings store.
        real = self.mod._setup_hotkeys_module()
        fake = types.SimpleNamespace(
            planned=real.planned,
            duplicate_bindings=real.duplicate_bindings,
            conflicts_with_push_tile=lambda items, native=None: [
                ("left", "<Super>Left"),
            ],
        )
        self.enterContext(mock.patch.object(
            self.mod, "_setup_hotkeys_module", lambda: fake,
        ))

    def pump(self):
        while self.gtk.events_pending():
            self.gtk.main_iteration()

    def descendants(self, widget):
        yield widget
        if isinstance(widget, self.gtk.Container):
            for child in widget.get_children():
                yield from self.descendants(child)

    @staticmethod
    def buffer_text(view):
        buffer = view.get_buffer()
        return buffer.get_text(
            buffer.get_start_iter(), buffer.get_end_iter(), False
        )

    def overview(self):
        with mock.patch.object(
            self.ed, "on_save",
            side_effect=AssertionError("the overview saved the draft"),
        ):
            built = self.ed.build_shortcuts_overview()
        self.assertIsNotNone(built)
        dlg, view = built
        self.addCleanup(dlg.destroy)
        return dlg, view

    def test_more_menu_offers_the_saved_overview(self):
        labels = {
            widget.get_label()
            for widget in self.descendants(self.ed.more_pop)
            if isinstance(widget, self.gtk.Label)
        }
        self.assertIn("Overview of saved shortcuts…", labels)
        self.assertIn("Apply hotkeys in Cinnamon", labels)

    def test_overview_is_read_only_scrollable_and_keyboard_accessible(self):
        dlg, view = self.overview()
        self.assertFalse(view.get_editable())
        self.assertTrue(view.get_can_focus())
        self.assertEqual(view.get_wrap_mode(), self.gtk.WrapMode.WORD)
        self.assertIsInstance(view.get_parent(), self.gtk.ScrolledWindow)
        self.assertIn("saved", dlg.get_title().lower())
        self.assertEqual(self.conf.read_text(encoding="utf-8"), CONFIG)

    def test_overview_shows_names_and_bindings_without_commands(self):
        _dlg, view = self.overview()
        text = self.buffer_text(view)
        self.assertIn("Saved configuration", text)
        self.assertIn("Unsaved changes on the canvas are not included", text)
        self.assertIn("main", text)
        self.assertIn("notes", text)
        self.assertIn("move left", text)
        self.assertNotIn("zone-tiler.py", text)
        self.assertNotIn("apply", text)

    def test_overview_reports_duplicates_and_only_the_two_known_checks(self):
        _dlg, view = self.overview()
        lines = self.buffer_text(view).splitlines()
        index = lines.index("Duplicate GridSnap shortcuts (1)")
        duplicate_line = lines[index + 1]
        self.assertIn("main", duplicate_line)
        self.assertIn("notes", duplicate_line)
        self.assertIn("Muffin native move conflicts (1)", lines)
        self.assertIn("move left", "\n".join(lines))
        footer = "\n".join(lines)
        self.assertIn("Only duplicate GridSnap shortcuts", footer)
        self.assertIn("not an exhaustive conflict report", footer)

    def test_overview_describes_the_file_not_the_canvas_draft(self):
        _dlg, first_view = self.overview()
        first = self.buffer_text(first_view)
        # An unsaved draft with the zones gone must not change the overview.
        self.ed.default_zones = []
        self.ed.zones = []
        self.ed.edited.add("TEST-1")
        _dlg2, second_view = self.overview()
        self.assertEqual(self.buffer_text(second_view), first)
        self.assertIn("Duplicate GridSnap shortcuts (1)", first)
        self.assertEqual(self.conf.read_text(encoding="utf-8"), CONFIG)


if __name__ == "__main__":
    unittest.main(verbosity=2)
