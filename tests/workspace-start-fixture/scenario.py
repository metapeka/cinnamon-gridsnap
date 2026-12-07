import json
from dataclasses import asdict
import os
import subprocess
import sys
import time
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk
import window_backend as wb
from zone_workspace_start import Slot, save
from zone_workspace_start_live import Backend, _snapshot, _run_lock


tmp = Path(os.environ["TEST_ROOT"])
conf = tmp / "wm-layout.conf"
conf.write_text("[zones]\nleft = 0.03,0.08,0.46,0.7\nright = 0.52,0.08,0.45,0.7\n"
                "[workspace-start]\nkey = <Super><Alt>b\n")
apps = Path(os.environ["XDG_DATA_HOME"]) / "applications"
apps.mkdir(parents=True, exist_ok=True)
fixture = Path(__file__).with_name("window.py")
for desktop, title, cls, delay in [
        ("gridsnap-test-editor", "Slow editor", "TestEditor", 1200),
        ("gridsnap-test-browser", "Local browser", "TestBrowser", 250)]:
    (apps / f"{desktop}.desktop").write_text(
        f"[Desktop Entry]\nName={title}\nType=Application\nStartupWMClass={cls}\n"
        f"Exec=/usr/bin/python3 \"{fixture}\" {cls} \"{title}\" {delay}\n")
def cmd(*parts):
    return subprocess.check_output(parts, text=True)
def until(predicate, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if ret := predicate():
            return ret
        time.sleep(0.06)
    raise AssertionError("Condition did not become true")
def current(ws):
    cmd("xdotool", "set_desktop", str(ws))
    until(lambda: wb.current_workspace() == ws)
def window(cls, ws):
    matches = [w for w in _snapshot() if w.workspace == ws and w.wm_class == cls]
    return matches[0] if len(matches) == 1 else None
def frame(win):
    return wb.read_frame(win.xid, wb.frame_extents(win.xid))
def at(actual, expected):
    return all(abs(a-b) <= 4 for a,b in zip(actual, expected))
def startup(*args, expected=None):
    result = subprocess.run([sys.executable, "zone_workspace_start_live.py", "--conf", str(conf),
                             "--json", *args], text=True, capture_output=True, timeout=30)
    print("START", result.returncode, result.stdout.strip(), result.stderr.strip(), flush=True)
    payload = json.loads(result.stdout)
    if expected is not None:
        assert payload["statuses"] == expected, payload
    return payload

assert Gtk.init_check()[0] and Gdk.Display.get_default()
cmd("xdotool", "set_num_desktops", "2")
until(lambda: " = 2" in cmd("xprop", "-root", "_NET_NUMBER_OF_DESKTOPS"))
current(0)
foreign_proc = subprocess.Popen([sys.executable, str(fixture), "TestEditor", "Foreign editor", "0"])
try:
    foreign = until(lambda: window("TestEditor", 0))
    # Measure a settled frame, not the application's first map/configure.
    cmd("xdotool", "windowmove", str(foreign.xid), "82", "610")
    foreign_rect = until(lambda: (rect if (rect := frame(foreign)) and rect[1] >= 570 else None))
    current(1)
    backend = Backend(conf)
    output, zones = next(iter(backend.outputs(1).items()))
    left = Slot(output, "left", "gridsnap-test-editor.desktop", "TestEditor")
    right = Slot(output, "right", "gridsnap-test-browser.desktop", "TestBrowser")
    off = Slot("OFFLINE-TEST", "right", right.app, right.wm_class)
    save(conf, {1: [left, right, off]})
    assert backend.preview(1, [left,right,off]) == ["ready", "ready", "no-target"]
    print("PASS preflight: two ready, missing monitor skipped", flush=True)
    startup(expected=["placed", "placed", "no-target"])
    local = until(lambda: window("TestEditor", 1))
    fast = until(lambda: window("TestBrowser", 1))
    assert local.xid != foreign.xid and frame(foreign) == foreign_rect, (local, foreign, frame(foreign), foreign_rect)
    assert at(frame(local), zones["left"]) and at(frame(fast), zones["right"])
    print("PASS two clean launches, slow editor, foreign window unchanged", flush=True)
    cmd("xdotool", "windowmove", str(local.xid), "356", "175")
    until(lambda: not at(frame(local), zones["left"]))
    moved = frame(local)
    startup(expected=["existing", "existing", "no-target"])
    assert window("TestEditor", 1).xid == local.xid and frame(local) == moved
    print("PASS repeat: no duplicates, manual placement unchanged", flush=True)
    def retry(slot, expected):
        startup("--workspace", "1", "--retry-slot", json.dumps(asdict(slot)), expected=[expected])

    cmd("xdotool", "windowmove", str(fast.xid), "315", "300")
    until(lambda: not at(frame(fast), zones["right"]))
    fast_manual = frame(fast)
    retry(left, "placed")
    assert at(frame(local), zones["left"])
    assert frame(fast) == fast_manual and frame(foreign) == foreign_rect
    assert window("TestEditor", 1).xid == local.xid
    current(0)
    retry(left, "workspace-changed")
    current(1)
    absent = Slot(output, "left", "gridsnap-test-editor.desktop", "DoesNotExist")
    save(conf, {1: [absent, right, off]})
    retry(left, "recipe-changed")
    retry(absent, "retry-no-window")
    assert window("TestEditor", 1).xid == local.xid
    assert not any(w.wm_class == "DoesNotExist" for w in _snapshot())
    save(conf, {1: [left, right, off]})
    print("PASS single-zone retry leaves other windows alone and never relaunches", flush=True)
    startup("--restore", expected=["placed", "placed", "no-target"])
    assert at(frame(local), zones["left"]) and frame(foreign) == foreign_rect
    print("PASS explicit restore uses only current workspace", flush=True)
    with _run_lock(conf):
        assert startup()["error"]
    print("PASS overlapping invocations blocked", flush=True)
    out = cmd(sys.executable, "setup-hotkeys.py", "--conf", str(conf), "--list")
    assert "workspace startup" in out and "<Super><Alt>b" in out, out
    print("PASS opt-in hotkey plan; nothing installed", flush=True)
finally:
    foreign_proc.terminate()
    foreign_proc.wait(timeout=5)
