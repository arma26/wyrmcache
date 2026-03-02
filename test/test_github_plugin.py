import json
import os
import tempfile
import unittest
from unittest import mock

from src.core import LocalImportCandidate, StateStore, run_job
from src.plugins.github_release_plugin import (
    GitHubReleasePlugin,
    _plan_import_resources,
)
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
    def test_plan_import_resources_matches_local_assets_by_regex(self):
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = os.path.join(tmp, "tool.zip")
            with open(zip_path, "w", encoding="utf-8") as handle:
                handle.write("zip")
            txt_path = os.path.join(tmp, "notes.txt")
            with open(txt_path, "w", encoding="utf-8") as handle:
                handle.write("txt")

            job = {
                "plugin": "github_release",
                "name": "release-assets",
                "repo": "owner/repo",
                "dest_dir": "releases/owner-repo",
                "asset_regex": r"\.zip$",
            }
            candidates = [
                LocalImportCandidate(source_path=zip_path, filename="tool.zip"),
                LocalImportCandidate(source_path=txt_path, filename="notes.txt"),
            ]

            planned = _plan_import_resources(job, {}, candidates)

            self.assertEqual(len(planned), 1)
            self.assertEqual(planned[0].resource.key, "owner/repo:tool.zip")
            self.assertEqual(
                planned[0].resource.relative_path,
                os.path.join("releases/owner-repo", "tool.zip"),
            )

    def test_plan_import_resources_skips_non_matching_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            txt_path = os.path.join(tmp, "notes.txt")
            with open(txt_path, "w", encoding="utf-8") as handle:
                handle.write("txt")

            job = {
                "plugin": "github_release",
                "repo": "owner/repo",
                "asset_regex": r"\.zip$",
            }
            candidates = [
                LocalImportCandidate(source_path=txt_path, filename="notes.txt"),
            ]

            planned = _plan_import_resources(job, {}, candidates)

            self.assertEqual(planned, [])

    def test_plan_import_resources_rejects_ambiguous_local_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            first_path = os.path.join(tmp, "tool-linux.zip")
            with open(first_path, "w", encoding="utf-8") as handle:
                handle.write("linux")
            second_path = os.path.join(tmp, "tool-macos.zip")
            with open(second_path, "w", encoding="utf-8") as handle:
                handle.write("macos")

            job = {
                "plugin": "github_release",
                "repo": "owner/repo",
                "asset_regex": r"\.zip$",
            }
            candidates = [
                LocalImportCandidate(source_path=first_path, filename="tool-linux.zip"),
                LocalImportCandidate(source_path=second_path, filename="tool-macos.zip"),
            ]

            with self.assertRaises(ValueError) as ctx:
                _plan_import_resources(job, {}, candidates)

            self.assertIn("ambiguous", str(ctx.exception).lower())

    def test_github_plugin_uses_releases_endpoint_for_prerelease(self):
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
            "prerelease": True,
        }

        release_payload = [
            {
                "id": 1,
                "tag_name": "v1.0.0",
                "prerelease": False,
                "draft": False,
                "published_at": "2024-01-01T00:00:00Z",
                "assets": [],
            },
            {
                "id": 2,
                "tag_name": "v1.1.0-rc1",
                "prerelease": True,
                "draft": False,
                "published_at": "2024-01-02T00:00:00Z",
                "assets": [],
            },
        ]
        seen_release_url = {"value": None}

        def fake_urlopen(request, timeout=30):
            url = request.full_url
            if url.endswith("/releases"):
                seen_release_url["value"] = url
                body = json.dumps(release_payload).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                result = run_job(plugin, job, state, downloads)

        self.assertFalse(result.updated)
        self.assertEqual(
            seen_release_url["value"],
            "https://api.github.com/repos/owner/repo/releases",
        )

    def test_github_plugin_uses_releases_endpoint_for_draft(self):
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
            "draft": True,
        }

        release_payload = [
            {
                "id": 1,
                "tag_name": "v1.0.0",
                "prerelease": False,
                "draft": False,
                "published_at": "2024-01-01T00:00:00Z",
                "assets": [],
            },
            {
                "id": 2,
                "tag_name": "v1.1.0-draft",
                "prerelease": False,
                "draft": True,
                "published_at": "2024-01-03T00:00:00Z",
                "assets": [],
            },
        ]
        seen_release_url = {"value": None}

        def fake_urlopen(request, timeout=30):
            url = request.full_url
            if url.endswith("/releases"):
                seen_release_url["value"] = url
                body = json.dumps(release_payload).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                result = run_job(plugin, job, state, downloads)

        self.assertFalse(result.updated)
        self.assertEqual(
            seen_release_url["value"],
            "https://api.github.com/repos/owner/repo/releases",
        )

    def test_github_plugin_asset_regex_accepts_list(self):
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
            "asset_regex": [r"\.dmg$", r"\.zip$"],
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
            if url.endswith("/releases/latest"):
                body = json.dumps([release_payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                result = run_job(plugin, job, state, downloads)

        self.assertTrue(result.updated)

    def test_list_resources_sets_expected_bytes_from_asset_size(self):
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
        }

        release_payload = {
            "id": 10,
            "assets": [
                {
                    "name": "tool.zip",
                    "size": 12345,
                    "updated_at": "2024-01-01T00:00:00Z",
                    "browser_download_url": "https://example.com/tool.zip",
                    "url": "https://api.github.com/assets/10",
                }
            ],
        }

        def fake_urlopen(request, timeout=30):
            _ = timeout
            url = request.full_url
            if url.endswith("/releases/latest"):
                body = json.dumps(release_payload).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            raise AssertionError(f"unexpected URL: {url}")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            listing = plugin.list_resources(job, {"versions": {}})

        self.assertEqual(listing.resources[0].meta["expected_bytes"], 12345)

    def test_github_plugin_asset_regex_rejects_invalid_list(self):
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
            "asset_regex": [r"\.zip$", 123],
        }

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            with self.assertRaises(RuntimeError):
                run_job(plugin, job, state, os.path.join(tmp, "downloads"))

    def test_github_plugin_asset_regex_matches_created_artifact_path(self):
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
            "dest_dir": "releases/owner-repo",
            "asset_regex": r"^releases/owner-repo/.*\.zip$",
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
            if url.endswith("/releases/latest"):
                body = json.dumps([release_payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                result = run_job(plugin, job, state, downloads)

        self.assertTrue(result.updated)

    def test_github_plugin_supports_owner_plus_repo_fields(self):
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "owner": "FreeCAD",
            "repo": "FreeCAD",
            "asset_regex": "\\.zip$",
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
        seen_release_url = {"value": None}

        def fake_urlopen(request, timeout=30):
            url = request.full_url
            if url.endswith("/releases/latest"):
                seen_release_url["value"] = url
                body = json.dumps([release_payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                result = run_job(plugin, job, state, downloads)

        self.assertTrue(result.updated)
        self.assertEqual(
            seen_release_url["value"],
            "https://api.github.com/repos/FreeCAD/FreeCAD/releases/latest",
        )

    def test_github_plugin_writes_debug_logs(self):
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
            "asset_regex": "\\.zip$",
            "dest_dir": "releases/owner-repo",
        }

        release_payload = {
            "id": 10,
            "tag_name": "v1.2.3",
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
            if url.endswith("/releases/latest"):
                body = json.dumps([release_payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            stdout_log_path = os.path.join(tmp, "stdout.log")
            stderr_log_path = os.path.join(tmp, "stderr.log")
            job["stdout_log_path"] = stdout_log_path
            job["stderr_log_path"] = stderr_log_path
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                result = run_job(plugin, job, state, downloads)

            self.assertTrue(result.updated)
            with open(stdout_log_path, "r", encoding="utf-8") as handle:
                stdout_log = handle.read()
            self.assertIn("github_release config:", stdout_log)
            self.assertIn("github_release API endpoint:", stdout_log)
            self.assertIn("github_release matched asset:", stdout_log)
            self.assertIn("github_release download start:", stdout_log)
            self.assertIn("github_release download complete:", stdout_log)
            if os.path.exists(stderr_log_path):
                with open(stderr_log_path, "r", encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), "")

    def test_github_plugin_defaults_dest_dir_to_workspace_root(self):
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
            "asset_regex": "\\.zip$",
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
            if url.endswith("/releases/latest"):
                body = json.dumps([release_payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch(
                "time.time", return_value=1000
            ):
                result = run_job(plugin, job, state, downloads)

            self.assertTrue(result.updated)
            self.assertTrue(
                os.path.exists(os.path.join(downloads, "github_release", "1000", "tool.zip"))
            )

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
            if url.endswith("/releases/latest"):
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

    def test_github_plugin_uses_authenticated_asset_api_url_when_token_present(self):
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
                    "url": "https://api.github.com/repos/owner/repo/releases/assets/1",
                    "updated_at": "2024-01-01T00:00:00Z",
                    "browser_download_url": "https://example.com/tool.zip",
                }
            ],
        }
        seen_asset_request = {"url": None, "authorization": None, "accept": None}

        def fake_urlopen(request, timeout=30):
            url = request.full_url
            if url.endswith("/releases/latest"):
                body = json.dumps([release_payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            seen_asset_request["url"] = url
            seen_asset_request["authorization"] = request.headers.get("Authorization")
            seen_asset_request["accept"] = request.headers.get("Accept")
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")

            with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "token-value"}, clear=False):
                with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                    result = run_job(plugin, job, state, downloads)

            self.assertTrue(result.updated)
            self.assertEqual(
                seen_asset_request["url"],
                "https://api.github.com/repos/owner/repo/releases/assets/1",
            )
            self.assertEqual(
                seen_asset_request["authorization"],
                "Bearer token-value",
            )
            self.assertEqual(
                seen_asset_request["accept"],
                "application/octet-stream",
            )

    def test_github_plugin_records_download_timing_fields(self):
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
            if url.endswith("/releases/latest"):
                body = json.dumps([release_payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            return FakeResponse(b"content")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job["output_dir"] = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                listing = plugin.list_resources(job, state.get_plugin_state("github_release"))
                self.assertEqual(len(listing.resources), 1)
                resource = listing.resources[0]
                plugin.fetch(resource, os.path.join(tmp, "asset.tmp"))
                timing = resource.meta.get("otel_timings", {}).get("download", {})
                self.assertIn("duration_s", timing)
                self.assertIn("return_code", timing)
                self.assertIn("bytes", timing)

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
            if url.endswith("/releases/latest"):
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
            if url.endswith("/releases/latest"):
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

    def test_scenario_keep_versions_prunes_old_assets(self):
        """Scenario: keep a few program versions and prune the oldest."""
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/repo",
            "asset_regex": "\\.zip$",
            "dest_dir": "releases/owner-repo",
            "keep_versions": 2,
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
                "id": 11,
                "assets": [
                    {
                        "name": "tool.zip",
                        "updated_at": "2024-01-02T00:00:00Z",
                        "browser_download_url": "https://example.com/tool.zip",
                    }
                ],
            },
            {
                "id": 12,
                "assets": [
                    {
                        "name": "tool.zip",
                        "updated_at": "2024-01-03T00:00:00Z",
                        "browser_download_url": "https://example.com/tool.zip",
                    }
                ],
            },
        ]
        asset_payloads = [b"content-1", b"content-2", b"content-3"]
        calls = {"release": 0, "asset": 0}

        def fake_urlopen(request, timeout=30):
            url = request.full_url
            if url.endswith("/releases/latest"):
                payload = release_payloads[calls["release"]]
                calls["release"] += 1
                body = json.dumps([payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            payload = asset_payloads[calls["asset"]]
            calls["asset"] += 1
            return FakeResponse(payload)

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch(
                "time.time", side_effect=[1000, 1000, 2000, 2000, 3000, 3000]
            ):
                first = run_job(plugin, job, state, downloads)
                second = run_job(plugin, job, state, downloads)
                third = run_job(plugin, job, state, downloads)

            self.assertTrue(first.updated)
            self.assertTrue(second.updated)
            self.assertTrue(third.updated)
            base_dir = os.path.join(downloads, "github_release", "releases/owner-repo")
            version_dirs = sorted(name for name in os.listdir(base_dir) if name.isdigit())
            self.assertEqual(version_dirs, ["2000", "3000"])
            trash_dir = os.path.join(base_dir, ".to-be-deleted", "1000")
            self.assertTrue(os.path.isdir(trash_dir))

    def test_scenario_multi_platform_program_assets(self):
        """Scenario: keep a program updated with multi-OS assets."""
        plugin = GitHubReleasePlugin()
        job = {
            "plugin": "github_release",
            "repo": "owner/tool",
            "asset_regex": "\\.(zip|tar\\.gz)$",
            "dest_dir": "vault/tools/tool",
            "keep_versions": 10,
        }

        release_payloads = [
            {
                "id": 10,
                "assets": [
                    {
                        "name": "tool-linux.tar.gz",
                        "updated_at": "2024-01-01T00:00:00Z",
                        "browser_download_url": "https://example.com/linux.tgz",
                    },
                    {
                        "name": "tool-macos.zip",
                        "updated_at": "2024-01-01T00:00:00Z",
                        "browser_download_url": "https://example.com/macos.zip",
                    },
                    {
                        "name": "tool-windows.zip",
                        "updated_at": "2024-01-01T00:00:00Z",
                        "browser_download_url": "https://example.com/windows.zip",
                    },
                ],
            },
            {
                "id": 11,
                "assets": [
                    {
                        "name": "tool-linux.tar.gz",
                        "updated_at": "2024-01-02T00:00:00Z",
                        "browser_download_url": "https://example.com/linux.tgz",
                    },
                    {
                        "name": "tool-macos.zip",
                        "updated_at": "2024-01-02T00:00:00Z",
                        "browser_download_url": "https://example.com/macos.zip",
                    },
                    {
                        "name": "tool-windows.zip",
                        "updated_at": "2024-01-02T00:00:00Z",
                        "browser_download_url": "https://example.com/windows.zip",
                    },
                ],
            },
        ]
        asset_payloads = [
            b"linux-v1",
            b"macos-v1",
            b"windows-v1",
            b"linux-v2",
            b"macos-v2",
            b"windows-v2",
        ]
        calls = {"release": 0, "asset": 0}

        def fake_urlopen(request, timeout=30):
            url = request.full_url
            if url.endswith("/releases/latest"):
                payload = release_payloads[calls["release"]]
                calls["release"] += 1
                body = json.dumps([payload]).encode("utf-8")
                return FakeResponse(body, headers={"ETag": '"etag"'})
            payload = asset_payloads[calls["asset"]]
            calls["asset"] += 1
            return FakeResponse(payload)

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                first = run_job(plugin, job, state, downloads)
                second = run_job(plugin, job, state, downloads)

            self.assertTrue(first.updated)
            self.assertTrue(second.updated)
            base_dir = os.path.join(downloads, "github_release", "vault/tools/tool")
            version_dirs = sorted(
                name for name in os.listdir(base_dir) if name.isdigit()
            )
            self.assertGreaterEqual(len(version_dirs), 2)
            version_dirs_desc = sorted(version_dirs, reverse=True)
            expected_v2 = {
                "tool-linux.tar.gz": b"linux-v2",
                "tool-macos.zip": b"macos-v2",
                "tool-windows.zip": b"windows-v2",
            }
            for name, payload in expected_v2.items():
                dest_path = None
                for epoch in version_dirs_desc:
                    candidate = os.path.join(base_dir, epoch, name)
                    if os.path.exists(candidate):
                        dest_path = candidate
                        break
                self.assertIsNotNone(dest_path)
                with open(dest_path, "rb") as handle:
                    self.assertEqual(handle.read(), payload)


if __name__ == "__main__":
    unittest.main()
