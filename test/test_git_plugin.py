import os
import tempfile
import unittest
from unittest import mock

from src.core import StateStore, run_job
from src.plugins.git_plugin import GitPlugin
from test.test_base import LoggedTestCase


class TestGitPlugin(LoggedTestCase):
    def test_git_plugin_mirrors_repo(self):
        """Mirrors a git repo and writes status."""
        plugin = GitPlugin()
        job = {
            "plugin": "git",
            "url": "https://example.com/repo.git",
            "dest": "repos/example.git",
        }

        ls_remote_output = b"deadbeef refs/heads/main\n"

        def _run(cmd, capture_output, text=False, **kwargs):
            if cmd[:2] == ["git", "ls-remote"]:
                return mock.Mock(returncode=0, stdout=ls_remote_output, stderr=b"")
            return mock.Mock(returncode=0, stdout=b"", stderr=b"")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)

            marker_path = os.path.join(
                downloads, "git", "repos", "example.git", ".mirror-status"
            )
            with open(marker_path, "rb") as handle:
                self.assertEqual(handle.read(), ls_remote_output)
            self.assertTrue(result.updated)

    def test_git_plugin_skips_when_versions_match(self):
        """Skips when ls-remote hash matches."""
        plugin = GitPlugin()
        job = {
            "plugin": "git",
            "url": "https://example.com/repo.git",
            "dest": "repos/example.git",
        }

        ls_remote_output = b"deadbeef refs/heads/main\n"
        expected_hash = "e9d73b313d6d0fdfe5c361f9e0596810"

        def _run(cmd, capture_output, text=False, **kwargs):
            if cmd[:2] == ["git", "ls-remote"]:
                return mock.Mock(returncode=0, stdout=ls_remote_output, stderr=b"")
            return mock.Mock(returncode=0, stdout=b"", stderr=b"")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.get_plugin_state("git").setdefault("versions", {})[
                "git:https://example.com/repo.git:repos/example.git"
            ] = expected_hash
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run) as mocked:
                result = run_job(plugin, job, state, downloads)

            self.assertFalse(result.updated)
            self.assertEqual(mocked.call_count, 1)


if __name__ == "__main__":
    unittest.main()
