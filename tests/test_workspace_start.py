import tempfile
import unittest
from pathlib import Path
from zone_workspace_start import Slot, Window, load, save, preview, run

A = Slot("A", "left", "editor.desktop", "Editor")
B = Slot("A", "right", "browser.desktop", "Browser")
OFF = Slot("B", "right", "browser.desktop", "Browser")
RECT = (10, 20, 300, 250)
TARGETS = {("A", "left"): RECT, ("A", "right"): RECT}


class Scene:
    def __init__(self, initial=(), arrivals=(), launch_ok=True):
        self.now = 0
        self.initial = list(initial)
        self.arrivals = arrivals
        self.calls = []
        self.placed = []
        self.desktop = 1
        self.launch_ok = launch_ok
    def windows(self):
        return self.initial + [win for t, win in self.arrivals if self.now >= t]
    def launch(self, app):
        self.calls.append(app)
        return self.launch_ok
    def place(self, window, slot, rect):
        self.placed.append((window.xid, slot, rect))
        return True
    def sleep(self, delta):
        self.now += delta
    def run(self, slots, restore=False):
        return run(1, slots, TARGETS, windows=self.windows, available=lambda _app: True,
                   launch=self.launch, place=self.place, current=lambda: self.desktop,
                   restore=restore, timeout=1, clock=lambda: self.now, sleep=self.sleep)


class Gate(unittest.TestCase):
    def test_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "zones.conf"
            file.write_text("unchanged")
            self.assertEqual(load(file), {})
            save(file, {0: [A], 2: [B]})
            self.assertEqual(load(file), {0: [A], 2: [B]})
            self.assertEqual(file.read_text(), "unchanged")
            with self.assertRaises(ValueError):
                save(file, {0: [Slot("A", "left", "../app.desktop", "Editor")]})
            self.assertEqual(load(file), {0: [A], 2: [B]})
    def test_preview_read_only_and_skip_disconnected(self):
        s = Scene()
        self.assertEqual(preview(1, [A, OFF], TARGETS, s.windows(), lambda _app: True),
                         ["ready", "no-target"])
        self.assertEqual(s.run([OFF]), ["no-target"])
        self.assertEqual((s.calls, s.placed), ([], []))
    def test_existing_repeat_and_restore(self):
        s = Scene([Window(1, 0, "Editor"), Window(2, 1, "editor")])
        self.assertEqual(s.run([A]), ["existing"])
        self.assertEqual((s.calls, s.placed), ([], []))
        self.assertEqual(s.run([A], restore=True), ["placed"])
        self.assertEqual(s.placed, [(2, A, RECT)])
    def test_new_after_delay_and_ignore_foreign(self):
        s = Scene([Window(1, 0, "Editor")], [(0.3, Window(2, 1, "Editor"))])
        self.assertEqual(s.run([A]), ["placed"])
        self.assertEqual(s.run([A]), ["existing"])
        self.assertEqual(s.calls, ["editor.desktop"])
        self.assertEqual(s.placed, [(2, A, RECT)])
    def test_independent_launches_and_timeout(self):
        s = Scene(arrivals=[(0.3, Window(6, 1, "Browser"))])
        self.assertEqual(s.run([A, B]), ["timeout", "placed"])
        self.assertCountEqual(s.calls, [A.app, B.app])
        self.assertEqual(s.placed, [(6, B, RECT)])
        self.assertLess(s.now, 1.3)
    def test_same_class_ambiguity(self):
        s = Scene([Window(1, 1, "Editor", "One"), Window(2, 1, "Editor", "Two")])
        self.assertEqual(s.run([A], restore=True), ["ambiguous"])
        self.assertEqual((s.calls, s.placed), ([], []))
        specific = Slot("A", "left", "editor.desktop", "Editor", "One")
        self.assertEqual(s.run([specific], restore=True), ["placed"])
        self.assertEqual(s.placed, [(1, specific, RECT)])
    def test_same_app_two_empty_slots(self):
        second = Slot("A", "right", A.app, A.wm_class)
        s = Scene()
        self.assertEqual(s.run([A, second]), ["ambiguous", "ambiguous"])
        self.assertEqual(s.calls, [])
    def test_workspace_switch_before_launch(self):
        s = Scene()
        s.desktop = 0
        self.assertEqual(s.run([A]), ["workspace-changed"])
        self.assertEqual((s.calls, s.placed), ([], []))
    def test_workspace_switch_while_waiting(self):
        s = Scene(arrivals=[(0.3, Window(3, 1, "Editor"))])
        tick = s.sleep
        def sleep(amount):
            tick(amount)
            s.desktop = 0
        s.sleep = sleep
        self.assertEqual(s.run([A]), ["workspace-changed"])
        self.assertFalse(s.placed)
    def test_switch_between_launches_does_not_open_next_app(self):
        s = Scene()
        first = s.launch
        def launch(app):
            result = first(app)
            s.desktop = 0
            return result
        s.launch = launch
        self.assertEqual(s.run([A, B]), ["workspace-changed", "workspace-changed"])
        self.assertEqual(s.calls, [A.app])
        self.assertFalse(s.placed)

    def test_launch_fails(self):
        s = Scene(launch_ok=False)
        self.assertEqual(s.run([A]), ["launch-failed"])
        self.assertFalse(s.placed)


if __name__ == "__main__":
    unittest.main()
