import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[1]
STUB = """#!/usr/bin/python3
import json
import os
from pathlib import Path
import sys

tool = Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ["AWAKINTOSH_TEST_TRACE"], "a") as stream:
    stream.write(json.dumps([tool, *args]) + "\\n")
if tool == "uname":
    print("Darwin")
elif tool == "id":
    print("0")
elif tool == "python3" and args[-1] == "stop":
    if os.environ.get("AWAKINTOSH_TEST_RESTORE_FAIL"):
        sys.exit(1)
    Path(os.environ["AWAKINTOSH_TEST_STATE"]).unlink()
"""


class InstallationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="awakintosh test ")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.trace = self.root / "trace"
        self.state = self.root / "session.json"
        self.env = dict(
            os.environ,
            AWAKINTOSH_TEST_TRACE=str(self.trace),
            AWAKINTOSH_TEST_STATE=str(self.state),
        )
        tools = self.root / "tools"
        tools.mkdir()
        replacements = {
            "/usr/bin/uname": "uname",
            "/usr/bin/python3": "python3",
            "/usr/bin/id": "id",
            "/usr/bin/plutil": "plutil",
            "/usr/bin/sudo": "sudo",
            "/usr/bin/install": "install",
            "/bin/launchctl": "launchctl",
            "/bin/rm": "rm",
        }
        for tool in replacements.values():
            stub = tools / tool
            stub.write_text(STUB)
            stub.chmod(0o755)
        for relative in (
            "bin/awakintosh", "src/awakintosh/helper.py",
            "launchd/local.awakintosh.watchdog.plist",
        ):
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PROJECT / relative, target)
        (self.root / "scripts").mkdir()
        for name in ("install.sh", "uninstall.sh"):
            text = (PROJECT / "scripts" / name).read_text()
            for path, tool in replacements.items():
                text = text.replace(path, shlex.quote(str(tools / tool)))
            text = text.replace("/var/db/local.awakintosh/session.json", shlex.quote(str(self.state)))
            text = text.replace(
                "/Library/PrivilegedHelperTools/local.awakintosh/helper.py",
                shlex.quote(str(self.root / "src/awakintosh/helper.py")),
            )
            (self.root / "scripts" / name).write_text(text)

    def run_script(self, name):
        result = subprocess.run(
            ["/bin/sh", str(self.root / "scripts" / name)],
            env=self.env, text=True, capture_output=True, timeout=10,
        )
        calls = [json.loads(line) for line in self.trace.read_text().splitlines()]
        return result, calls

    def test_install_refuses_active_session_before_changes(self):
        self.state.write_text("{}")
        result, calls = self.run_script("install.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.state.exists())
        self.assertFalse(any(call[0] in ("install", "launchctl", "rm") for call in calls))

    def test_install_does_not_start_session(self):
        result, calls = self.run_script("install.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any(call[:2] == ["launchctl", "bootstrap"] for call in calls))
        self.assertFalse(any(call[0] == "python3" and "run" in call for call in calls))

    def test_uninstall_restores_before_removing_watchdog(self):
        self.state.write_text("{}")
        result, calls = self.run_script("uninstall.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        restore = next(i for i, call in enumerate(calls) if call[-1] == "stop")
        bootout = next(i for i, call in enumerate(calls) if call[:2] == ["launchctl", "bootout"])
        remove = next(i for i, call in enumerate(calls) if call[0] == "rm")
        self.assertLess(restore, bootout)
        self.assertLess(bootout, remove)

    def test_failed_restore_preserves_watchdog(self):
        self.state.write_text("{}")
        self.env["AWAKINTOSH_TEST_RESTORE_FAIL"] = "1"
        result, calls = self.run_script("uninstall.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.state.exists())
        self.assertFalse(any(call[0] in ("launchctl", "rm") for call in calls))
