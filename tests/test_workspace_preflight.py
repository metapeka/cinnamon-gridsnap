import contextlib, io, json, pathlib, tempfile, sys, unittest
import importlib.util
from unittest.mock import Mock, patch
import zone_workspace_start as r

class Resource(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.dir=pathlib.Path(self.tmp.name); self.output={("screen","left"):(1,1,200,200)}
    def slot(self,resource):
        return r.Slot("screen","left","sample.desktop","Sample",resource=resource)
    def expect(self, resource, status, targets=None):
        slot=self.slot(resource)
        targets = self.output if targets is None else targets
        self.assertEqual(r.preview(0,[slot],targets,[],lambda _a:True),[status])
        launch=Mock()
        self.assertEqual(r.run(0,[slot],targets,windows=lambda:[],available=lambda _a: True,launch=launch,place=Mock(),current=lambda:0,timeout=0),[status])
        launch.assert_not_called()
    def test_missing_file_and_uri(self):
        absent=self.dir/"calendar file.txt"
        self.expect(str(absent),"missing-resource")
        self.expect(absent.as_uri(),"missing-resource")
    def test_dangling_symlink(self):
        link=self.dir/"link"
        link.symlink_to(self.dir/"somewhere")
        self.expect(str(link),"missing-resource")
    def test_keep_absent_recipe(self):
        p=self.dir/"missing.txt"
        s=self.slot(str(p)); conf=self.dir/"zones.conf"
        r.save(conf,{0:[s]})
        self.assertEqual(r.load(conf),{0:[s]})
    def test_existing_directory_or_url(self):
        for val in (str(self.dir),"https://example.invalid/no-network"):
            self.assertEqual(r.preview(0,[self.slot(val)],self.output,[],lambda _a:True),["ready"])
    def test_invalid_unchanged_and_monitor_precedence(self):
        f=self.dir/"program";f.write_text("plain test data");f.chmod(0o700)
        self.expect(str(f),"invalid-resource")
        self.expect("sftp://example.invalid/path","invalid-resource")
        self.expect(str(self.dir/"missing"),"no-target",{})
    def test_reason_is_visible_and_grouped(self):
        from zone_workspace_start_live import STATUS
        self.assertEqual(STATUS["missing-resource"],"The saved file or folder is unavailable")
        self.assertEqual(r.attention_groups(["missing-resource"]),(("app",1),))
        self.assertEqual(r.remediation_key("missing-resource"),"resource")

class Hotkeys(unittest.TestCase):
    def setUp(self):
        spec=importlib.util.spec_from_file_location("hotkeys","setup-hotkeys.py")
        self.h=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.h)
    def test_json_does_not_write_or_disclose_commands(self):
        rows=[("alpha","<Super>b","/private/action1"),("beta","<Super>b","/private/action2")]
        out,err=io.StringIO(),io.StringIO()
        with patch.object(self.h,"planned",return_value=rows),patch.object(self.h,"conflicts_with_push_tile",return_value=[("left","<Super>Left")]),patch.object(self.h,"custom_ids",side_effect=AssertionError("custom list consulted")),patch.object(self.h,"gs_reset",side_effect=AssertionError("reset")),patch.object(sys,"argv",["setup-hotkeys.py","--list","--json"]),contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            self.assertIn(self.h.main(),(None,0))
        self.assertEqual(json.loads(out.getvalue()),{"schema_version":1,"bindings":[{"action":"alpha","binding":"<Super>b"},{"action":"beta","binding":"<Super>b"}],"duplicates":[{"binding":"<Super>b","actions":["alpha","beta"]}],"native_move_conflicts":[{"direction":"left","binding":"<Super>Left"}]})
        self.assertEqual(err.getvalue(),"")
    def test_json_rejects_any_mutation_before_planning(self):
        for argv in (["--json"],["--list","--json","--remove"]):
            with patch.object(self.h,"planned",side_effect=AssertionError("plan unexpectedly called")),patch.object(self.h,"remove_owned",side_effect=AssertionError("mutated")),patch.object(sys,"argv",["setup-hotkeys.py",*argv]),contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit) as exc:
                self.h.main()
            self.assertEqual(exc.exception.code,2)
if __name__=="__main__": unittest.main(verbosity=2)
