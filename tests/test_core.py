import os
import tempfile
import unittest
from unittest import mock

from src.core import StateStore, atomic_replace, download_to_temp, resolve_resource_path, run_job
from src.core import Plugin, RemoteResource, ResourceListing
from tests.test_base import LoggedTestCase


class TestStateStore(LoggedTestCase):
    def test_state_store_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            state = StateStore(path)
            state.set_etag("key", "value")
            state.get_plugin_state("plugin")["count"] = 1
            state.save()

            loaded = StateStore(path)
            loaded.load()

            self.assertEqual(loaded.get_etag("key"), "value")
            self.assertEqual(loaded.get_plugin_state("plugin")["count"], 1)

    def test_download_to_temp_and_atomic_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "file.txt")
            temp_path = download_to_temp(dest)
            with open(temp_path, "w", encoding="utf-8") as handle:
                handle.write("data")

            atomic_replace(temp_path, dest)
            with open(dest, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "data")

    def test_resolve_resource_path_uses_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            job_config = {"output_dir": os.path.join(tmp, "out")}
            result = resolve_resource_path(job_config, "nested/file.txt")
            self.assertEqual(result, os.path.join(job_config["output_dir"], "nested/file.txt"))

    def test_run_job_skips_when_versions_match(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="res",
                            relative_path="file.txt",
                            remote_version="v1",
                            local_version="v1",
                        )
                    ]
                )

            def fetch(self, resource, temp_path):
                raise AssertionError("fetch should not be called when versions match")

        plugin = StaticPlugin()
        job = {"plugin": "static"}
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            result = run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            self.assertFalse(result.updated)

    def test_run_job_resolves_epoch_paths(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="res",
                            relative_path="file.txt",
                            remote_version="v2",
                            local_version=None,
                        )
                    ]
                )

            def fetch(self, resource, temp_path):
                with open(temp_path, "w", encoding="utf-8") as handle:
                    handle.write("data")

        plugin = StaticPlugin()
        job = {"plugin": "static"}
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            with mock.patch("time.time", return_value=1234):
                result = run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            self.assertTrue(result.updated)
            dest = os.path.join(tmp, "downloads", "static", "1234", "file.txt")
            with open(dest, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "data")

    def test_run_job_runs_pre_post_commands(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="res",
                            relative_path="file.txt",
                            remote_version="v2",
                            local_version=None,
                        )
                    ]
                )

            def fetch(self, resource, temp_path):
                with open(temp_path, "w", encoding="utf-8") as handle:
                    handle.write("data")

        plugin = StaticPlugin()
        job = {
            "plugin": "static",
            "pre_command": "echo pre",
            "post_command": "echo post",
        }
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            with mock.patch("subprocess.run") as mocked:
                mocked.return_value = mock.Mock(returncode=0, stdout="ok", stderr="")
                run_job(plugin, job, state, downloads)
            calls = [call_args.args[0] for call_args in mocked.call_args_list]
            self.assertIn("echo pre", calls)
            self.assertIn("echo post", calls)

    def test_run_job_version_compare_command_skips(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="res",
                            relative_path="file.txt",
                            remote_version="v2",
                            local_version="v1",
                        )
                    ]
                )

            def fetch(self, resource, temp_path):
                with open(temp_path, "w", encoding="utf-8") as handle:
                    handle.write("data")

        plugin = StaticPlugin()
        job = {
            "plugin": "static",
            "version_compare_command": "cmp $LOCAL_PATH $REMOTE_PATH",
        }
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads = os.path.join(tmp, "downloads")
            local_path = os.path.join(downloads, "static", "1000", "file.txt")
            os.makedirs(os.path.dirname(local_path), exist_ok=True)
            with open(local_path, "w", encoding="utf-8") as handle:
                handle.write("data")
            state.get_plugin_state("static").setdefault("versions", {})["res"] = "v1"
            with mock.patch("subprocess.run") as mocked, mock.patch(
                "time.time", return_value=2000
            ):
                mocked.side_effect = [
                    mock.Mock(returncode=0, stdout="ok", stderr=""),
                    mock.Mock(returncode=0),
                ]
                result = run_job(plugin, job, state, downloads)
            self.assertFalse(result.updated)

    def test_run_job_skips_duplicate_destination(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="res",
                            relative_path="file.txt",
                            remote_version="v2",
                            local_version="v1",
                        )
                    ]
                )

            def fetch(self, resource, temp_path):
                with open(temp_path, "w", encoding="utf-8") as handle:
                    handle.write("data")

        plugin = StaticPlugin()
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = os.path.join(tmp, "out")
            os.makedirs(output_dir, exist_ok=True)
            with open(os.path.join(output_dir, "file.txt"), "w", encoding="utf-8") as handle:
                handle.write("existing")
            job = {"plugin": "static", "output_dir": output_dir, "keep_versions": 0}
            state = StateStore(os.path.join(tmp, "state.json"))
            result = run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            self.assertFalse(result.updated)
            self.assertEqual(result.skipped, 1)

    def test_run_job_version_compare_command_error(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="res",
                            relative_path="file.txt",
                            remote_version="v2",
                            local_version="v1",
                        )
                    ]
                )

            def fetch(self, resource, temp_path):
                with open(temp_path, "w", encoding="utf-8") as handle:
                    handle.write("data")

        plugin = StaticPlugin()
        job = {
            "plugin": "static",
            "version_compare_command": "exit 2",
            "keep_versions": 0,
        }
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            local_path = os.path.join(tmp, "downloads", "static", "1000", "file.txt")
            os.makedirs(os.path.dirname(local_path), exist_ok=True)
            with open(local_path, "w", encoding="utf-8") as handle:
                handle.write("data")
            with self.assertRaises(RuntimeError):
                run_job(plugin, job, state, os.path.join(tmp, "downloads"))

    def test_run_job_frequency_skips(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="res",
                            relative_path="file.txt",
                            remote_version="v2",
                            local_version="v1",
                        )
                    ]
                )

            def fetch(self, resource, temp_path):
                raise AssertionError("fetch should not be called when frequency skips")

        plugin = StaticPlugin()
        job = {"plugin": "static", "frequency": "hour"}
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            plugin_state = state.get_plugin_state("static")
            plugin_state.setdefault("last_run", {})["static:static"] = 1000
            with mock.patch("time.time", return_value=1000 + 60):
                result = run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            self.assertFalse(result.updated)
            self.assertEqual(result.skipped, 1)

    def test_run_job_frequency_override_on_failure(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="res",
                            relative_path="file.txt",
                            remote_version="v2",
                            local_version="v1",
                        )
                    ]
                )

            def fetch(self, resource, temp_path):
                with open(temp_path, "w", encoding="utf-8") as handle:
                    handle.write("data")

        plugin = StaticPlugin()
        job = {
            "plugin": "static",
            "frequency": "hour",
            "frequency_on_failure": "minute",
        }
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            plugin_state = state.get_plugin_state("static")
            plugin_state.setdefault("last_run", {})["static:static"] = 1000
            plugin_state.setdefault("last_status", {})["static:static"] = "error"
            with mock.patch("time.time", return_value=1061):
                result = run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            self.assertTrue(result.updated)
            self.assertEqual(
                plugin_state.get("last_status", {}).get("static:static"),
                "ok",
            )


if __name__ == "__main__":
    unittest.main()
