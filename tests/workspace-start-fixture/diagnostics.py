from pathlib import Path
import sys
import unittest

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
from zone_workspace_start import Slot, Window, result_counts, retry_existing

sys.path.insert(0, str(Path.cwd() / "tests" / "workspace-start-fixture"))
from editor import Backend, lookup
from zone_workspace_start_ui import _WorkspaceStartDialog

A = Slot("Screen", "main", "editor.desktop", "Editor")
B = Slot("Screen", "side", "browser.desktop", "Browser")
SAME = Slot("Screen", "side", "other.desktop", "Editor")
RECT = (0, 0, 400, 600)
TARGET = {("Screen", "main"): RECT}


class CoreGate(unittest.TestCase):
    def retry(self, entries, *, slots=(A,B), targets=TARGET, active=0, place_result=True):
        marks=[]
        def place(window, slot, rect):
            marks.append((window.xid,slot,rect))
            return place_result
        code=retry_existing(0,A,slots,targets,windows=lambda:entries,place=place,current=lambda:active)
        return code,marks
    def test_counts(self):
        self.assertEqual(result_counts(["placed","existing","timeout","unrecognized","placed"]),(2,1,2))
        self.assertEqual(result_counts([]),(0,0,0))
    def test_retry_picks_exact_local_window(self):
        self.assertEqual(self.retry([Window(1,1,"Editor"),Window(2,0,"EDITOR")]),
                         ("placed",[(2,A,RECT)]))
    def test_absent_ignores_sticky_and_foreign(self):
        self.assertEqual(self.retry([Window(1,2,"Editor"),Window(2,-1,"Editor")]),("retry-no-window",[]))
    def test_multiple_and_shared_window_are_not_moved(self):
        self.assertEqual(self.retry([Window(1,0,"Editor"),Window(2,0,"Editor")]),("ambiguous",[]))
        self.assertEqual(self.retry([Window(1,0,"Editor")],slots=(A,SAME)),("ambiguous",[]))
    def test_missing_target_recipe_change_workspace(self):
        windows=[Window(1,0,"Editor")]
        self.assertEqual(self.retry(windows,targets={}),("no-target",[]))
        self.assertEqual(self.retry(windows,slots=(B,)),("recipe-changed",[]))
        self.assertEqual(self.retry(windows,active=1),("workspace-changed",[]))
    def test_failure_and_active_workspace_after_observation(self):
        window=Window(1,0,"Editor")
        self.assertEqual(self.retry([window],place_result=False),("place-failed",[(1,A,RECT)]))
        ws=[0]
        def observe():
            ws[0]=1
            return [window]
        def must_not_place(*_args):
            self.fail("placed after workspace changed")
        self.assertEqual(retry_existing(0,A,(A,),TARGET,windows=observe,place=must_not_place,
                                        current=lambda:ws[0]), "workspace-changed")


class LiveUIBackend(Backend):
    def __init__(self):
        super().__init__(True)
        self.tries=[]
        self.current_number=0
    def load(self):
        return {0:[A,B]}
    def current(self):
        return self.current_number
    def start(self, workspace, on_done, restore=False):
        on_done(["placed","timeout"],None)
    def retry(self, workspace, slot, on_done):
        self.tries.append((workspace,slot))
        on_done("placed",None)


class GtkGate(unittest.TestCase):
    def test_only_failed_slot_has_retry_and_result_updates(self):
        backend=LiveUIBackend()
        dlg=_WorkspaceStartDialog(None,backend,2,0)
        self.addCleanup(dlg.shut_down)
        dlg.show_all()
        self.assertIsNone(lookup(dlg,"workspace-start-retry"))
        dlg.start(restore=False)
        btn=lookup(dlg,"workspace-start-retry")
        self.assertIsNotNone(btn)
        self.assertTrue(btn.get_visible())
        backend.current_number=1
        btn.clicked()
        self.assertFalse(backend.tries)
        backend.current_number=0
        dlg._poll()
        btn=lookup(dlg,"workspace-start-retry")
        self.assertIsNotNone(btn)
        btn.clicked()
        self.assertEqual(backend.tries,[(0,B)])
        self.assertIsNone(lookup(dlg,"workspace-start-retry"))
        self.assertEqual(backend.writes,[])


def texts(node):
    if isinstance(node,Gtk.Label):
        yield node.get_text()
    if isinstance(node,Gtk.Container):
        for w in node.get_children():
            yield from texts(w)

class ReportEdges(unittest.TestCase):
    def scene(self, start):
        backend=LiveUIBackend()
        backend.start=start
        d=_WorkspaceStartDialog(None,backend,2,0)
        self.addCleanup(d.shut_down)
        d.show_all()
        return d,backend

    def test_backend_failure_counts_unchecked_slots(self):
        d,_=self.scene(lambda _ws, done, **_: done([], "Test backend failure"))
        d.start(restore=False)
        values=" ".join(texts(d._pages[0].root))
        self.assertIn("2 need attention",values)
        self.assertIn("Test backend failure",values)
        self.assertIsNone(lookup(d,"workspace-start-retry"))

    def test_result_refers_to_recipe_sent_not_subsequent_edit(self):
        callback=[]
        d,b=self.scene(lambda _ws, done, **_: callback.append(done))
        d.start(restore=False)
        d._recipes[0]=[A,Slot("Screen","side","new.desktop","New window")]
        d._update_dirty()
        callback[0](["placed","timeout"],None)
        button=lookup(d,"workspace-start-retry")
        self.assertIsNotNone(button)
        self.assertFalse(button.get_sensitive())
        button.clicked()
        self.assertFalse(b.tries)
        index=d._last_run[0]["slots"].index(B)
        self.assertEqual(index,1)

if __name__=="__main__":
    unittest.main()
