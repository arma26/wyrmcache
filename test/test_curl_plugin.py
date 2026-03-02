import os
import subprocess
import tempfile
import unittest
from unittest import mock

from src.core import StateStore, run_job
from src.plugins.curl_plugin import CurlPlugin
from src.plugins.curl_plugin import _extract_timing_metrics
from test.test_base import LoggedTestCase


def _fake_run_status(status: int, etag: str | None = None, payload: str = "payload"):
    def _run(cmd, capture_output, text, **kwargs):
        if "-I" in cmd:
            header_path = cmd[cmd.index("-D") + 1]
            with open(header_path, "w", encoding="utf-8") as handle:
                handle.write(f"HTTP/1.1 {status} OK\n")
                if etag:
                    handle.write(f"ETag: {etag}\n")
            return mock.Mock(returncode=0, stderr="")
        out_path = cmd[cmd.index("-o") + 1]
        with open(out_path, "w", encoding="utf-8") as handle:
            handle.write(payload)
        return mock.Mock(returncode=0, stderr="")

    return _run


def _find_download(root: str, relative_path: str) -> str:
    direct = os.path.join(root, relative_path)
    if os.path.exists(direct):
        return direct
    for dirpath, _, filenames in os.walk(root):
        if os.path.basename(relative_path) not in filenames:
            continue
        candidate = os.path.join(dirpath, os.path.basename(relative_path))
        if candidate.endswith(relative_path):
            return candidate
    return direct


