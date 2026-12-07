"""Pure tests for the opt-in login entry point of workspace startup.

No X server, no GTK, no loginctl and no real desktop are involved: environment,
clock, readiness, session verification and execution are injected.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import zone_workspace_start_live as live  # noqa: E402


def write_conf(path, workspace):
    path.write_text(f"[workspace-start]\nlogin-workspace = {workspace}\n", encoding="utf-8")
    return path


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class LoginWorkspaceConfig(unittest.TestCase):
    def test_default_is_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(live.load_login_workspace(Path(tmp) / "missing.conf"))
            path = Path(tmp) / "zones.conf"
            path.write_text("[zones]\nleft = 0,0,1,1\n", encoding="utf-8")
            self.assertIsNone(live.load_login_workspace(path))

    def test_exactly_one_one_based_workspace(self):
        cases = {
            "1": 1,
            "12": 12,
            " 7 ": 7,
            "01": 1,
            "0": None,
            "-1": None,
            "1 2": None,
            "1,2": None,
            "1.0": None,
            "two": None,
            "": None,
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw), tempfile.TemporaryDirectory() as tmp:
                path = write_conf(Path(tmp) / "zones.conf", raw)
                self.assertEqual(live.load_login_workspace(path), expected)


class PrivateRuntime(unittest.TestCase):
    def test_requires_private_directory_of_this_user(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "runtime"
            runtime.mkdir()
            self.assertFalse(live.private_runtime(None))
            self.assertFalse(live.private_runtime(""))
            self.assertFalse(live.private_runtime("relative/path"))
            self.assertFalse(live.private_runtime(str(Path(tmp) / "missing")))
            os.chmod(runtime, 0o755)
            self.assertFalse(live.private_runtime(str(runtime)))
            os.chmod(runtime, 0o710)
            self.assertTrue(live.private_runtime(str(runtime)))
            os.chmod(runtime, 0o730)
            self.assertFalse(live.private_runtime(str(runtime)))
            os.chmod(runtime, 0o700)
            self.assertTrue(live.private_runtime(str(runtime)))
            file = runtime / "file"
            file.write_text("", encoding="utf-8")
            self.assertFalse(live.private_runtime(str(file)))


def loginctl(stdout, returncode=0):
    return types.SimpleNamespace(returncode=returncode, stdout=stdout, stderr="")


class VerifyLoginSession(unittest.TestCase):
    ENV = {"XDG_SESSION_ID": "c2"}
    GOOD = "Type=x11\nClass=user\nActive=yes\nName=tester\n"

    def verify(self, stdout=None, *, env=None, returncode=0, user="tester"):
        return live.verify_login_session(
            self.ENV if env is None else env,
            run=lambda *_args, **_kwargs: loginctl(
                self.GOOD if stdout is None else stdout, returncode),
            user=user,
        )

    def test_verified_x11_user_session(self):
        self.assertEqual(self.verify(), ("c2", None))

    def test_missing_session_id_does_not_call_loginctl(self):
        def forbidden(*_args, **_kwargs):
            self.fail("loginctl must not run without a session id")

        self.assertEqual(
            live.verify_login_session({}, run=forbidden, user="tester"),
            (None, "no-login-session"),
        )

    def test_failed_loginctl_is_not_a_login_identity(self):
        def missing(*_args, **_kwargs):
            raise FileNotFoundError("loginctl")

        self.assertEqual(
            live.verify_login_session(self.ENV, run=missing, user="tester"),
            (None, "no-login-session"),
        )
        self.assertEqual(self.verify(returncode=1), (None, "no-login-session"))

    def test_wayland_greeter_and_inactive_are_rejected(self):
        for stdout in (
            "Type=wayland\nClass=user\nActive=yes\nName=tester\n",
            "Type=x11\nClass=greeter\nActive=yes\nName=tester\n",
            "Type=x11\nClass=user\nActive=no\nName=tester\n",
            "Type=x11\nClass=user\nName=tester\n",
        ):
            with self.subTest(stdout=stdout):
                self.assertEqual(self.verify(stdout), (None, "not-graphical-login"))

    def test_another_users_session_is_rejected(self):
        stdout = "Type=x11\nClass=user\nActive=yes\nName=someone-else\n"
        self.assertEqual(self.verify(stdout), (None, "not-login-user"))


class WaitForWm(unittest.TestCase):
    def test_returns_as_soon_as_ready(self):
        clock = FakeClock()
        seen = []

        def ready():
            seen.append(clock.now)
            return len(seen) == 3

        self.assertTrue(live.wait_for_wm(
            ready, timeout=5, interval=1, clock=clock.clock, sleep=clock.sleep))
        self.assertEqual(seen, [0, 1, 2])

    def test_never_waits_past_the_deadline(self):
        clock = FakeClock()
        self.assertFalse(live.wait_for_wm(
            lambda: False, timeout=2, interval=0.5,
            clock=clock.clock, sleep=clock.sleep))
        self.assertEqual(clock.now, 2)
        self.assertEqual(len(clock.sleeps), 4)


class LoginFlow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime = self.root / "runtime"
        self.runtime.mkdir()
        os.chmod(self.runtime, 0o700)
        self.conf = write_conf(self.root / "zones.conf", 2)
        self.env = {
            "XDG_CURRENT_DESKTOP": "X-Cinnamon",
            "XDG_SESSION_TYPE": "x11",
            "DISPLAY": ":7",
            "XDG_RUNTIME_DIR": str(self.runtime),
        }

    def login(self, execute, *, conf=None, env=None, ready=True, number=1,
              verify=None, **kwargs):
        ready_fn = ready if callable(ready) else (lambda: ready)
        return live.login(
            conf if conf is not None else self.conf,
            execute=execute,
            env=self.env if env is None else env,
            wm_ready=ready_fn,
            current=lambda: number,
            verify=verify if verify is not None else (lambda _env: ("session-1", None)),
            **kwargs,
        )

    def test_off_by_default_never_executes(self):
        self.conf.unlink()
        calls = []
        result = self.login(lambda workspace: calls.append(workspace) or ([], []))
        self.assertEqual((result["state"], result["reason"]), ("skipped", "disabled"))
        self.assertIsNone(result["workspace"])
        self.assertEqual(calls, [])

    def test_requires_explicit_cinnamon_x11_private_runtime(self):
        cases = (
            ("XDG_CURRENT_DESKTOP", "GNOME", "not-cinnamon"),
            ("XDG_CURRENT_DESKTOP", "", "not-cinnamon"),
            ("XDG_SESSION_TYPE", "wayland", "not-x11"),
            ("XDG_SESSION_TYPE", "tty", "not-x11"),
            ("XDG_SESSION_TYPE", "", "not-x11"),
            ("DISPLAY", "", "no-display"),
            ("XDG_RUNTIME_DIR", "", "no-private-runtime"),
            ("XDG_RUNTIME_DIR", str(self.root / "missing"), "no-private-runtime"),
        )
        for key, value, reason in cases:
            with self.subTest(key=key, value=value):
                env = dict(self.env)
                env[key] = value
                calls = []
                result = self.login(
                    lambda workspace: calls.append(workspace) or ([], []), env=env)
                self.assertEqual((result["state"], result["reason"]), ("skipped", reason))
                self.assertEqual(calls, [])

    def test_shared_runtime_directory_is_rejected(self):
        os.chmod(self.runtime, 0o755)
        calls = []
        result = self.login(lambda workspace: calls.append(workspace) or ([], []))
        self.assertEqual((result["state"], result["reason"]),
                         ("skipped", "no-private-runtime"))
        self.assertEqual(calls, [])

    def test_unverified_identity_reason_is_reported(self):
        calls = []
        result = self.login(
            lambda workspace: calls.append(workspace) or ([], []),
            verify=lambda _env: (None, "not-login-user"),
        )
        self.assertEqual((result["state"], result["reason"]),
                         ("skipped", "not-login-user"))
        self.assertEqual(calls, [])

    def test_wm_wait_is_bounded_and_never_executes(self):
        clock = FakeClock()
        calls = []
        result = live.login(
            self.conf,
            execute=lambda workspace: calls.append(workspace) or ([], []),
            env=self.env,
            wm_ready=lambda: False,
            current=lambda: 1,
            verify=lambda _env: ("session-1", None),
            clock=clock.clock,
            sleep=clock.sleep,
            timeout=2,
            interval=0.5,
        )
        self.assertEqual((result["state"], result["reason"]), ("skipped", "wm-timeout"))
        self.assertEqual(calls, [])
        self.assertEqual(clock.now, 2)

    def test_workspace_that_is_not_current_is_skipped(self):
        for number in (0, 2, None):
            with self.subTest(number=number):
                calls = []
                result = self.login(
                    lambda workspace: calls.append(workspace) or ([], []),
                    number=number,
                )
                self.assertEqual((result["state"], result["reason"]),
                                 ("skipped", "workspace-not-current"))
                self.assertEqual(calls, [])

    def test_executes_exactly_the_configured_one_based_workspace(self):
        calls = []

        def execute(workspace):  # no restore keyword: login must not request it
            calls.append(workspace)
            return [], ["placed"]

        result = self.login(execute)
        self.assertEqual(result["state"], "started")
        self.assertEqual(result["workspace"], 2)
        self.assertEqual(result["statuses"], ["placed"])
        self.assertEqual(calls, [2])

    def test_claim_is_once_per_session_and_config_even_after_failure(self):
        calls = []

        def failing(workspace):
            calls.append(workspace)
            raise RuntimeError("boom")

        first = self.login(failing)
        self.assertEqual((first["state"], first["error"]), ("failed", "boom"))
        second = self.login(lambda workspace: calls.append(workspace) or ([], []))
        self.assertEqual((second["state"], second["reason"]), ("skipped", "duplicate"))
        self.assertEqual(calls, [2])

    def test_claim_is_keyed_by_config_and_graphical_session(self):
        other = write_conf(self.root / "other.conf", 2)
        calls = []

        def execute(workspace):
            calls.append(workspace)
            return [], []

        self.assertEqual(self.login(execute)["state"], "started")
        self.assertEqual(
            self.login(execute)["reason"], "duplicate")
        self.assertEqual(
            self.login(execute, conf=other)["state"], "started")
        self.assertEqual(
            self.login(execute, verify=lambda _env: ("session-2", None))["state"],
            "started")
        self.assertEqual(calls, [2, 2, 2])


class MainEntry(unittest.TestCase):
    def test_login_json_is_concise_and_contains_no_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf = write_conf(Path(tmp) / "zones.conf", 2)
            env = {
                "XDG_CURRENT_DESKTOP": "X-Cinnamon",
                "XDG_SESSION_TYPE": "wayland",
                "DISPLAY": ":0",
                "XDG_RUNTIME_DIR": tmp,
            }
            output = io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), \
                    contextlib.redirect_stdout(output):
                code = live.main(["--login", "--json", "--conf", str(conf)])
            payload = json.loads(output.getvalue())
            self.assertEqual(code, 0)
            self.assertEqual((payload["state"], payload["reason"]),
                             ("skipped", "not-x11"))
            self.assertEqual(payload["statuses"], [])
            self.assertNotIn("command", payload)
            self.assertNotIn("commands", payload)


if __name__ == "__main__":
    unittest.main()
