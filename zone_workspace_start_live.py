"""Explicit workspace startup on Cinnamon/X11: manual run, retry and opt-in login."""
import argparse
from contextlib import contextmanager
from dataclasses import asdict
import fcntl
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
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
    "invalid-resource": _("Resource is not a safe local file, directory, or HTTP(S) URL"),
    "unsupported-resource": _("The selected application does not accept this kind of resource"),
    "missing-resource": _("The saved file or folder is unavailable"),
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

# Login startup runs at most once per graphical session and config. The wait for
# a usable X11 window manager is bounded: login autostart must never hang.
LOGIN_TIMEOUT = 15.0
LOGIN_INTERVAL = 0.2
LOGIN_STARTED = "started"
LOGIN_SKIPPED = "skipped"
LOGIN_FAILED = "failed"


def load_hotkey(conf):
    """Read the optional binding using the same config syntax as existing bindings."""
    try:
        data = _read_conf(conf, missing_ok=True)
        return data.get("workspace-start", "key", fallback="").strip() if data else ""
    except (OSError, ValueError):
        return ""


def _one_workspace(value):
    """Exactly one one-based workspace number, or ``None``.

    This deliberately accepts nothing else: extra values or a zero/negative
    number are a disabled login startup, not an excuse to guess a workspace.
    """
    parts = str(value).split()
    if len(parts) != 1 or not parts[0].isdecimal():
        return None
    number = int(parts[0])
    return number if number >= 1 else None


def load_login_workspace(conf):
    """The workspace from ``[workspace-start] login-workspace``, or ``None``.

    Login startup is off by default. An absent/blank key, a non-numeric value or
    a list of workspaces leaves it off; a malformed config does not make login
    fatal either.
    """
    try:
        data = _read_conf(conf, missing_ok=True)
        if not data:
            return None
        return _one_workspace(data.get("workspace-start", "login-workspace", fallback=""))
    except (OSError, ValueError, SystemExit):
        return None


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


def private_runtime(path):
    """Whether only its owner can read or write the runtime directory."""
    if not path or not os.path.isabs(os.fspath(path)):
        return False
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return (stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) & 0o700 == 0o700
            and stat.S_IMODE(info.st_mode) & 0o066 == 0)


def _is_cinnamon(env):
    """Whether the session declares Cinnamon as one of its desktop names."""
    desktop = str(env.get("XDG_CURRENT_DESKTOP") or "")
    return any(
        part.strip().casefold() in ("cinnamon", "x-cinnamon")
        for part in desktop.split(":")
    )


