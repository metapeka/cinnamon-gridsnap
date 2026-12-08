#!/usr/bin/env python3
"""GS-27 private GTK gate: visible application suggestions never touch the recipe."""
import os, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CHROME = "google-chrome.desktop"


class Fake:
    def __init__(self, mod):
        self.mod = mod
        self.saved = False
        self.started = False
        self.saved_recipes = None
    def load(self):
        return {0: [self.mod.workspace_start.Slot("screen", "main", "other.desktop", "Other")]}
    def apps(self):
        return [
            ("google-chrome.desktop", "Google Chrome", "Google-chrome"),
            ("chromium.desktop", "Chromium", "Chromium"),
            ("google-chrome-beta.desktop", "Google Chrome Beta", "Google-chrome-beta"),
            ("firefox.desktop", "Firefox", "Firefox"),
            ("slack.desktop", "Slack", "Slack"),
            ("other.desktop", "Other", "Other"),
        ]
    def current(self): return 0
    def outputs(self, _workspace): return {"screen": {"main": (0.0, 0.0, 1.0, 1.0)}}
    def open_windows(self, _workspace): return []
    def preview(self, _workspace, slots): return ["ready" for _ in slots]
    def save(self, recipes):
        self.saved = True
        self.saved_recipes = {workspace: list(slots) for workspace, slots in recipes.items()}
    def start(self, _workspace, _done, *, restore):
        self.started = True
        raise AssertionError("start must not fire")


