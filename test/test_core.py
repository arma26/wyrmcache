import os
import errno
import stat
import tempfile
import unittest
from contextlib import nullcontext
from unittest import mock

from src.core import (
    PlannedImportResource,
    PluginRegistry,
    StateStore,
    atomic_replace,
    download_to_temp,
    prune_versions,
)
from src.core import (
    iter_manifest_paths,
    resolve_resource_path,
    run_imported_resource,
    run_job,
    validate_manifest_file,
)
from src.core import Plugin, RemoteResource, ResourceListing
from src.core import _log_subprocess_command
from src.plugins import register_plugins
from src.plugins.common import record_timing, run_logged_subprocess
from test.test_base import LoggedTestCase


class TestStateStore(LoggedTestCase):
    def test_plugin_registry_excludes_core_file_actions(self):
        registry = PluginRegistry()
        register_plugins(registry)
        with self.assertRaises(KeyError):
            registry.get("copy")
        with self.assertRaises(KeyError):
            registry.get("move")

    def _build_version_tree(self, parent: str, epochs: list[int]) -> None:
        for epoch in epochs:
            version_dir = os.path.join(parent, str(epoch))
            os.makedirs(version_dir, exist_ok=True)
            file_path = os.path.join(version_dir, "file.txt")
            with open(file_path, "w", encoding="utf-8") as handle:
                handle.write(str(epoch))
            os.utime(file_path, (epoch, epoch))
            os.utime(version_dir, (epoch, epoch))

    def test_state_store_roundtrip(self):
        """Persists and reloads state data."""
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
        """Downloads to temp and replaces destination atomically."""
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "file.txt")
            temp_path = download_to_temp(dest, None, "job")
            with open(temp_path, "w", encoding="utf-8") as handle:
                handle.write("data")

            atomic_replace(temp_path, dest)
            with open(dest, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "data")

    def test_download_to_temp_uses_visible_unique_filenames(self):
        """Temporary files must not acquire hidden flags from dot-prefixed names."""
        # On macOS/ExFAT, a dot-prefixed file can acquire UF_HIDDEN, which
        # atomic_replace's metadata-preserving copy fallback can carry to assets.
        # Guard both default and configured staging roots; a hidden parent is
        # not the source of that flag. This portable test checks the naming
        # contract, not ExFAT's platform-specific flag propagation itself.
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "asset.bin")
            for temp_root in (None, os.path.join(tmp, "staging")):
                with self.subTest(temp_root=temp_root):
                    first = download_to_temp(dest, temp_root, "job")
                    second = download_to_temp(dest, temp_root, "job")
                    self.assertFalse(os.path.basename(first).startswith("."))
                    self.assertFalse(os.path.basename(second).startswith("."))
                    self.assertNotEqual(first, second)
                    self.assertTrue(os.path.isfile(first))
                    self.assertTrue(os.path.isfile(second))

    def test_atomic_replace_falls_back_when_hard_links_are_unsupported(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "file.txt")
            temp_path = download_to_temp(dest, None, "job")
            with open(temp_path, "w", encoding="utf-8") as handle:
                handle.write("data")

            original_link = os.link

            def _link(src, dst):
                if src == temp_path and dst == dest:
                    raise OSError(errno.EOPNOTSUPP, "Operation not supported")
                return original_link(src, dst)

            with mock.patch("os.link", side_effect=_link):
                atomic_replace(temp_path, dest)

            with open(dest, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "data")
            self.assertFalse(os.path.exists(temp_path))

    def test_log_subprocess_command_uses_shell_quoting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "stdout.log")
            _log_subprocess_command(path, ["python", "-c", "print('x y')"], shell=False)
            with open(path, "r", encoding="utf-8") as handle:
                content = handle.read()
            self.assertIn("command: python -c", content)
            self.assertIn("print('\"'\"'x y'\"'\"')", content)

    def test_run_logged_subprocess_logs_and_returns_timing(self):
        with tempfile.TemporaryDirectory() as tmp:
            stdout_log = os.path.join(tmp, "stdout.log")
            stderr_log = os.path.join(tmp, "stderr.log")
            with mock.patch("subprocess.run") as mocked:
                mocked.return_value = mock.Mock(returncode=0, stdout="ok\n", stderr="")
                result, timing = run_logged_subprocess(
                    ["echo", "ok"],
                    stdout_log_path=stdout_log,
                    stderr_log_path=stderr_log,
                    shell=False,
                    text=True,
                    phase="probe",
                )
            self.assertEqual(result.returncode, 0)
            self.assertEqual(timing["return_code"], 0)
            self.assertIn("duration_s", timing)
            with open(stdout_log, "r", encoding="utf-8") as handle:
                self.assertIn("command: echo ok", handle.read())

    def test_run_logged_subprocess_wraps_timeout(self):
        with mock.patch("subprocess.run", side_effect=TimeoutError("x")):
            with self.assertRaises(RuntimeError) as ctx:
                run_logged_subprocess(
                    ["echo", "ok"],
                    shell=False,
                    text=True,
                    timeout=1,
                    timeout_label="probe command",
                )
        self.assertIn("probe command timed out after 1 seconds", str(ctx.exception))

    def test_run_logged_subprocess_merges_env_with_process_env(self):
        captured = {}

        def _run(cmd, shell=False, capture_output=True, text=True, check=False, env=None, **kwargs):
            _ = cmd, shell, capture_output, text, check, kwargs
            captured["env"] = env
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.dict(
            os.environ,
            {"SSH_AUTH_SOCK": "/tmp/agent.sock", "BASE_ONLY": "1"},
            clear=False,
        ):
            with mock.patch("subprocess.run", side_effect=_run):
                run_logged_subprocess(
                    ["echo", "ok"],
                    shell=False,
                    text=True,
                    env={"JOB_ONLY": "2", "BASE_ONLY": "override"},
                )

        self.assertEqual(captured["env"]["SSH_AUTH_SOCK"], "/tmp/agent.sock")
        self.assertEqual(captured["env"]["JOB_ONLY"], "2")
        self.assertEqual(captured["env"]["BASE_ONLY"], "override")

    def test_record_timing_stores_under_otel_timings(self):
        meta = {}
        record_timing(meta, "fetch", {"return_code": 0, "duration_s": 0.1})
        self.assertIn("otel_timings", meta)
        self.assertIn("fetch", meta["otel_timings"])

    def test_resolve_resource_path_uses_output_dir(self):
        """Resolves paths relative to output_dir."""
        with tempfile.TemporaryDirectory() as tmp:
            job_config = {"output_dir": os.path.join(tmp, "out")}
            result = resolve_resource_path(job_config, "nested/file.txt")
            self.assertEqual(result, os.path.join(job_config["output_dir"], "nested/file.txt"))

    def test_run_job_skips_when_versions_match(self):
        """Skips downloading when versions match."""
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

    def test_run_job_creates_download_span_per_resource(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="res-1",
                            relative_path="file-1.txt",
                            remote_version="v1",
                            local_version=None,
                        ),
                        RemoteResource(
                            key="res-2",
                            relative_path="file-2.txt",
                            remote_version="v2",
                            local_version=None,
                        ),
                    ]
                )

            def fetch(self, resource, temp_path):
                with open(temp_path, "w", encoding="utf-8") as handle:
                    handle.write(resource.key)

        plugin = StaticPlugin()
        job = {"plugin": "static"}
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            with mock.patch("src.core.get_tracer", return_value=object()), mock.patch(
                "src.core.start_span", return_value=nullcontext()
            ) as mock_span, mock.patch("time.time", return_value=1234):
                result = run_job(plugin, job, state, os.path.join(tmp, "downloads"))

        self.assertTrue(result.updated)
        download_calls = [
            call
            for call in mock_span.call_args_list
            if len(call.args) >= 2 and call.args[1] == "wyrmcache.download"
        ]
        self.assertEqual(len(download_calls), 2)

    def test_run_job_resolves_epoch_paths(self):
        """Uses epoch subdirectories for versioned downloads."""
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

    def test_run_job_writes_manifest_and_read_only_files(self):
        """Creates a manifest and marks files read-only."""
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
            dest_dir = os.path.join(tmp, "downloads", "static", "1234")
            dest_path = os.path.join(dest_dir, "file.txt")
            manifests = [
                name
                for name in os.listdir(dest_dir)
                if name.startswith("manifest-") and name.endswith(".json")
            ]
            self.assertEqual(len(manifests), 1)
            file_mode = stat.S_IMODE(os.stat(dest_path).st_mode)
            manifest_mode = stat.S_IMODE(os.stat(os.path.join(dest_dir, manifests[0])).st_mode)
            self.assertEqual(file_mode & stat.S_IWUSR, 0)
            self.assertEqual(manifest_mode & stat.S_IWUSR, 0)

    def test_run_job_records_finalize_attributes_on_download_span(self):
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

        class FakeSpan:
            def __init__(self):
                self.attributes = {}

            def set_attribute(self, key, value):  # noqa: ANN001, ANN201
                self.attributes[key] = value

        plugin = StaticPlugin()
        job = {"plugin": "static", "overwrite_destination": True}
        spans = []

        def _fake_start_span(tracer, name, attributes=None):
            _ = tracer, name, attributes
            span = FakeSpan()
            spans.append(span)
            return nullcontext(span)

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            with mock.patch("src.core.get_tracer", return_value=object()), mock.patch(
                "src.core.start_span",
                side_effect=_fake_start_span,
            ), mock.patch("time.time", return_value=1234):
                result = run_job(plugin, job, state, os.path.join(tmp, "downloads"))

        self.assertTrue(result.updated)
        download_span = spans[-1]
        self.assertTrue(download_span.attributes["download.finalize.updated"])
        self.assertTrue(download_span.attributes["download.manifest_written"])
        self.assertFalse(download_span.attributes["download.pruned_versions"])
        self.assertTrue(download_span.attributes["download.overwrite_existing"])

    def test_run_imported_resource_reuses_finalize_and_state_updates(self):
        class StaticPlugin(Plugin):
            name = "static"

        plugin = StaticPlugin()
        job = {"plugin": "static", "name": "seed"}
        with tempfile.TemporaryDirectory() as tmp:
            source_path = os.path.join(tmp, "source.txt")
            with open(source_path, "w", encoding="utf-8") as handle:
                handle.write("seed-data")

            state = StateStore(os.path.join(tmp, "state.json"))
            resource = RemoteResource(
                key="seed-key",
                relative_path="release-assets/file.txt",
                remote_version="import-v1",
            )
            planned = PlannedImportResource(
                job=job,
                job_type="static",
                source_path=source_path,
                resource=resource,
            )

            with mock.patch("time.time", return_value=1234):
                result = run_imported_resource(
                    plugin,
                    planned,
                    state,
                    os.path.join(tmp, "downloads"),
                )

            self.assertTrue(result.updated)
            final_dir = os.path.join(tmp, "downloads", "seed", "release-assets", "1234")
            final_path = os.path.join(final_dir, "file.txt")
            with open(final_path, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "seed-data")
            manifests = [
                name
                for name in os.listdir(final_dir)
                if name.startswith("manifest-") and name.endswith(".json")
            ]
            self.assertEqual(len(manifests), 1)
            self.assertEqual(
                state.get_plugin_state("static").get("versions", {}).get("seed-key"),
                "import-v1",
            )

    def test_run_imported_resource_hashes_source_when_remote_version_missing(self):
        class StaticPlugin(Plugin):
            name = "static"

        plugin = StaticPlugin()
        job = {"plugin": "static", "name": "seed"}
        with tempfile.TemporaryDirectory() as tmp:
            source_path = os.path.join(tmp, "source.txt")
            with open(source_path, "w", encoding="utf-8") as handle:
                handle.write("seed-data")

            state = StateStore(os.path.join(tmp, "state.json"))
            resource = RemoteResource(
                key="seed-key",
                relative_path="release-assets/file.txt",
                remote_version=None,
            )
            planned = PlannedImportResource(
                job=job,
                job_type="static",
                source_path=source_path,
                resource=resource,
            )

            with mock.patch("time.time", return_value=1234):
                result = run_imported_resource(
                    plugin,
                    planned,
                    state,
                    os.path.join(tmp, "downloads"),
                )

            self.assertTrue(result.updated)
            self.assertEqual(
                state.get_plugin_state("static").get("versions", {}).get("seed-key"),
                "62bae91f6de909d810902dabc8175bf6",
            )

    def test_validate_manifest_file_reports_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            target_path = os.path.join(tmp, "file.txt")
            with open(target_path, "w", encoding="utf-8") as handle:
                handle.write("data")
            manifest_path = os.path.join(tmp, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "{\n"
                    f'  "final_path": "{target_path}",\n'
                    '  "content_md5": "8d777f385d3dfec8815d20f7496026dc"\n'
                    "}\n"
                )

            result = validate_manifest_file(manifest_path)

            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["manifest_path"], manifest_path)

    def test_validate_manifest_file_reports_missing_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            target_path = os.path.join(tmp, "file.txt")
            manifest_path = os.path.join(tmp, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "{\n"
                    f'  "final_path": "{target_path}",\n'
                    '  "content_md5": "8d777f385d3dfec8815d20f7496026dc"\n'
                    "}\n"
                )

            result = validate_manifest_file(manifest_path)

            self.assertEqual(result["status"], "missing")

    def test_validate_manifest_file_reports_md5_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            target_path = os.path.join(tmp, "file.txt")
            with open(target_path, "w", encoding="utf-8") as handle:
                handle.write("data")
            manifest_path = os.path.join(tmp, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "{\n"
                    f'  "final_path": "{target_path}",\n'
                    '  "content_md5": "00000000000000000000000000000000"\n'
                    "}\n"
                )

            result = validate_manifest_file(manifest_path)

            self.assertEqual(result["status"], "mismatch")

    def test_validate_manifest_file_reports_malformed_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = os.path.join(tmp, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write("{ not-json }\n")

            result = validate_manifest_file(manifest_path)

            self.assertEqual(result["status"], "malformed")

    def test_validate_manifest_file_prefers_relative_path_under_validation_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            downloads_root = os.path.join(tmp, "downloads")
            os.makedirs(os.path.join(downloads_root, "job"), exist_ok=True)
            target_path = os.path.join(downloads_root, "job", "file.txt")
            with open(target_path, "w", encoding="utf-8") as handle:
                handle.write("data")
            manifest_path = os.path.join(downloads_root, "job", "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "{\n"
                    '  "relative_path": "job/file.txt",\n'
                    '  "final_path": "/stale/tmp/file.txt",\n'
                    '  "content_md5": "8d777f385d3dfec8815d20f7496026dc"\n'
                    "}\n"
                )

            result = validate_manifest_file(manifest_path, downloads_root)

            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["validated_path"], target_path)

    def test_validate_manifest_file_resolves_relative_path_from_manifest_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            downloads_root = os.path.join(tmp, "downloads")
            manifest_dir = os.path.join(downloads_root, "workspace", "1000", "zims")
            os.makedirs(manifest_dir, exist_ok=True)
            target_path = os.path.join(manifest_dir, "site.zim")
            with open(target_path, "w", encoding="utf-8") as handle:
                handle.write("data")
            manifest_path = os.path.join(manifest_dir, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "{\n"
                    '  "relative_path": "zims/site.zim",\n'
                    '  "final_path": "/stale/tmp/site.zim",\n'
                    '  "content_md5": "8d777f385d3dfec8815d20f7496026dc"\n'
                    "}\n"
                )

            result = validate_manifest_file(manifest_path, downloads_root)

            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["validated_path"], target_path)

    def test_validate_manifest_file_prefers_adjacent_asset_before_path_reconstruction(self):
        with tempfile.TemporaryDirectory() as tmp:
            downloads_root = os.path.join(tmp, "downloads")
            manifest_dir = os.path.join(downloads_root, "workspace", "1000", "zims")
            os.makedirs(manifest_dir, exist_ok=True)
            target_path = os.path.join(manifest_dir, "site.zim")
            with open(target_path, "w", encoding="utf-8") as handle:
                handle.write("data")
            manifest_path = os.path.join(manifest_dir, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "{\n"
                    '  "relative_path": "totally/wrong/site.zim",\n'
                    '  "final_path": "/stale/tmp/site.zim",\n'
                    '  "content_md5": "8d777f385d3dfec8815d20f7496026dc"\n'
                    "}\n"
                )

            result = validate_manifest_file(manifest_path, downloads_root)

            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["validated_path"], target_path)

    def test_run_job_cleans_temp_root_on_success(self):
        """Removes the job temp dir after a successful run."""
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
        job = {"plugin": "static", "temp_root": None}
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = os.path.join(tmp, "tmp")
            job["temp_root"] = temp_root
            state = StateStore(os.path.join(tmp, "state.json"))
            with mock.patch("time.time", return_value=1234):
                run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            job_temp_root = os.path.join(temp_root, "static")
            self.assertFalse(os.path.exists(job_temp_root))

    def test_run_job_cleans_non_empty_temp_root(self):
        """Removes non-empty temp dirs after a successful run."""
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
        job = {"plugin": "static", "temp_root": None}
        with tempfile.TemporaryDirectory() as tmp:
            temp_root = os.path.join(tmp, "tmp")
            job["temp_root"] = temp_root
            state = StateStore(os.path.join(tmp, "state.json"))
            job_temp_root = os.path.join(temp_root, "static")
            os.makedirs(job_temp_root, exist_ok=True)
            with open(os.path.join(job_temp_root, "leftover.txt"), "w", encoding="utf-8") as handle:
                handle.write("leftover")
            with mock.patch("time.time", return_value=1234):
                run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            self.assertFalse(os.path.exists(job_temp_root))

    def test_run_job_writes_stdout_stderr_logs(self):
        """Writes stdout and stderr logs for job commands."""
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        plugin = StaticPlugin()
        job = {
            "plugin": "static",
            "pre_command": "sh -c 'echo out; echo err 1>&2'",
        }
        with tempfile.TemporaryDirectory() as tmp:
            stdout_log = os.path.join(tmp, "stdout.log")
            stderr_log = os.path.join(tmp, "stderr.log")
            job["stdout_log_path"] = stdout_log
            job["stderr_log_path"] = stderr_log
            state = StateStore(os.path.join(tmp, "state.json"))
            run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            with open(stdout_log, "r", encoding="utf-8") as handle:
                content = handle.read()
                self.assertIn("command: sh -c 'echo out; echo err 1>&2'", content)
                self.assertIn("out", content)
            with open(stderr_log, "r", encoding="utf-8") as handle:
                self.assertIn("err", handle.read())

    def test_run_job_runs_pre_post_commands(self):
        """Runs pre and post commands for a job."""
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

    def test_run_job_pre_post_commands_use_cwd(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        plugin = StaticPlugin()
        job = {
            "plugin": "static",
            "pre_command": "echo pre",
            "post_command": "echo post",
            "cwd": "work",
        }
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            output_dir = os.path.join(tmp, "downloads", "static")
            job["output_dir"] = output_dir
            with mock.patch("subprocess.run") as mocked:
                mocked.return_value = mock.Mock(returncode=0, stdout="ok", stderr="")
                run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            cwd_values = [call.kwargs.get("cwd") for call in mocked.call_args_list]
            expected = os.path.abspath(os.path.join(output_dir, "work"))
            self.assertIn(expected, cwd_values)

    def test_run_job_output_false_executes_command_without_assets(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                raise AssertionError("list_resources should not run when output=false")

            def fetch(self, resource, temp_path):
                raise AssertionError("fetch should not run when output=false")

        plugin = StaticPlugin()
        job = {
            "plugin": "static",
            "name": "cron-like",
            "output": False,
            "command": "echo tick",
            "stdout_log_path": None,
            "stderr_log_path": None,
        }

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            with mock.patch("subprocess.run") as mocked:
                mocked.return_value = mock.Mock(returncode=0, stdout="tick\n", stderr="")
                result = run_job(plugin, job, state, os.path.join(tmp, "downloads"))

        self.assertFalse(result.updated)
        self.assertEqual(result.message, "executed without output")
        self.assertEqual(mocked.call_count, 1)

    def test_run_job_output_false_requires_command(self):
        class StaticPlugin(Plugin):
            name = "static"

            def list_resources(self, job, local_state):
                raise AssertionError("list_resources should not run when output=false")

            def fetch(self, resource, temp_path):
                raise AssertionError("fetch should not run when output=false")

        plugin = StaticPlugin()
        job = {"plugin": "static", "output": False}

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            with self.assertRaises(ValueError):
                run_job(plugin, job, state, os.path.join(tmp, "downloads"))

    def test_run_job_version_compare_command_skips(self):
        """Skips when version compare command reports no change."""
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
        """Skips when destination file already exists."""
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
        """Raises when version compare command fails."""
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
        """Skips jobs when frequency window has not elapsed."""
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

    def test_run_job_frequency_does_not_override_after_failure(self):
        """Keeps normal frequency behavior even when last status was error."""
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
        job = {"plugin": "static", "frequency": "hour"}
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            plugin_state = state.get_plugin_state("static")
            plugin_state.setdefault("last_run", {})["static:static"] = 1000
            plugin_state.setdefault("last_status", {})["static:static"] = "error"
            with mock.patch("time.time", return_value=1061):
                result = run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            self.assertFalse(result.updated)
            self.assertEqual(result.skipped, 1)
            self.assertEqual(
                plugin_state.get("last_status", {}).get("static:static"),
                "error",
            )

    def test_run_job_frequency_accepts_numeric_days(self):
        """Supports numeric frequency strings like '2 days'."""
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
        job = {"plugin": "static", "frequency": "2 days"}
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            plugin_state = state.get_plugin_state("static")
            plugin_state.setdefault("last_run", {})["static:static"] = 1000
            with mock.patch("time.time", return_value=1000 + (60 * 60 * 24)):
                skipped = run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            with mock.patch("time.time", return_value=1000 + (60 * 60 * 24 * 2) + 1):
                ran = run_job(plugin, job, state, os.path.join(tmp, "downloads"))

        self.assertFalse(skipped.updated)
        self.assertEqual(skipped.skipped, 1)
        self.assertTrue(ran.updated)

    def test_run_job_frequency_accepts_decimal_days(self):
        """Supports decimal frequency strings like '2.5 days'."""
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
        job = {"plugin": "static", "frequency": "2.5 days"}
        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            plugin_state = state.get_plugin_state("static")
            plugin_state.setdefault("last_run", {})["static:static"] = 1000
            with mock.patch("time.time", return_value=1000 + int(2.4 * 60 * 60 * 24)):
                skipped = run_job(plugin, job, state, os.path.join(tmp, "downloads"))
            with mock.patch("time.time", return_value=1000 + int(2.5 * 60 * 60 * 24) + 1):
                ran = run_job(plugin, job, state, os.path.join(tmp, "downloads"))

        self.assertFalse(skipped.updated)
        self.assertEqual(skipped.skipped, 1)
        self.assertTrue(ran.updated)

    def test_prune_versions_moves_to_graveyard(self):
        """Moves a single pruned version into the trash directory."""
        with tempfile.TemporaryDirectory() as tmp:
            parent = os.path.join(tmp, "job")
            self._build_version_tree(parent, [1000, 2000, 3000])
            prune_versions(parent, "file.txt", keep_versions=2)
            self.assertFalse(os.path.isdir(os.path.join(parent, "1000")))
            trash_dir = os.path.join(parent, ".to-be-deleted", "1000")
            self.assertTrue(os.path.isdir(trash_dir))
            self.assertTrue(os.path.exists(os.path.join(trash_dir, "file.txt")))

    def test_prune_versions_refuses_multiple_prunes(self):
        """Errors when a prune would remove multiple versions."""
        with tempfile.TemporaryDirectory() as tmp:
            pass_parent = os.path.join(tmp, "pass")
            self._build_version_tree(pass_parent, [1000, 2000, 3000])
            prune_versions(pass_parent, "file.txt", keep_versions=2)

            parent = os.path.join(tmp, "job")
            self._build_version_tree(parent, [1000, 2000, 3000, 4000])
            with self.assertRaises(RuntimeError):
                prune_versions(parent, "file.txt", keep_versions=2)

    def test_prune_versions_preserves_keep_versions(self):
        """Leaves keep_versions entries after pruning."""
        with tempfile.TemporaryDirectory() as tmp:
            parent = os.path.join(tmp, "job")
            self._build_version_tree(parent, [1000, 2000, 3000])
            prune_versions(parent, "file.txt", keep_versions=2)
            remaining = [name for name in os.listdir(parent) if name.isdigit()]
            self.assertEqual(sorted(remaining), ["2000", "3000"])

    def test_prune_versions_no_prune_when_within_limit(self):
        """Does not prune when versions are within keep_versions."""
        with tempfile.TemporaryDirectory() as tmp:
            parent = os.path.join(tmp, "job")
            self._build_version_tree(parent, [1000, 2000])
            prune_versions(parent, "file.txt", keep_versions=2)
            remaining = sorted(name for name in os.listdir(parent) if name.isdigit())
            self.assertEqual(remaining, ["1000", "2000"])
            self.assertFalse(os.path.exists(os.path.join(parent, ".to-be-deleted")))

    def test_prune_versions_refuses_three_prunes(self):
        """Halts when three versions would be pruned."""
        with tempfile.TemporaryDirectory() as tmp:
            pass_parent = os.path.join(tmp, "pass")
            self._build_version_tree(pass_parent, [1000, 2000, 3000])
            prune_versions(pass_parent, "file.txt", keep_versions=2)

            parent = os.path.join(tmp, "job")
            self._build_version_tree(parent, [1000, 2000, 3000, 4000, 5000])
            with self.assertRaises(RuntimeError):
                prune_versions(parent, "file.txt", keep_versions=2)
            remaining = sorted(name for name in os.listdir(parent) if name.isdigit())
            self.assertEqual(remaining, ["1000", "2000", "3000", "4000", "5000"])

    def test_prune_versions_protects_epochs(self):
        """Keeps protected epochs even when they are the oldest."""
        with tempfile.TemporaryDirectory() as tmp:
            parent = os.path.join(tmp, "job")
            self._build_version_tree(parent, [1000, 2000, 3000, 4000])
            prune_versions(parent, "file.txt", keep_versions=2, protected_versions=[1000])
            remaining = sorted(name for name in os.listdir(parent) if name.isdigit())
            self.assertEqual(remaining, ["1000", "3000", "4000"])
            trash_dir = os.path.join(parent, ".to-be-deleted", "2000")
            self.assertTrue(os.path.isdir(trash_dir))


if __name__ == "__main__":
    unittest.main()
