import os
import tempfile
import unittest
from unittest import mock

from src.core import StateStore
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


class TestPageFileLinksPlugin(LoggedTestCase):
    def test_matches_direct_file_links_from_page_by_basename_glob(self):
        plugin = PageFileLinksPlugin()
        job = {
            "plugin": "page_file_links",
            "url": "https://example.com/downloads/",
            "file_globs": ["*.pdf"],
            "dest_dir": "pdfs",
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
        self.assertEqual(listing.resources[0].relative_path, os.path.join("pdfs", "guide.pdf"))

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
        self.assertEqual(resource.relative_path, os.path.join("pdfs", "guide.pdf"))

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


if __name__ == "__main__":
    unittest.main()
