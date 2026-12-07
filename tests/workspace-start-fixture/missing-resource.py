import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path.cwd()/"tests/workspace-start-fixture"))
from diagnostics import LiveUIBackend, texts
from editor import lookup
from zone_workspace_start_ui import _WorkspaceStartDialog
class MissingResourceUI(unittest.TestCase):
    def test_reason_and_hint_without_retrying_or_launching_a_slot(self):
        backend=LiveUIBackend()
        backend.start=lambda ws,done,**kw:done(["missing-resource","existing"],None)
        dlg=_WorkspaceStartDialog(None,backend,2,0)
        self.addCleanup(dlg.shut_down)
        dlg.show_all()
        dlg.start(restore=False)
        hint=lookup(dlg,"workspace-start-next-action")
        self.assertIsNotNone(hint)
        self.assertTrue(hint.get_visible())
        self.assertEqual(hint.get_text(),"Check the path and application support.")
        self.assertIn("The saved file or folder is unavailable"," ".join(texts(dlg._pages[0].root)))
        self.assertIsNone(lookup(dlg,"workspace-start-retry"))
if __name__=="__main__":unittest.main(verbosity=2)
