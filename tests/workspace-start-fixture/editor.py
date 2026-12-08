import unittest
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
from zone_workspace_start import Slot, Window
from zone_workspace_start_ui import _WorkspaceStartDialog
BASE = Slot("Screen", "main", "editor.desktop", "Editor", "Project A")

class Backend:
    def __init__(self, record):
        self.writes = []
        self.record = record
    def load(self):
        return {0:[BASE]} if self.record else {}
    def save(self, recipes):
        self.writes.append(recipes)
    def current(self):
        return 0
    def outputs(self, _ws):
        return {"Screen":{"main":(0,0,400,600),"side":(400,0,400,600)}}
    def apps(self):
        return [("editor.desktop","Editor","Editor"),
                ("terminal.desktop","Terminal",""),
                ("browser.desktop","Browser","Browser")]
    def preview(self, ws, slots):
        return ["ready"]*len(slots)
    def open_windows(self, _ws):
        raise AssertionError("manual workflow should not scan existing windows")
    def start(self, *_args, **_kw):
        raise AssertionError("manual assignment should not launch")

def lookup(box,name):
    if box.get_name()==name:
        return box
    if isinstance(box,Gtk.Container):
        for child in box.get_children():
            if found:=lookup(child,name):
                return found
    return None

class Gate(unittest.TestCase):
    def scene(self, record=True):
        backend = Backend(record)
        dialog = _WorkspaceStartDialog(None,backend,2,0)
        self.addCleanup(dialog.shut_down)
        dialog.show_all()
        page=dialog._pages[0]
        dialog.select_zone(page,"main")
        return backend,dialog,page
    def controls(self,page):
        entry=lookup(page.root,"workspace-start-class")
        btn=lookup(page.root,"workspace-start-class-apply")
        self.assertIsNotNone(entry)
        self.assertIsNotNone(btn)
        return entry,btn
    def test_invalid_preserves_saved_and_does_not_write(self):
        b,d,p=self.scene()
        p.app_combo.set_active_id("terminal.desktop")
        entry,btn=self.controls(p)
        self.assertTrue(entry.is_visible())
        self.assertEqual(p.app_combo.get_active_id(),"terminal.desktop")
        self.assertEqual(d._recipes,{0:[BASE]})
        entry.set_text("  ")
        self.assertFalse(btn.get_sensitive())
        entry.emit("activate")
        self.assertEqual(d._recipes,{0:[BASE]})
        self.assertFalse(d._dirty)
        self.assertFalse(b.writes)
    def test_apply_via_enter_replaces_and_save(self):
        b,d,p=self.scene()
        p.app_combo.set_active_id("terminal.desktop")
        entry,btn=self.controls(p)
        entry.set_text("  Terminal  ")
        self.assertTrue(btn.get_sensitive())
        entry.emit("activate")
        self.assertEqual(d._recipes,{0:[Slot("Screen","main","terminal.desktop","Terminal","")]})
        self.assertTrue(d._dirty)
        self.assertFalse(d.run_btn.get_sensitive())
        self.assertFalse(b.writes)
        self.assertTrue(d.save())
        self.assertEqual(b.writes,[d._recipes])
    def test_resource_is_draft_until_save_and_clears_on_app_replacement(self):
        backend, dialog, page = self.scene()
        entry = lookup(page.root, "workspace-start-resource")
        resource = "https://example.invalid/project"
        entry.set_text(resource)
        self.assertEqual(dialog._recipes[0][0].resource, resource)
        self.assertFalse(dialog.run_btn.get_sensitive())
        self.assertFalse(backend.writes)
        self.assertTrue(dialog.save())
        self.assertEqual(backend.writes[-1][0][0].resource, resource)
        self.assertEqual(entry.get_text(), resource)

        page.app_combo.set_active_id("terminal.desktop")
        entry_class, _apply = self.controls(page)
        self.assertFalse(entry.get_sensitive())
        entry_class.set_text("Terminal")
        entry_class.emit("activate")
        self.assertEqual(dialog._recipes[0][0].resource, "")
        self.assertEqual(entry.get_text(), "")
        self.assertEqual(backend.writes[-1][0][0].resource, resource)

    def test_pending_replacement_does_not_start_the_old_recipe(self):
        b,d,p=self.scene()
        self.assertTrue(d.run_btn.get_sensitive())
        p.app_combo.set_active_id("terminal.desktop")
        self.assertFalse(d.run_btn.get_sensitive())
        self.assertFalse(d.restore_btn.get_sensitive())
        d.start(restore=False)
        p.clear_btn.clicked()
        self.assertEqual(d._recipes,{0:[BASE]})
        self.assertTrue(d.run_btn.get_sensitive())

    def test_switch_zone_abandons_pending_without_dirtying(self):
        b,d,p=self.scene()
        p.app_combo.set_active_id("terminal.desktop")
        self.controls(p)[0].set_text("Terminal")
        d.select_zone(p,"side")
        d.select_zone(p,"main")
        self.assertEqual(p.app_combo.get_active_id(),"editor.desktop")
        self.assertEqual(d._recipes,{0:[BASE]})
        self.assertFalse(d._dirty)
    def test_no_previous_click_to_apply(self):
        b,d,p=self.scene(False)
        p.app_combo.set_active_id("terminal.desktop")
        entry,btn=self.controls(p)
        self.assertEqual(d._recipes,{})
        entry.set_text("Terminal")
        btn.clicked()
        self.assertEqual(d._recipes,{0:[Slot("Screen","main","terminal.desktop","Terminal","")]})
    def test_metadata_app_is_assigned_without_manual_input(self):
        b,d,p=self.scene()
        p.app_combo.set_active_id("browser.desktop")
        entry,_=self.controls(p)
        self.assertFalse(entry.is_visible())
        self.assertEqual(d._recipes,{0:[Slot("Screen","main","browser.desktop","Browser","")]})

