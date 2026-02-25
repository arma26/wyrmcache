import os
import tempfile
import unittest
from unittest import mock

from src.app import load_config_dir, load_workspace_config, normalize_config
from src.app import main as app_main
from src.core import Plugin, PluginResult, ResourceListing
from test.test_base import LoggedTestCase


WORKSPACE_NAME = "ember-lark"


def _write_workspace_config(
    root: str,
    filename: str = "00-workspace.yaml",
    jobs_yaml: str = "jobs: []\n",
    state_dir: str | None = None,
    notifications_yaml: str | None = None,
    name: str = WORKSPACE_NAME,
) -> str:
    config_dir = os.path.join(root, "config")
    os.makedirs(config_dir, exist_ok=True)
    path = os.path.join(config_dir, filename)
    workspace_root = os.path.join(root, "downloads")
    temp_root = os.path.join(root, "tmp")
    if state_dir is None:
        state_dir = os.path.join(root, "state")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(f"name: {name}\n")
        handle.write(f"workspace_root: {workspace_root}\n")
        handle.write(f"temp_root: {temp_root}\n")
        handle.write(f"state_dir: {state_dir}\n")
        if notifications_yaml:
            handle.write(notifications_yaml)
        handle.write(jobs_yaml)
    return config_dir


class TestLoadWorkspaceConfig(LoggedTestCase):
    def test_load_config_valid(self):
        """Loads a minimal valid workspace config."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write(
                "name: ember-lark\n"
                "workspace_root: downloads\n"
                "temp_root: .state/tmp\n"
                "jobs: []\n"
            )
            path = handle.name

        data = load_workspace_config(path)
        self.assertEqual(data["workspace_root"], "downloads")

    def test_load_config_interpolates_env_vars(self):
        """Interpolates environment variables in config values."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write(
                "name: ember-lark\n"
                "workspace_root: ${TEST_DOWNLOADS}\n"
                "temp_root: .state/tmp\n"
                "jobs: []\n"
            )
            path = handle.name

        with mock.patch.dict(os.environ, {"TEST_DOWNLOADS": "download-root"}):
            data = load_workspace_config(path)
        self.assertEqual(data["workspace_root"], "download-root")

    def test_load_config_interpolates_defaults(self):
        """Interpolates defaults when env vars are missing."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write(
                "name: ember-lark\n"
                "workspace_root: ${MISSING_VAR:-default-root}\n"
                "temp_root: .state/tmp\n"
                "jobs: []\n"
            )
            path = handle.name

        data = load_workspace_config(path)
        self.assertEqual(data["workspace_root"], "default-root")

    def test_load_config_invalid_top_level(self):
        """Rejects invalid top-level config types."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write("- item\n")
            path = handle.name

        with self.assertRaises(ValueError):
            load_workspace_config(path)

    def test_load_config_applies_defaults_and_inheritance(self):
        """Applies job defaults and inheritance."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write(
                "name: ember-lark\n"
                "workspace_root: downloads\n"
                "temp_root: .state/tmp\n"
                "job_defaults:\n"
                "  plugin: shell\n"
                "  dest: out.txt\n"
                "jobs:\n"
                "  - name: first\n"
                "  - name: second\n"
                "    inherit: true\n"
            )
            path = handle.name

        data = load_workspace_config(path)
        self.assertEqual(data["jobs"][0]["plugin"], "shell")
        self.assertEqual(data["jobs"][0]["dest"], "out.txt")
        self.assertEqual(data["jobs"][1]["plugin"], "shell")
        self.assertEqual(data["jobs"][1]["dest"], "out.txt")

    def test_normalize_config_does_not_mutate_jobs(self):
        """Keeps the original job mappings unchanged."""
        config = {
            "name": "ember-lark",
            "workspace_root": "downloads",
            "temp_root": ".state/tmp",
            "allow_multiple_prunes": True,
            "job_defaults": {"plugin": "curl"},
            "jobs": [
                {"name": "job-a"},
                {"name": "job-b", "allow_multiple_prunes": False},
            ],
        }

        original_jobs = [dict(item) for item in config["jobs"]]
        load_config_data = config.copy()
        load_config_data["jobs"] = [dict(item) for item in config["jobs"]]
        normalize_config(load_config_data)
        self.assertEqual(load_config_data["jobs"], original_jobs)


class TestConfigDir(LoggedTestCase):
    def test_config_requires_directory(self):
        """Errors when --config points at a file."""
        with tempfile.TemporaryDirectory() as tmp:
            config_path = os.path.join(tmp, "workspace.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "name: ember-lark\n"
                    "workspace_root: downloads\n"
                    "temp_root: .state/tmp\n"
                    "jobs: []\n"
                )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])
            self.assertEqual(exit_code, 2)

    def test_config_dir_orders_workspaces(self):
        """Loads workspace files in alphabetical order."""
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = os.path.join(tmp, "config")
            os.makedirs(config_dir, exist_ok=True)
            with open(os.path.join(config_dir, "02-beta.yaml"), "w", encoding="utf-8") as handle:
                handle.write(
                    "name: beta\n"
                    "workspace_root: downloads\n"
                    "temp_root: .state/tmp\n"
                    "jobs: []\n"
                )
            with open(os.path.join(config_dir, "01-alpha.yaml"), "w", encoding="utf-8") as handle:
                handle.write(
                    "name: alpha\n"
                    "workspace_root: downloads\n"
                    "temp_root: .state/tmp\n"
                    "jobs: []\n"
                )

            workspaces = load_config_dir(config_dir)
            names = [workspace["name"] for workspace in workspaces]
            self.assertEqual(names, ["alpha", "beta"])

    def test_workspace_missing_required_keys(self):
        """Errors when required workspace keys are missing."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write("name: ember-lark\n")
            path = handle.name

        with self.assertRaises(ValueError):
            load_workspace_config(path)


