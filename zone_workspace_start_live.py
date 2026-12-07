"""Explicit workspace startup on Cinnamon/X11; no startup hook or daemon state."""
import argparse
from contextlib import contextmanager
from dataclasses import asdict
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

import window_backend as wb
import zone_workspace_start as recipes
from zone_config import _read_conf, zt
from zone_i18n import _

STATUS = {
    "ready": _("Ready to open"),
    "existing": _("Already open; left in place"),
    "no-target": _("Monitor or zone unavailable"),
    "no-app": _("Application unavailable"),
    "ambiguous": _("Window match is ambiguous"),
    "placed": _("Placed"),
    "launch-failed": _("Could not open the application"),
    "timeout": _("No matching window appeared"),
    "place-failed": _("Could not place the window"),
    "workspace-changed": _("Active workspace changed"),
    "retry-no-window": _("No open matching window on this workspace"),
    "recipe-changed": _("The saved assignment changed; run the updated recipe first"),
}
BUSY = _("A workspace startup is already running.")
NOT_CURRENT = _("Switch to this workspace before starting it.")
EMPTY = _("No apps are assigned to this workspace.")
FAILED = _("Workspace startup could not run.")


def load_hotkey(conf):
    """Read the optional binding using the same config syntax as existing bindings."""
    try:
        data = _read_conf(conf, missing_ok=True)
        return data.get("workspace-start", "key", fallback="").strip() if data else ""
    except (OSError, ValueError):
        return ""


def _gio():
    from gi.repository import Gio
    return Gio


def _resize_tolerance(xid):
    """Allow the size quantization declared by this window, not a blanket fudge."""
    try:
        hints = subprocess.check_output(
            ["xprop", "-id", hex(xid), "WM_NORMAL_HINTS"],
            text=True, stderr=subprocess.DEVNULL, timeout=0.5,
            env={**os.environ, "LC_ALL": "C"},
        )
        match = re.search(r"resize increment:\s*(\d+) by (\d+)\b", hints)
        if match:
            return tuple(max(4, min(32, int(step) - 1)) for step in match.groups())
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return (4, 4)


def _snapshot():
    """Get normal managed windows; don't guess their workspace when metadata is missing."""
    def xprop(*args):
        return subprocess.check_output(
            ["xprop", *args], text=True, stderr=subprocess.DEVNULL, timeout=1,
        )
    raw = xprop("-root", "_NET_CLIENT_LIST")
    if "_NET_CLIENT_LIST(WINDOW)" not in raw:
        raise RuntimeError("Managed X11 window list unavailable")
    found = []
    for xid in re.findall(r"0x[0-9a-fA-F]+", raw):
        try:
            raw = xprop("-id", xid, "_NET_WM_DESKTOP", "WM_CLASS", "_NET_WM_NAME",
                        "WM_NAME", "_NET_WM_WINDOW_TYPE", "WM_TRANSIENT_FOR")
        except subprocess.CalledProcessError:
            continue  # A window closed while reading.
        props = wb._xprop_props("\n".join(
            line for line in raw.splitlines() if re.match(r"^\w+\([^)]+\)\s*=", line)
        ))
        kind = " ".join(props.get("_NET_WM_WINDOW_TYPE", ()))
        ignored = ((kind and kind != "_NET_WM_WINDOW_TYPE_NORMAL")
                   or bool(props.get("WM_TRANSIENT_FOR")))
        desktop = " ".join(props.get("_NET_WM_DESKTOP", ())).strip()
        cls = wb._strings(" ".join(props.get("WM_CLASS", ())))
        title = wb._strings(" ".join(props.get("_NET_WM_NAME") or props.get("WM_NAME") or ()))
        number = int(desktop) if desktop.isdecimal() else -1
        # Include unknown windows in the initial global XID snapshot so they
        # cannot later be mistaken for newly opened windows.
        found.append(recipes.Window(int(xid, 16), number if not ignored else -1,
                                    cls[-1] if cls and not ignored else "",
                                    title[0] if title else ""))
    return found


