from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path.cwd()/"tests/workspace-start-fixture"))
from diagnostics import LiveUIBackend, Gtk, texts
from editor import lookup
import zone_workspace_start as core
from zone_workspace_start_ui import _WorkspaceStartDialog
class Gate(unittest.TestCase):
    def test_codes_order_and_unknown(self):
        self.assertEqual(core.attention_groups(iter(["timeout",None,"placed","existing","no-target","launch-failed","no-app","recipe-changed","workspace-changed",["unknown"]])),(("layout",1),("app",2),("window",1),("workspace",2),("other",2)))
    def test_empty_and_success(self):
        self.assertEqual(core.attention_groups(["placed","existing"]),())
        self.assertEqual(core.attention_groups([]),())
    def test_individual_codes(self):
        for key,codes in {"app":["invalid-resource","unsupported-resource"],"window":["ambiguous","place-failed","retry-no-window"],"other":["ready","unknown","",3]}.items():
            self.assertEqual(core.attention_groups(codes),((key,len(codes)),))
    def scene(self, codes):
        b=LiveUIBackend()
        b.start=lambda _ws,done,**unused: done(codes,None)
        d=_WorkspaceStartDialog(None,b,2,0)
        self.addCleanup(d.shut_down)
        d.show_all();d.start(restore=False)
        return d
    def test_visible_group_and_preserved_rows(self):
        d=self.scene(["no-target","timeout"])
        hint=lookup(d,"workspace-start-attention")
        self.assertIsNotNone(hint)
        self.assertTrue(hint.get_visible())
        self.assertEqual(hint.get_text(),"Layout: 1 · Windows: 1")
        self.assertIsNotNone(lookup(d,"workspace-start-retry"))
        self.assertIn("2 need attention"," ".join(texts(d._pages[0].root)))
    def test_workspace_reason_uses_the_new_bucket(self):
        d=self.scene(["recipe-changed","workspace-changed"])
        hint=lookup(d,"workspace-start-attention")
        self.assertIsNotNone(hint)
        self.assertTrue(hint.get_visible())
        self.assertEqual(hint.get_text(),"Workspace: 2")
    def test_no_label_for_success(self):
        self.assertIsNone(lookup(self.scene(["placed","existing"]),"workspace-start-attention"))
    def test_confirmation_after_retry(self):
        d=self.scene(["placed","timeout"])
        self.assertEqual(lookup(d,"workspace-start-attention").get_text(),"Windows: 1")
        lookup(d,"workspace-start-retry").clicked()
        self.assertIsNone(lookup(d,"workspace-start-attention"))
if __name__=="__main__":
    unittest.main(verbosity=2)
