from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path.cwd()/"tests/workspace-start-fixture"))
from diagnostics import LiveUIBackend, Gtk
from editor import lookup
import zone_workspace_start as core
from zone_workspace_start_ui import _WorkspaceStartDialog
def nodes(widget):
    yield widget
    if isinstance(widget,Gtk.Container):
        for child in widget.get_children(): yield from nodes(child)
class Gate(unittest.TestCase):
    def test_mapping(self):
        expect={"no-target":"layout","invalid-resource":"resource","unsupported-resource":"resource","ambiguous":"match","workspace-changed":"workspace","retry-no-window":"open"}
        self.assertEqual({k:core.remediation_key(k) for k in expect},expect)
    def test_no_hint(self):
        for code in ("placed","existing","timeout","",None,[],{}):
            self.assertIsNone(core.remediation_key(code))
    def scene(self,codes):
        b=LiveUIBackend(); b.start=lambda _ws,done,**kw:done(codes,None)
        d=_WorkspaceStartDialog(None,b,2,0);self.addCleanup(d.shut_down);d.show_all();d.start(restore=False)
        return d
    def hints(self,d):
        return [w.get_text() for w in nodes(d) if w.get_name()=="workspace-start-next-action" and w.get_visible()]
    def test_visible_distinct_hints(self):
        self.assertEqual(self.hints(self.scene(["no-target","ambiguous"])),["Check the monitor and zone.","Narrow the window title filter."])
    def test_unknown_has_no_hint_but_keeps_retry(self):
        d=self.scene(["placed","timeout"])
        self.assertEqual(self.hints(d),[])
        self.assertIsNotNone(lookup(d,"workspace-start-retry"))
    def test_revision_hint_after_retry(self):
        d=self.scene(["timeout","existing"])
        d.backend.retry=lambda _ws,_slot,done:done("retry-no-window",None)
        lookup(d,"workspace-start-retry").clicked()
        self.assertEqual(self.hints(d),["Open the assigned app on this workspace."])
    def test_calls_core_even_for_injected_status(self):
        from unittest.mock import patch
        with patch.object(core,"remediation_key",side_effect=lambda c:"workspace" if c=="sentinel" else None):
            self.assertEqual(self.hints(self.scene(["sentinel","existing"])),["Return to the saved workspace."])
if __name__=="__main__":
    unittest.main(verbosity=2)
