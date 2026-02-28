import os
import tempfile
import unittest
from typing import Optional
from unittest import mock

from src.core import LocalImportCandidate, StateStore, run_job
from src.plugins.file_repo_latest_plugin import (
    FileRepoLatestPlugin,
    _plan_import_resources,
)
from test.test_base import LoggedTestCase


class _FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status
        self.headers = {}

    def read(self, _size: int = -1) -> bytes:
        body = self._body
        self._body = b""
        return body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _find_download(root: str, filename: str) -> Optional[str]:
    direct = os.path.join(root, filename)
    if os.path.exists(direct):
        return direct
    for dirpath, _, filenames in os.walk(root):
        if filename in filenames:
            return os.path.join(dirpath, filename)
    return None


class TestFileRepoLatestPlugin(LoggedTestCase):
    def test_plan_import_resources_matches_local_files_by_file_glob(self):
        with tempfile.TemporaryDirectory() as tmp:
            matched_path = os.path.join(tmp, "ai.stackexchange.com_en_all_2026-02.zim")
            with open(matched_path, "w", encoding="utf-8") as handle:
                handle.write("zim-data")
            readme_path = os.path.join(tmp, "readme.txt")
            with open(readme_path, "w", encoding="utf-8") as handle:
                handle.write("readme")

            job = {
                "name": "release-assets",
                "plugin": "file_repo_latest",
                "url": "https://download.kiwix.org/zim/stack_exchange/",
                "file_globs": ["ai.stackexchange.com_en_all_*.zim"],
                "dest_dir": "zim",
            }
            candidates = [
                LocalImportCandidate(
                    source_path=matched_path,
                    filename="ai.stackexchange.com_en_all_2026-02.zim",
                ),
                LocalImportCandidate(
                    source_path=readme_path,
                    filename="readme.txt",
                ),
            ]

            planned = _plan_import_resources(job, {}, candidates)

            self.assertEqual(len(planned), 1)
            self.assertEqual(
                planned[0].resource.key,
                (
                    "release-assets:"
                    "https://download.kiwix.org/zim/stack_exchange/:"
                    "ai.stackexchange.com_en_all_2026-02.zim"
                ),
            )
            self.assertEqual(
                planned[0].resource.relative_path,
                os.path.join("zim", "ai.stackexchange.com_en_all_2026-02.zim"),
            )
            self.assertIsNone(planned[0].resource.remote_version)

    def test_plan_import_resources_dedupes_overlapping_globs(self):
        with tempfile.TemporaryDirectory() as tmp:
            matched_path = os.path.join(tmp, "ai.stackexchange.com_en_all_2026-02.zim")
            with open(matched_path, "w", encoding="utf-8") as handle:
                handle.write("zim-data")

            job = {
                "name": "release-assets",
                "plugin": "file_repo_latest",
                "url": "https://download.kiwix.org/zim/stack_exchange/",
                "file_globs": [
                    "ai.stackexchange.com_en_all_*.zim",
                    "ai.stackexchange.com_en_all_2026-02.zim",
                ],
            }
            candidates = [
                LocalImportCandidate(
                    source_path=matched_path,
                    filename="ai.stackexchange.com_en_all_2026-02.zim",
                )
            ]

            planned = _plan_import_resources(job, {}, candidates)

            self.assertEqual(len(planned), 1)

    def test_plan_import_resources_rejects_ambiguous_local_matches(self):
        job = {
            "name": "release-assets",
            "plugin": "file_repo_latest",
            "url": "https://download.kiwix.org/zim/stack_exchange/",
            "file_globs": ["ai.stackexchange.com_en_all_*.zim"],
        }
        candidates = [
            LocalImportCandidate(
                source_path="/tmp/ai.stackexchange.com_en_all_2026-01.zim",
                filename="ai.stackexchange.com_en_all_2026-01.zim",
            ),
            LocalImportCandidate(
                source_path="/tmp/ai.stackexchange.com_en_all_2026-02.zim",
                filename="ai.stackexchange.com_en_all_2026-02.zim",
            ),
        ]

        with self.assertRaises(ValueError) as ctx:
            _plan_import_resources(job, {}, candidates)

        self.assertIn("ambiguous", str(ctx.exception).lower())

    def test_selects_newest_per_glob_and_dedupes(self):
        plugin = FileRepoLatestPlugin()
        job = {
            "plugin": "file_repo_latest",
            "url": "https://download.kiwix.org/zim/stack_exchange/",
            "file_globs": [
                "ai.stackexchange.com_en_all_*.zim",
                "ai.stackexchange.com_en_all_2026-02.zim",
            ],
            "dest_dir": "zim",
        }

        index_html = (
            "<html><body>"
            '<a href="ai.stackexchange.com_en_all_2025-12.zim">'
            "ai.stackexchange.com_en_all_2025-12.zim</a> 2025-12-12 10:07 99M\n"
            '<a href="ai.stackexchange.com_en_all_2026-02.zim">'
            "ai.stackexchange.com_en_all_2026-02.zim</a> 2026-02-01 21:20 100M\n"
            "</body></html>"
        ).encode("utf-8")

        downloads = []

        def _urlopen(req, timeout=30):
            _ = timeout
            url = req.full_url if hasattr(req, "full_url") else req
            if url == "https://download.kiwix.org/zim/stack_exchange/":
                return _FakeResponse(index_html)
            downloads.append(url)
            return _FakeResponse(b"payload")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen):
                result = run_job(plugin, job, state, downloads_dir)

            self.assertTrue(result.updated)
            self.assertEqual(len(downloads), 1)
            self.assertTrue(downloads[0].endswith("ai.stackexchange.com_en_all_2026-02.zim"))
            self.assertTrue(
                os.path.exists(
                    _find_download(
                        os.path.join(downloads_dir, "file_repo_latest", "zim"),
                        "ai.stackexchange.com_en_all_2026-02.zim",
                    )
                )
            )

    def test_allow_no_matches(self):
        plugin = FileRepoLatestPlugin()
        job = {
            "plugin": "file_repo_latest",
            "url": "https://download.kiwix.org/zim/stack_exchange/",
            "file_globs": ["missing-*.zim"],
            "allow_no_matches": True,
        }

        index_html = "<html><body></body></html>".encode("utf-8")

        def _urlopen(req, timeout=30):
            _ = timeout
            return _FakeResponse(index_html)

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen):
                result = run_job(plugin, job, state, downloads_dir)

            self.assertFalse(result.updated)
            self.assertEqual(result.message, "no resources")

    def test_skips_entries_without_last_modified(self):
        plugin = FileRepoLatestPlugin()
        job = {
            "plugin": "file_repo_latest",
            "url": "https://download.kiwix.org/zim/stack_exchange/",
            "file_globs": ["*.zim"],
        }

        index_html = (
            "<html><body>"
            '<a href="a.zim">a.zim</a> 2026-02-01 12:00 10M\n'
            '<a href="b.zim">b.zim</a>\n'
            "</body></html>"
        ).encode("utf-8")

        downloads = []

        def _urlopen(req, timeout=30):
            _ = timeout
            url = req.full_url if hasattr(req, "full_url") else req
            if url == "https://download.kiwix.org/zim/stack_exchange/":
                return _FakeResponse(index_html)
            downloads.append(url)
            return _FakeResponse(b"payload")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen):
                result = run_job(plugin, job, state, downloads_dir)

            self.assertTrue(result.updated)
            self.assertEqual(
                downloads, ["https://download.kiwix.org/zim/stack_exchange/a.zim"]
            )

    def test_snapshot_index_file_if_present(self):
        snapshot = os.path.expanduser(
            "~/hs/tmp/2026-02-24/Index of _zim_stack_exchange.html"
        )
        if not os.path.exists(snapshot):
            self.skipTest("snapshot file not available")
        plugin = FileRepoLatestPlugin()
        job = {
            "plugin": "file_repo_latest",
            "url": "https://download.kiwix.org/zim/stack_exchange/",
            "file_globs": ["*.zim"],
            "index_html_file": snapshot,
            "allow_no_matches": True,
        }

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            with mock.patch(
                "urllib.request.urlopen", return_value=_FakeResponse(b"payload")
            ):
                result = run_job(plugin, job, state, downloads_dir)

        self.assertTrue(result.updated)
