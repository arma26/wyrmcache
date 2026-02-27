import os
import tarfile
import tempfile
import unittest
import urllib.error
from unittest import mock

from src.core import StateStore, run_job
from src.plugins.html_index_wget_tar_plugin import HtmlIndexWgetTarPlugin
from test.test_base import LoggedTestCase


class _FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status
        self.headers = {}

    def read(self, _size: int = -1) -> bytes:
        return self._body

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


class TestHtmlIndexWgetTarPlugin(LoggedTestCase):
    def test_html_index_logs_curl_streams_and_records_timing(self):
        plugin = HtmlIndexWgetTarPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            stdout_log = os.path.join(tmp, "stdout.log")
            stderr_log = os.path.join(tmp, "stderr.log")
            job = {
                "plugin": "html_index_wget_tar",
                "url": "https://download.blender.org/release/",
                "dir_glob": "Blender*",
                "resolve_ip": "104.20.41.146",
                "dest": "bundles/blender.tar",
                "stdout_log_path": stdout_log,
                "stderr_log_path": stderr_log,
            }

            index_html = '<a href="Blender4.2/">Blender4.2/</a> 22-Aug-2024 12:43 -\n'

            def _run(
                cmd,
                shell=False,
                capture_output=True,
                text=False,
                check=False,
                env=None,
                cwd=None,
                timeout=None,
            ):
                _ = shell, capture_output, text, check, env, cwd, timeout
                if cmd[:2] == ["curl", "-fsSL"]:
                    return mock.Mock(returncode=0, stdout=index_html, stderr="index warning\n")
                out_dir = cmd[cmd.index("-P") + 1]
                os.makedirs(os.path.join(out_dir, "pkg"), exist_ok=True)
                with open(os.path.join(out_dir, "pkg", "blender-4.2.tar.xz"), "wb") as handle:
                    handle.write(b"data")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch("urllib.request.urlopen", side_effect=RuntimeError("skip urllib")), mock.patch(
                "subprocess.run", side_effect=_run
            ):
                listing = plugin.list_resources(job, {"versions": {}})
            resource = listing.resources[0]
            timing = resource.meta.get("otel_timings", {}).get("index_fetch", {})
            self.assertEqual(timing.get("return_code"), 0)
            self.assertNotIn("phase", timing)
            with open(stdout_log, "r", encoding="utf-8") as handle:
                stdout_data = handle.read()
            with open(stderr_log, "r", encoding="utf-8") as handle:
                stderr_data = handle.read()
            self.assertIn("command: curl -fsSL", stdout_data)
            self.assertIn("index warning", stderr_data)

    def test_passes_curl_args_and_wget_args(self):
        plugin = HtmlIndexWgetTarPlugin()
        job = {
            "plugin": "html_index_wget_tar",
            "url": "https://example.com/packages/",
            "dir_glob": "pkg-*",
            "curl_args": ["--connect-timeout", "5"],
            "wget_args": "--timeout=5 --tries=1",
            "dest": "bundles/pkg.tar",
        }

        def _urlopen(req, timeout=30):
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)

        commands = []

        def _run(cmd, capture_output, text, check, env, **kwargs):
            _ = capture_output, text, check, env, kwargs
            commands.append(cmd)
            if cmd[:2] == ["curl", "-fsSL"]:
                self.assertIn("--connect-timeout", cmd)
                self.assertIn("5", cmd)
                return mock.Mock(
                    returncode=0,
                    stdout='<a href="pkg-2025-01-01/">pkg-2025-01-01/</a>',
                    stderr="",
                )
            self.assertIn("--timeout=5", cmd)
            self.assertIn("--tries=1", cmd)
            out_dir = cmd[cmd.index("-P") + 1]
            os.makedirs(os.path.join(out_dir, "pkg"), exist_ok=True)
            with open(os.path.join(out_dir, "pkg", "file.bin"), "wb") as handle:
                handle.write(b"x")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen), mock.patch(
                "subprocess.run", side_effect=_run
            ):
                result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertEqual(len(commands), 2)

    def test_uses_resolve_ip_for_index_and_download(self):
        plugin = HtmlIndexWgetTarPlugin()
        job = {
            "plugin": "html_index_wget_tar",
            "url": "https://download.blender.org/release/",
            "dir_glob": "Blender*",
            "resolve_ip": "104.20.41.146",
            "dest": "bundles/blender.tar",
        }

        index_html = (
            "<html><body>"
            '<a href="Blender4.2/">Blender4.2/</a> 22-Aug-2024 12:43 -\n'
            "</body></html>"
        )
        commands = []

        def _urlopen(req, timeout=30):
            raise RuntimeError("urlopen should not run when resolve_ip is set")

        def _run(cmd, capture_output, text, check, env, **kwargs):
            _ = capture_output, text, check, env, kwargs
            commands.append(cmd)
            if cmd[:2] == ["curl", "-fsSL"]:
                self.assertIn("--resolve", cmd)
                self.assertIn("download.blender.org:443:104.20.41.146", cmd)
                return mock.Mock(returncode=0, stdout=index_html, stderr="")
            out_dir = cmd[cmd.index("-P") + 1]
            self.assertIn("--header", cmd)
            self.assertIn("Host: download.blender.org", cmd)
            self.assertIn("--no-check-certificate", cmd)
            self.assertTrue(cmd[-1].startswith("https://104.20.41.146/"))
            os.makedirs(os.path.join(out_dir, "pkg"), exist_ok=True)
            with open(os.path.join(out_dir, "pkg", "blender-4.2.tar.xz"), "wb") as handle:
                handle.write(b"data")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen), mock.patch(
                "subprocess.run", side_effect=_run
            ):
                result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertEqual(len(commands), 2)

    def test_selects_newest_matching_dir_by_modified_timestamp(self):
        plugin = HtmlIndexWgetTarPlugin()
        job = {
            "plugin": "html_index_wget_tar",
            "url": "https://download.blender.org/release/",
            "dir_glob": "Blender*",
            "dest": "bundles/blender.tar",
        }

        index_html = (
            "<html><body>"
            '<a href="Blender4.1/">Blender4.1/</a> 18-Jul-2024 09:10 -\n'
            '<a href="Blender4.2/">Blender4.2/</a> 22-Aug-2024 12:43 -\n'
            '<a href="Blender4.0/">Blender4.0/</a> 10-Jun-2024 08:00 -\n'
            "</body></html>"
        ).encode("utf-8")

        def _urlopen(req, timeout=30):
            _ = timeout
            return _FakeResponse(index_html)

        commands = []

        def _run(cmd, capture_output, text, check, env, **kwargs):
            _ = capture_output, text, check, env, kwargs
            commands.append(cmd)
            out_dir = cmd[cmd.index("-P") + 1]
            os.makedirs(os.path.join(out_dir, "pkg"), exist_ok=True)
            with open(os.path.join(out_dir, "pkg", "blender-4.2.tar.xz"), "wb") as handle:
                handle.write(b"data")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen), mock.patch(
                "subprocess.run", side_effect=_run
            ):
                result = run_job(plugin, job, state, downloads)

            self.assertTrue(result.updated)
            self.assertTrue(commands)
            self.assertTrue(commands[0][-1].endswith("/Blender4.2/"))

    def test_falls_back_to_wget_for_index_when_http_forbidden(self):
        plugin = HtmlIndexWgetTarPlugin()
        job = {
            "plugin": "html_index_wget_tar",
            "url": "https://example.com/packages/",
            "dir_glob": "next-*",
            "dest": "bundles/next.tar",
        }

        index_html = (
            "<html><body>"
            '<a href="next-2026-01-01/">next-2026-01-01/</a>'
            '<a href="next-2026-02-20/">next-2026-02-20/</a>'
            "</body></html>"
        )

        def _urlopen(req, timeout=30):
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)

        calls = {"index": 0, "download": 0}

        def _run(cmd, capture_output, text, check, env, **kwargs):
            _ = capture_output, text, check, env, kwargs
            if cmd[:2] == ["curl", "-fsSL"]:
                calls["index"] += 1
                return mock.Mock(returncode=0, stdout=index_html, stderr="")
            calls["download"] += 1
            out_dir = cmd[cmd.index("-P") + 1]
            os.makedirs(os.path.join(out_dir, "release"), exist_ok=True)
            with open(os.path.join(out_dir, "release", "next.deb"), "wb") as handle:
                handle.write(b"pkg")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen), mock.patch(
                "subprocess.run", side_effect=_run
            ):
                result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)
            self.assertEqual(calls["index"], 1)
            self.assertEqual(calls["download"], 1)

    def test_selects_newest_matching_dir(self):
        plugin = HtmlIndexWgetTarPlugin()
        job = {
            "plugin": "html_index_wget_tar",
            "url": "https://example.com/packages/",
            "dir_glob": "app-a-*",
            "dest": "bundles/app-a.tar",
        }

        index_html = (
            "<html><body>"
            '<a href="app-a-2024-01-04/">app-a-2024-01-04/</a>'
            '<a href="app-b-2025-03-01/">app-b-2025-03-01/</a>'
            '<a href="app-a-2025-02-10/">app-a-2025-02-10/</a>'
            "</body></html>"
        ).encode("utf-8")

        def _urlopen(req, timeout=30):
            _ = timeout
            return _FakeResponse(index_html)

        commands = []

        def _run(cmd, capture_output, text, check, env, **kwargs):
            _ = capture_output, text, check, env, kwargs
            commands.append(cmd)
            out_dir = cmd[cmd.index("-P") + 1]
            os.makedirs(os.path.join(out_dir, "release"), exist_ok=True)
            with open(os.path.join(out_dir, "release", "app-a.bin"), "wb") as handle:
                handle.write(b"data")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen), mock.patch(
                "subprocess.run", side_effect=_run
            ):
                result = run_job(plugin, job, state, downloads)

            tar_path = _find_download(downloads, "bundles/app-a.tar")
            self.assertTrue(result.updated)
            self.assertTrue(os.path.exists(tar_path))
            with tarfile.open(tar_path, "r:") as archive:
                self.assertEqual(archive.getnames(), ["release/app-a.bin"])
            self.assertTrue(commands)
            self.assertTrue(commands[0][-1].endswith("/app-a-2025-02-10/"))

    def test_artifact_globs_passed_to_wget_and_tar(self):
        plugin = HtmlIndexWgetTarPlugin()
        job = {
            "plugin": "html_index_wget_tar",
            "url": "https://example.com/packages/",
            "dir_glob": "tool-*",
            "artifact_globs": ["*.deb", "*.rpm"],
            "dest": "bundles/tool.tar",
        }

        index_html = (
            "<html><body>"
            '<a href="tool-2025-01-05/">tool-2025-01-05/</a>'
            "</body></html>"
        ).encode("utf-8")

        def _urlopen(req, timeout=30):
            _ = req, timeout
            return _FakeResponse(index_html)

        commands = []

        def _run(cmd, capture_output, text, check, env, **kwargs):
            _ = capture_output, text, check, env, kwargs
            commands.append(cmd)
            out_dir = cmd[cmd.index("-P") + 1]
            os.makedirs(os.path.join(out_dir, "pkg"), exist_ok=True)
            with open(os.path.join(out_dir, "pkg", "a.deb"), "wb") as handle:
                handle.write(b"a")
            with open(os.path.join(out_dir, "pkg", "b.rpm"), "wb") as handle:
                handle.write(b"b")
            with open(os.path.join(out_dir, "pkg", "c.txt"), "wb") as handle:
                handle.write(b"c")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen), mock.patch(
                "subprocess.run", side_effect=_run
            ):
                result = run_job(plugin, job, state, downloads)

            tar_path = _find_download(downloads, "bundles/tool.tar")
            self.assertTrue(result.updated)
            self.assertIn("--accept", commands[0])
            self.assertIn("*.deb,*.rpm", commands[0])
            with tarfile.open(tar_path, "r:") as archive:
                self.assertEqual(sorted(archive.getnames()), ["pkg/a.deb", "pkg/b.rpm"])

    def test_errors_when_dir_glob_matches_nothing(self):
        plugin = HtmlIndexWgetTarPlugin()
        job = {
            "plugin": "html_index_wget_tar",
            "url": "https://example.com/packages/",
            "dir_glob": "missing-*",
            "dest": "bundles/missing.tar",
        }
        index_html = (
            "<html><body>"
            '<a href="other-2025-01-05/">other-2025-01-05/</a>'
            "</body></html>"
        ).encode("utf-8")

        def _urlopen(req, timeout=30):
            _ = req, timeout
            return _FakeResponse(index_html)

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen):
                with self.assertRaises(RuntimeError):
                    run_job(plugin, job, state, downloads)


if __name__ == "__main__":
    unittest.main()