@contextmanager
def _run_lock(conf):
    """Serialize editor and hotkey runs for the config on this X display."""
    path = Path(zt.config_home()) / "gridsnap"
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    base = Path(runtime) if runtime else Path(path)
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = hashlib.sha256(f"{Path(conf).resolve()}:{os.getenv('DISPLAY')}".encode()).hexdigest()[:20]
    fd = os.open(base / f"gridsnap-start-{key}.lock",
                 os.O_CLOEXEC | os.O_NOFOLLOW | os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(BUSY) from exc
        yield
    finally:
        os.close(fd)


class Backend:
    def __init__(self, conf):
        self.conf = Path(conf).absolute()

    def load(self):
        return recipes.load(self.conf)

    def save(self, data):
        recipes.save(self.conf, data)

    def current(self):
        return wb.current_workspace()

    def outputs(self, workspace):
        out = {}
        screens = zt.monitor_outputs()
        fallback = zt.grid_for_workspace(self.conf, workspace)
        for name, area in screens:
            if not name:
                continue
            layout, _profile = zt.grid_for_output(
                self.conf, name, fallback=fallback, workspace=workspace, quiet=True,
            )
            out[name] = {zone: layout.rect(zone, area, name) for zone in layout.zones_for(name)}
        return out

    def _targets(self, workspace, slots):
        monitors = {name.casefold(): zones for name, zones in self.outputs(workspace).items()}
        return {(s.output, s.zone): monitors[s.output.casefold()][s.zone] for s in slots
                if s.zone in monitors.get(s.output.casefold(), {})}

    def apps(self):
        out = {}
        for app in _gio().AppInfo.get_all():
            if app.should_show() and (key := app.get_id()):
                startup_class = getattr(app, "get_startup_wm_class", lambda: None)()
                out[key] = (key, app.get_display_name() or key, startup_class or "")
        return sorted(out.values(), key=lambda row: (row[1].casefold(), row[0]))

    def open_windows(self, workspace):
        return [win for win in _snapshot() if win.workspace == workspace and win.wm_class]

    @staticmethod
    def _app(key):
        app = _gio().DesktopAppInfo.new(key)
        return app if app is not None and app.should_show() else None

    def preview(self, workspace, slots):
        return recipes.preview(workspace, slots, self._targets(workspace, slots),
                               _snapshot(), lambda key: self._app(key) is not None)

    def execute(self, workspace, restore=False):
        from gi.repository import Gdk, GLib
        display = Gdk.Display.get_default()
        if display is None or not os.environ.get("DISPLAY"):
            raise RuntimeError(FAILED)
        with _run_lock(self.conf):
            if self.current() != workspace:
                raise RuntimeError(NOT_CURRENT)
            slots = self.load().get(workspace, [])
            if not slots:
                return slots, []
            targets = self._targets(workspace, slots)

            def launch(key):
                if self.current() != workspace:
                    return False
                app = self._app(key)
                if app is None:
                    return False
                context = display.get_app_launch_context()
                context.set_desktop(workspace)
                # The launched GUI must not keep our short command's report pipes open.
                flags = (GLib.SpawnFlags.SEARCH_PATH | GLib.SpawnFlags.STDOUT_TO_DEV_NULL
                         | GLib.SpawnFlags.STDERR_TO_DEV_NULL)
                return bool(app.launch_uris_as_manager([], context, flags))

            return slots, recipes.run(workspace, slots, targets, windows=_snapshot,
                                      available=lambda key: self._app(key) is not None,
                                      launch=launch, place=lambda w, s, r: self._place(workspace, w, s, r),
                                      current=self.current,
                                      restore=restore)

    def _place(self, workspace, window, slot, rect):
        if self._targets(workspace, [slot]).get((slot.output, slot.zone)) != rect:
            return False
        wm_class, title = wb.window_class_title(window.xid)
        if (wm_class.casefold() != slot.wm_class.casefold()
                or slot.title.casefold() not in title.casefold()
                or wb.window_workspace(window.xid) != workspace
                or self.current() != workspace):
            return False
        tolerance = (4, 4, *_resize_tolerance(window.xid))
        zt.apply_zone(window.xid, rect, quiet=True)
        for _attempt in range(10):
            extents = wb.frame_extents(window.xid)
            actual = wb.read_frame(window.xid, extents)
            if actual is not None and all(abs(a - b) <= t for a, b, t in zip(actual, rect, tolerance)):
                return True
            time.sleep(0.03)
        return False

    def execute_retry(self, workspace, slot):
        """Re-read the current saved target; never run a desktop entry."""
        with _run_lock(self.conf):
            if self.current() != workspace:
                return "workspace-changed"
            slots = self.load().get(workspace, [])
            if slot not in slots:
                return "recipe-changed"
            return recipes.retry_existing(
                workspace, slot, slots, self._targets(workspace, [slot]),
                windows=_snapshot, current=self.current,
                place=lambda w, s, r: self._place(workspace, w, s, r),
            )

    def start(self, workspace, on_done, restore=False):
        self._request(workspace, on_done, ["--restore"] if restore else [])

    def retry(self, workspace, slot, on_done):
        """Try a single still-saved assignment. Child runs the same X11 lock."""
        def done(statuses, error):
            on_done(statuses[0] if len(statuses) == 1 else "place-failed", error)
        self._request(workspace, done, ["--retry-slot", json.dumps(asdict(slot))])

    def _request(self, workspace, on_done, args):
        """Run X11/GIO in a child, not on the dialog/UI thread."""
        from gi.repository import GLib

        def run_child():
            argv = [sys.executable, __file__, "--conf", str(self.conf), "--json",
                    "--workspace", str(workspace)]
            argv.extend(args)
            try:
                child = subprocess.run(argv, capture_output=True, text=True, timeout=35, check=False)
                result = json.loads(child.stdout)
                values, error = result["statuses"], result.get("error")
            except (OSError, ValueError, subprocess.SubprocessError, KeyError):
                values, error = [], FAILED

            def deliver():
                on_done(values, error)
                return False
            GLib.idle_add(deliver)

        threading.Thread(target=run_child, daemon=True).start()


def main(argv=None):
    parser = argparse.ArgumentParser(description=_("Start the saved workspace recipe"))
    parser.add_argument("--conf", default=zt.default_conf())
    parser.add_argument("--workspace", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--restore", action="store_true")
    parser.add_argument("--retry-slot", help=argparse.SUPPRESS)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    modes.add_argument("--show-report", action="store_true")
    args = parser.parse_args(argv)
    if args.retry_slot is not None and (not args.json or args.restore or args.workspace is None):
        parser.error("--retry-slot requires --json and --workspace, without --restore")

    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk
    Gdk.set_allowed_backends("x11")
    backend = Backend(args.conf)
    statuses, slots, error = [], [], None
    try:
        workspace = backend.current() if args.workspace is None else args.workspace
        if workspace is None or not Gtk.init_check()[0]:
            raise RuntimeError(NOT_CURRENT)
        if args.retry_slot is not None:
            slot = recipes._slot_from_mapping(json.loads(args.retry_slot))
            slots, statuses = [slot], [backend.execute_retry(workspace, slot)]
        else:
            slots, statuses = backend.execute(workspace, restore=args.restore)
    except (Exception, SystemExit) as exc:
        error = str(exc) if str(exc) in (BUSY, NOT_CURRENT, FAILED) else FAILED
        if error == FAILED:
            print(exc, file=sys.stderr)
    if args.json:
        print(json.dumps({"statuses": statuses, "error": error}))
    elif args.show_report and Gdk.Display.get_default() is not None:
        report = Gtk.MessageDialog(
            buttons=Gtk.ButtonsType.CLOSE, message_type=Gtk.MessageType.INFO,
            text=_("Workspace startup"),
        )
        lines = [f"{slot.output} / {slot.zone}: {STATUS.get(result, result)}"
                 for slot, result in zip(slots, statuses)]
        report.format_secondary_text(error or "\n".join(lines) or EMPTY)
        report.run()
        report.destroy()
    else:
        print(error or "\n".join(statuses) or EMPTY)
    return int(error is not None or any(code not in ("existing", "placed") for code in statuses))


if __name__ == "__main__":
    sys.exit(main())