def verify_login_session(env=None, *, run=None, user=None):
    """``(session id, None)`` for a verified graphical login of this user, else a reason.

    ``loginctl`` is the authority for the login identity: the XDG session id alone
    is not trusted, because a stale Wayland/greeter value can leak into the
    environment. The caller can pass a fake ``run`` in unit tests.
    """
    env = os.environ if env is None else env
    session = str(env.get("XDG_SESSION_ID") or "").strip()
    if not session:
        return None, "no-login-session"
    run = subprocess.run if run is None else run
    user = getpass.getuser() if user is None else user
    try:
        result = run(
            ["loginctl", "show-session", session,
             "-p", "Type", "-p", "Class", "-p", "Active", "-p", "Name"],
            capture_output=True, text=True, timeout=2, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None, "no-login-session"
    if getattr(result, "returncode", 1) != 0:
        return None, "no-login-session"
    fields = {}
    for line in (result.stdout or "").splitlines():
        key, separator, value = line.partition("=")
        if separator:
            fields[key.strip()] = value.strip()
    if (fields.get("Type") != "x11"
            or fields.get("Class") != "user"
            or fields.get("Active") != "yes"):
        return None, "not-graphical-login"
    if not user or fields.get("Name") != user:
        return None, "not-login-user"
    return session, None


def wait_for_wm(ready, *, timeout=LOGIN_TIMEOUT, interval=LOGIN_INTERVAL,
                clock=time.monotonic, sleep=time.sleep):
    """Poll ``ready`` until the bounded deadline; never switch or inspect desktops."""
    clock = clock or time.monotonic
    sleep = sleep or time.sleep
    delay = max(0.01, float(interval))
    deadline = clock() + max(0.0, float(timeout))
    polls = max(1, int(max(0.0, float(timeout)) / delay) + 1)
    for _attempt in range(polls):
        try:
            if ready():
                return True
        except Exception:
            pass
        remaining = deadline - clock()
        if remaining <= 0:
            return False
        sleep(min(delay, remaining))
    return False


def claim_login(conf, session, env=None):
    """Atomically claim this graphical session and config; ``False`` means already claimed.

    The marker is keyed by the verified login session and the resolved config path
    and is never removed: a second invocation in the same session must not launch,
    including after the first launch failed. ``O_EXCL`` makes the claim a single
    winner even when two invocations race.
    """
    env = os.environ if env is None else env
    runtime = env.get("XDG_RUNTIME_DIR")
    if not private_runtime(runtime):
        raise OSError("XDG_RUNTIME_DIR is not private")
    directory = Path(runtime) / "gridsnap"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not private_runtime(directory) or stat.S_IMODE(directory.lstat().st_mode) != 0o700:
        raise OSError("GridSnap marker directory is not private")
    identity = f"{session}:{Path(conf).resolve()}"
    key = hashlib.sha256(identity.encode()).hexdigest()[:20]
    marker = directory / f"login-{key}.marker"
    try:
        fd = os.open(
            marker,
            os.O_CLOEXEC | os.O_EXCL | os.O_NOFOLLOW | os.O_CREAT | os.O_WRONLY,
            0o600,
        )
    except FileExistsError:
        return False
    try:
        os.write(fd, json.dumps({
            "config": str(Path(conf).resolve()),
            "session": session,
        }).encode() + b"\n")
    finally:
        os.close(fd)
    return True


def login(conf, *, execute, env=None, clock=time.monotonic, sleep=time.sleep,
          timeout=LOGIN_TIMEOUT, interval=LOGIN_INTERVAL, wm_ready=None,
          current=None, verify=None, claim=None):
    """Run the configured login workspace once; return a JSON-ready status mapping.

    The mapping is ``{"state", "reason", "workspace", "statuses", "error"}`` with
    ``state`` one of ``started``/``skipped``/``failed``. A skipped run carries an
    explicit machine-readable ``reason`` and never reaches ``execute``. There is
    no UI, no workspace switching, no retry and no command text in the result.
    """
    env = os.environ if env is None else env
    result = {
        "state": LOGIN_SKIPPED,
        "reason": "disabled",
        "workspace": None,
        "statuses": [],
        "error": None,
    }
    workspace = load_login_workspace(conf)
    if workspace is None:
        return result
    result["workspace"] = workspace
    if not {"cinnamon", "x-cinnamon"}.intersection(
            str(env.get("XDG_CURRENT_DESKTOP") or "").casefold().split(":")):
        result["reason"] = "not-cinnamon"
        return result
    if str(env.get("XDG_SESSION_TYPE") or "").strip().casefold() != "x11":
        result["reason"] = "not-x11"
        return result
    if not str(env.get("DISPLAY") or "").strip():
        result["reason"] = "no-display"
        return result
    if not private_runtime(env.get("XDG_RUNTIME_DIR")):
        result["reason"] = "no-private-runtime"
        return result
    verify = verify_login_session if verify is None else verify
    try:
        session, reason = verify(env)
    except Exception:
        session, reason = None, "no-login-session"
    if session is None:
        result["reason"] = reason or "no-login-session"
        return result
    ready = (lambda: wb.read_session_id() is not None) if wm_ready is None else wm_ready
    if not wait_for_wm(ready, timeout=timeout, interval=interval, clock=clock, sleep=sleep):
        result["reason"] = "wm-timeout"
        return result
    active = wb.current_workspace if current is None else current
    try:
        number = active()
    except Exception:
        number = None
    if number is None or number + 1 != workspace:
        result["reason"] = "workspace-not-current"
        return result
    claim = claim_login if claim is None else claim
    try:
        claimed = claim(conf, session, env)
    except OSError:
        result["reason"] = "claim-failed"
        return result
    if not claimed:
        result["reason"] = "duplicate"
        return result
    try:
        _slots, statuses = execute(workspace)
    except Exception as exc:
        result["state"] = LOGIN_FAILED
        result["reason"] = "execution-failed"
        result["error"] = str(exc) or FAILED
        return result
    result["state"] = LOGIN_STARTED
    result["reason"] = "executed"
    result["statuses"] = list(statuses)
    return result


def login_text(result):
    """A concise one-line (or per-zone) login status; never opens a dialog."""
    if result["state"] == LOGIN_FAILED:
        return result["error"] or FAILED
    if result["state"] == LOGIN_STARTED:
        return "\n".join(STATUS.get(code, code) for code in result["statuses"]) or EMPTY
    return _("Login workspace startup skipped: {reason}").format(reason=result["reason"])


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

    @staticmethod
    def _accepts_resource(app, uri):
        return app.supports_uris() or (uri.startswith("file:") and app.supports_files())

    def _supports_resource(self, key, uri):
        app = self._app(key)
        return app is not None and self._accepts_resource(app, uri)

    def preview(self, workspace, slots):
        return recipes.preview(workspace, slots, self._targets(workspace, slots),
                               _snapshot(), lambda key: self._app(key) is not None,
                               supports_resource=self._supports_resource)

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

            def launch(key, uri=""):
                if self.current() != workspace:
                    return False
                app = self._app(key)
                if app is None:
                    return False
                if uri and (not self._accepts_resource(app, uri)
                            or (uri.startswith("file:")
                                and (recipes.resource_uri(uri) != uri
                                     or recipes.local_resource_missing(uri)))):
                    return False
                context = display.get_app_launch_context()
                context.set_desktop(workspace)
                # The launched GUI must not keep our short command's report pipes open.
                flags = (GLib.SpawnFlags.SEARCH_PATH | GLib.SpawnFlags.STDOUT_TO_DEV_NULL
                         | GLib.SpawnFlags.STDERR_TO_DEV_NULL)
                return bool(app.launch_uris_as_manager([uri] if uri else [], context, flags))

            return slots, recipes.run(workspace, slots, targets, windows=_snapshot,
                                      available=lambda key: self._app(key) is not None,
                                      supports_resource=self._supports_resource,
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


def _run_login(args):
    """The explicit login entry point: checks, bounded wait, one claim, one execute."""
    def execute(workspace):
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, Gtk
        Gdk.set_allowed_backends("x11")
        if not Gtk.init_check()[0]:
            raise RuntimeError(FAILED)
        return Backend(args.conf).execute(workspace - 1)

    result = login(args.conf, execute=execute)
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(login_text(result))
    return int(result["state"] == LOGIN_FAILED or (
        result["state"] == LOGIN_STARTED
        and any(code not in ("existing", "placed") for code in result["statuses"])))


def main(argv=None):
    parser = argparse.ArgumentParser(description=_("Start the saved workspace recipe"))
    parser.add_argument("--conf", default=zt.default_conf())
    parser.add_argument("--workspace", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--restore", action="store_true")
    parser.add_argument("--retry-slot", help=argparse.SUPPRESS)
    parser.add_argument("--login", action="store_true",
                        help=_("Start the configured login workspace"))
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    modes.add_argument("--show-report", action="store_true")
    args = parser.parse_args(argv)
    if args.login:
        if (args.workspace is not None or args.restore
                or args.retry_slot is not None or args.show_report):
            parser.error(
                "--login cannot be combined with --workspace, --restore, "
                "--retry-slot or --show-report"
            )
        return _run_login(args)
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
