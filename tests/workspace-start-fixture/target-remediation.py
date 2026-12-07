from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path.cwd()/"tests/workspace-start-fixture"))
from diagnostics import LiveUIBackend, Gtk, A, B
from zone_workspace_start_ui import _WorkspaceStartDialog
MISSING = "Reconnect the assigned monitor."
ZONE = "Choose a zone that still exists."
GENERIC = "Check the monitor and zone."
class Contract(unittest.TestCase):
    def hints(self, outputs, slot=A, error=False, status="no-target"):
        backend=LiveUIBackend()
        backend.load=lambda:{0:[slot]}
        backend.outputs=lambda _ws:outputs
        backend.start=lambda _ws,done,**kw:done([status],None)
        d=_WorkspaceStartDialog(None,backend,2,0); self.addCleanup(d.shut_down); d.show_all()
        if error:
            def fail(_ws):
                raise RuntimeError("could not read monitor snapshot")
            backend.outputs=fail
        d.start(restore=False)
        def children(w):
            yield w
            if isinstance(w,Gtk.Container):
                for item in w.get_children(): yield from children(item)
        return [w.get_text() for w in children(d) if w.get_name()=="workspace-start-next-action" and w.get_visible()]
    def test_unplugged_monitor(self):
        self.assertEqual(self.hints({"Television":{"side":(0,0,50,50)}}),[MISSING])
    def test_connected_empty_monitor_casefold(self):
        self.assertEqual(self.hints({"sCrEeN":{}}),[ZONE])
    def test_zone_name_is_exact(self):
        self.assertEqual(self.hints({"Screen":{"MAIN":(0,0,50,50)}}),[ZONE])
    def test_current_target_present_stays_generic(self):
        self.assertEqual(self.hints({"screen":{"main":(0,0,50,50)}}),[GENERIC])
    def test_fresh_snapshot_error_stays_generic(self):
        self.assertEqual(self.hints({},error=True),[GENERIC])
    def test_empty_snapshot_does_not_guess_which_monitor_is_unplugged(self):
        self.assertEqual(self.hints({}),[GENERIC])
    def test_unrelated_error_unchanged(self):
        self.assertEqual(self.hints({"Screen":{"main":(0,0,50,50)}},status="ambiguous"),["Narrow the window title filter."])
if __name__=="__main__": unittest.main(verbosity=2)
