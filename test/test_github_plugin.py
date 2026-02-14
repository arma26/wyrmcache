import json
import os
import tempfile
import unittest
from unittest import mock

from src.core import StateStore, run_job
from src.plugins.github_release_plugin import GitHubReleasePlugin
from test.test_base import LoggedTestCase


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200, headers: dict | None = None):
        self._body = body
        self.status = status
        self.headers = headers or {}

    def read(self, size: int | None = None):
        if size is None:
            body = self._body
            self._body = b""
            return body
        chunk = self._body[:size]
        self._body = self._body[size:]
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _find_download(root: str, relative_path: str) -> str:
    direct = os.path.join(root, relative_path)
    if os.path.exists(direct):
        return direct
    for dirpath, _, filenames in os.walk(root):
        if os.path.basename(relative_path) in filenames:
            return os.path.join(dirpath, os.path.basename(relative_path))
    return direct


class TestGitHubReleasePlugin(LoggedTestCase):
    def test_github_plugin_downloads_assets(self):
        """Downloads release assets and updates state."""
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
            "asset_regex": "\\.zip$",
            "dest_dir": "releases/owner-repo",
        }

        release_payload = {
            "id": 10,
            "assets": [
                {
                    "name": "tool.zip",
                    "updated_at": "2024-01-01T00:00:00Z",
                    "browser_download_url": "https://example.com/tool.zip",
                }
            ],
        }

        def fake_urlopen(request, timeout=30):
            url = request.full_url
            if url.endswith("/releases"):
                body = json.dumps([release_payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                result = run_job(plugin, job, state, downloads)

            dest_path = _find_download(
                downloads, os.path.join("releases/owner-repo", "tool.zip")
            )
            with open(dest_path, "rb") as handle:
                self.assertEqual(handle.read(), b"content")

            plugin_state = state.get_plugin_state("github_release")
            self.assertEqual(plugin_state["etag"], '"etag"')
            self.assertTrue(result.updated)

    def test_github_plugin_no_new_assets(self):
        """Skips when versions match existing assets."""
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
            "asset_regex": "\\.zip$",
            "dest_dir": "releases/owner-repo",
        }

        release_payload = {
            "id": 10,
            "assets": [
                {
                    "name": "tool.zip",
                    "updated_at": "2024-01-01T00:00:00Z",
                    "browser_download_url": "https://example.com/tool.zip",
                }
            ],
        }

        def fake_urlopen(request, timeout=30):
            url = request.full_url
            if url.endswith("/releases"):
                body = json.dumps([release_payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            key = "owner/repo:tool.zip"
            state.get_plugin_state("github_release").setdefault("versions", {})[
                key
            ] = "2024-01-01T00:00:00Z"
            dest_path = os.path.join(
                downloads,
                "github_release",
                "1000",
                "releases/owner-repo",
                "tool.zip",
            )
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            with open(dest_path, "wb") as handle:
                handle.write(b"content")

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen) as mocked:
                result = run_job(plugin, job, state, downloads)

            self.assertFalse(result.updated)
            self.assertEqual(mocked.call_count, 1)

    def test_github_plugin_keep_versions_skips_same_hash(self):
        """Keeps versions and skips same-hash updates."""
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
            "asset_regex": "\\.zip$",
            "dest_dir": "releases/owner-repo",
            "keep_versions": 3,
        }

        release_payloads = [
            {
                "id": 10,
                "assets": [
                    {
                        "name": "tool.zip",
                        "updated_at": "2024-01-01T00:00:00Z",
                        "browser_download_url": "https://example.com/tool.zip",
                    }
                ],
            },
            {
                "id": 10,
                "assets": [
                    {
                        "name": "tool.zip",
                        "updated_at": "2024-01-02T00:00:00Z",
                        "browser_download_url": "https://example.com/tool.zip",
                    }
                ],
            },
        ]

        calls = {"release": 0}

        def fake_urlopen(request, timeout=30):
            url = request.full_url
            if url.endswith("/releases"):
                payload = release_payloads[calls["release"]]
                calls["release"] += 1
                body = json.dumps([payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch(
                "time.time", side_effect=[1000, 2000]
            ):
                first = run_job(plugin, job, state, downloads)
                second = run_job(plugin, job, state, downloads)

            self.assertTrue(first.updated)
            self.assertFalse(second.updated)
            base_dir = os.path.join(downloads, "github_release", "releases/owner-repo")
            version_dirs = sorted(name for name in os.listdir(base_dir) if name.isdigit())
            self.assertEqual(version_dirs, ["1000"])


if __name__ == "__main__":
    unittest.main()
