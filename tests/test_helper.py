import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "helper", Path(__file__).resolve().parents[1] / "src/awakintosh/helper.py"
)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.controller = helper.Controller(Path(self.directory.name))
        self.disabled = False
        self.calls = []
        self.now = 1000
        self.ticks = 100
        self.boot = "boot-a"
        self.owner = "original"
        patches = [
            patch.object(helper, "diagnostic"),
            patch.object(helper, "command", return_value="loaded"),
            patch.object(helper, "boot_id", side_effect=lambda: self.boot),
            patch.object(helper, "owner_id", side_effect=lambda pid: self.owner),
            patch.object(helper, "sleep_disabled", side_effect=lambda: self.disabled),
            patch.object(helper, "set_sleep", side_effect=self.set_sleep),
            patch.object(helper.time, "time", side_effect=lambda: self.now),
            patch.object(helper.time, "monotonic", side_effect=lambda: self.ticks),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def set_sleep(self, disabled):
        self.calls.append(disabled)
        self.disabled = disabled

    def start(self):
        return self.controller.start(7200)

    def assert_restored(self):
        self.controller.check()
        self.assertFalse(self.disabled)
        self.assertIsNone(self.controller.read())

    def test_active_until_deadline(self):
        token = self.start()
        self.now += 7199
        self.ticks += 7199
        self.controller.check()
        self.assertTrue(self.controller.active(token))
        self.assertTrue(self.disabled)
        self.now += 1
        self.assert_restored()

    def test_monotonic_deadline_survives_wall_clock_rollback(self):
        self.start()
        self.now -= 3600
        self.ticks += 7200
        self.assert_restored()

    def test_wall_clock_forward_fails_safe(self):
        self.start()
        self.now += 7201
        self.assert_restored()

    def test_reboot_restores(self):
        self.start()
        self.boot = "boot-b"
        self.ticks = 1
        self.assert_restored()

    def test_dead_or_reused_owner_restores(self):
        self.start()
        self.owner = "different"
        self.assert_restored()

    def test_overlap_rejected(self):
        self.start()
        with self.assertRaises(RuntimeError):
            self.start()
        self.assertEqual(self.calls, [True])

    def test_existing_external_override_untouched(self):
        self.disabled = True
        with self.assertRaises(RuntimeError):
            self.start()
        self.assertEqual(self.calls, [])
        self.assertIsNone(self.controller.read())

    def test_cleanup_cannot_stop_new_session(self):
        old = self.start()
        self.controller.stop(old)
        new = self.start()
        self.controller.stop(old)
        self.assertTrue(self.controller.active(new))
        self.assertTrue(self.disabled)

    def test_failed_restore_retains_recovery_and_retries(self):
        self.start()
        self.now += 7200
        with patch.object(helper, "set_sleep", side_effect=RuntimeError("failed")):
            with self.assertRaises(RuntimeError):
                self.controller.check()
        self.assertIsNotNone(self.controller.read())
        self.assert_restored()

    def test_failed_enable_attempts_restore(self):
        with patch.object(helper, "set_sleep", side_effect=[RuntimeError("failed"), None]) as power:
            with self.assertRaises(RuntimeError):
                self.start()
        self.assertEqual([call.args[0] for call in power.call_args_list], [True, False])
        self.assertIsNone(self.controller.read())

    def test_corrupt_state_fails_safe(self):
        self.start()
        self.controller.state_file.write_text("invalid json")
        self.assert_restored()

    def test_idle_watchdog_does_not_change_power(self):
        self.controller.check()
        self.assertEqual(self.calls, [])

    def test_boot_change_reports_values(self):
        self.start()
        self.boot = "boot-b"
        with patch.object(helper, "diagnostic") as log:
            self.controller.check()
        log.assert_any_call("stopping", reason="boot identity changed",
                            expected="boot-a", actual="boot-b")

    def test_owner_change_reports_values(self):
        self.start()
        self.owner = "different"
        with patch.object(helper, "diagnostic") as log:
            self.controller.check()
        log.assert_any_call("stopping", reason="owner missing or identity changed",
                            owner_pid=helper.os.getpid(), expected="original",
                            actual="different")

    def test_deadline_reports_reason(self):
        self.start()
        self.now += 7200
        with patch.object(helper, "diagnostic") as log:
            self.controller.check()
        log.assert_any_call("stopping", reason="wall-clock deadline reached",
                            now=self.now, deadline=self.now)

    def test_signal_reports_name(self):
        with patch.object(helper, "diagnostic") as log:
            with self.assertRaises(KeyboardInterrupt):
                helper.interrupted(helper.signal.SIGHUP, None)
        log.assert_called_once_with("signal received", signal="SIGHUP")


class RunDurationTests(unittest.TestCase):
    def setUp(self):
        patches = [
            patch.object(helper.os, "geteuid", return_value=0),
            patch.object(helper.os, "umask"),
            patch.object(helper.sys, "argv", ["helper.py", "run", "1"]),
            patch.object(helper.signal, "signal"),
            patch.object(helper, "diagnostic"),
            patch.object(helper.time, "monotonic", side_effect=[100, 165]),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        controller_patch = patch.object(helper, "Controller")
        self.controller = controller_patch.start().return_value
        self.addCleanup(controller_patch.stop)
        self.controller.active.return_value = False
        output_patch = patch.object(helper.sys, "stdout", new_callable=io.StringIO)
        self.output = output_patch.start()
        self.addCleanup(output_patch.stop)

    def assert_duration(self):
        self.assertIn("Wake time: 0h 01m 05s.", self.output.getvalue())

    def test_normal_exit(self):
        helper.main()
        self.assert_duration()

    def test_interrupt(self):
        self.controller.active.side_effect = KeyboardInterrupt
        helper.main()
        self.assert_duration()

    def test_runtime_error(self):
        self.controller.active.side_effect = RuntimeError("check failed")
        with self.assertRaisesRegex(RuntimeError, "check failed"):
            helper.main()
        self.assert_duration()

    def test_cleanup_error(self):
        self.controller.stop.side_effect = RuntimeError("restore failed")
        with self.assertRaisesRegex(RuntimeError, "restore failed"):
            helper.main()
        self.assert_duration()
        self.assertNotIn("normal sleep restored", self.output.getvalue())

    def test_startup_failure(self):
        self.controller.start.side_effect = RuntimeError("already running")
        with self.assertRaisesRegex(RuntimeError, "already running"):
            helper.main()
        self.assertIn("0h 00m 00s (session did not start)", self.output.getvalue())
        self.controller.stop.assert_not_called()

    def test_duration_format(self):
        self.assertEqual(helper.format_duration(7323.9), "2h 02m 03s")
        self.assertEqual(helper.format_duration(-1), "0h 00m 00s")


class IdentityLocaleTests(unittest.TestCase):
    def test_command_overrides_inherited_locale(self):
        with patch.dict(helper.os.environ, {"LC_ALL": "he_IL.UTF-8"}):
            with patch.object(helper.subprocess, "check_output", return_value="ok") as run:
                self.assertEqual(helper.command("/bin/ps"), "ok")
        self.assertEqual(run.call_args.kwargs["env"]["LC_ALL"], "C")

    def test_real_identities_match_across_locales(self):
        with patch.dict(helper.os.environ, {"LC_ALL": "he_IL.UTF-8"}):
            owner = helper.owner_id(helper.os.getpid())
            boot = helper.boot_id()
        with patch.dict(helper.os.environ, {"LC_ALL": "C"}):
            self.assertEqual(helper.owner_id(helper.os.getpid()), owner)
            self.assertEqual(helper.boot_id(), boot)
        self.assertTrue(owner)


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.until = root / "diagnostics-until"
        self.log = root / "sessions.log"
        for item in (
            patch.object(helper, "MONITOR_UNTIL", self.until),
            patch.object(helper, "SESSION_LOG", self.log),
            patch.object(helper.time, "time", return_value=1000),
            patch.object(helper.sys, "stderr", new_callable=io.StringIO),
        ):
            item.start()
            self.addCleanup(item.stop)

    def test_active_window_persists_stop_reason(self):
        self.until.write_text("2000")
        helper.diagnostic("stopping", reason="boot identity changed")
        record = json.loads(self.log.read_text())
        self.assertEqual(record["reason"], "boot identity changed")
        self.assertEqual(self.log.stat().st_mode & 0o777, 0o600)

    def test_expired_window_does_not_write(self):
        self.until.write_text("1000")
        helper.diagnostic("stopping")
        self.assertFalse(self.log.exists())

    def test_unconfigured_window_does_not_write(self):
        helper.diagnostic("stopping")
        self.assertFalse(self.log.exists())

    def test_file_error_does_not_interrupt(self):
        self.until.write_text("2000")
        with patch.object(helper.os, "open", side_effect=OSError("disk full")):
            helper.diagnostic("stopping")

    def test_closed_stderr_still_persists(self):
        self.until.write_text("2000")
        with patch("builtins.print", side_effect=BrokenPipeError):
            helper.diagnostic("signal received", signal="SIGHUP")
        self.assertEqual(json.loads(self.log.read_text())["signal"], "SIGHUP")


if __name__ == "__main__":
    unittest.main(verbosity=2)
