import os
import tempfile
import unittest
from unittest import mock

from src.core import StateStore, run_job
from src.plugins.wget_spider_plugin import WgetSpiderPlugin
from test.test_base import LoggedTestCase


def _find_download(root: str, relative_path: str) -> str:
    direct = os.path.join(root, relative_path)
    if os.path.exists(direct):
        return direct
    for dirpath, _, filenames in os.walk(root):
        if os.path.basename(relative_path) in filenames:
            return os.path.join(dirpath, os.path.basename(relative_path))
    return direct


class TestWgetSpiderPlugin(LoggedTestCase):
    def test_wget_spider_downloads_log(self):
        """Downloads a spider log when versions differ."""
        plugin = WgetSpiderPlugin()
        job = {
            "plugin": "wget_spider",
            "url": "https://example.com",
            "dest": "spider/log.txt",
        }

        output = b"Spidering example.com"

        def _run(cmd, capture_output, **kwargs):
            return mock.Mock(returncode=0, stdout=b"", stderr=output)

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run), mock.patch(
                "time.time", return_value=1234
            ):
                result = run_job(plugin, job, state, downloads)

            dest_path = _find_download(downloads, "spider/log.txt")
            with open(dest_path, "rb") as handle:
                self.assertEqual(handle.read(), output)
            self.assertTrue(result.updated)

    def test_wget_spider_skips_when_versions_match(self):
        """Skips when the spider output matches prior version."""
        plugin = WgetSpiderPlugin()
        job = {
            "plugin": "wget_spider",
            "url": "https://example.com",
            "dest": "spider/log.txt",
        }

        output = b"Spidering example.com"

        def _run(cmd, capture_output, **kwargs):
            return mock.Mock(returncode=0, stdout=b"", stderr=output)

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.get_plugin_state("wget_spider").setdefault("versions", {})[
                "wget_spider:https://example.com:spider/log.txt"
            ] = "36c31ce55016982f66e33200750ee071"
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)

            self.assertFalse(result.updated)


if __name__ == "__main__":
    unittest.main()
