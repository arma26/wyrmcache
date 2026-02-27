import os
import tempfile
import unittest
from unittest import mock

from src.core import RemoteResource, StateStore, run_job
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

    def test_git_plugin_uses_shallow_clone_when_enabled(self):
        """Uses shallow clone flags when shallow mode is enabled."""
        plugin = GitPlugin()
        job = {
            "plugin": "git",
            "url": "https://example.com/repo.git",
            "dest": "repos/example.git",
            "shallow": True,
        }

        ls_remote_output = b"deadbeef refs/heads/main\n"
        seen_cmds = []

        def _run(cmd, capture_output, text=False, **kwargs):
            seen_cmds.append(cmd)
            if cmd[:2] == ["git", "ls-remote"]:
                return mock.Mock(returncode=0, stdout=ls_remote_output, stderr=b"")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
        self.assertEqual(
            seen_cmds[1][:7],
            ["git", "clone", "--bare", "--depth", "1", "--no-single-branch", "https://example.com/repo.git"],
        )

    def test_git_plugin_uses_shallow_fetch_for_existing_repo(self):
        """Uses shallow fetch flags on update when shallow mode is enabled."""
        plugin = GitPlugin()
        resource = RemoteResource(
            key="git:https://example.com/repo.git:repos/example.git",
            relative_path="repos/example.git/.mirror-status",
            remote_version="abc",
            local_version=None,
            meta={
                "url": "https://example.com/repo.git",
                "ls_remote": b"deadbeef refs/heads/main\n",
                "env": None,
                "cwd": None,
                "shallow": True,
                "depth": 5,
            },
        )

        seen_cmds = []

        def _run(
            cmd,
            shell=False,
            capture_output=True,
            text=True,
            check=False,
            env=None,
            cwd=None,
            timeout=None,
        ):
            _ = (shell, capture_output, text, check, env, cwd, timeout)
            seen_cmds.append(cmd)
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = os.path.join(tmp, "repo")
            os.makedirs(repo_dir, exist_ok=True)
            with open(os.path.join(repo_dir, "HEAD"), "w", encoding="utf-8") as handle:
                handle.write("ref: refs/heads/main\n")
            temp_path = os.path.join(repo_dir, ".mirror-status")
            with mock.patch("subprocess.run", side_effect=_run):
                plugin.fetch(resource, temp_path)
        self.assertEqual(
            seen_cmds[0],
            [
                "git",
                "-C",
                repo_dir,
                "fetch",
                "--prune",
                "--tags",
                "--force",
                "--depth",
                "5",
                "origin",
            ],
        )

    def test_git_plugin_rejects_invalid_shallow_type(self):
        """Rejects non-boolean shallow values."""
        plugin = GitPlugin()
        job = {
            "plugin": "git",
            "url": "https://example.com/repo.git",
            "dest": "repos/example.git",
            "shallow": "yes",
        }
        with self.assertRaisesRegex(ValueError, "shallow must be a boolean"):
            plugin.list_resources(job, {})

    def test_git_plugin_rejects_invalid_depth(self):
        """Rejects invalid depth values."""
        plugin = GitPlugin()
        job = {
            "plugin": "git",
            "url": "https://example.com/repo.git",
            "dest": "repos/example.git",
            "depth": 0,
        }
        with self.assertRaisesRegex(ValueError, "depth must be a positive integer"):
            plugin.list_resources(job, {})

    def test_git_plugin_logs_ls_remote_streams(self):
        plugin = GitPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            stdout_log = os.path.join(tmp, "stdout.log")
            stderr_log = os.path.join(tmp, "stderr.log")
            job = {
                "plugin": "git",
                "url": "https://example.com/repo.git",
                "dest": "repos/example.git",
                "stdout_log_path": stdout_log,
                "stderr_log_path": stderr_log,
            }

            def _run(
                cmd,
                shell=False,
                capture_output=True,
                text=False,
                check=False,
                env=None,
                cwd=None,
                timeout=None,
            ):
                _ = shell, capture_output, text, check, env, cwd, timeout
                return mock.Mock(
                    returncode=0,
                    stdout=b"deadbeef refs/heads/main\n",
                    stderr=b"ls-remote warning\n",
                )

            with mock.patch("subprocess.run", side_effect=_run):
                listing = plugin.list_resources(job, {"versions": {}})
            self.assertEqual(len(listing.resources), 1)
            with open(stdout_log, "r", encoding="utf-8") as handle:
                stdout_data = handle.read()
            with open(stderr_log, "r", encoding="utf-8") as handle:
                stderr_data = handle.read()
            self.assertIn("command: git ls-remote https://example.com/repo.git", stdout_data)
            self.assertIn("refs/heads/main", stdout_data)
            self.assertIn("ls-remote warning", stderr_data)


if __name__ == "__main__":
    unittest.main()
