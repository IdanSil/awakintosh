from pathlib import Path
import subprocess
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "bin/awakintosh"


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            ["/bin/sh", str(CLI), *args],
            text=True, capture_output=True, timeout=5,
        )

    def test_help_without_privilege(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("120 minutes", result.stdout)

    def test_invalid_duration(self):
        for value in ("0", "121", "-1", "1.5", "abc", "001", "9" * 100):
            with self.subTest(value=value):
                result = self.run_cli(value)
                self.assertEqual(result.returncode, 2)
                self.assertIn("whole number", result.stderr)

    def test_extra_arguments(self):
        for args in (("1", "2"), ("status", "extra"), ("stop", "extra")):
            with self.subTest(args=args):
                self.assertEqual(self.run_cli(*args).returncode, 2)

    def test_valid_dispatch_without_sudo(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            helper = root / "helper.py"
            helper.touch()
            launcher = root / "awakintosh"
            text = CLI.read_text().replace(
                "/Library/PrivilegedHelperTools/local.awakintosh/helper.py",
                str(helper),
            ).replace("/usr/bin/sudo", "/bin/echo")
            launcher.write_text(text)
            for args, expected in (
                ([], ["run", "120"]),
                (["1"], ["run", "1"]),
                (["120"], ["run", "120"]),
                (["status"], ["status"]),
                (["stop"], ["stop"]),
            ):
                with self.subTest(args=args):
                    result = subprocess.run(
                        ["/bin/sh", str(launcher), *args],
                        capture_output=True, text=True, timeout=5,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(
                        result.stdout.strip().split(),
                        ["/usr/bin/python3", "-I", str(helper), *expected],
                    )


if __name__ == "__main__":
    unittest.main()
