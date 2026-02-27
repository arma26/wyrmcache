import os
import tempfile
import unittest
from unittest import mock

from src.core import RemoteResource, StateStore, run_job
from src.plugins.git_shallow_clone_plugin import GitShallowClonePlugin
from test.test_base import LoggedTestCase


class TestGitShallowClonePlugin(LoggedTestCase):
    def test_shallow_clone_downloads_and_tracks_remote_head(self):
        plugin = GitShallowClonePlugin()
        job = {
            "name": "repo-sync",
            "plugin": "git_shallow_clone",
            "url": "https://example.com/repo.git",
            "dest": "repos/example",
            "depth": 1,
        }
        ls_remote = b"deadbeef refs/heads/main\n"
        seen_cmds = []

        def _run(cmd, shell=False, capture_output=True, text=False, check=False, **kwargs):
            _ = shell, capture_output, text, check, kwargs
            seen_cmds.append(cmd)
            if cmd[:2] == ["git", "ls-remote"]:
                return mock.Mock(returncode=0, stdout=ls_remote, stderr=b"")
            if cmd[:2] == ["git", "clone"]:
                repo_dir = cmd[-1]
                os.makedirs(os.path.join(repo_dir, ".git"), exist_ok=True)
                return mock.Mock(returncode=0, stdout="", stderr="")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)

            status_path = os.path.join(
                downloads,
                "repo-sync",
                "repos",
                "example",
                ".clone-status",
            )
            repo_git = os.path.join(downloads, "repo-sync", "repos", "example", ".git")
            self.assertTrue(os.path.exists(status_path))
            self.assertTrue(os.path.isdir(repo_git))
            self.assertTrue(result.updated)
            self.assertEqual(
                seen_cmds[1][:4],
                ["git", "clone", "--depth", "1"],
            )

    def test_shallow_clone_skips_when_remote_version_matches(self):
        plugin = GitShallowClonePlugin()
        job = {
            "name": "repo-sync",
            "plugin": "git_shallow_clone",
            "url": "https://example.com/repo.git",
            "dest": "repos/example",
            "depth": 1,
        }
        ls_remote = b"deadbeef refs/heads/main\n"
        resource_key = "repo-sync:https://example.com/repo.git:repos/example:HEAD"

        def _run(cmd, shell=False, capture_output=True, text=False, check=False, **kwargs):
            _ = shell, capture_output, text, check, kwargs
            if cmd[:2] == ["git", "ls-remote"]:
                return mock.Mock(returncode=0, stdout=ls_remote, stderr=b"")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.get_plugin_state("git_shallow_clone").setdefault("versions", {})[
                resource_key
            ] = "deadbeef"
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run) as mocked:
                result = run_job(plugin, job, state, downloads)

            self.assertFalse(result.updated)
            self.assertEqual(mocked.call_count, 1)

    def test_shallow_clone_fetches_and_resets_existing_repo(self):
        plugin = GitShallowClonePlugin()
        seen_cmds = []

        def _run(cmd, shell=False, capture_output=True, text=True, check=False, **kwargs):
            _ = shell, capture_output, text, check, kwargs
            seen_cmds.append(cmd)
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = os.path.join(tmp, "repo")
            os.makedirs(os.path.join(repo_dir, ".git"), exist_ok=True)
            resource = RemoteResource(
                key="repo-sync:https://example.com/repo.git:repos/example:HEAD",
                relative_path="repos/example/.clone-status",
                remote_version="deadbeef",
                meta={
                    "repo_dir": repo_dir,
                    "url": "https://example.com/repo.git",
                    "ref": "HEAD",
                    "depth": 1,
                    "clean": True,
                    "remote_state": b"deadbeef refs/heads/main\n",
                },
            )
            temp_path = os.path.join(tmp, ".clone-status")
            with mock.patch("subprocess.run", side_effect=_run):
                plugin.fetch(resource, temp_path)

        self.assertEqual(
            seen_cmds,
            [
                ["git", "-C", repo_dir, "fetch", "--depth", "1", "origin"],
                ["git", "-C", repo_dir, "reset", "--hard", "FETCH_HEAD"],
                ["git", "-C", repo_dir, "clean", "-fdx"],
            ],
        )

    def test_shallow_clone_rejects_invalid_depth(self):
        plugin = GitShallowClonePlugin()
        job = {
            "plugin": "git_shallow_clone",
            "url": "https://example.com/repo.git",
            "dest": "repos/example",
            "depth": 0,
            "output_dir": ".",
        }
        with self.assertRaisesRegex(ValueError, "depth must be a positive integer"):
            plugin.list_resources(job, {})

    def test_shallow_clone_rejects_invalid_clean_flag(self):
        plugin = GitShallowClonePlugin()
        job = {
            "plugin": "git_shallow_clone",
            "url": "https://example.com/repo.git",
            "dest": "repos/example",
            "clean": "true",
            "output_dir": ".",
        }
        with self.assertRaisesRegex(ValueError, "clean must be a boolean"):
            plugin.list_resources(job, {})


if __name__ == "__main__":
    unittest.main()