class TestCurlPlugin(LoggedTestCase):
    def test_extract_timing_metrics_parses_writeout(self):
        metrics = _extract_timing_metrics(
            "curl timing phase=get dns=0.001 connect=0.002 tls=0.010 "
            "ttfb=0.050 total=1.234 speed=12345.0 http_code=200\n"
        )
        self.assertIsNotNone(metrics)
        assert metrics is not None
        self.assertEqual(metrics["phase"], "get")
        self.assertEqual(metrics["http_code"], 200)
        self.assertEqual(metrics["total"], 1.234)

    def test_curl_plugin_applies_timeout(self):
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
            "timeout": 12,
        }

        seen_timeouts = []

        def _run(cmd, capture_output, text, **kwargs):
            _ = capture_output, text
            seen_timeouts.append(kwargs.get("timeout"))
            if "-I" in cmd:
                header_path = cmd[cmd.index("-D") + 1]
                with open(header_path, "w", encoding="utf-8") as handle:
                    handle.write("HTTP/1.1 200 OK\nETag: \"etag\"\n")
                return mock.Mock(returncode=0, stderr="")
            out_path = cmd[cmd.index("-o") + 1]
            with open(out_path, "w", encoding="utf-8") as handle:
                handle.write("payload")
            return mock.Mock(returncode=0, stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)

        self.assertEqual(seen_timeouts, [12, 12])

    def test_curl_plugin_allows_disabling_timeout(self):
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
            "timeout": None,
        }

        seen_timeouts = []

        def _run(cmd, capture_output, text, **kwargs):
            _ = capture_output, text
            seen_timeouts.append(kwargs.get("timeout"))
            if "-I" in cmd:
                header_path = cmd[cmd.index("-D") + 1]
                with open(header_path, "w", encoding="utf-8") as handle:
                    handle.write("HTTP/1.1 200 OK\nETag: \"etag\"\n")
                return mock.Mock(returncode=0, stderr="")
            out_path = cmd[cmd.index("-o") + 1]
            with open(out_path, "w", encoding="utf-8") as handle:
                handle.write("payload")
            return mock.Mock(returncode=0, stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)

        self.assertEqual(seen_timeouts, [None, None])

    def test_curl_plugin_timeout_accepts_frequency_syntax(self):
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
            "timeout": "2.5 minutes",
        }

        seen_timeouts = []

        def _run(cmd, capture_output, text, **kwargs):
            _ = capture_output, text
            seen_timeouts.append(kwargs.get("timeout"))
            if "-I" in cmd:
                header_path = cmd[cmd.index("-D") + 1]
                with open(header_path, "w", encoding="utf-8") as handle:
                    handle.write("HTTP/1.1 200 OK\nETag: \"etag\"\n")
                return mock.Mock(returncode=0, stderr="")
            out_path = cmd[cmd.index("-o") + 1]
            with open(out_path, "w", encoding="utf-8") as handle:
                handle.write("payload")
            return mock.Mock(returncode=0, stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)

        self.assertEqual(seen_timeouts, [150.0, 150.0])

    def test_curl_plugin_rejects_invalid_frequency_timeout(self):
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
            "timeout": "30 seconds",
        }

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with self.assertRaises(RuntimeError):
                run_job(plugin, job, state, downloads)

    def test_curl_plugin_timeout_raises_runtime_error(self):
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
            "timeout": 5,
        }

        def _run(cmd, capture_output, text, **kwargs):
            _ = capture_output, text, kwargs
            if "-I" in cmd:
                header_path = cmd[cmd.index("-D") + 1]
                with open(header_path, "w", encoding="utf-8") as handle:
                    handle.write("HTTP/1.1 200 OK\nETag: \"etag\"\n")
                return mock.Mock(returncode=0, stderr="")
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=5)

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                with self.assertRaises(RuntimeError) as ctx:
                    run_job(plugin, job, state, downloads)

        self.assertIn("timed out after 5.0 seconds", str(ctx.exception))

    def test_curl_plugin_applies_user_agent_and_curl_args(self):
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
            "user_agent": "agent-test",
            "curl_args": "--retry 2",
        }

        seen = {"head": None, "get": None}

        def _run(cmd, capture_output, text, **kwargs):
            _ = capture_output, text, kwargs
            if "-I" in cmd:
                seen["head"] = list(cmd)
                header_path = cmd[cmd.index("-D") + 1]
                with open(header_path, "w", encoding="utf-8") as handle:
                    handle.write("HTTP/1.1 200 OK\nETag: \"etag\"\n")
                return mock.Mock(returncode=0, stderr="")
            seen["get"] = list(cmd)
            out_path = cmd[cmd.index("-o") + 1]
            with open(out_path, "w", encoding="utf-8") as handle:
                handle.write("payload")
            return mock.Mock(returncode=0, stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)

        self.assertIsNotNone(seen["head"])
        self.assertIsNotNone(seen["get"])
        self.assertIn("-A", seen["head"])
        self.assertIn("agent-test", seen["head"])
        self.assertIn("--retry", seen["head"])
        self.assertIn("2", seen["head"])
        self.assertIn("-A", seen["get"])
        self.assertIn("agent-test", seen["get"])
        self.assertIn("--retry", seen["get"])
        self.assertIn("2", seen["get"])

    def test_list_resources_sets_expected_bytes_from_content_length(self):
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
        }

        def _run(cmd, capture_output, text, **kwargs):
            _ = capture_output, text, kwargs
            header_path = cmd[cmd.index("-D") + 1]
            with open(header_path, "w", encoding="utf-8") as handle:
                handle.write("HTTP/1.1 200 OK\n")
                handle.write("ETag: \"etag\"\n")
                handle.write("Content-Length: 123\n")
            return mock.Mock(returncode=0, stderr="", stdout="")

        with mock.patch("subprocess.run", side_effect=_run):
            listing = plugin.list_resources(job, {"versions": {}})

        self.assertEqual(listing.resources[0].meta["expected_bytes"], 123)

    def test_curl_plugin_log_timing_adds_writeout_for_head_and_get(self):
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
            "log_timing": True,
        }

        seen = {"head": None, "get": None}

        def _run(cmd, capture_output, text, **kwargs):
            _ = capture_output, text, kwargs
            if "-I" in cmd:
                seen["head"] = list(cmd)
                header_path = cmd[cmd.index("-D") + 1]
                with open(header_path, "w", encoding="utf-8") as handle:
                    handle.write("HTTP/1.1 200 OK\nETag: \"etag\"\n")
                return mock.Mock(returncode=0, stderr="", stdout="")
            seen["get"] = list(cmd)
            out_path = cmd[cmd.index("-o") + 1]
            with open(out_path, "w", encoding="utf-8") as handle:
                handle.write("payload")
            return mock.Mock(returncode=0, stderr="", stdout="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)
            self.assertTrue(result.updated)

        self.assertIsNotNone(seen["head"])
        self.assertIsNotNone(seen["get"])
        self.assertIn("-w", seen["head"])
        self.assertIn("-w", seen["get"])
        head_writeout = seen["head"][seen["head"].index("-w") + 1]
        get_writeout = seen["get"][seen["get"].index("-w") + 1]
        self.assertIn("phase=head", head_writeout)
        self.assertIn("phase=get", get_writeout)

    def test_curl_plugin_records_head_and_get_baseline_timings(self):
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
        }

        def _run(cmd, capture_output, text, **kwargs):
            _ = capture_output, text, kwargs
            if "-I" in cmd:
                header_path = cmd[cmd.index("-D") + 1]
                with open(header_path, "w", encoding="utf-8") as handle:
                    handle.write("HTTP/1.1 200 OK\nETag: \"etag\"\n")
                return mock.Mock(returncode=0, stderr="", stdout="")
            out_path = cmd[cmd.index("-o") + 1]
            with open(out_path, "w", encoding="utf-8") as handle:
                handle.write("payload")
            return mock.Mock(returncode=0, stderr="", stdout="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            job["output_dir"] = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                listing = plugin.list_resources(job, state.get_plugin_state("curl"))
                self.assertEqual(len(listing.resources), 1)
                resource = listing.resources[0]
                self.assertIn("head", resource.meta.get("otel_timings", {}))
                self.assertIn("return_code", resource.meta["otel_timings"]["head"])
                plugin.fetch(resource, os.path.join(tmp, "payload.tmp"))
                self.assertIn("get", resource.meta.get("otel_timings", {}))
                self.assertIn("return_code", resource.meta["otel_timings"]["get"])

    def test_curl_plugin_rejects_invalid_log_timing(self):
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
            "log_timing": "yes",
        }
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with self.assertRaises(RuntimeError):
                run_job(plugin, job, state, downloads)

    def test_curl_plugin_downloads_and_tracks_etag(self):
        """Downloads content and stores etag."""
        plugin = CurlPlugin()
        job = {"plugin": "curl", "url": "https://example.com/file", "dest": "file.txt"}

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")

            with mock.patch("subprocess.run", side_effect=_fake_run_status(200, '"etag"')):
                result = run_job(plugin, job, state, downloads)

            dest_path = _find_download(downloads, "file.txt")
            with open(dest_path, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "payload")
            versions = state.get_plugin_state("curl").get("versions", {})
            self.assertEqual(
                versions.get("curl:https://example.com/file:file.txt"),
                '"etag"',
            )
            self.assertTrue(result.updated)

    def test_curl_plugin_not_modified(self):
        """Skips when server reports not modified."""
        plugin = CurlPlugin()
        job = {"plugin": "curl", "url": "https://example.com/file", "dest": "file.txt"}

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.get_plugin_state("curl").setdefault("versions", {})[
                "curl:https://example.com/file:file.txt"
            ] = '"etag"'
            downloads = os.path.join(tmp, "downloads")
            dest_path = os.path.join(downloads, "curl", "1000", "file.txt")
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            with open(dest_path, "w", encoding="utf-8") as handle:
                handle.write("old")

            with mock.patch("subprocess.run", side_effect=_fake_run_status(304)):
                result = run_job(plugin, job, state, downloads)

            with open(dest_path, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "old")
            self.assertFalse(result.updated)

    def test_curl_plugin_uses_if_modified_since_for_last_modified_versions(self):
        plugin = CurlPlugin()
        job = {"plugin": "curl", "url": "https://example.com/file", "dest": "file.txt"}
        seen_head = []

        def _run(cmd, capture_output, text, **kwargs):
            _ = capture_output, text, kwargs
            if "-I" in cmd:
                seen_head.append(list(cmd))
                header_path = cmd[cmd.index("-D") + 1]
                with open(header_path, "w", encoding="utf-8") as handle:
                    handle.write("HTTP/1.1 304 Not Modified\n")
                return mock.Mock(returncode=0, stderr="")
            raise AssertionError("download request should not run when HEAD is 304")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.get_plugin_state("curl").setdefault("versions", {})[
                "curl:https://example.com/file:file.txt"
            ] = "lastmod:Wed, 21 Oct 2015 07:28:00 GMT"
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)

            self.assertFalse(result.updated)
            self.assertEqual(len(seen_head), 1)
            joined = " ".join(seen_head[0])
            self.assertIn("If-Modified-Since: Wed, 21 Oct 2015 07:28:00 GMT", joined)

    def test_curl_plugin_logs_head_command_streams(self):
        plugin = CurlPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            stdout_log = os.path.join(tmp, "stdout.log")
            stderr_log = os.path.join(tmp, "stderr.log")
            job = {
                "plugin": "curl",
                "url": "https://example.com/file",
                "dest": "file.txt",
                "stdout_log_path": stdout_log,
                "stderr_log_path": stderr_log,
                "log_timing": True,
            }

            def _run(cmd, capture_output, text, **kwargs):
                _ = capture_output, text, kwargs
                if "-I" in cmd:
                    header_path = cmd[cmd.index("-D") + 1]
                    with open(header_path, "w", encoding="utf-8") as handle:
                        handle.write("HTTP/1.1 200 OK\nETag: \"etag\"\n")
                    return mock.Mock(
                        returncode=0,
                        stdout="curl timing phase=head total=0.1 http_code=200\n",
                        stderr="head-warn\n",
                    )
                out_path = cmd[cmd.index("-o") + 1]
                with open(out_path, "w", encoding="utf-8") as handle:
                    handle.write("payload")
                return mock.Mock(returncode=0, stdout="", stderr="")

            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                run_job(plugin, job, state, downloads)

            with open(stdout_log, "r", encoding="utf-8") as handle:
                stdout_data = handle.read()
            with open(stderr_log, "r", encoding="utf-8") as handle:
                stderr_data = handle.read()
            self.assertIn("command: curl", stdout_data)
            self.assertIn("phase=head", stdout_data)
            self.assertIn("head-warn", stderr_data)

    def test_curl_plugin_downloads_when_last_modified_changes(self):
        plugin = CurlPlugin()
        job = {"plugin": "curl", "url": "https://example.com/file", "dest": "file.txt"}
        seen_head = []
        download_calls = 0

        def _run(cmd, capture_output, text, **kwargs):
            nonlocal download_calls
            _ = capture_output, text, kwargs
            if "-I" in cmd:
                seen_head.append(list(cmd))
                header_path = cmd[cmd.index("-D") + 1]
                with open(header_path, "w", encoding="utf-8") as handle:
                    handle.write("HTTP/1.1 200 OK\n")
                    handle.write("Last-Modified: Thu, 22 Oct 2015 07:28:00 GMT\n")
                    handle.write("Content-Length: 123\n")
                return mock.Mock(returncode=0, stderr="")
            download_calls += 1
            out_path = cmd[cmd.index("-o") + 1]
            with open(out_path, "w", encoding="utf-8") as handle:
                handle.write("new")
            return mock.Mock(returncode=0, stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.get_plugin_state("curl").setdefault("versions", {})[
                "curl:https://example.com/file:file.txt"
            ] = "lastmod:Wed, 21 Oct 2015 07:28:00 GMT"
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run", side_effect=_run):
                result = run_job(plugin, job, state, downloads)

            versions = state.get_plugin_state("curl").get("versions", {})
            self.assertEqual(
                versions.get("curl:https://example.com/file:file.txt"),
                "lastmodlen:Thu, 22 Oct 2015 07:28:00 GMT|123",
            )
            self.assertTrue(result.updated)
            self.assertEqual(download_calls, 1)
            self.assertEqual(len(seen_head), 1)

    def test_curl_plugin_keep_versions_prunes_old(self):
        """Prunes old versions beyond keep_versions."""
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
            "keep_versions": 2,
        }

        payloads = ["one", "two", "three"]

        def _run(cmd, capture_output, text, **kwargs):
            if "-I" in cmd:
                return _fake_run_status(200)(cmd, capture_output, text)
            return _fake_run_status(200, payload=payloads.pop(0))(cmd, capture_output, text)

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")

            with mock.patch("subprocess.run", side_effect=_run), mock.patch(
                "time.time", side_effect=[1000, 1001, 2000, 2001, 3000, 3001]
            ):
                run_job(plugin, job, state, downloads)
                run_job(plugin, job, state, downloads)
                run_job(plugin, job, state, downloads)

            self.assertFalse(os.path.exists(os.path.join(downloads, "curl", "1000")))
            with open(
                os.path.join(downloads, "curl", "2000", "file.txt"),
                "r",
                encoding="utf-8",
            ) as handle:
                self.assertEqual(handle.read(), "two")
            with open(
                os.path.join(downloads, "curl", "3000", "file.txt"),
                "r",
                encoding="utf-8",
            ) as handle:
                self.assertEqual(handle.read(), "three")

    def test_curl_plugin_keep_versions_skips_same_hash(self):
        """Skips when downloaded content hash matches."""
        plugin = CurlPlugin()
        job = {
            "plugin": "curl",
            "url": "https://example.com/file",
            "dest": "file.txt",
            "keep_versions": 5,
        }

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            state.load()
            downloads = os.path.join(tmp, "downloads")

            with mock.patch("subprocess.run", side_effect=_fake_run_status(200, payload="same")), mock.patch(
                "time.time", side_effect=[1000, 2000]
            ):
                first = run_job(plugin, job, state, downloads)
                second = run_job(plugin, job, state, downloads)

            self.assertTrue(first.updated)
            self.assertFalse(second.updated)
            version_dirs = sorted(
                name for name in os.listdir(os.path.join(downloads, "curl")) if name.isdigit()
            )
            self.assertEqual(version_dirs, ["1000"])


if __name__ == "__main__":
    unittest.main()
