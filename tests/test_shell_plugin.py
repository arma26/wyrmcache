import os
import tempfile
import unittest
from unittest import mock

from src.core import StateStore, run_job
from src.plugins.shell_plugin import ShellPlugin
from tests.test_base import LoggedTestCase


class TestShellPlugin(LoggedTestCase):
    def test_shell_plugin_downloads_output(self):
        plugin = ShellPlugin()
        job = {
            "plugin": "shell",
            "command": "echo data",
            "dest": "output.txt",
        }

        def _run(cmd, shell, capture_output):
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
        plugin = ShellPlugin()
        job = {
            "plugin": "shell",
            "command": "echo data",
            "version_command": "echo version",
            "dest": "output.txt",
        }

        def _run(cmd, shell, capture_output):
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


if __name__ == "__main__":
    unittest.main()
