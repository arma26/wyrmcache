import os
import tempfile
import unittest
from unittest import mock

from src.config_check import main as config_check_main
from test.test_base import LoggedTestCase


def _write_config(root: str) -> str:
    path = os.path.join(root, "config.yaml")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(f"workspace_root: {os.path.join(root, 'downloads')}\n")
        handle.write(f"state_dir: {os.path.join(root, 'state')}\n")
        handle.write(f"temp_dir: {os.path.join(root, 'tmp')}\n")
        handle.write("workspaces:\n")
        handle.write("  - name: sample\n")
        handle.write("    jobs:\n")
        handle.write("      - name: pkg\n")
        handle.write("        plugin: html_index_wget_tar\n")
        handle.write("        url: https://example.com/packages/\n")
        handle.write("        dir_glob: app-a-*\n")
        handle.write("        dest: bundles/app-a.tar\n")
    return path


def _write_index(root: str) -> str:
    path = os.path.join(root, "index.html")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(
            "<html><body>"
            '<a href="app-a-2024-01-04/">app-a-2024-01-04/</a>'
            '<a href="app-a-2025-02-10/">app-a-2025-02-10/</a>'
            "</body></html>"
        )
    return path


class TestConfigCheck(LoggedTestCase):
    def test_selection_check_passes_with_expected_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config(tmp)
            html_path = _write_index(tmp)
            with mock.patch("urllib.request.urlopen") as urlopen:
                exit_code = config_check_main(
                    [
                        config_path,
                        "--html-index-file",
                        html_path,
                        "--expect-selected-dir",
                        "app-a-2025-02-10",
                    ]
                )
            self.assertEqual(exit_code, 0)
            urlopen.assert_not_called()

    def test_selection_check_fails_when_expected_dir_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config(tmp)
            html_path = _write_index(tmp)
            exit_code = config_check_main(
                [
                    config_path,
                    "--html-index-file",
                    html_path,
                    "--expect-selected-dir",
                    "app-a-2024-01-04",
                ]
            )
            self.assertEqual(exit_code, 1)


if __name__ == "__main__":
    unittest.main()