class PendingGate(unittest.TestCase):
    def test_capture_binds_pending_app_not_previous_and_clears_old_title(self):
        b,d,p = Gate.scene(self)
        win=Window(1,0,"Terminal","Open session with a transient title")
        b.open_windows=lambda _: [win]
        d._choose_window=lambda *_: win
        p.app_combo.set_active_id("terminal.desktop")
        d.use_open_window(p)
        self.assertEqual(d._recipes,{0:[Slot("Screen","main","terminal.desktop","Terminal","")]})
        self.assertTrue(d._dirty)
        self.assertFalse(b.writes)

class VisualGate(unittest.TestCase):
    def test_counts_follow_changes_and_active_follows_cinnamon(self):
        b = Backend(True)
        d = _WorkspaceStartDialog(None,b,2,0)
        self.addCleanup(d.shut_down)
        d.show_all()
        first, second = (d.notebook.get_tab_label(d.notebook.get_nth_page(i)) for i in (0,1))
        labels = [lookup(first,"workspace-start-tab-0"),lookup(second,"workspace-start-tab-1")]
        self.assertTrue(all(labels))
        self.assertEqual([label.get_text() for label in labels],["Workspace 1","Workspace 2"])
        self.assertEqual([d._pages[i].tab_now_label.get_visible() for i in (0,1)],[True,False])
        counts = [d._pages[i].tab_count_label for i in (0,1)]
        self.assertEqual([count.get_visible() for count in counts],[True,False])
        self.assertEqual([count.get_text() for count in counts],["1",""])
        self.assertTrue(d.run_btn.get_style_context().has_class("suggested-action"))
        self.assertFalse(d.restore_btn.get_style_context().has_class("suggested-action"))
        old_page = d.notebook.get_nth_page(1)
        d.notebook.set_current_page(1)
        page = d._pages[1]
        d.select_zone(page,"main")
        page.app_combo.set_active_id("browser.desktop")
        self.assertTrue(counts[1].get_visible())
        self.assertEqual(counts[1].get_text(),"1")
        self.assertFalse(d.run_btn.get_sensitive())
        b.current = lambda: 1
        d._poll()
        self.assertEqual([d._pages[i].tab_now_label.get_visible() for i in (0,1)],[False,True])
        self.assertIs(d.notebook.get_nth_page(1),old_page)
        self.assertEqual(d.notebook.get_current_page(),1)
        self.assertTrue(labels[1].get_tooltip_text())
        d.clear_selected(page)
        self.assertFalse(counts[1].get_visible())
        self.assertEqual(counts[1].get_text(),"")
        self.assertFalse(b.writes)

if __name__ == "__main__":
    unittest.main()
