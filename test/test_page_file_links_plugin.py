import os
import tempfile
import unittest
from unittest import mock

from src.core import StateStore, latest_versioned_file, run_job
from src.plugins.page_file_links_plugin import PageFileLinksPlugin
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


def _find_download(root: str, filename: str) -> str | None:
    direct = os.path.join(root, filename)
    if os.path.exists(direct):
        return direct
    for dirpath, _, filenames in os.walk(root):
        if filename in filenames:
            return os.path.join(dirpath, filename)
    return None


def _epoch_dirs(root: str) -> list[str]:
    if not os.path.isdir(root):
        return []
    return sorted(
        name for name in os.listdir(root) if name.isdigit() and os.path.isdir(os.path.join(root, name))
    )


class TestPageFileLinksPlugin(LoggedTestCase):
    def test_matches_direct_file_links_from_page_by_basename_glob(self):
        plugin = PageFileLinksPlugin()
        job = {
            "plugin": "page_file_links",
            "url": "https://example.com/downloads/",
            "file_globs": ["*.pdf"],
            "dest_dir": "pdfs",
            "keep_versions": 3,
        }
        index_html = (
            "<html><body>"
            '<a href="guide.pdf">Guide</a>'
            '<a href="notes.txt">Notes</a>'
            "</body></html>"
        ).encode("utf-8")

        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeResponse(index_html),
        ):
            listing = plugin.list_resources(job, {"versions": {}})

        self.assertEqual(len(listing.resources), 1)
        self.assertEqual(
            listing.resources[0].relative_path,
            os.path.join("pdfs", "guide.pdf", "guide.pdf"),
        )

    def test_resolves_relative_links_against_page_url(self):
        plugin = PageFileLinksPlugin()
        job = {
            "plugin": "page_file_links",
            "url": "https://example.com/downloads/index.html",
            "file_globs": ["*.zip"],
        }
        index_html = (
            "<html><body>"
            '<a href="../releases/app.zip">Download</a>'
            "</body></html>"
        ).encode("utf-8")

        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeResponse(index_html),
        ):
            listing = plugin.list_resources(job, {"versions": {}})

        self.assertEqual(len(listing.resources), 1)
        self.assertEqual(
            listing.resources[0].meta["file_url"],
            "https://example.com/releases/app.zip",
        )

    def test_rejects_ambiguous_basename_collisions(self):
        plugin = PageFileLinksPlugin()
        job = {
            "plugin": "page_file_links",
            "url": "https://example.com/downloads/",
            "file_globs": ["report.pdf"],
        }
        index_html = (
            "<html><body>"
            '<a href="a/report.pdf">Report A</a>'
            '<a href="b/report.pdf">Report B</a>'
            "</body></html>"
        ).encode("utf-8")

        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeResponse(index_html),
        ):
            with self.assertRaises(ValueError) as ctx:
                plugin.list_resources(job, {"versions": {}})

        self.assertIn("ambiguous", str(ctx.exception).lower())

    def test_allow_no_matches_only_when_enabled(self):
        plugin = PageFileLinksPlugin()
        base_job = {
            "plugin": "page_file_links",
            "url": "https://example.com/downloads/",
            "file_globs": ["*.zip"],
        }
        index_html = (
            "<html><body>"
            '<a href="guide.pdf">Guide</a>'
            "</body></html>"
        ).encode("utf-8")

        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeResponse(index_html),
        ):
            with self.assertRaises(ValueError):
                plugin.list_resources(base_job, {"versions": {}})

        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeResponse(index_html),
        ):
            listing = plugin.list_resources(
                {**base_job, "allow_no_matches": True},
                {"versions": {}},
            )

        self.assertEqual(listing.resources, [])

    def test_resource_key_and_relative_path_are_deterministic(self):
        plugin = PageFileLinksPlugin()
        job = {
            "name": "docs",
            "plugin": "page_file_links",
            "url": "https://example.com/downloads/",
            "file_globs": ["guide.pdf"],
            "dest_dir": "pdfs",
            "keep_versions": 3,
        }
        index_html = (
            "<html><body>"
            '<a href="guide.pdf">Guide</a>'
            "</body></html>"
        ).encode("utf-8")

        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeResponse(index_html),
        ):
            listing = plugin.list_resources(job, {"versions": {}})

        self.assertEqual(len(listing.resources), 1)
        resource = listing.resources[0]
        self.assertEqual(resource.key, "docs:https://example.com/downloads/guide.pdf")
        self.assertEqual(
            resource.relative_path,
            os.path.join("pdfs", "guide.pdf", "guide.pdf"),
        )

    def test_rejects_duplicate_basename_from_distinct_absolute_urls(self):
        plugin = PageFileLinksPlugin()
        job = {
            "plugin": "page_file_links",
            "url": "https://example.com/downloads/",
            "file_globs": ["guide.pdf"],
        }
        index_html = (
            "<html><body>"
            '<a href="https://cdn.example.com/a/guide.pdf">A</a>'
            '<a href="https://mirror.example.com/b/guide.pdf">B</a>'
            "</body></html>"
        ).encode("utf-8")

        with mock.patch(
            "urllib.request.urlopen",
            return_value=_FakeResponse(index_html),
        ):
            with self.assertRaises(ValueError) as ctx:
                plugin.list_resources(job, {"versions": {}})

        self.assertIn("guide.pdf", str(ctx.exception))

    def test_matched_files_download_to_expected_relative_path(self):
        plugin = PageFileLinksPlugin()
        job = {
            "name": "docs",
            "plugin": "page_file_links",
            "url": "https://example.com/downloads/",
            "file_globs": ["guide.pdf"],
            "dest_dir": "pdfs",
        }
        index_html = (
            "<html><body>"
            '<a href="guide.pdf">Guide</a>'
            "</body></html>"
        ).encode("utf-8")

        def _urlopen(req, timeout=30):
            _ = timeout
            url = req.full_url if hasattr(req, "full_url") else req
            if url == "https://example.com/downloads/":
                return _FakeResponse(index_html)
            return _FakeResponse(b"guide-content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen):
                result = run_job(plugin, job, state, downloads_dir)

            self.assertTrue(result.updated)
            final_path = _find_download(
                os.path.join(downloads_dir, "docs", "pdfs"),
                "guide.pdf",
            )
            self.assertIsNotNone(final_path)

    def test_unchanged_files_are_skipped_on_later_runs(self):
        plugin = PageFileLinksPlugin()
        job = {
            "name": "docs",
            "plugin": "page_file_links",
            "url": "https://example.com/downloads/",
            "file_globs": ["guide.pdf"],
            "dest_dir": "pdfs",
        }
        index_html = (
            "<html><body>"
            '<a href="guide.pdf">Guide</a>'
            "</body></html>"
        ).encode("utf-8")

        def _urlopen(req, timeout=30):
            _ = timeout
            url = req.full_url if hasattr(req, "full_url") else req
            if url == "https://example.com/downloads/":
                return _FakeResponse(index_html)
            return _FakeResponse(b"guide-content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen):
                first = run_job(plugin, job, state, downloads_dir)
                second = run_job(plugin, job, state, downloads_dir)

            self.assertTrue(first.updated)
            self.assertFalse(second.updated)

    def test_changed_content_for_same_basename_is_treated_as_updated(self):
        plugin = PageFileLinksPlugin()
        job = {
            "name": "docs",
            "plugin": "page_file_links",
            "url": "https://example.com/downloads/",
            "file_globs": ["guide.pdf"],
            "dest_dir": "pdfs",
        }
        index_html = (
            "<html><body>"
            '<a href="guide.pdf">Guide</a>'
            "</body></html>"
        ).encode("utf-8")
        file_payloads = [b"guide-v1", b"guide-v2"]

        def _urlopen(req, timeout=30):
            _ = timeout
            url = req.full_url if hasattr(req, "full_url") else req
            if url == "https://example.com/downloads/":
                return _FakeResponse(index_html)
            return _FakeResponse(file_payloads.pop(0))

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen):
                first = run_job(plugin, job, state, downloads_dir)
                second = run_job(plugin, job, state, downloads_dir)

            self.assertTrue(first.updated)
            self.assertTrue(second.updated)
            final_path = latest_versioned_file(
                os.path.join(downloads_dir, "docs", "pdfs", "guide.pdf"),
                "guide.pdf",
            )
            self.assertIsNotNone(final_path)
            with open(final_path, "rb") as handle:
                self.assertEqual(handle.read(), b"guide-v2")

    def test_keep_versions_prunes_per_file_history(self):
        plugin = PageFileLinksPlugin()
        job = {
            "name": "docs",
            "plugin": "page_file_links",
            "url": "https://example.com/downloads/",
            "file_globs": ["*.pdf"],
            "dest_dir": "pdfs",
            "keep_versions": 2,
        }
        index_html = (
            "<html><body>"
            '<a href="alpha.pdf">Alpha</a>'
            '<a href="beta.pdf">Beta</a>'
            "</body></html>"
        ).encode("utf-8")
        alpha_payloads = [b"alpha-v1", b"alpha-v2", b"alpha-v3"]

        def _urlopen(req, timeout=30):
            _ = timeout
            url = req.full_url if hasattr(req, "full_url") else req
            if url == "https://example.com/downloads/":
                return _FakeResponse(index_html)
            if url.endswith("/alpha.pdf"):
                return _FakeResponse(alpha_payloads.pop(0))
            if url.endswith("/beta.pdf"):
                return _FakeResponse(b"beta-v1")
            raise AssertionError(f"unexpected url {url}")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen):
                first = run_job(plugin, job, state, downloads_dir)
                second = run_job(plugin, job, state, downloads_dir)
                third = run_job(plugin, job, state, downloads_dir)

            self.assertTrue(first.updated)
            self.assertTrue(second.updated)
            self.assertTrue(third.updated)

            alpha_root = os.path.join(downloads_dir, "docs", "pdfs", "alpha.pdf")
            beta_root = os.path.join(downloads_dir, "docs", "pdfs", "beta.pdf")
            self.assertEqual(len(_epoch_dirs(alpha_root)), 2)
            self.assertEqual(len(_epoch_dirs(beta_root)), 1)

            latest_alpha = latest_versioned_file(alpha_root, "alpha.pdf")
            latest_beta = latest_versioned_file(beta_root, "beta.pdf")
            self.assertIsNotNone(latest_alpha)
            self.assertIsNotNone(latest_beta)
            with open(latest_alpha, "rb") as handle:
                self.assertEqual(handle.read(), b"alpha-v3")
            with open(latest_beta, "rb") as handle:
                self.assertEqual(handle.read(), b"beta-v1")


if __name__ == "__main__":
    unittest.main()
