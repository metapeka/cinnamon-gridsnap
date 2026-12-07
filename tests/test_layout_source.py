import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.getcwd())
from zone_config import describe_layout_source, zt

BASE = "[zones]\nbase = 0, 0, 1, 1\n"
PROFILE = "[zones]\nprofile = 0, 0, .80, 1\n"


class SourceTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.path = self.root / "zones.conf"
        (self.root / "templates").mkdir()
        for name in ("screen", "desk"):
            (self.root / "templates" / (name + ".conf")).write_text(PROFILE)
        self.enterContext(patch.object(zt, "current_workspace", return_value=None))

    def describe(self, extra="", workspace=0, output="HDMI-1"):
        self.path.write_text(BASE + extra)
        before = self.path.read_bytes()
        v = describe_layout_source(str(self.path), output, workspace)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(set(v), {"source", "profile", "missing"})
        self.assertIsInstance(v["missing"], tuple)
        return v

    def test_monitor_wins_case_insensitively(self):
        self.assertEqual(self.describe("\n[workspaces]\n1 = desk\n[monitors]\nhdmi-1 = screen\n"),
                         dict(source="monitor", profile="screen", missing=()))

    def test_workspace_wins_over_default_and_is_zero_based(self):
        self.assertEqual(self.describe("\n[workspaces]\n2 = desk\n", workspace=1),
                         dict(source="workspace", profile="desk", missing=()))

    def test_default_when_unmapped(self):
        self.assertEqual(self.describe(), dict(source="default", profile=None, missing=()))

    def test_missing_monitor_falls_back_to_workspace(self):
        self.assertEqual(self.describe("\n[workspaces]\n1 = desk\n[monitors]\nHDMI-1 = absent\n"),
                         dict(source="workspace", profile="desk", missing=("absent",)))

    def test_missing_monitor_and_workspace_fall_back_to_default(self):
        self.assertEqual(self.describe("\n[workspaces]\n1 = absent_2\n[monitors]\nHDMI-1 = absent\n"),
                         dict(source="default", profile=None, missing=("absent", "absent_2")))

    def test_masked_workspace_is_not_reported_missing(self):
        self.assertEqual(self.describe("\n[workspaces]\n1 = absent\n[monitors]\nHDMI-1 = screen\n"),
                         dict(source="monitor", profile="screen", missing=()))

    def test_unknown_workspace_still_allows_monitor(self):
        self.assertEqual(self.describe("\n[workspaces]\n1 = desk\n[monitors]\nHDMI-1 = screen\n",
                                       workspace=None),
                         dict(source="monitor", profile="screen", missing=()))

    def test_malformed_profile_is_not_claimed_active(self):
        (self.root / "templates" / "screen.conf").write_text("[broken")
        self.assertEqual(self.describe("\n[monitors]\nHDMI-1 = screen\n")["source"], "unavailable")

if __name__ == "__main__":
    unittest.main(verbosity=2)