@unittest.skipUnless(os.environ.get("DISPLAY"), "run on a private display")
class AppSuggestionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk
        if not Gtk.init_check()[0]:
            raise unittest.SkipTest("GTK cannot open a display")
        import zone_workspace_start_ui
        cls.Gdk, cls.Gtk, cls.mod = Gdk, Gtk, zone_workspace_start_ui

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
        while self.Gtk.events_pending():
            self.Gtk.main_iteration()

    def recipe(self):
        return tuple(self.dialog._recipes.get(0, ()))

    def saved_recipe(self):
        return tuple(self.dialog._saved.get(0, ()))

    def rows(self):
        return self.page.app_suggestions.get_children()

    def suggestion_ids(self):
        return [getattr(row, "app_id", None) for row in self.rows()]

    def labels(self, widget):
        if isinstance(widget, self.Gtk.Label):
            return [widget]
        found = []
        if isinstance(widget, self.Gtk.Container):
            for child in widget.get_children():
                found.extend(self.labels(child))
        return found

    def images(self, widget):
        if isinstance(widget, self.Gtk.Image):
            return [widget]
        found = []
        if isinstance(widget, self.Gtk.Container):
            for child in widget.get_children():
                found.extend(self.images(child))
        return found

    def assert_rendered(self, row, text):
        self.assertTrue(row.get_mapped(), "suggestion row is not mapped")
        labels = self.labels(row)
        self.assertEqual(len(labels), 1, "one plain label per suggestion row")
        label = labels[0]
        self.assertIn(text, label.get_text())
        self.assertTrue(label.get_visible(), "suggestion label is not visible")
        self.assertTrue(label.get_mapped(), "suggestion label is not mapped")
        self.assertGreater(label.get_allocation().width, 0, "suggestion label has no width")

    def send_key(self, keyval):
        event = self.Gdk.Event.new(self.Gdk.EventType.KEY_PRESS)
        event.window = self.dialog.get_window()
        event.keyval = keyval
        event.state = self.Gdk.ModifierType(0)
        event.send_event = True
        return self.page.app_search.emit("key-press-event", event)

    def test_search_panel_hidden_until_a_real_match_is_typed(self):
        page = self.page
        recipe, saved = self.recipe(), self.saved_recipe()
        self.assertEqual(page.app_search.get_text(), "")
        self.assertFalse(page.app_suggestions.get_visible())
        self.assertFalse(page.app_suggestions.get_mapped())
        self.assertEqual(page.app_combo.get_active_id(), "other.desktop")
        self.assertFalse(page.app_combo.get_property("popup-shown"))

        page.app_search.set_text("ch")
        self.pump()

        self.assertTrue(page.app_suggestions.get_visible())
        self.assertTrue(page.app_suggestions.get_mapped())
        self.assertFalse(page.app_combo.get_property("popup-shown"))
        self.assertEqual(
            self.suggestion_ids(),
            ["chromium.desktop", CHROME, "google-chrome-beta.desktop"],
            "prefix matches first, then by display name",
        )
        self.assert_rendered(self.rows()[0], "Chromium")
        self.assert_rendered(self.rows()[1], "Google Chrome")

        self.assertEqual(page.app_combo.get_active_id(), "other.desktop")
        self.assertEqual(self.recipe(), recipe)
        self.assertEqual(self.saved_recipe(), saved)
        self.assertFalse(self.dialog._dirty)
        self.assertFalse(self.backend.saved or self.backend.started)

    def test_empty_hint_is_visible_and_activation_is_inert(self):
        page = self.page
        recipe = self.recipe()
        page.app_search.set_text("zzzz")
        self.pump()

        self.assertTrue(page.app_suggestions.get_visible())
        self.assertTrue(page.app_suggestions.get_mapped())
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        hint = rows[0]
        self.assertIsNone(getattr(hint, "app_id", None))
        self.assertFalse(hint.get_selectable())
        self.assertFalse(hint.get_activatable())
        self.assert_rendered(hint, self.mod._("No matching applications"))

        page.app_suggestions.emit("row-activated", hint)
        self.pump()
        self.assertEqual(self.recipe(), recipe)
        self.assertEqual(self.saved_recipe(), recipe)
        self.assertEqual(page.app_combo.get_active_id(), "other.desktop")
        self.assertFalse(self.dialog._dirty)
        self.assertFalse(self.backend.saved or self.backend.started)

    def test_click_assigns_chrome_but_saves_only_on_request(self):
        page = self.page
        recipe, saved = self.recipe(), self.saved_recipe()
        page.app_search.set_text("ch")
        self.pump()
        chrome = next(row for row in self.rows() if getattr(row, "app_id", None) == CHROME)

        page.app_suggestions.emit("row-activated", chrome)
        self.pump()

        self.assertEqual(page.app_combo.get_active_id(), CHROME)
        self.assertEqual([slot.app for slot in self.dialog._recipes[0]], [CHROME])
        self.assertEqual([slot.title for slot in self.dialog._recipes[0]], [""])
        self.assertEqual(page.app_search.get_text(), "")
        self.assertFalse(page.app_suggestions.get_visible())
        self.assertEqual(self.saved_recipe(), saved)
        self.assertFalse(self.backend.saved)
        self.assertTrue(self.dialog._dirty)
        self.assertNotEqual(self.recipe(), recipe)

        self.assertTrue(self.dialog.save())
        self.assertEqual(
            [slot.app for slot in self.backend.saved_recipes[0]], [CHROME]
        )
        self.assertEqual(self.saved_recipe(), self.recipe())
        self.assertFalse(self.dialog._dirty)
        self.assertFalse(self.backend.started)

    def test_suggestions_frame_groups_rows_and_chrome_icon_never_touches_recipe(self):
        page = self.page
        frame = page.app_suggestions_frame
        recipe, saved = self.recipe(), self.saved_recipe()
        self.assertFalse(frame.get_visible())
        self.assertFalse(frame.get_mapped())

        page.app_search.set_text("ch")
        self.pump()

        self.assertTrue(frame.get_visible(), "suggestions frame is not visible")
        self.assertTrue(frame.get_mapped(), "suggestions frame is not mapped")
        self.assertEqual(frame.get_label(), self.mod._("Suggestions"))
        chrome = next(row for row in self.rows() if getattr(row, "app_id", None) == CHROME)
        self.assert_rendered(chrome, "Google Chrome")
        icons = self.images(chrome)
        self.assertEqual(len(icons), 1, "one icon placeholder per suggestion row")
        icon = icons[0]
        self.assertTrue(icon.get_visible(), "suggestion icon is not visible")
        self.assertTrue(icon.get_mapped(), "suggestion icon is not mapped")
        self.assertGreater(icon.get_allocation().width, 0, "suggestion icon has no width")
        self.assertTrue(
            icon.get_gicon() is not None or icon.get_icon_name(),
            "suggestion icon has neither a GIcon nor an icon name",
        )
        self.assertEqual(self.recipe(), recipe)
        self.assertEqual(self.saved_recipe(), saved)
        self.assertFalse(self.backend.saved or self.backend.started)

        page.app_suggestions.emit("row-activated", chrome)
        self.pump()
        self.assertFalse(frame.get_visible(), "frame stays visible after an explicit choice")
        self.assertFalse(page.app_suggestions.get_visible())
        self.assertEqual(page.app_combo.get_active_id(), CHROME)
        chosen = self.recipe()
        self.assertEqual(self.saved_recipe(), saved)

        page.app_search.set_text("zzzz")
        self.pump()
        self.assertTrue(frame.get_visible())
        hint = self.rows()[0]
        self.assertIsNone(getattr(hint, "app_id", None))
        self.assertFalse(hint.get_activatable(), "no-match hint must stay inert")
        self.assertTrue(self.send_key(self.Gdk.KEY_Escape))
        self.pump()
        self.assertFalse(frame.get_visible(), "frame stays visible after a clear")
        self.assertFalse(page.app_suggestions.get_visible())
        self.assertEqual(page.app_search.get_text(), "")
        self.assertEqual(self.recipe(), chosen)
        self.assertFalse(self.backend.saved or self.backend.started)

    def test_keyboard_enter_selects_and_escape_clears_without_closing(self):
        page = self.page
        recipe = self.recipe()
        page.app_search.set_text("ch")
        self.pump()

        self.assertTrue(self.send_key(self.Gdk.KEY_Return))
        self.pump()
        self.assertEqual(page.app_combo.get_active_id(), "chromium.desktop")
        self.assertEqual([slot.app for slot in self.dialog._recipes[0]], ["chromium.desktop"])
        self.assertEqual(self.saved_recipe(), recipe)
        self.assertFalse(self.backend.saved)
        self.assertFalse(page.app_suggestions.get_visible())
        self.assertTrue(self.dialog.get_visible())

        page.app_search.set_text("zzzz")
        self.pump()
        self.assertTrue(self.send_key(self.Gdk.KEY_Return))
        self.pump()
        self.assertEqual(page.app_search.get_text(), "zzzz")
        self.assertEqual([slot.app for slot in self.dialog._recipes[0]], ["chromium.desktop"])
        self.assertEqual(self.saved_recipe(), recipe)
        self.assertFalse(self.backend.saved)
        self.assertTrue(self.dialog.get_visible())

        page.app_search.set_text("ch")
        self.pump()
        self.assertTrue(self.send_key(self.Gdk.KEY_Escape))
        self.pump()
        self.assertEqual(page.app_search.get_text(), "")
        self.assertFalse(page.app_suggestions.get_visible())
        self.assertEqual([slot.app for slot in self.dialog._recipes[0]], ["chromium.desktop"])
        self.assertTrue(self.dialog.get_visible())
        self.assertFalse(self.backend.saved or self.backend.started)


if __name__ == "__main__":
    unittest.main()
