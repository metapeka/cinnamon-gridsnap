import unittest
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
from zone_workspace_start import Slot, Window
from zone_workspace_start_ui import ANSWER_DISCARD, _WorkspaceStartDialog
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

class ReopenBackend(Backend):
    """Like Backend, but load() replays the last save so a reopen sees it."""
    def load(self):
        if self.writes:
            return {workspace: list(slots) for workspace, slots in self.writes[-1].items()}
        return super().load()

def lookup(box,name):
    if box.get_name()==name:
        return box
    if isinstance(box,Gtk.Container):
        for child in box.get_children():
            if found:=lookup(child,name):
                return found
    return None

class Gate(unittest.TestCase):
    def scene(self, record=True, backend=None):
        backend = Backend(record) if backend is None else backend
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
    def test_invalid_text_keeps_pending_without_binding_or_writing(self):
        b,d,p=self.scene()
        p.app_combo.set_active_id("terminal.desktop")
        pending=Slot("Screen","main","terminal.desktop","")
        self.assertEqual(d._recipes,{0:[pending]})
        entry,btn=self.controls(p)
        self.assertTrue(entry.is_visible())
        self.assertEqual(p.app_combo.get_active_id(),"terminal.desktop")
        self.assertEqual(d._saved,{0:[BASE]})
        self.assertTrue(d._dirty)
        self.assertTrue(d.save_btn.get_sensitive())
        self.assertFalse(d.run_btn.get_sensitive())
        self.assertFalse(d.restore_btn.get_sensitive())
        entry.set_text("  ")
        self.assertFalse(btn.get_sensitive())
        entry.emit("activate")
        self.assertEqual(d._recipes,{0:[pending]})
        self.assertTrue(d._dirty)
        self.assertEqual(b.writes,[])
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
        self.assertFalse(d.restore_btn.get_sensitive())
        self.assertFalse(b.writes)
        self.assertTrue(d.save())
        self.assertEqual(b.writes,[d._recipes])
    def test_resource_is_draft_until_save_and_clears_on_app_replacement(self):
        backend, dialog, page = self.scene()
        entry = lookup(page.root, "workspace-start-resource")
        resource = "https://example.invalid/project"
        entry.set_text(resource)
        self.assertEqual(dialog._recipes[0][0].resource, resource)
        self.assertEqual(dialog._recipes[0][0].title, "Project A")
        self.assertFalse(dialog.run_btn.get_sensitive())
        self.assertFalse(backend.writes)
        self.assertTrue(dialog.save())
        self.assertEqual(backend.writes[-1][0][0].resource, resource)
        self.assertEqual(entry.get_text(), resource)

        page.app_combo.set_active_id("terminal.desktop")
        entry_class, _apply = self.controls(page)
        pending = Slot("Screen","main","terminal.desktop","")
        self.assertEqual(dialog._recipes,{0:[pending]})
        self.assertEqual(entry.get_text(), "")
        self.assertTrue(entry.get_sensitive())
        self.assertEqual(backend.writes[-1][0][0].resource, resource)
        entry_class.set_text("Terminal")
        entry_class.emit("activate")
        self.assertEqual(dialog._recipes[0][0].resource, "")
        self.assertEqual(dialog._recipes[0][0].title, "")
        self.assertEqual(entry.get_text(), "")
        self.assertEqual(backend.writes[-1][0][0].resource, resource)

    def test_clear_pending_does_not_revive_previous_or_start(self):
        b,d,p=self.scene()
        self.assertTrue(d.run_btn.get_sensitive())
        p.app_combo.set_active_id("terminal.desktop")
        self.assertFalse(d.run_btn.get_sensitive())
        self.assertFalse(d.restore_btn.get_sensitive())
        d.start(restore=False)
        p.clear_btn.clicked()
        self.assertEqual(d._recipes,{})
        self.assertEqual(d._saved,{0:[BASE]})
        self.assertTrue(d._dirty)
        self.assertTrue(d.save_btn.get_sensitive())
        self.assertFalse(d.run_btn.get_sensitive())
        self.assertEqual(b.writes,[])

    def test_switch_zone_preserves_pending_and_clears_typed_class(self):
        b,d,p=self.scene()
        p.app_combo.set_active_id("terminal.desktop")
        pending=Slot("Screen","main","terminal.desktop","")
        entry,_=self.controls(p)
        entry.set_text("Terminal")
        self.assertEqual(entry.get_text(),"Terminal")
        d.select_zone(p,"side")
        self.assertEqual(d._recipes,{0:[pending]})
        self.assertEqual(entry.get_text(),"")
        self.assertTrue(d._dirty)
        d.select_zone(p,"main")
        self.assertEqual(p.app_combo.get_active_id(),"terminal.desktop")
        self.assertEqual(entry.get_text(),"")
        self.assertEqual(d._recipes,{0:[pending]})
        self.assertTrue(d._dirty)
        self.assertEqual(b.writes,[])
    def test_no_previous_click_to_apply_keeps_same_app_details(self):
        b,d,p=self.scene(False)
        p.app_combo.set_active_id("terminal.desktop")
        entry,btn=self.controls(p)
        self.assertEqual(d._recipes,{0:[Slot("Screen","main","terminal.desktop","")]})
        title=lookup(p.root,"workspace-start-title")
        resource=lookup(p.root,"workspace-start-resource")
        title.set_text("MAX window")
        resource.set_text("https://example.invalid/max")
        self.assertEqual(d._recipes[0][0].title,"MAX window")
        self.assertEqual(d._recipes[0][0].resource,"https://example.invalid/max")
        entry.set_text("Terminal")
        btn.clicked()
        self.assertEqual(d._recipes,{0:[Slot("Screen","main","terminal.desktop","Terminal",
                                               "MAX window","https://example.invalid/max")]})
        self.assertEqual(b.writes,[])
    def test_metadata_app_is_assigned_without_manual_input(self):
        b,d,p=self.scene()
        p.app_combo.set_active_id("browser.desktop")
        entry,_=self.controls(p)
        self.assertFalse(entry.is_visible())
        self.assertEqual(d._recipes,{0:[Slot("Screen","main","browser.desktop","Browser","")]})
        self.assertTrue(d._dirty)
        self.assertFalse(b.writes)

    def test_discard_preserves_stored_recipe(self):
        b,d,p=self.scene()
        p.app_combo.set_active_id("terminal.desktop")
        self.assertEqual(d._recipes,{0:[Slot("Screen","main","terminal.desktop","")]})
        d._ask_unsaved=lambda:ANSWER_DISCARD
        self.assertTrue(d.confirm_close())
        self.assertEqual(d._saved,{0:[BASE]})
        self.assertEqual(b.writes,[])
        reopened=_WorkspaceStartDialog(None,b,2,0)
        self.addCleanup(reopened.shut_down)
        reopened.show_all()
        reopened.select_zone(reopened._pages[0],"main")
        self.assertEqual(reopened._recipes,{0:[BASE]})
        self.assertFalse(reopened._dirty)

    def test_empty_workspace_saves_and_reopens_pending(self):
        backend=ReopenBackend(False)
        b,d,p=self.scene(False,backend=backend)
        self.assertEqual(d._recipes,{})
        p.app_combo.set_active_id("terminal.desktop")
        pending=Slot("Screen","main","terminal.desktop","")
        self.assertEqual(d._recipes,{0:[pending]})
        self.assertTrue(d.save())
        self.assertEqual(b.writes,[{0:[pending]}])
        reopened=_WorkspaceStartDialog(None,backend,2,0)
        self.addCleanup(reopened.shut_down)
        reopened.show_all()
        page=reopened._pages[0]
        reopened.select_zone(page,"main")
        self.assertEqual(reopened._recipes,{0:[pending]})
        self.assertFalse(reopened._dirty)
        entry,_=self.controls(page)
        self.assertTrue(entry.is_visible())
        self.assertEqual(page.app_combo.get_active_id(),"terminal.desktop")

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
