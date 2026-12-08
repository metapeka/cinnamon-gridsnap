#!/usr/bin/env python3
"""GS-28 independent gate: the editor palette chooser and the workspace tab strip."""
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

import zone_theme  # noqa: E402

CONF = "[zones]\nmain = 0, 0, 1, 1\n"
THEME = "[theme]\npreset = nord\n\n[colors]\naccent = #123456\n"
TINT = 0.22


def contrast(left, right):
    a, b = zone_theme.luminance(left), zone_theme.luminance(right)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def blend(front, back, alpha):
    f, b = zone_theme.rgb(front), zone_theme.rgb(back)
    return zone_theme.hex_of(tuple(alpha * f[i] + (1 - alpha) * b[i] for i in range(3)))


class PaletteGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.conf = self.dir / "zones.conf"
        self.conf.write_text(CONF, encoding="utf-8")
        self.theme_file = self.dir / "theme.conf"
        self.theme_file.write_text(THEME, encoding="utf-8")
        self.before = self.theme_file.read_bytes()

    def test_names_and_default_follows_theme_conf(self):
        self.assertEqual(
            list(zone_theme.EDITOR_PRESETS),
            ["theme-file", "graphite", "nord", "tokyo-night",
             "catppuccin-mocha", "solarized-light"],
        )
        self.assertEqual(
            list(zone_theme.EDITOR_PRESETS.values()),
            ["Theme from file", "Graphite", "Nord", "Tokyo Night",
             "Catppuccin Mocha", "Solarized Light"],
        )
        self.assertEqual(zone_theme.editor_theme_choice(str(self.conf)), "theme-file")
        theme = zone_theme.load_editor_theme(str(self.conf))
        self.assertEqual(theme.colors["accent"], "#123456")
        self.assertEqual(theme.path, str(self.theme_file))
        self.assertEqual(self.theme_file.read_bytes(), self.before)

    def test_named_choices_round_trip(self):
        selection = self.dir / "theme-selection.conf"
        for key in ("nord", "solarized-light"):
            zone_theme.save_editor_theme_choice(str(self.conf), key)
            self.assertEqual(zone_theme.editor_theme_choice(str(self.conf)), key)
            self.assertIn(f"choice = {key}", selection.read_text(encoding="utf-8"))
            theme = zone_theme.load_editor_theme(str(self.conf))
            self.assertEqual(theme.colors, zone_theme.PRESETS[key])
            self.assertEqual(theme.name, key)
            self.assertEqual(self.theme_file.read_bytes(), self.before)
        self.assertFalse((self.dir / "theme-selection.conf.tmp").exists())
        self.assertEqual(
            {path.name for path in self.dir.iterdir()},
            {"zones.conf", "theme.conf", "theme-selection.conf"},
        )

    def test_invalid_choice_is_rejected_and_unknown_falls_back(self):
        before = set(self.dir.iterdir())
        with self.assertRaises(ValueError):
            zone_theme.save_editor_theme_choice(str(self.conf), "not-a-theme")
        self.assertEqual(set(self.dir.iterdir()), before)
        (self.dir / "theme-selection.conf").write_text(
            "[theme]\nchoice = bogus\n", encoding="utf-8"
        )
        self.assertEqual(zone_theme.editor_theme_choice(str(self.conf)), "theme-file")
        self.assertEqual(
            zone_theme.load_editor_theme(str(self.conf)).colors["accent"], "#123456"
        )

    def test_scoped_css_and_label_contrast(self):
        for key in ("nord", "solarized-light"):
            zone_theme.save_editor_theme_choice(str(self.conf), key)
            theme = zone_theme.load_editor_theme(str(self.conf))
            css = theme.gtk_css()
            for selector in (
                "notebook.workspace-tabs > header tab:checked",
                "notebook.workspace-tabs > header tab:checked label",
                ".workspace-current-tag",
            ):
                self.assertIn(selector, css)
            tinted = blend(theme.colors["accent"], theme.colors["bg_panel"], TINT)
            self.assertGreaterEqual(contrast(theme.colors["fg"], tinted), 4.5)
            self.assertGreaterEqual(
                contrast(theme.colors["fg"], theme.colors["bg_panel"]), 4.5
            )
            self.assertGreaterEqual(
                contrast(
                    zone_theme.contrast_text(theme.colors["accent"]),
                    theme.colors["accent"],
                ),
                4.5,
            )


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private display")
class GtkGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk

        if not Gtk.init_check()[0]:
            raise unittest.SkipTest("GTK cannot open a display")
        cls.Gtk = Gtk
        spec = importlib.util.spec_from_file_location(
            "editor_themes_editor", ROOT / "zone-editor.py"
        )
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        import zone_workspace_start_ui

        cls.wsui = zone_workspace_start_ui

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.conf = self.dir / "zones.conf"
        self.conf.write_text(CONF, encoding="utf-8")
        self.theme_file = self.dir / "theme.conf"
        self.theme_file.write_text(THEME, encoding="utf-8")
        self.enterContext(patch.object(self.mod, "desktops_count", return_value=3))
        self.enterContext(
            patch.object(
                self.mod.zt,
                "monitor_outputs",
                return_value=[("TEST-1", (0, 0, 1280, 800))],
            )
        )
        self.enterContext(patch.object(self.mod.Editor, "workspace_hint", return_value=""))
        desk = SimpleNamespace(current=lambda: 0, load=lambda: {})
        self.enterContext(
            patch.object(self.mod.Editor, "_this_desk_backend", return_value=desk)
        )

    def editor(self):
        widget = self.mod.Editor(str(self.conf))
        self.addCleanup(widget.destroy)
        widget.show_all()
        self.pump()
        return widget

    def pump(self):
        while self.Gtk.events_pending():
            self.Gtk.main_iteration()

    def ids(self, combo):
        model, values = combo.get_model(), []
        item = model.get_iter_first()
        while item is not None:
            values.append(model.get_value(item, 0))
            if not model.iter_next(item):
                break
        return values

    def lookup(self, widget, name):
        if widget.get_name() == name:
            return widget
        if isinstance(widget, self.Gtk.Container):
            for child in widget.get_children():
                found = self.lookup(child, name)
                if found is not None:
                    return found
        return None

    def test_theme_combo_ids_and_round_trip(self):
        editor = self.editor()
        combo = editor.theme_combo
        self.assertIsInstance(combo, self.Gtk.ComboBoxText)
        self.assertEqual(self.ids(combo), list(zone_theme.EDITOR_PRESETS))
        self.assertEqual(combo.get_active_id(), "theme-file")
        self.assertEqual(editor.theme.colors["accent"], "#123456")
        before = self.theme_file.read_bytes()
        with (
            patch.object(
                zone_theme,
                "refresh_gtk_theme",
                side_effect=AssertionError("settings write"),
            ),
            patch.object(
                zone_theme,
                "wallpaper_image",
                side_effect=AssertionError("wallpaper read"),
            ),
        ):
            self.assertTrue(combo.set_active_id("nord"))
            self.pump()
            self.assertEqual(zone_theme.editor_theme_choice(str(self.conf)), "nord")
            self.assertEqual(editor.theme.colors, zone_theme.PRESETS["nord"])
            self.assertTrue(combo.set_active_id("solarized-light"))
            self.pump()
            self.assertEqual(editor.theme.colors, zone_theme.PRESETS["solarized-light"])
        self.assertEqual(self.theme_file.read_bytes(), before)
        reopened = self.editor()
        self.assertEqual(reopened.theme_combo.get_active_id(), "solarized-light")
        self.assertEqual(
            reopened.theme.colors, zone_theme.PRESETS["solarized-light"]
        )
        self.assertTrue(reopened.theme_combo.set_active_id("theme-file"))
        self.pump()
        self.assertEqual(zone_theme.editor_theme_choice(str(self.conf)), "theme-file")
        self.assertEqual(reopened.theme.colors["accent"], "#123456")
        self.assertEqual(self.theme_file.read_bytes(), before)
        self.assertEqual(
            {path.name for path in self.dir.iterdir()},
            {"zones.conf", "theme.conf", "theme-selection.conf"},
        )

    def test_workspace_tabs_and_now_badge(self):
        backend = SimpleNamespace(
            load=lambda: {},
            current=lambda: 0,
            apps=lambda: [],
            outputs=lambda _workspace: {"TEST-1": {"main": (0, 0, 1, 1)}},
            preview=lambda _workspace, slots: ["ready"] * len(slots),
        )
        dialog = self.wsui._WorkspaceStartDialog(
            None, backend, 3, 0, initial_workspace=1
        )
        self.addCleanup(dialog.shut_down)
        dialog.show_all()
        self.pump()
        notebook = dialog.notebook
        self.assertTrue(notebook.get_style_context().has_class("workspace-tabs"))
        self.assertEqual(notebook.get_current_page(), 1)
        tabs = [
            notebook.get_tab_label(notebook.get_nth_page(index))
            for index in range(3)
        ]
        titles = [self.lookup(tab, f"workspace-start-tab-{i}") for i, tab in enumerate(tabs)]
        badges = [
            self.lookup(tab, f"workspace-start-tab-now-{i}")
            for i, tab in enumerate(tabs)
        ]
        self.assertTrue(all(titles) and all(badges))
        self.assertEqual(
            [label.get_text() for label in titles],
            ["Workspace 1", "Workspace 2", "Workspace 3"],
        )
        self.assertTrue(all(label.get_mapped() for label in titles))
        self.assertEqual([label.get_visible() for label in badges], [True, False, False])
        self.assertTrue(badges[0].get_mapped())
        self.assertTrue(badges[0].get_text())
        self.assertTrue(badges[0].get_style_context().has_class("workspace-current-tag"))
        backend.current = lambda: 1
        dialog._poll()
        self.pump()
        self.assertEqual([label.get_visible() for label in badges], [False, True, False])
        self.assertTrue(badges[1].get_mapped())
        self.assertFalse(badges[0].get_style_context().has_class("workspace-current-tag"))


if __name__ == "__main__":
    unittest.main()
