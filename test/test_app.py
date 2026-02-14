import os
import tempfile
import unittest
from unittest import mock

from src.app import load_config, normalize_config
from src.app import main as app_main
from test.test_base import LoggedTestCase


class TestLoadConfig(LoggedTestCase):
    def test_load_config_valid(self):
        """Loads a minimal valid config."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write("downloads_dir: downloads\n")
            path = handle.name

        data = load_config(path)
        self.assertEqual(data["downloads_dir"], "downloads")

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
    def test_lockfile_blocks_run(self):
        """Stops when the lockfile already exists."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "downloader.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("99999")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write("state_dir: " + state_dir + "\n")
                handle.write("jobs: []\n")
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])
            self.assertEqual(exit_code, 2)

    def test_lockfile_ignored_when_flag_set(self):
        """Allows run when ignore-lockfile is set."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            os.makedirs(state_dir, exist_ok=True)
            lock_path = os.path.join(state_dir, "downloader.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("99999")
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write("state_dir: " + state_dir + "\n")
                handle.write("jobs: []\n")
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path, "--ignore-lockfile"])
            self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main()