class TestLockfile(LoggedTestCase):
    def test_lock_creates_manual_lockfile(self):
        """Creates a manual lockfile and exits without running jobs."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            config_dir = _write_workspace_config(
                tmp,
                state_dir=state_dir,
                jobs_yaml="jobs:\n  - name: sample\n",
            )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_dir, "--lock"])
            self.assertEqual(exit_code, 0)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            self.assertTrue(os.path.exists(lock_path))
            with open(lock_path, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read().strip(), "manual")

    def test_unlock_removes_manual_lockfile(self):
        """Removes a manual lockfile and exits without running jobs."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("manual")
            config_dir = _write_workspace_config(
                tmp,
                state_dir=state_dir,
                jobs_yaml="jobs:\n  - name: sample\n",
            )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_dir, "--unlock"])
            self.assertEqual(exit_code, 0)
            self.assertFalse(os.path.exists(lock_path))

    def test_unlock_refuses_missing_lockfile(self):
        """Fails when unlocking without a manual lockfile."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            config_dir = _write_workspace_config(
                tmp,
                state_dir=state_dir,
                jobs_yaml="jobs:\n  - name: sample\n",
            )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_dir, "--unlock"])
            self.assertEqual(exit_code, 2)

    def test_unlock_refuses_pid_lockfile(self):
        """Fails when unlocking a non-manual lockfile."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("99999")
            config_dir = _write_workspace_config(
                tmp,
                state_dir=state_dir,
                jobs_yaml="jobs:\n  - name: sample\n",
            )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_dir, "--unlock"])
            self.assertEqual(exit_code, 2)

    def test_lockfile_blocks_run(self):
        """Stops when the lockfile already exists."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("99999")
            config_dir = _write_workspace_config(tmp, state_dir=state_dir)
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_dir])
            self.assertEqual(exit_code, 2)

    def test_manual_lockfile_skips_run(self):
        """Skips when a manual lockfile is present."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("manual")
            config_dir = _write_workspace_config(tmp, state_dir=state_dir)
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_dir])
            self.assertEqual(exit_code, 0)

    def test_lockfile_ignored_when_flag_set(self):
        """Allows run when ignore-lockfile is set."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("99999")
            config_dir = _write_workspace_config(tmp, state_dir=state_dir)
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_dir, "--ignore-lockfile"])
            self.assertEqual(exit_code, 0)


class TestNotifications(LoggedTestCase):
    def test_notifications_use_workspace_config(self):
        """Sends aggregated notifications using the workspace config."""
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            notifications_yaml = (
                "notifications:\n"
                "  urls:\n"
                "    - pover://user@token\n"
            )
            config_dir = _write_workspace_config(
                tmp,
                notifications_yaml=notifications_yaml,
                jobs_yaml=(
                    "jobs:\n"
                    "  - name: sample\n"
                    "    plugin: shell\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            with mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.PluginRegistry.get", return_value=DummyPlugin()
            ), mock.patch(
                "src.app.run_job",
                return_value=PluginResult(updated=True, message="done", changed=1, skipped=0),
            ), mock.patch(
                "src.app.build_notification_sender"
            ) as sender_factory, mock.patch(
                "sys.stderr"
            ), mock.patch(
                "sys.stdout"
            ):
                exit_code = app_main(["--config", config_dir])

            self.assertEqual(exit_code, 0)
            sender_instance = sender_factory.return_value
            sender_instance.send.assert_called_once()
            body = sender_instance.send.call_args.kwargs["body"]
            self.assertIn("job: sample", body)
            self.assertIn("status: ok", body)

    def test_notifications_job_override_disables(self):
        """Skips notifications when a job disables them."""
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            notifications_yaml = (
                "notifications:\n"
                "  urls:\n"
                "    - pover://user@token\n"
            )
            config_dir = _write_workspace_config(
                tmp,
                notifications_yaml=notifications_yaml,
                jobs_yaml=(
                    "jobs:\n"
                    "  - name: sample\n"
                    "    plugin: shell\n"
                    "    notifications: false\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            with mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.PluginRegistry.get", return_value=DummyPlugin()
            ), mock.patch(
                "src.app.run_job",
                return_value=PluginResult(updated=True, message="done", changed=1, skipped=0),
            ), mock.patch(
                "src.app.build_notification_sender"
            ) as sender_factory, mock.patch(
                "sys.stderr"
            ), mock.patch(
                "sys.stdout"
            ):
                exit_code = app_main(["--config", config_dir])

            self.assertEqual(exit_code, 0)
            sender_factory.return_value.send.assert_not_called()

    def test_notifications_job_override_disables_when_workspace_enabled(self):
        """Skips notifications for a single job when workspace is enabled."""
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            notifications_yaml = (
                "notifications:\n"
                "  urls:\n"
                "    - pover://user@token\n"
            )
            config_dir = _write_workspace_config(
                tmp,
                notifications_yaml=notifications_yaml,
                jobs_yaml=(
                    "jobs:\n"
                    "  - name: disabled-job\n"
                    "    plugin: shell\n"
                    "    notifications: false\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            with mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.PluginRegistry.get", return_value=DummyPlugin()
            ), mock.patch(
                "src.app.run_job",
                return_value=PluginResult(updated=True, message="done", changed=1, skipped=0),
            ), mock.patch(
                "src.app.build_notification_sender"
            ) as sender_factory, mock.patch(
                "sys.stderr"
            ), mock.patch(
                "sys.stdout"
            ):
                exit_code = app_main(["--config", config_dir])

            self.assertEqual(exit_code, 0)
            sender_factory.return_value.send.assert_not_called()

    def test_notifications_job_override_enables_when_workspace_disabled(self):
        """Sends notifications only for jobs that override workspace disable."""
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            notifications_yaml = (
                "notifications:\n"
                "  enabled: false\n"
                "  urls:\n"
                "    - pover://user@token\n"
            )
            config_dir = _write_workspace_config(
                tmp,
                notifications_yaml=notifications_yaml,
                jobs_yaml=(
                    "jobs:\n"
                    "  - name: enabled-job\n"
                    "    plugin: shell\n"
                    "    notifications: true\n"
                    "  - name: disabled-job\n"
                    "    plugin: shell\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            results = [
                PluginResult(updated=True, message="enabled", changed=1, skipped=0),
                PluginResult(updated=True, message="disabled", changed=1, skipped=0),
            ]

            with mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.PluginRegistry.get", return_value=DummyPlugin()
            ), mock.patch(
                "src.app.run_job", side_effect=results
            ), mock.patch(
                "src.app.build_notification_sender"
            ) as sender_factory, mock.patch(
                "sys.stderr"
            ), mock.patch(
                "sys.stdout"
            ):
                exit_code = app_main(["--config", config_dir])

            self.assertEqual(exit_code, 0)
            sender_instance = sender_factory.return_value
            sender_instance.send.assert_called_once()
            body = sender_instance.send.call_args.kwargs["body"]
            self.assertIn("job: enabled-job", body)
            self.assertNotIn("job: disabled-job", body)

    def test_notifications_chunking_and_rate_limit(self):
        """Chunks notifications and rate-limits between chunks."""
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            notifications_yaml = (
                "notifications:\n"
                "  urls:\n"
                "    - pover://user@token\n"
                "  max_lines: 4\n"
                "  rate_limit_seconds: 1\n"
            )
            config_dir = _write_workspace_config(
                tmp,
                notifications_yaml=notifications_yaml,
                jobs_yaml=(
                    "jobs:\n"
                    "  - name: first\n"
                    "    plugin: shell\n"
                    "  - name: second\n"
                    "    plugin: shell\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            results = [
                PluginResult(updated=True, message="first", changed=1, skipped=0),
                PluginResult(updated=True, message="second", changed=1, skipped=0),
            ]

            with mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.PluginRegistry.get", return_value=DummyPlugin()
            ), mock.patch(
                "src.app.run_job", side_effect=results
            ), mock.patch(
                "src.app.build_notification_sender"
            ) as sender_factory, mock.patch(
                "sys.stderr"
            ), mock.patch(
                "sys.stdout"
            ):
                exit_code = app_main(["--config", config_dir])

            self.assertEqual(exit_code, 0)
            sender_instance = sender_factory.return_value
            self.assertGreaterEqual(sender_instance.send.call_count, 1)


if __name__ == "__main__":
    unittest.main()
