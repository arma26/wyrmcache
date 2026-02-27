import os
import tempfile
import time
import unittest
from unittest import mock

from src.core import StateStore, run_job
from src.plugins.shell_plugin import ShellPlugin
from test.test_base import LoggedTestCase


class TestShellPlugin(LoggedTestCase):
    def test_shell_plugin_downloads_output(self):
        """Downloads shell output into a file."""
        plugin = ShellPlugin()
        job = {
            "plugin": "shell",
            "command": "echo data",
            "dest": "output.txt",
            "stdout_log_path": "stdout.log",
            "stderr_log_path": "stderr.log",
        }

        def _run(cmd, shell, capture_output, **kwargs):
            return mock.Mock(returncode=0, stdout=b"payload", stderr=b"")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run), mock.patch(
                "time.time", return_value=1234
            ):
                result = run_job(plugin, job, state, downloads)

            dest_path = os.path.join(downloads, "shell", "1234", "output.txt")
            with open(dest_path, "rb") as handle:
                self.assertEqual(handle.read(), b"payload")
            self.assertTrue(result.updated)

    def test_shell_plugin_skips_when_versions_match(self):
        """Skips when the version command matches prior output."""
        plugin = ShellPlugin()
        job = {
            "plugin": "shell",
            "command": "echo data",
            "version_command": "echo version",
            "dest": "output.txt",
            "stdout_log_path": "stdout.log",
            "stderr_log_path": "stderr.log",
        }

        def _run(cmd, shell, capture_output, **kwargs):
            if cmd == "echo version":
                return mock.Mock(returncode=0, stdout=b"v1", stderr=b"")
            return mock.Mock(returncode=0, stdout=b"payload", stderr=b"")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.get_plugin_state("shell").setdefault("versions", {})[
                "shell:echo data:output.txt"
            ] = "6654c734ccab8f440ff0825eb443dc7f"
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)

            self.assertFalse(result.updated)

    def test_shell_plugin_second_output_updates(self):
        """Creates a new output when version changes."""
        plugin = ShellPlugin()
        job = {
            "plugin": "shell",
            "command": "date -u +%S",
            "version_command": "date -u +%S",
            "dest": "output.txt",
            "stdout_log_path": "stdout.log",
            "stderr_log_path": "stderr.log",
        }

        version_values = [b"01", b"02"]
        output_values = [b"sec1", b"sec2"]

        def _run(cmd, shell, capture_output, **kwargs):
            if cmd == "date -u +%S":
                value = version_values.pop(0) if version_values else b"03"
                return mock.Mock(returncode=0, stdout=value, stderr=b"")
            return mock.Mock(returncode=0, stdout=output_values.pop(0), stderr=b"")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                first = run_job(plugin, job, state, downloads)
                time.sleep(1)
                second = run_job(plugin, job, state, downloads)

            self.assertTrue(first.updated)
            self.assertTrue(second.updated)

    def test_shell_plugin_passes_cwd_to_subprocess(self):
        plugin = ShellPlugin()
        job = {
            "plugin": "shell",
            "command": "echo data",
            "version_command": "echo data",
            "dest": "output.txt",
            "cwd": "repo",
            "output_dir": "/tmp/workspace",
        }
        seen_cwds = []

        def _run(cmd, shell, capture_output, **kwargs):
            seen_cwds.append(kwargs.get("cwd"))
            return mock.Mock(returncode=0, stdout=b"payload", stderr=b"")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                run_job(plugin, job, state, downloads)
        expected = os.path.abspath("/tmp/workspace/repo")
        self.assertIn(expected, seen_cwds)

    def test_shell_plugin_logs_version_command_streams(self):
        plugin = ShellPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            stdout_log = os.path.join(tmp, "stdout.log")
            stderr_log = os.path.join(tmp, "stderr.log")
            job = {
                "plugin": "shell",
                "name": "versioned",
                "command": "echo payload",
                "version_command": "echo v1",
                "dest": "output.txt",
                "stdout_log_path": stdout_log,
                "stderr_log_path": stderr_log,
            }

            def _run(cmd, shell, capture_output, **kwargs):
                _ = shell, capture_output, kwargs
                if cmd == "echo v1":
                    return mock.Mock(returncode=0, stdout=b"v1\n", stderr=b"warn\n")
                return mock.Mock(returncode=0, stdout=b"payload\n", stderr=b"")

            with mock.patch("subprocess.run", side_effect=_run):
                plugin.list_resources(job, {"versions": {}})

            with open(stdout_log, "r", encoding="utf-8") as handle:
                stdout_data = handle.read()
            with open(stderr_log, "r", encoding="utf-8") as handle:
                stderr_data = handle.read()
            self.assertIn("command: echo v1", stdout_data)
            self.assertIn("v1", stdout_data)
            self.assertIn("warn", stderr_data)


if __name__ == "__main__":
    unittest.main()
