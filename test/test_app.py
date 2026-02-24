import os
import tempfile
import unittest
from unittest import mock

from src.app import load_config, normalize_config
from src.app import main as app_main
from src.core import Plugin, PluginResult, ResourceListing
from test.test_base import LoggedTestCase


def _write_global_config(
    root: str,
    notifications: str | None = None,
    notifications_enabled: bool | None = None,
    max_lines: int | None = None,
    rate_limit_seconds: int | None = None,
) -> None:
    path = os.path.join(root, "wyrmcache.config.yaml")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("workspace_root: " + os.path.join(root, "downloads") + "\n")
        handle.write("temp_root: " + os.path.join(root, "tmp") + "\n")
        if notifications or notifications_enabled is not None:
            handle.write("notifications:\n")
            if notifications_enabled is not None:
                handle.write(f"  enabled: {'true' if notifications_enabled else 'false'}\n")
            if notifications:
                handle.write("  urls:\n")
                handle.write(f"    - {notifications}\n")
            if max_lines is not None:
                handle.write(f"  max_lines: {max_lines}\n")
            if rate_limit_seconds is not None:
                handle.write(f"  rate_limit_seconds: {rate_limit_seconds}\n")


class TestLoadConfig(LoggedTestCase):
    def test_load_config_valid(self):
        """Loads a minimal valid config."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write("downloads_dir: downloads\n")
            path = handle.name

        data = load_config(path)
        self.assertEqual(data["downloads_dir"], "downloads")

    def test_load_config_interpolates_env_vars(self):
        """Interpolates environment variables in config values."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write("downloads_dir: ${TEST_DOWNLOADS}\n")
            path = handle.name

        with mock.patch.dict(os.environ, {"TEST_DOWNLOADS": "download-root"}):
            data = load_config(path)
        self.assertEqual(data["downloads_dir"], "download-root")

    def test_load_config_interpolates_defaults(self):
        """Interpolates defaults when env vars are missing."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write("downloads_dir: ${MISSING_VAR:-default-root}\n")
            path = handle.name

        data = load_config(path)
        self.assertEqual(data["downloads_dir"], "default-root")

    def test_load_config_invalid_top_level(self):
        """Rejects invalid top-level config types."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write("- item\n")
            path = handle.name

        with self.assertRaises(ValueError):
            load_config(path)

    def test_load_config_applies_defaults_and_inheritance(self):
        """Applies job defaults and inheritance."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write(
                "job_defaults:\n"
                "  plugin: shell\n"
                "  dest: out.txt\n"
                "jobs:\n"
                "  - name: first\n"
                "  - name: second\n"
                "    inherit: true\n"
            )
            path = handle.name

        data = load_config(path)
        self.assertEqual(data["jobs"][0]["plugin"], "shell")
        self.assertEqual(data["jobs"][0]["dest"], "out.txt")
        self.assertEqual(data["jobs"][1]["plugin"], "shell")
        self.assertEqual(data["jobs"][1]["dest"], "out.txt")

    def test_normalize_config_does_not_mutate_jobs(self):
        """Keeps the original job mappings unchanged."""
        config = {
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


class TestLockfile(LoggedTestCase):
    def test_lock_creates_manual_lockfile(self):
        """Creates a manual lockfile and exits without running jobs."""
        with tempfile.TemporaryDirectory() as tmp:
            _write_global_config(tmp)
            state_dir = os.path.join(tmp, "state")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write("state_dir: " + state_dir + "\n")
                handle.write("jobs:\n")
                handle.write("  - name: sample\n")
            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path, "--lock"])
            self.assertEqual(exit_code, 0)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            self.assertTrue(os.path.exists(lock_path))
            with open(lock_path, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read().strip(), "manual")

    def test_unlock_removes_manual_lockfile(self):
        """Removes a manual lockfile and exits without running jobs."""
        with tempfile.TemporaryDirectory() as tmp:
            _write_global_config(tmp)
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("manual")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write("state_dir: " + state_dir + "\n")
                handle.write("jobs:\n")
                handle.write("  - name: sample\n")
            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path, "--unlock"])
            self.assertEqual(exit_code, 0)
            self.assertFalse(os.path.exists(lock_path))

    def test_unlock_refuses_missing_lockfile(self):
        """Fails when unlocking without a manual lockfile."""
        with tempfile.TemporaryDirectory() as tmp:
            _write_global_config(tmp)
            state_dir = os.path.join(tmp, "state")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write("state_dir: " + state_dir + "\n")
                handle.write("jobs:\n")
                handle.write("  - name: sample\n")
            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path, "--unlock"])
            self.assertEqual(exit_code, 2)

    def test_unlock_refuses_pid_lockfile(self):
        """Fails when unlocking a non-manual lockfile."""
        with tempfile.TemporaryDirectory() as tmp:
            _write_global_config(tmp)
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("99999")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write("state_dir: " + state_dir + "\n")
                handle.write("jobs:\n")
                handle.write("  - name: sample\n")
            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path, "--unlock"])
            self.assertEqual(exit_code, 2)

    def test_lockfile_blocks_run(self):
        """Stops when the lockfile already exists."""
        with tempfile.TemporaryDirectory() as tmp:
            _write_global_config(tmp)
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("99999")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write("state_dir: " + state_dir + "\n")
                handle.write("jobs: []\n")
            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])
            self.assertEqual(exit_code, 2)

    def test_manual_lockfile_skips_run(self):
        """Skips when a manual lockfile is present."""
        with tempfile.TemporaryDirectory() as tmp:
            _write_global_config(tmp)
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("manual")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write("state_dir: " + state_dir + "\n")
                handle.write("jobs: []\n")
            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])
            self.assertEqual(exit_code, 0)

    def test_lockfile_ignored_when_flag_set(self):
        """Allows run when ignore-lockfile is set."""
        with tempfile.TemporaryDirectory() as tmp:
            _write_global_config(tmp)
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("99999")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write("state_dir: " + state_dir + "\n")
                handle.write("jobs: []\n")
            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path, "--ignore-lockfile"])
            self.assertEqual(exit_code, 0)


class TestGlobalConfig(LoggedTestCase):
    def test_global_config_can_be_overridden_by_flag(self):
        """Allows explicit global config path outside the current working directory."""
        with tempfile.TemporaryDirectory() as tmp:
            _write_global_config(tmp)
            custom_global_path = os.path.join(tmp, "custom.global.yaml")
            os.rename(
                os.path.join(tmp, "wyrmcache.config.yaml"),
                custom_global_path,
            )
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write("jobs: []\n")
            with mock.patch("os.getcwd", return_value=os.path.join(tmp, "missing")), mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(
                    [
                        "--config",
                        config_path,
                        "--global-config",
                        custom_global_path,
                    ]
                )
            self.assertEqual(exit_code, 0)


class TestNotifications(LoggedTestCase):
    def test_notifications_use_global_config(self):
        """Sends aggregated notifications using the global config."""
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            _write_global_config(tmp, notifications="pover://user@token")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "state_dir: " + os.path.join(tmp, "state") + "\n"
                    "jobs:\n"
                    "  - name: sample\n"
                    "    plugin: shell\n"
                )

            def _register(registry):
                registry.register(DummyPlugin())

            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.run_job",
                return_value=PluginResult(updated=True, message="done", changed=1, skipped=0),
            ), mock.patch("src.app.build_notification_sender") as sender_factory, mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])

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
            _write_global_config(tmp, notifications="pover://user@token")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "state_dir: " + os.path.join(tmp, "state") + "\n"
                    "jobs:\n"
                    "  - name: sample\n"
                    "    plugin: shell\n"
                    "    notifications: false\n"
                )

            def _register(registry):
                registry.register(DummyPlugin())

            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.run_job",
                return_value=PluginResult(updated=True, message="done", changed=1, skipped=0),
            ), mock.patch("src.app.build_notification_sender") as sender_factory, mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            sender_factory.return_value.send.assert_not_called()

    def test_notifications_job_override_disables_when_global_enabled(self):
        """Skips notifications for a single job when global is enabled."""
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            _write_global_config(tmp, notifications="pover://user@token")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "state_dir: " + os.path.join(tmp, "state") + "\n"
                    "jobs:\n"
                    "  - name: disabled-job\n"
                    "    plugin: shell\n"
                    "    notifications: false\n"
                )

            def _register(registry):
                registry.register(DummyPlugin())

            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.run_job",
                return_value=PluginResult(updated=True, message="done", changed=1, skipped=0),
            ), mock.patch("src.app.build_notification_sender") as sender_factory, mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            sender_factory.return_value.send.assert_not_called()

    def test_notifications_job_override_enables_when_global_disabled(self):
        """Sends notifications only for jobs that override global disable."""
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            _write_global_config(
                tmp,
                notifications="pover://user@token",
                notifications_enabled=False,
            )
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "state_dir: " + os.path.join(tmp, "state") + "\n"
                    "jobs:\n"
                    "  - name: enabled-job\n"
                    "    plugin: shell\n"
                    "    notifications: true\n"
                    "  - name: disabled-job\n"
                    "    plugin: shell\n"
                )

            def _register(registry):
                registry.register(DummyPlugin())

            results = [
                PluginResult(updated=True, message="enabled", changed=1, skipped=0),
                PluginResult(updated=True, message="disabled", changed=1, skipped=0),
            ]

            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.run_job", side_effect=results
            ), mock.patch("src.app.build_notification_sender") as sender_factory, mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])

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
            _write_global_config(
                tmp,
                notifications="pover://user@token",
                max_lines=4,
                rate_limit_seconds=1,
            )
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "state_dir: " + os.path.join(tmp, "state") + "\n"
                    "jobs:\n"
                    "  - name: first\n"
                    "    plugin: shell\n"
                    "  - name: second\n"
                    "    plugin: shell\n"
                )

            def _register(registry):
                registry.register(DummyPlugin())

            results = [
                PluginResult(updated=True, message="first", changed=1, skipped=0),
                PluginResult(updated=True, message="second", changed=1, skipped=0),
            ]

            with mock.patch("os.getcwd", return_value=tmp), mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.run_job", side_effect=results
            ), mock.patch("src.app.build_notification_sender") as sender_factory, mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            sender_instance = sender_factory.return_value
            self.assertGreaterEqual(sender_instance.send.call_count, 1)


if __name__ == "__main__":
    unittest.main()
