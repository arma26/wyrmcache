import tempfile
import unittest

from src.app import load_config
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


if __name__ == "__main__":
    unittest.main()
