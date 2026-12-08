#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Storage tests for the workspace editor: load/save without switching desktops.

The editor API is checked on a temporary ``zones.conf`` and a ``templates``
directory: independent calls for two workspaces sharing one profile, the
monitor-profile priority marker, the legacy shared fallback, persistence of
rules/ignore/bindings, and rejection of unreadable input before any write.

Running:
    python3 tests/test_workspace_editor_storage.py
"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

try:
    import i18n_env  # noqa: F401  (the tests run in the source language)
except ImportError:  # a run of the form `python3 -m unittest tests.<module>`
    from tests import i18n_env  # noqa: F401

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import zone_config as zc  # noqa: E402

CONF = (
    "[grid]\ncols = 1.0\nrows = 1.0\n"
    "[zones]\nshared-main = 0, 0, 0.5, 1\n"
    "[zones:HDMI-1]\nshared-hdmi = 0, 0, 1, 0.5\n"
    "[keys]\nshared-main = <Super>1\n"
    "[rules]\nChrome = shared-main\n"
    "[ignore]\nclass = Shared\n"
    "[workspaces]\n1 = legacy\n2 = legacy\n3 = gone\n"
    "[monitors]\nHDMI-1 = screen\n"
    "[daemon]\nreflow = off\n"
    "[action:Main]\nrun = echo hi\n"
)

LEGACY_PROFILE = (
    "[grid]\ncols = 1.0\nrows = 1.0\n"
    "[zones]\nlegacy-main = 0, 0, 0.5, 1\n"
    "[zones:HDMI-1]\nlegacy-hdmi = 0.5, 0, 0.5, 1\n"
    "[rules]\nChrome = legacy-main\n"
    "[ignore]\nclass = Legacy\n"
    "[keys]\nlegacy-main = <Super>L\n"
)

SCREEN_PROFILE = "[grid]\ncols = 1.0\nrows = 1.0\n[zones]\nscreen-main = 0, 0, 1, 1\n"


def without_section(text, section):
    """The file text without the lines of one section (header and body)."""
    out, skip = [], False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            skip = stripped[1:-1].strip().lower() == section
        if not skip:
            out.append(line)
    return "\n".join(out)


class WorkspaceEditorStorageTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="gridsnap-ws-editor-")
        self.conf = os.path.join(self.dir, "zones.conf")
        self.templates = os.path.join(self.dir, "templates")
        os.makedirs(self.templates)
        self.write(self.conf, CONF)
        self.write(os.path.join(self.templates, "legacy.conf"), LEGACY_PROFILE)
        self.write(os.path.join(self.templates, "screen.conf"), SCREEN_PROFILE)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    @staticmethod
    def write(path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    @staticmethod
    def read(path):
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def profile_names(self):
        return sorted(
            entry[:-5]
            for entry in os.listdir(self.templates)
            if entry.endswith(".conf")
        )

    def test_loads_workspace_profile_and_independent_data(self):
        sets, extra, profile, overrides = zc.load_workspace_editor_state(self.conf, 0)
        self.assertEqual(profile, "legacy")
        self.assertEqual([z.name for z in sets[None]], ["legacy-main"])
        self.assertEqual([z.name for z in sets["HDMI-1"]], ["legacy-hdmi"])
        self.assertEqual(sets[None][0].binding, "<Super>L")
        self.assertEqual(extra, {"rules": ["Chrome = legacy-main"], "ignore": ["class = Legacy"]})
        self.assertEqual(overrides, {"hdmi-1"})

        # Mutating one result must not leak into a fresh load — the editor relies on
        # both workspaces being editable at the same time.
        sets[None][0].x = 0.9
        sets[None].append(zc.Zone("added", 0.5, 0, 0.5, 1))
        extra["rules"].append("Extra = legacy-main")
        extra["ignore"].clear()

        again, extra_again, profile_again, _ = zc.load_workspace_editor_state(self.conf, 0)
        self.assertIsNot(again[None][0], sets[None][0])
        self.assertEqual(again[None][0].x, 0.0)
        self.assertEqual([z.name for z in again[None]], ["legacy-main"])
        self.assertEqual(extra_again, {"rules": ["Chrome = legacy-main"], "ignore": ["class = Legacy"]})
        self.assertEqual(profile_again, "legacy")

    def test_shared_profile_twice_is_independent(self):
        first = zc.load_workspace_editor_state(self.conf, 0)
        second = zc.load_workspace_editor_state(self.conf, 1)
        self.assertEqual(first[2], "legacy")
        self.assertEqual(second[2], "legacy")
        self.assertIsNot(first[0][None][0], second[0][None][0])
        first[0][None][0].name = "changed"
        self.assertEqual(second[0][None][0].name, "legacy-main")

    def test_monitor_profile_priority_is_reported_not_merged(self):
        sets, _extra, _profile, overrides = zc.load_workspace_editor_state(self.conf, 0)
        self.assertIn("HDMI-1", sets)  # the workspace profile's own screen set
        self.assertEqual(overrides, {"hdmi-1"})

        missing = zc.load_workspace_editor_state(self.conf, 2)  # bound to absent "gone"
        self.assertIsNone(missing[2])
        self.assertEqual([z.name for z in missing[0][None]], ["shared-main"])
        self.assertNotIn("screen-main", [z.name for zones in missing[0].values() for z in zones])
        self.assertEqual(overrides, {"hdmi-1"})

        os.unlink(os.path.join(self.templates, "screen.conf"))
        self.assertEqual(zc.load_workspace_editor_state(self.conf, 0)[3], set())

    def test_save_snapshots_shared_profile_and_persists(self):
        before_legacy = self.read(os.path.join(self.templates, "legacy.conf"))
        before_conf = self.read(self.conf)
        before_profiles = self.profile_names()

        solo = zc.Zone("solo", 0, 0, 0.5, 0.5, "<Super>S")
        hdmi = zc.Zone("solo-hdmi", 0.5, 0, 0.5, 0.5, "<Super>H")
        name = zc.save_workspace_editor_state(
            self.conf,
            0,
            [solo],
            {"HDMI-1": [hdmi]},
            {"rules": ["Firefox = solo"], "ignore": ["class = Ignored"]},
        )

        self.assertNotIn(name, ("legacy", "screen", "gone"))
        self.assertEqual(self.read(os.path.join(self.templates, "legacy.conf")), before_legacy)
        self.assertEqual(
            zc.load_workspace_map(self.conf), {1: name, 2: "legacy", 3: "gone"}
        )
        self.assertEqual(zc.load_monitor_map(self.conf), {"hdmi-1": "screen"})
        # Everything except [workspaces] stays byte for byte.
        self.assertEqual(
            without_section(self.read(self.conf), "workspaces"),
            without_section(before_conf, "workspaces"),
        )

        sets, extra, profile, overrides = zc.load_workspace_editor_state(self.conf, 0)
        self.assertEqual(profile, name)
        self.assertEqual([z.name for z in sets[None]], ["solo"])
        self.assertEqual(sets[None][0].binding, "<Super>S")
        self.assertEqual([z.name for z in sets["HDMI-1"]], ["solo-hdmi"])
        self.assertEqual(extra, {"rules": ["Firefox = solo"], "ignore": ["class = Ignored"]})
        self.assertEqual(overrides, {"hdmi-1"})

        # The other workspace still uses the untouched shared profile.
        other = zc.load_workspace_editor_state(self.conf, 1)
        self.assertEqual(other[2], "legacy")
        self.assertEqual([z.name for z in other[0][None]], ["legacy-main"])
        self.assertEqual(len(self.profile_names()), len(before_profiles) + 1)

        # A second save makes a new snapshot and moves only this workspace.
        name2 = zc.save_workspace_editor_state(
            self.conf, 0, [zc.Zone("solo2", 0, 0, 1, 1)], {}, {}
        )
        self.assertNotEqual(name2, name)
        self.assertEqual(zc.load_workspace_map(self.conf), {1: name2, 2: "legacy", 3: "gone"})
        self.assertEqual(
            [z.name for z in zc.load_workspace_editor_state(self.conf, 0)[0][None]], ["solo2"]
        )
        self.assertEqual(
            [z.name for z in zc.load_workspace_editor_state(self.conf, 1)[0][None]],
            ["legacy-main"],
        )

    def test_rejects_bad_input_before_any_write(self):
        before_conf = self.read(self.conf)
        before_profiles = self.profile_names()
        good = zc.Zone("good", 0, 0, 1, 1)
        cases = [
            (-1, [good], None, {}),
            (True, [good], None, {}),
            ("0", [good], None, {}),
            (0.5, [good], None, {}),
            (0, [], None, {}),
            (0, [zc.Zone("zero", 0, 0, 0, 1)], None, {}),
            (0, [zc.Zone("wide", 0.9, 0, 0.2, 1)], None, {}),
            (0, [zc.Zone("nan", float("nan"), 0, 0.5, 1)], None, {}),
            (0, [good], {"HDMI-1": []}, {}),
            (0, [good], None, {"rules": ["Chrome = missing"]}),
            (0, [zc.Zone("a", 0, 0, 0.5, 1), zc.Zone("A", 0.5, 0, 0.5, 1)], None, {}),
            (0, [good], None, {"daemon": []}),
        ]
        for workspace, zones, monitors, extra in cases:
            with self.subTest(workspace=workspace, zones=zones, monitors=monitors, extra=extra):
                with self.assertRaises(ValueError):
                    zc.save_workspace_editor_state(self.conf, workspace, zones, monitors, extra)
        self.assertEqual(self.read(self.conf), before_conf)
        self.assertEqual(self.profile_names(), before_profiles)
        self.assertEqual([n for n in os.listdir(self.dir) if n.startswith(".zones-")], [])

    def test_failed_commit_leaves_unreferenced_backup_and_does_not_reuse_it(self):
        before_conf = self.read(self.conf)
        before_profiles = set(self.profile_names())
        with mock.patch.object(zc.os, "replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                zc.save_workspace_editor_state(
                    self.conf, 0, [zc.Zone("kept", 0, 0, 1, 1)], None, {}
                )
        self.assertEqual(self.read(self.conf), before_conf)
        self.assertEqual(zc.load_workspace_map(self.conf), {1: "legacy", 2: "legacy", 3: "gone"})
        self.assertEqual([n for n in os.listdir(self.dir) if n.startswith(".zones-")], [])
        backup = set(self.profile_names()) - before_profiles
        self.assertEqual(len(backup), 1)
        backup_name = backup.pop()

        name = zc.save_workspace_editor_state(
            self.conf, 0, [zc.Zone("fresh", 0, 0, 1, 1)], None, {}
        )
        self.assertNotEqual(name, backup_name)
        self.assertEqual(zc.load_workspace_map(self.conf)[1], name)


if __name__ == "__main__":
    unittest.main()
