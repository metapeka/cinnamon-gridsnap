import pathlib, tempfile, unittest
from unittest.mock import Mock
import zone_workspace_start as r

class Acceptance(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.path = pathlib.Path(self.root.name, "a b.txt")
        self.path.write_text("Test")
        self.conf = self.path.with_name("zones.conf")
    def slot(self, url="", app="demo.desktop", cls="Example", zone="left", title=""):
        return r.Slot("screen", zone, app, cls, title, resource=url) if url else r.Slot("screen", zone, app, cls, title)
    def test_old_and_explicit_round_trip(self):
        old=self.slot()
        r.save(self.conf,{0:[old]})
        self.assertNotIn('"resource"',pathlib.Path(r.sidecar_path(self.conf)).read_text())
        self.assertEqual(r.load(self.conf),{0:[old]})
        new=self.slot(str(self.path))
        r.save(self.conf,{1:[new]})
        self.assertIn(r.load(self.conf)[1][0].resource,(str(self.path),self.path.as_uri()))
    def test_reject_invalid(self):
        for invalid in ["relative.txt","http:///path","https://secret:pass@example.org/a","ssh://example.org","/tmp/a\nsecond"]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                r.save(self.conf,{0:[self.slot(invalid)]})
    def launch(self, slot):
        launch=Mock(return_value=False)
        state=r.run(0,[slot],{("screen","left"):(0,0,10,10)},windows=lambda:[], available=lambda *a: True, launch=launch, place=Mock(),current=lambda:0)
        self.assertEqual(state,["launch-failed"])
        return launch
    def test_canonical_file_uri_and_legacy_arity(self):
        self.launch(self.slot(str(self.path))).assert_called_once_with("demo.desktop",self.path.as_uri())
        self.launch(self.slot()).assert_called_once_with("demo.desktop")
    def test_https_no_shell(self):
        url="https://example.invalid/path?q=%3B"
        self.launch(self.slot(url)).assert_called_once_with("demo.desktop",url)
    def test_reject_executable(self):
        self.path.chmod(0o700)
        launch=Mock()
        state=r.run(0,[self.slot(str(self.path))],{("screen","left"):(0,0,10,10)},windows=lambda:[], available=lambda *a: True, launch=launch, place=Mock(),current=lambda:0,timeout=0)
        self.assertNotEqual(state,["placed"])
        launch.assert_not_called()
    def test_two_resources_same_application_fail_closed(self):
        slots=[self.slot(str(self.path)),self.slot("https://example.invalid/",zone="right")]
        launch=Mock()
        statuses=r.run(0,slots,{("screen","left"):(0,0,10,10),("screen","right"):(10,0,10,10)},windows=lambda:[], available=lambda *a: True, launch=launch,place=Mock(),current=lambda:0,timeout=0)
        self.assertEqual(statuses,["ambiguous","ambiguous"])
        launch.assert_not_called()
if __name__ == "__main__":
    unittest.main(verbosity=2)
