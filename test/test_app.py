import io
import json
import os
import tempfile
import unittest
from contextlib import nullcontext
from unittest import mock

import src.app as app_module
import src.workspace_runtime as workspace_runtime
from src.app import _print_job_logs, load_config_file, normalize_config
from src.app import main as app_main
from src.core import Plugin, PluginResult, RemoteResource, ResourceListing
from test.test_base import LoggedTestCase


WORKSPACE_NAME = "ember-lark"


def _write_config_file(
    root: str,
    name: str = WORKSPACE_NAME,
    jobs_yaml: str = "    jobs: []\n",
    state_dir: str | None = None,
    global_extra_yaml: str | None = None,
    global_env_yaml: str | None = None,
    workspace_env_yaml: str | None = None,
    notifications_yaml: str | None = None,
    plugin_config_yaml: str | None = None,
    otel_yaml: str | None = None,
    workspace_extra_yaml: str | None = None,
) -> str:
    path = os.path.join(root, "config.yaml")
    workspace_root = os.path.join(root, "downloads")
    temp_dir = os.path.join(root, "tmp")
    if state_dir is None:
        state_dir = os.path.join(root, "state")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(f"workspace_root: {workspace_root}\n")
        handle.write(f"state_dir: {state_dir}\n")
        handle.write(f"temp_dir: {temp_dir}\n")
        if global_extra_yaml:
            handle.write(global_extra_yaml)
        if global_env_yaml:
            handle.write(global_env_yaml)
        if notifications_yaml:
            handle.write(notifications_yaml)
        if plugin_config_yaml:
            handle.write(plugin_config_yaml)
        if otel_yaml:
            handle.write(otel_yaml)
        handle.write("workspaces:\n")
        handle.write(f"  - name: {name}\n")
        if workspace_env_yaml:
            handle.write(workspace_env_yaml)
        if workspace_extra_yaml:
            handle.write(workspace_extra_yaml)
        handle.write(jobs_yaml)
    return path


class TestLoadConfigFile(LoggedTestCase):
    def test_load_config_valid(self):
        """Loads a minimal valid config file."""
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(tmp)
            data = load_config_file(config_path)

        self.assertEqual(data["workspace_root"], os.path.join(tmp, "downloads"))
        self.assertEqual(data["workspaces"][0]["name"], WORKSPACE_NAME)
        self.assertFalse(data["otel"]["enabled"])
        self.assertTrue(data["otel"]["instrument_logging"])
        self.assertIsNone(data["otel"]["service_name"])

    def test_load_config_otel_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                otel_yaml=(
                    "otel:\n"
                    "  enabled: true\n"
                    "  service_name: wyrmcache-dev\n"
                    "  instrument_logging: false\n"
                ),
            )
            data = load_config_file(config_path)

        self.assertTrue(data["otel"]["enabled"])
        self.assertEqual(data["otel"]["service_name"], "wyrmcache-dev")
        self.assertFalse(data["otel"]["instrument_logging"])

    def test_load_config_interpolates_env_vars(self):
        """Interpolates environment variables in config values."""
        with tempfile.TemporaryDirectory() as tmp:
            global_env_yaml = "env:\n  ROOT: ${TEST_ROOT}\n"
            workspace_yaml = "    jobs: []\n"
            config_path = _write_config_file(
                tmp, global_env_yaml=global_env_yaml, jobs_yaml=workspace_yaml
            )

            with mock.patch.dict(os.environ, {"TEST_ROOT": "download-root"}):
                data = load_config_file(config_path)

        self.assertEqual(data["env"]["ROOT"], "download-root")

    def test_load_config_interpolates_defaults(self):
        """Interpolates defaults when env vars are missing."""
        with tempfile.TemporaryDirectory() as tmp:
            global_env_yaml = "env:\n  ROOT: ${MISSING_VAR:-default-root}\n"
            config_path = _write_config_file(tmp, global_env_yaml=global_env_yaml)
            data = load_config_file(config_path)

        self.assertEqual(data["env"]["ROOT"], "default-root")

    def test_workspace_min_free_space_accepts_integer_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                global_extra_yaml="workspace_min_free_space: 1024\n",
            )
            data = load_config_file(config_path)

        self.assertEqual(data["workspace_min_free_space"], 1024)

    def test_workspace_min_free_space_accepts_human_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                global_extra_yaml="workspace_min_free_space: 10GiB\n",
            )
            data = load_config_file(config_path)

        self.assertEqual(data["workspace_min_free_space"], 10 * 1024 * 1024 * 1024)

    def test_workspace_min_free_space_rejects_invalid_values(self):
        invalid_values = ("0", "-1", "12MB", "bogus")

        for value in invalid_values:
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                config_path = _write_config_file(
                    tmp,
                    global_extra_yaml=f"workspace_min_free_space: {value}\n",
                )

                with self.assertRaises(ValueError):
                    load_config_file(config_path)

    def test_load_config_invalid_top_level(self):
        """Rejects invalid top-level config types."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write("- item\n")
            path = handle.name

        with self.assertRaises(ValueError):
            load_config_file(path)

    def test_load_config_requires_global_keys(self):
        """Errors when required global keys are missing."""
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as handle:
            handle.write("workspaces: []\n")
            path = handle.name

        with self.assertRaises(ValueError):
            load_config_file(path)

    def test_env_inheritance_priority(self):
        """Job env overrides workspace env and workspace overrides global env."""
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                global_env_yaml="env:\n  SITE: global\n",
                workspace_env_yaml="    env:\n      SITE: workspace\n",
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: spider\n"
                    "        plugin: shell\n"
                    "        env:\n"
                    "          SITE: job\n"
                    "        dest: ${SITE}\n"
                ),
            )

            data = load_config_file(config_path)

        job = data["workspaces"][0]["jobs"][0]
        self.assertEqual(job["env"]["SITE"], "job")
        self.assertEqual(job["dest"], "job")

    def test_workspace_env_file_overrides_global_and_inherits_other_vars(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file_path = os.path.join(tmp, "workspace.env")
            with open(env_file_path, "w", encoding="utf-8") as handle:
                handle.write("SITE=workspace-file\n")
                handle.write("ONLY_FILE=${ROOT}/file\n")
            config_path = _write_config_file(
                tmp,
                global_env_yaml="env:\n  SITE: global\n  ROOT: root-value\n",
                workspace_extra_yaml=f"    env_file: {env_file_path}\n",
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: spider\n"
                    "        plugin: shell\n"
                    "        dest: ${SITE}/${ROOT}/${ONLY_FILE}\n"
                ),
            )
            data = load_config_file(config_path)

        job = data["workspaces"][0]["jobs"][0]
        self.assertEqual(job["env"]["SITE"], "workspace-file")
        self.assertEqual(job["env"]["ROOT"], "root-value")
        self.assertEqual(job["env"]["ONLY_FILE"], "root-value/file")
        self.assertEqual(job["dest"], "workspace-file/root-value/root-value/file")

    def test_workspace_env_file_path_resolves_relative_to_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file_path = os.path.join(tmp, "workspace.env")
            with open(env_file_path, "w", encoding="utf-8") as handle:
                handle.write("SITE=workspace-file\n")
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml="    env_file: workspace.env\n",
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: spider\n"
                    "        plugin: shell\n"
                    "        dest: ${SITE}\n"
                ),
            )
            data = load_config_file(config_path)

        job = data["workspaces"][0]["jobs"][0]
        self.assertEqual(job["dest"], "workspace-file")

    def test_workspace_env_file_missing_raises_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml="    env_file: missing.env\n",
                jobs_yaml="    jobs: []\n",
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_normalize_config_does_not_mutate_jobs(self):
        """Keeps the original job mappings unchanged."""
        config = {
            "name": "ember-lark",
            "allow_multiple_prunes": True,
            "job_defaults": {"plugin": "curl"},
            "jobs": [
                {"name": "job-a"},
                {"name": "job-b", "allow_multiple_prunes": False},
            ],
        }

        original_jobs = [dict(item) for item in config["jobs"]]
        load_config_data = config.copy()
        load_config_data["jobs"] = [dict(item) for item in config["jobs"]]
        normalize_config(load_config_data)
        self.assertEqual(load_config_data["jobs"], original_jobs)

    def test_load_config_applies_global_plugin_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                plugin_config_yaml=(
                    "plugin_config:\n"
                    "  \"*\":\n"
                    "    debug: true\n"
                    "  curl:\n"
                    "    user_agent: test-agent\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: c\n"
                    "        plugin: curl\n"
                    "        url: https://example.com/file.txt\n"
                    "      - name: s\n"
                    "        plugin: shell\n"
                    "        command: \"printf hi\"\n"
                    "        dest: shell/out.txt\n"
                ),
            )

            data = load_config_file(config_path)

        jobs = data["workspaces"][0]["jobs"]
        curl_job = next(item for item in jobs if item.get("plugin") == "curl")
        shell_job = next(item for item in jobs if item.get("plugin") == "shell")
        self.assertTrue(curl_job["debug"])
        self.assertEqual(curl_job["user_agent"], "test-agent")
        self.assertTrue(shell_job["debug"])
        self.assertNotIn("user_agent", shell_job)

    def test_load_config_rejects_invalid_plugin_config_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                plugin_config_yaml=(
                    "plugin_config:\n"
                    "  curl: invalid\n"
                ),
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_rejects_invalid_otel(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                otel_yaml="otel: invalid\n",
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_applies_global_frequency_to_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                global_extra_yaml="frequency: 2 days\n",
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: task\n"
                    "        plugin: shell\n"
                    "        command: \"date -u +%s\"\n"
                    "        dest: shell/out.txt\n"
                ),
            )
            data = load_config_file(config_path)
        job = data["workspaces"][0]["jobs"][0]
        self.assertEqual(job["frequency"], "2 days")

    def test_load_config_workspace_frequency_overrides_global(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                global_extra_yaml="frequency: day\n",
                workspace_extra_yaml="    frequency: hour\n",
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: task\n"
                    "        plugin: shell\n"
                    "        command: \"date -u +%s\"\n"
                    "        dest: shell/out.txt\n"
                ),
            )
            data = load_config_file(config_path)
        job = data["workspaces"][0]["jobs"][0]
        self.assertEqual(job["frequency"], "hour")

    def test_load_config_job_frequency_overrides_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml="    frequency: hour\n",
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: task\n"
                    "        plugin: shell\n"
                    "        frequency: week\n"
                    "        command: \"date -u +%s\"\n"
                    "        dest: shell/out.txt\n"
                ),
            )
            data = load_config_file(config_path)
        job = data["workspaces"][0]["jobs"][0]
        self.assertEqual(job["frequency"], "week")

    def test_load_config_applies_workspace_timeout_to_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml="    timeout: minute\n",
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: task\n"
                    "        plugin: curl\n"
                    "        url: https://example.com/file\n"
                    "        dest: file.txt\n"
                ),
            )
            data = load_config_file(config_path)
        job = data["workspaces"][0]["jobs"][0]
        self.assertEqual(job["timeout"], "minute")

    def test_load_config_rejects_invalid_global_keep_failed_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                global_extra_yaml="keep_failed_builds: maybe\n",
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_rejects_invalid_job_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: disabled\n"
                    "        enabled: maybe\n"
                    "        plugin: shell\n"
                    "        command: \"date -u +%s\"\n"
                    "        version_command: \"date -u +%s\"\n"
                    "        dest: shell/out.txt\n"
                ),
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_rejects_invalid_job_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: command-only\n"
                    "        output: maybe\n"
                    "        plugin: shell\n"
                    "        command: \"date -u +%s\"\n"
                    "        dest: shell/out.txt\n"
                ),
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_rejects_invalid_job_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: file-copy\n"
                    "        type: copy\n"
                    "        source_dir: ./source\n"
                    "        dry_run: maybe\n"
                ),
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_accepts_type_based_external_and_core_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: repo-worktree\n"
                    "        type: git_shallow_clone\n"
                    "        url: https://example.com/repo.git\n"
                    "        ref: main\n"
                    "        dest: repo-worktree\n"
                    "      - name: copy-docs\n"
                    "        type: copy\n"
                    "        source_dir: repo-worktree\n"
                    "        dest_dir: ./dropbox\n"
                ),
            )
            data = load_config_file(config_path)

        jobs = data["workspaces"][0]["jobs"]
        self.assertEqual(jobs[0]["type"], "git_shallow_clone")
        self.assertEqual(jobs[1]["type"], "copy")

    def test_load_config_accepts_keyed_job_syntax(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    trigger:\n"
                    "      - git_shallow_clone:\n"
                    "          name: repo-worktree\n"
                    "          url: https://example.com/repo.git\n"
                    "          ref: main\n"
                    "          dest: repo-worktree\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - copy:\n"
                    "          name: copy-docs\n"
                    "          source_dir: repo-worktree\n"
                    "          dest_dir: ./dropbox\n"
                ),
            )
            data = load_config_file(config_path)

        trigger = data["workspaces"][0]["trigger"][0]
        job = data["workspaces"][0]["jobs"][0]
        self.assertEqual(trigger["type"], "git_shallow_clone")
        self.assertEqual(trigger["name"], "repo-worktree")
        self.assertEqual(job["type"], "copy")
        self.assertEqual(job["name"], "copy-docs")

    def test_load_config_rejects_file_copy_plugin_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: file-copy\n"
                    "        plugin: file_copy\n"
                    "        source_dir: ./source\n"
                ),
            )
            with self.assertRaises(ValueError) as ctx:
                load_config_file(config_path)

        self.assertIn("file_copy", str(ctx.exception))

    def test_load_config_rejects_versioning_fields_on_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: copy-docs\n"
                    "        type: copy\n"
                    "        source_dir: ./source\n"
                    "        keep_versions: 2\n"
                ),
            )
            with self.assertRaises(ValueError) as ctx:
                load_config_file(config_path)

        self.assertIn("keep_versions", str(ctx.exception))

    def test_load_config_rejects_invalid_job_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: shell-job\n"
                    "        plugin: shell\n"
                    "        command: \"date -u\"\n"
                    "        dest: shell/out.txt\n"
                    "        cwd: 123\n"
                ),
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_rejects_invalid_job_max_deletes(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: file-copy\n"
                    "        plugin: file_copy\n"
                    "        source_dir: ./source\n"
                    "        max_deletes: true\n"
                ),
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_rejects_invalid_job_shallow(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: git-job\n"
                    "        plugin: git\n"
                    "        url: https://example.com/repo.git\n"
                    "        dest: repos/example.git\n"
                    "        shallow: maybe\n"
                ),
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_rejects_invalid_job_depth(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: git-job\n"
                    "        plugin: git\n"
                    "        url: https://example.com/repo.git\n"
                    "        dest: repos/example.git\n"
                    "        depth: 0\n"
                ),
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_rejects_invalid_workspace_trigger(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml="    trigger: maybe\n",
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_rejects_core_action_trigger(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    trigger:\n"
                    "      - name: local-copy\n"
                    "        type: copy\n"
                    "        source_dir: ./source\n"
                ),
            )
            with self.assertRaises(ValueError) as ctx:
                load_config_file(config_path)

        self.assertIn("trigger", str(ctx.exception))

    def test_load_config_rejects_frequency_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: retry\n"
                    "        plugin: shell\n"
                    "        frequency_on_failure: minute\n"
                    "        command: \"date -u +%s\"\n"
                    "        dest: shell/out.txt\n"
                ),
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_load_config_rejects_invalid_failed_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: retry\n"
                    "        plugin: shell\n"
                    "        failed_retry: nope\n"
                    "        command: \"date -u +%s\"\n"
                    "        dest: shell/out.txt\n"
                ),
            )
            with self.assertRaises(ValueError):
                load_config_file(config_path)


class TestConfigFile(LoggedTestCase):
    def _workspace_epochs(self, root: str) -> list[str]:
        workspace_root = os.path.join(root, "downloads", WORKSPACE_NAME)
        if not os.path.isdir(workspace_root):
            return []
        return sorted(
            [
                name
                for name in os.listdir(workspace_root)
                if name.isdigit() and os.path.isdir(os.path.join(workspace_root, name))
            ]
        )

    def test_main_man_flag_prints_cli_manpage_info(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
            exit_code = app_main(["--man"])
        self.assertEqual(exit_code, 0)
        output = stdout.getvalue()
        self.assertIn("CLI manpage:", output)
        self.assertIn("man wyrmcache", output)
        self.assertIn("share/man/man1/wyrmcache.1", output)
        self.assertEqual(stderr.getvalue(), "")

    def test_main_man_config_flag_prints_config_manpage_info(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
            exit_code = app_main(["--man-config"])
        self.assertEqual(exit_code, 0)
        output = stdout.getvalue()
        self.assertIn("Config manpage:", output)
        self.assertIn("man 5 wyrmcache-config", output)
        self.assertIn("share/man/man5/wyrmcache-config.5", output)
        self.assertEqual(stderr.getvalue(), "")

    def test_config_requires_file(self):
        """Errors when --config points at a directory."""
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", tmp])
            self.assertEqual(exit_code, 2)

    def test_workspace_missing_required_keys(self):
        """Errors when required workspace keys are missing."""
        with tempfile.TemporaryDirectory() as tmp:
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "workspace_root: downloads\n"
                    "state_dir: state\n"
                    "temp_dir: tmp\n"
                    "workspaces:\n"
                    "  - jobs: []\n"
                )

            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_workspace_rejects_invalid_keep_failed_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "workspace_root: downloads\n"
                    "state_dir: state\n"
                    "temp_dir: tmp\n"
                    "workspaces:\n"
                    "  - name: bad\n"
                    "    keep_failed_builds: maybe\n"
                    "    jobs: []\n"
                )

            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_workspace_rejects_invalid_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "workspace_root: downloads\n"
                    "state_dir: state\n"
                    "temp_dir: tmp\n"
                    "workspaces:\n"
                    "  - name: bad\n"
                    "    enabled: maybe\n"
                    "    jobs: []\n"
                )

            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_disabled_workspace_skips_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    enabled: false\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: missing-plugin\n"
                    "      - name: shell-job\n"
                    "        plugin: shell\n"
                ),
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--config", config_path])
            self.assertEqual(exit_code, 0)
            out = stdout.getvalue()
            self.assertIn("Workspace disabled", out)
            self.assertIn("Workspace: ember-lark", stderr.getvalue())
            self.assertIn("missing-plugin", out)
            self.assertIn("shell-job", out)
            self.assertIn("Summary:", out)
            self.assertIn("downloaded=0", out)
            self.assertIn("skipped=2", out)
            self.assertIn("errors=0", out)

    def test_main_prints_trace_ids_when_available(self):
        class FakeSpan:
            def set_attribute(self, key, value):  # noqa: ANN001, ANN201
                return None

        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(tmp)
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("src.app.init_otel", return_value=object()), mock.patch(
                "src.app.start_span", return_value=nullcontext(FakeSpan())
            ), mock.patch(
                "src.app.run_span_ids",
                return_value=("trace-abc", "span-def"),
            ), mock.patch("src.app._run_workspace", return_value=0), mock.patch(
                "sys.stdout",
                stdout,
            ), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            self.assertIn("Trace ID: trace-abc", stdout.getvalue())

    def test_disabled_job_skips_without_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: disabled-no-plugin\n"
                    "        enabled: false\n"
                ),
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--config", config_path])
            self.assertEqual(exit_code, 0)
            self.assertIn("Job disabled", stdout.getvalue())

    def test_failed_retry_retries_then_succeeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: retry-job\n"
                    "        plugin: shell\n"
                    "        failed_retry: 1\n"
                    "        command: \"date -u +%s\"\n"
                    "        dest: shell/out.txt\n"
                ),
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch(
                "src.app.run_typed_job",
                side_effect=[
                    RuntimeError("first failure"),
                    PluginResult(updated=True, message="done", changed=1, skipped=0),
                ],
            ) as mocked_run_job:
                with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                    exit_code = app_main(["--config", config_path])
            self.assertEqual(exit_code, 0)
            self.assertEqual(mocked_run_job.call_count, 2)
            self.assertIn("Retrying job after failure (1/1)", stderr.getvalue())

    def test_main_fails_preflight_for_missing_absolute_copy_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_mount = os.path.join(tmp, "missing-drive", "sync", "offgrid-data")
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - copy:\n"
                    "          name: copy-docs\n"
                    "          source_dir: repo-worktree\n"
                    f"          dest_dir: {missing_mount}\n"
                    "          create_dest_dir: true\n"
                ),
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("src.app._run_workspace", side_effect=AssertionError("workspace should not run")):
                with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                    exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 2)
            self.assertIn("Destination preflight failed", stderr.getvalue())
            self.assertIn(missing_mount, stderr.getvalue())
            self.assertIn("copy-docs", stderr.getvalue())

    def test_main_fails_preflight_when_relative_copy_destination_has_no_existing_ancestor(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_temp_root = os.path.join(tmp, "offline-mount", "tmp")
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - copy:\n"
                    "          name: copy-docs\n"
                    "          source_dir: repo-worktree\n"
                    "          dest_dir: dropbox-sync\n"
                    "          create_dest_dir: true\n"
                ),
                global_extra_yaml=f"temp_dir: {missing_temp_root}\n",
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("src.app._run_workspace", side_effect=AssertionError("workspace should not run")):
                with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                    exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 2)
            self.assertIn("Destination preflight failed", stderr.getvalue())
            self.assertIn("dropbox-sync", stderr.getvalue())
            self.assertIn(os.path.abspath(missing_temp_root), stderr.getvalue())

    def test_import_assets_dry_run_reports_job_matches_without_writing_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            import_dir = os.path.join(tmp, "import")
            os.makedirs(import_dir, exist_ok=True)
            with open(
                os.path.join(import_dir, "ai.stackexchange.com_en_all_2026-02.zim"),
                "w",
                encoding="utf-8",
            ) as handle:
                handle.write("zim")

            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - release-assets/**/*.zim\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: release-assets\n"
                    "        plugin: file_repo_latest\n"
                    "        url: https://download.kiwix.org/zim/stack_exchange/\n"
                    "        file_globs:\n"
                    "          - ai.stackexchange.com_en_all_*.zim\n"
                ),
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(
                    [
                        "--config",
                        config_path,
                        "--import-assets",
                        WORKSPACE_NAME,
                        import_dir,
                    ]
                )

            self.assertEqual(exit_code, 0)
            self.assertIn("dry-run", stdout.getvalue().lower())
            self.assertIn("release-assets", stdout.getvalue())
            self.assertIn("--yes", stdout.getvalue())
            self.assertEqual(self._workspace_epochs(tmp), [])
            self.assertFalse(
                os.path.exists(os.path.join(tmp, "state", WORKSPACE_NAME, "state.json"))
            )

    def test_import_assets_dry_run_always_mentions_post_import_delete_follow_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            import_dir = os.path.join(tmp, "import")
            os.makedirs(import_dir, exist_ok=True)
            with open(os.path.join(import_dir, "tool.zip"), "w", encoding="utf-8") as handle:
                handle.write("zip")

            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - release-assets/*.zip\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: release-assets\n"
                    "        plugin: github_release\n"
                    "        repo: owner/repo\n"
                    "        asset_regex: '\\.zip$'\n"
                ),
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(
                    [
                        "--config",
                        config_path,
                        "--import-assets",
                        WORKSPACE_NAME,
                        import_dir,
                    ]
                )

            self.assertEqual(exit_code, 0)
            self.assertIn("--post-import-delete", stdout.getvalue())

    def test_import_assets_yes_imports_file_repo_latest_using_normal_job_state_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            import_dir = os.path.join(tmp, "import")
            os.makedirs(import_dir, exist_ok=True)
            filename = "ai.stackexchange.com_en_all_2026-02.zim"
            with open(os.path.join(import_dir, filename), "w", encoding="utf-8") as handle:
                handle.write("zim")

            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - release-assets/**/*.zim\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: release-assets\n"
                    "        plugin: file_repo_latest\n"
                    "        url: https://download.kiwix.org/zim/stack_exchange/\n"
                    "        file_globs:\n"
                    "          - ai.stackexchange.com_en_all_*.zim\n"
                ),
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(
                    [
                        "--config",
                        config_path,
                        "--import-assets",
                        WORKSPACE_NAME,
                        import_dir,
                        "--yes",
                    ]
                )

            self.assertEqual(exit_code, 0)
            epochs = self._workspace_epochs(tmp)
            self.assertEqual(len(epochs), 1)
            state_path = os.path.join(tmp, "state", WORKSPACE_NAME, "state.json")
            with open(state_path, "r", encoding="utf-8") as handle:
                state_data = json.load(handle)
            versions = state_data["plugins"]["file_repo_latest"]["versions"]
            expected_key = (
                "release-assets:"
                "https://download.kiwix.org/zim/stack_exchange/:"
                f"{filename}"
            )
            self.assertIn(expected_key, versions)

            epoch_dir = os.path.join(tmp, "downloads", WORKSPACE_NAME, epochs[0])
            manifests = []
            for dirpath, _, filenames in os.walk(epoch_dir):
                manifests.extend(
                    os.path.join(dirpath, name)
                    for name in filenames
                    if name.startswith("manifest-") and name.endswith(".json")
                )
            self.assertTrue(manifests)

    def test_import_assets_yes_imports_github_release_using_asset_regex(self):
        with tempfile.TemporaryDirectory() as tmp:
            import_dir = os.path.join(tmp, "import")
            os.makedirs(import_dir, exist_ok=True)
            with open(os.path.join(import_dir, "tool.zip"), "w", encoding="utf-8") as handle:
                handle.write("zip")
            with open(os.path.join(import_dir, "tool.txt"), "w", encoding="utf-8") as handle:
                handle.write("txt")

            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - release-assets/*.zip\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: release-assets\n"
                    "        plugin: github_release\n"
                    "        repo: owner/repo\n"
                    "        asset_regex: '\\.zip$'\n"
                ),
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(
                    [
                        "--config",
                        config_path,
                        "--import-assets",
                        WORKSPACE_NAME,
                        import_dir,
                        "--yes",
                    ]
                )

            self.assertEqual(exit_code, 0)
            epochs = self._workspace_epochs(tmp)
            self.assertEqual(len(epochs), 1)
            epoch_dir = os.path.join(tmp, "downloads", WORKSPACE_NAME, epochs[0])
            found_zip = []
            found_txt = []
            for dirpath, _, filenames in os.walk(epoch_dir):
                for name in filenames:
                    if name == "tool.zip":
                        found_zip.append(os.path.join(dirpath, name))
                    if name == "tool.txt":
                        found_txt.append(os.path.join(dirpath, name))
            self.assertTrue(found_zip)
            self.assertFalse(found_txt)

    def test_import_assets_yes_accepts_single_file_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            import_dir = os.path.join(tmp, "import")
            os.makedirs(import_dir, exist_ok=True)
            source_path = os.path.join(import_dir, "tool.zip")
            with open(source_path, "w", encoding="utf-8") as handle:
                handle.write("zip")

            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - release-assets/*.zip\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: release-assets\n"
                    "        plugin: github_release\n"
                    "        repo: owner/repo\n"
                    "        asset_regex: '\\.zip$'\n"
                ),
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(
                    [
                        "--config",
                        config_path,
                        "--import-assets",
                        WORKSPACE_NAME,
                        source_path,
                        "--yes",
                    ]
                )

            self.assertEqual(exit_code, 0)
            epochs = self._workspace_epochs(tmp)
            self.assertEqual(len(epochs), 1)
            imported_path = os.path.join(
                tmp,
                "downloads",
                WORKSPACE_NAME,
                epochs[0],
                "release-assets",
                "tool.zip",
            )
            self.assertTrue(os.path.exists(imported_path))

    def test_import_assets_yes_can_post_import_delete_imported_source_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            import_dir = os.path.join(tmp, "import")
            os.makedirs(import_dir, exist_ok=True)
            matched_path = os.path.join(import_dir, "tool.zip")
            with open(matched_path, "w", encoding="utf-8") as handle:
                handle.write("zip")
            unmatched_path = os.path.join(import_dir, "tool.txt")
            with open(unmatched_path, "w", encoding="utf-8") as handle:
                handle.write("txt")

            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - release-assets/*.zip\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: release-assets\n"
                    "        plugin: github_release\n"
                    "        repo: owner/repo\n"
                    "        asset_regex: '\\.zip$'\n"
                ),
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(
                    [
                        "--config",
                        config_path,
                        "--import-assets",
                        WORKSPACE_NAME,
                        import_dir,
                        "--yes",
                        "--post-import-delete",
                    ]
                )

            self.assertEqual(exit_code, 0)
            self.assertFalse(os.path.exists(matched_path))
            self.assertTrue(os.path.exists(unmatched_path))

    def test_import_assets_yes_emits_otel_summary_attributes(self):
        class FakeSpan:
            def __init__(self):
                self.attributes = {}

            def set_attribute(self, key, value):  # noqa: ANN001, ANN201
                self.attributes[key] = value

        with tempfile.TemporaryDirectory() as tmp:
            import_dir = os.path.join(tmp, "import")
            os.makedirs(import_dir, exist_ok=True)
            source_path = os.path.join(import_dir, "tool.zip")
            with open(source_path, "w", encoding="utf-8") as handle:
                handle.write("zip")

            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - release-assets/*.zip\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: release-assets\n"
                    "        plugin: github_release\n"
                    "        repo: owner/repo\n"
                    "        asset_regex: '\\.zip$'\n"
                ),
            )

            span = FakeSpan()
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("src.app.init_otel", return_value=object()), mock.patch(
                "src.workspace_runtime.start_span",
                return_value=nullcontext(span),
            ), mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(
                    [
                        "--config",
                        config_path,
                        "--import-assets",
                        WORKSPACE_NAME,
                        source_path,
                        "--yes",
                    ]
                )

            self.assertEqual(exit_code, 0)
            self.assertEqual(span.attributes["workspace.name"], WORKSPACE_NAME)
            self.assertTrue(span.attributes["import.execute"])
            self.assertFalse(span.attributes["import.post_delete"])
            self.assertEqual(span.attributes["import.source_kind"], "file")
            self.assertEqual(span.attributes["import.matched_jobs"], 1)
            self.assertEqual(span.attributes["import.matched_resources"], 1)
            self.assertEqual(span.attributes["import.imported"], 1)
            self.assertTrue(span.attributes["import.promoted"])

    def test_import_assets_fails_on_ambiguous_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            import_dir = os.path.join(tmp, "import")
            os.makedirs(import_dir, exist_ok=True)
            with open(os.path.join(import_dir, "tool-linux.zip"), "w", encoding="utf-8") as handle:
                handle.write("linux")
            with open(os.path.join(import_dir, "tool-macos.zip"), "w", encoding="utf-8") as handle:
                handle.write("macos")

            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - release-assets/*.zip\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: release-assets\n"
                    "        plugin: github_release\n"
                    "        repo: owner/repo\n"
                    "        asset_regex: '\\.zip$'\n"
                ),
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(
                    [
                        "--config",
                        config_path,
                        "--import-assets",
                        WORKSPACE_NAME,
                        import_dir,
                        "--yes",
                    ]
                )

            self.assertEqual(exit_code, 2)
            self.assertIn("ambiguous", stderr.getvalue().lower())
            self.assertEqual(self._workspace_epochs(tmp), [])

    def test_import_assets_applies_workspace_and_job_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            import_dir = os.path.join(tmp, "import")
            os.makedirs(os.path.join(import_dir, "releases"), exist_ok=True)
            os.makedirs(os.path.join(import_dir, "other"), exist_ok=True)
            with open(os.path.join(import_dir, "releases", "app.zip"), "w", encoding="utf-8") as handle:
                handle.write("zip")
            with open(os.path.join(import_dir, "releases", "notes.txt"), "w", encoding="utf-8") as handle:
                handle.write("txt")
            with open(os.path.join(import_dir, "other", "other.txt"), "w", encoding="utf-8") as handle:
                handle.write("txt")

            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - release-assets/**/*.zip\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: release-assets\n"
                    "        plugin: github_release\n"
                    "        repo: owner/repo\n"
                    "        asset_regex: '\\.zip$'\n"
                ),
            )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(
                    [
                        "--config",
                        config_path,
                        "--import-assets",
                        WORKSPACE_NAME,
                        import_dir,
                        "--yes",
                    ]
                )

            self.assertEqual(exit_code, 0)
            workspace_root = os.path.join(tmp, "downloads", WORKSPACE_NAME)
            epochs = [
                name
                for name in os.listdir(workspace_root)
                if name.isdigit() and os.path.isdir(os.path.join(workspace_root, name))
            ]
            self.assertEqual(len(epochs), 1)
            epoch_dir = os.path.join(workspace_root, epochs[0])
            self.assertTrue(os.path.exists(os.path.join(epoch_dir, "release-assets", "app.zip")))
            self.assertFalse(os.path.exists(os.path.join(epoch_dir, "release-assets", "notes.txt")))
            self.assertFalse(os.path.exists(os.path.join(epoch_dir, "other", "other.txt")))
            self.assertIn("Summary: imported=1", stdout.getvalue())

    def test_import_assets_workspace_not_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            import_dir = os.path.join(tmp, "import")
            os.makedirs(import_dir, exist_ok=True)
            config_path = _write_config_file(tmp)
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(
                    [
                        "--config",
                        config_path,
                        "--import-assets",
                        "missing",
                        import_dir,
                    ]
                )
            self.assertEqual(exit_code, 2)
            self.assertIn("Workspace not found: missing", stderr.getvalue())

    def test_validate_downloads_reports_success_for_matching_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            download_dir = os.path.join(tmp, "downloads")
            target_dir = os.path.join(download_dir, "job")
            os.makedirs(target_dir, exist_ok=True)
            final_path = os.path.join(target_dir, "file.txt")
            with open(final_path, "w", encoding="utf-8") as handle:
                handle.write("data")
            manifest_path = os.path.join(target_dir, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "{\n"
                    f'  "final_path": "{final_path}",\n'
                    '  "content_md5": "8d777f385d3dfec8815d20f7496026dc"\n'
                    "}\n"
                )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--validate-downloads", download_dir])

            self.assertEqual(exit_code, 0)
            self.assertIn("Summary:", stdout.getvalue())
            self.assertIn("ok=1", stdout.getvalue())
            self.assertEqual(stderr.getvalue(), "")
            self.assertIn("manifest-test.json", stdout.getvalue())
            self.assertIn("ok", stdout.getvalue())

    def test_validate_downloads_reports_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            download_dir = os.path.join(tmp, "downloads")
            target_dir = os.path.join(download_dir, "job")
            os.makedirs(target_dir, exist_ok=True)
            final_path = os.path.join(target_dir, "file.txt")
            manifest_path = os.path.join(target_dir, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "{\n"
                    f'  "final_path": "{final_path}",\n'
                    '  "content_md5": "8d777f385d3dfec8815d20f7496026dc"\n'
                    "}\n"
                )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--validate-downloads", download_dir])

            self.assertEqual(exit_code, 1)
            self.assertIn("missing=1", stdout.getvalue())
            self.assertIn("manifest-test.json", stdout.getvalue())
            self.assertIn("missing", stdout.getvalue())

    def test_validate_downloads_uses_relative_path_in_failure_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            download_dir = os.path.join(tmp, "downloads")
            target_dir = os.path.join(download_dir, "job")
            os.makedirs(target_dir, exist_ok=True)
            manifest_path = os.path.join(target_dir, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "{\n"
                    '  "relative_path": "job/file.txt",\n'
                    '  "final_path": "/stale/tmp/file.txt",\n'
                    '  "content_md5": "8d777f385d3dfec8815d20f7496026dc"\n'
                    "}\n"
                )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--validate-downloads", download_dir])

            self.assertEqual(exit_code, 1)
            self.assertIn("job/file.txt", stdout.getvalue())
            self.assertNotIn("/stale/tmp/file.txt", stdout.getvalue())

    def test_validate_downloads_reports_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            download_dir = os.path.join(tmp, "downloads")
            target_dir = os.path.join(download_dir, "job")
            os.makedirs(target_dir, exist_ok=True)
            final_path = os.path.join(target_dir, "file.txt")
            with open(final_path, "w", encoding="utf-8") as handle:
                handle.write("data")
            manifest_path = os.path.join(target_dir, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "{\n"
                    f'  "final_path": "{final_path}",\n'
                    '  "content_md5": "00000000000000000000000000000000"\n'
                    "}\n"
                )

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--validate-downloads", download_dir])

            self.assertEqual(exit_code, 1)
            self.assertIn("mismatch=1", stdout.getvalue())
            self.assertIn("manifest-test.json", stdout.getvalue())
            self.assertIn("mismatch", stdout.getvalue())

    def test_validate_downloads_reports_malformed_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            download_dir = os.path.join(tmp, "downloads")
            target_dir = os.path.join(download_dir, "job")
            os.makedirs(target_dir, exist_ok=True)
            manifest_path = os.path.join(target_dir, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write("{ not-json }\n")

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--validate-downloads", download_dir])

            self.assertEqual(exit_code, 1)
            self.assertIn("malformed=1", stdout.getvalue())
            self.assertIn("manifest-test.json", stdout.getvalue())
            self.assertIn("malformed", stdout.getvalue())

    def test_validate_downloads_sorts_output_when_validation_runs_out_of_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            download_dir = os.path.join(tmp, "downloads")
            target_dir = os.path.join(download_dir, "job")
            os.makedirs(target_dir, exist_ok=True)
            first_manifest = os.path.join(target_dir, "manifest-b.json")
            second_manifest = os.path.join(target_dir, "manifest-a.json")
            for path in (first_manifest, second_manifest):
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(
                        "{\n"
                        '  "relative_path": "job/file.txt",\n'
                        '  "final_path": "/stale/tmp/file.txt",\n'
                        '  "content_md5": "8d777f385d3dfec8815d20f7496026dc"\n'
                        "}\n"
                    )

            results = {
                first_manifest: {
                    "manifest_path": first_manifest,
                    "status": "ok",
                    "display_path": "job/file-b.txt",
                },
                second_manifest: {
                    "manifest_path": second_manifest,
                    "status": "ok",
                    "display_path": "job/file-a.txt",
                },
            }

            class _FakeFuture:
                def __init__(self, result):
                    self._result = result

                def result(self):
                    return self._result

            def _fake_submit(fn, path, download_root):
                _ = fn, download_root
                return _FakeFuture(results[path])

            def _fake_as_completed(futures):
                return list(reversed(futures))

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("src.app.ThreadPoolExecutor") as mock_pool, mock.patch(
                "src.app.as_completed",
                side_effect=_fake_as_completed,
            ), mock.patch(
                "src.app.validate_manifest_file",
                side_effect=lambda path, root: results[path],
            ):
                mock_pool.return_value.__enter__.return_value.submit.side_effect = _fake_submit
                with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                    exit_code = app_main(["--validate-downloads", download_dir])

            self.assertEqual(exit_code, 0)
            lines = [line for line in stdout.getvalue().splitlines() if line.startswith("manifest-")]
            self.assertEqual(
                lines,
                [
                    "manifest-a.json: ok (job/file-a.txt)",
                    "manifest-b.json: ok (job/file-b.txt)",
                ],
            )

    def test_validate_downloads_emits_otel_summary_attributes(self):
        class FakeSpan:
            def __init__(self):
                self.attributes = {}

            def set_attribute(self, key, value):  # noqa: ANN001, ANN201
                self.attributes[key] = value

        with tempfile.TemporaryDirectory() as tmp:
            download_dir = os.path.join(tmp, "downloads")
            target_dir = os.path.join(download_dir, "job")
            os.makedirs(target_dir, exist_ok=True)
            final_path = os.path.join(target_dir, "file.txt")
            with open(final_path, "w", encoding="utf-8") as handle:
                handle.write("data")
            manifest_path = os.path.join(target_dir, "manifest-test.json")
            with open(manifest_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "{\n"
                    '  "relative_path": "job/file.txt",\n'
                    f'  "final_path": "{final_path}",\n'
                    '  "content_md5": "8d777f385d3dfec8815d20f7496026dc"\n'
                    "}\n"
                )

            span = FakeSpan()
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("src.app.init_otel", return_value=object()), mock.patch(
                "src.app.start_span",
                return_value=nullcontext(span),
            ), mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(
                    [
                        "--config",
                        _write_config_file(tmp),
                        "--validate-downloads",
                        download_dir,
                    ]
                )

            self.assertEqual(exit_code, 0)
            self.assertEqual(span.attributes["validation.root"], download_dir)
            self.assertEqual(span.attributes["validation.manifest_count"], 1)
            self.assertEqual(span.attributes["validation.max_workers"], 1)
            self.assertEqual(span.attributes["validation.ok"], 1)
            self.assertEqual(span.attributes["validation.missing"], 0)
            self.assertEqual(span.attributes["validation.mismatch"], 0)
            self.assertEqual(span.attributes["validation.malformed"], 0)
            self.assertEqual(span.attributes["validation.exit_code"], 0)

    def test_workspace_flag_runs_only_named_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Write a config with TWO workspaces
            path = os.path.join(tmp, "config.yaml")
            workspace_root = os.path.join(tmp, "downloads")
            state_dir = os.path.join(tmp, "state")
            temp_dir = os.path.join(tmp, "tmp")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(f"workspace_root: {workspace_root}\n")
                handle.write(f"state_dir: {state_dir}\n")
                handle.write(f"temp_dir: {temp_dir}\n")
                handle.write("workspaces:\n")
                handle.write("  - name: alpha\n")
                handle.write("    jobs: []\n")
                handle.write("  - name: beta\n")
                handle.write("    jobs: []\n")

            ran = []
            original_run_workspace = app_module._run_workspace

            def tracking_run_workspace(workspace, config, args, tracer=None):
                ran.append(workspace["name"])
                return 0

            with mock.patch("src.app._run_workspace", side_effect=tracking_run_workspace):
                with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
                    exit_code = app_main(["--config", path, "--workspace", "alpha"])

            self.assertEqual(exit_code, 0)
            self.assertEqual(ran, ["alpha"])

    def test_workspace_flag_errors_on_unknown_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(tmp)
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("src.app._run_workspace", side_effect=AssertionError("should not run")):
                with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                    exit_code = app_main(["--config", config_path, "--workspace", "nonexistent"])
            self.assertEqual(exit_code, 2)
            self.assertIn("nonexistent", stderr.getvalue())


class TestLockfile(LoggedTestCase):
    def test_lock_creates_manual_lockfile(self):
        """Creates a manual lockfile and exits without running jobs."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            config_path = _write_config_file(
                tmp,
                state_dir=state_dir,
                jobs_yaml="    jobs:\n      - name: sample\n        plugin: shell\n",
            )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path, "--lock"])
            self.assertEqual(exit_code, 0)
            lock_path = os.path.join(state_dir, WORKSPACE_NAME, "wyrmcache.lock")
            self.assertTrue(os.path.exists(lock_path))
            with open(lock_path, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read().strip(), "manual")

    def test_unlock_removes_manual_lockfile(self):
        """Removes a manual lockfile and exits without running jobs."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            workspace_state_dir = os.path.join(state_dir, WORKSPACE_NAME)
            os.makedirs(workspace_state_dir, exist_ok=True)
            lock_path = os.path.join(workspace_state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("manual")
            config_path = _write_config_file(
                tmp,
                state_dir=state_dir,
                jobs_yaml="    jobs:\n      - name: sample\n        plugin: shell\n",
            )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path, "--unlock"])
            self.assertEqual(exit_code, 0)
            self.assertFalse(os.path.exists(lock_path))

    def test_unlock_refuses_missing_lockfile(self):
        """Fails when unlocking without a manual lockfile."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            config_path = _write_config_file(
                tmp,
                state_dir=state_dir,
                jobs_yaml="    jobs:\n      - name: sample\n        plugin: shell\n",
            )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path, "--unlock"])
            self.assertEqual(exit_code, 2)

    def test_unlock_refuses_pid_lockfile(self):
        """Fails when unlocking a non-manual lockfile."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            workspace_state_dir = os.path.join(state_dir, WORKSPACE_NAME)
            os.makedirs(workspace_state_dir, exist_ok=True)
            lock_path = os.path.join(workspace_state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("99999")
            config_path = _write_config_file(
                tmp,
                state_dir=state_dir,
                jobs_yaml="    jobs:\n      - name: sample\n        plugin: shell\n",
            )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path, "--unlock"])
            self.assertEqual(exit_code, 2)

    def test_lockfile_blocks_run(self):
        """Stops when the lockfile already exists."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            workspace_state_dir = os.path.join(state_dir, WORKSPACE_NAME)
            os.makedirs(workspace_state_dir, exist_ok=True)
            lock_path = os.path.join(workspace_state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("99999")
            config_path = _write_config_file(tmp, state_dir=state_dir)
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])
            self.assertEqual(exit_code, 2)

    def test_manual_lockfile_skips_run(self):
        """Skips when a manual lockfile is present."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            workspace_state_dir = os.path.join(state_dir, WORKSPACE_NAME)
            os.makedirs(workspace_state_dir, exist_ok=True)
            lock_path = os.path.join(workspace_state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("manual")
            config_path = _write_config_file(tmp, state_dir=state_dir)
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])
            self.assertEqual(exit_code, 0)

    def test_lockfile_ignored_when_flag_set(self):
        """Allows run when ignore-lockfile is set."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = os.path.join(tmp, "state")
            workspace_state_dir = os.path.join(state_dir, WORKSPACE_NAME)
            os.makedirs(workspace_state_dir, exist_ok=True)
            lock_path = os.path.join(workspace_state_dir, "wyrmcache.lock")
            with open(lock_path, "w", encoding="utf-8") as handle:
                handle.write("99999")
            config_path = _write_config_file(tmp, state_dir=state_dir)
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path, "--ignore-lockfile"])
            self.assertEqual(exit_code, 0)


class TestNotifications(LoggedTestCase):
    def test_notifications_job_override_selects_named_handlers(self):
        """Sends notifications using only the job-selected handlers."""
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            notifications_yaml = (
                "notifications:\n"
                "  - name: work_pushover\n"
                "    handler: apprise\n"
                "    urls:\n"
                "      - pover://work@token\n"
                "  - name: personal_pushover\n"
                "    handler: apprise\n"
                "    urls:\n"
                "      - pover://personal@token\n"
            )
            config_path = _write_config_file(
                tmp,
                notifications_yaml=notifications_yaml,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: sample\n"
                    "        plugin: shell\n"
                    "        notification_handlers:\n"
                    "          - work_pushover\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            with mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.PluginRegistry.get", return_value=DummyPlugin()
            ), mock.patch(
                "src.app.run_typed_job",
                return_value=PluginResult(updated=True, message="done", changed=1, skipped=0),
            ), mock.patch(
                "src.app.build_notification_sender"
            ) as sender_factory, mock.patch(
                "sys.stderr"
            ), mock.patch(
                "sys.stdout"
            ):
                sender_instance = mock.Mock()
                sender_factory.return_value = sender_instance
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            sender_instance.send.assert_called_once()
            self.assertEqual(sender_factory.call_args[0][0]["name"], "work_pushover")
            body = sender_instance.send.call_args.kwargs["body"]
            self.assertIn("job: sample", body)
            self.assertIn("status: ok", body)

    def test_notifications_recovered_on_failed_to_passing_transition(self):
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            notifications_yaml = (
                "notifications:\n"
                "  - name: work_pushover\n"
                "    handler: apprise\n"
                "    notify_on:\n"
                "      - recovered\n"
                "    urls:\n"
                "      - pover://work@token\n"
            )
            config_path = _write_config_file(
                tmp,
                notifications_yaml=notifications_yaml,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: sample\n"
                    "        plugin: shell\n"
                    "        notification_handlers:\n"
                    "          - work_pushover\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            sender_instance = mock.Mock()
            with mock.patch(
                "src.app.register_plugins", side_effect=_register
            ), mock.patch(
                "src.app.PluginRegistry.get", return_value=DummyPlugin()
            ), mock.patch(
                "src.app.run_typed_job",
                side_effect=[
                    RuntimeError("boom"),
                    PluginResult(updated=True, message="done", changed=1, skipped=0),
                ],
            ), mock.patch(
                "src.app.build_notification_sender", return_value=sender_instance
            ), mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                first = app_main(["--config", config_path])
                second = app_main(["--config", config_path, "--ignore-lockfile"])

            self.assertEqual(first, 1)
            self.assertEqual(second, 0)
            sender_instance.send.assert_called_once()
            body = sender_instance.send.call_args.kwargs["body"]
            self.assertIn("transition: failed_to_passing", body)

    def test_notifications_unknown_handler_errors(self):
        """Errors when a job references an unknown handler name."""
        with tempfile.TemporaryDirectory() as tmp:
            notifications_yaml = (
                "notifications:\n"
                "  - name: work_pushover\n"
                "    handler: apprise\n"
                "    urls:\n"
                "      - pover://work@token\n"
            )
            config_path = _write_config_file(
                tmp,
                notifications_yaml=notifications_yaml,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: sample\n"
                    "        plugin: shell\n"
                    "        notification_handlers:\n"
                    "          - missing_handler\n"
                ),
            )

            with self.assertRaises(ValueError):
                load_config_file(config_path)


class TestWorkspaceTriggers(LoggedTestCase):
    def test_workspace_trigger_short_circuits_jobs_when_inactive(self):
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    trigger:\n"
                    "      - name: check\n"
                    "        plugin: shell\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: copy\n"
                    "        plugin: shell\n"
                ),
            )

            seen_jobs = []

            def _run_job(registry, job_config, state, output_dir):
                _ = (registry, state, output_dir)
                seen_jobs.append(job_config.get("name"))
                return PluginResult(updated=False, message="no update", changed=0, skipped=0)

            def _register(registry):
                registry.register(DummyPlugin())

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("src.app.register_plugins", side_effect=_register), mock.patch(
                "src.app.PluginRegistry.get", return_value=DummyPlugin()
            ), mock.patch("src.app.run_typed_job", side_effect=_run_job), mock.patch(
                "sys.stdout", stdout
            ), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            self.assertEqual(seen_jobs, ["check"])
            self.assertIn("No trigger activity; skipping workspace jobs.", stdout.getvalue())
            self.assertIn("Skipped by trigger", stdout.getvalue())

    def test_workspace_trigger_runs_jobs_when_active(self):
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    trigger:\n"
                    "      - name: check\n"
                    "        plugin: shell\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: copy\n"
                    "        plugin: shell\n"
                ),
            )

            seen_jobs = []

            def _run_job(registry, job_config, state, output_dir):
                _ = (registry, state, output_dir)
                seen_jobs.append(job_config.get("name"))
                if job_config.get("name") == "check":
                    return PluginResult(updated=True, message="triggered", changed=1, skipped=0)
                return PluginResult(updated=False, message="done", changed=0, skipped=0)

            def _register(registry):
                registry.register(DummyPlugin())

            with mock.patch("src.app.register_plugins", side_effect=_register), mock.patch(
                "src.app.PluginRegistry.get", return_value=DummyPlugin()
            ), mock.patch("src.app.run_typed_job", side_effect=_run_job), mock.patch(
                "sys.stdout"
            ), mock.patch("sys.stderr"):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            self.assertEqual(seen_jobs, ["check", "copy"])

    def test_workspace_trigger_error_short_circuits_and_fails_workspace(self):
        class DummyPlugin(Plugin):
            name = "shell"

            def list_resources(self, job, local_state):
                return ResourceListing(resources=[])

        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    trigger:\n"
                    "      - name: check\n"
                    "        plugin: shell\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: copy\n"
                    "        plugin: shell\n"
                ),
            )

            seen_jobs = []

            def _run_job(registry, job_config, state, output_dir):
                _ = (registry, state, output_dir)
                seen_jobs.append(job_config.get("name"))
                if job_config.get("name") == "check":
                    raise RuntimeError("trigger failed")
                return PluginResult(updated=False, message="done", changed=0, skipped=0)

            def _register(registry):
                registry.register(DummyPlugin())

            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch("src.app.register_plugins", side_effect=_register), mock.patch(
                "src.app.PluginRegistry.get", return_value=DummyPlugin()
            ), mock.patch("src.app.run_typed_job", side_effect=_run_job), mock.patch(
                "sys.stdout", stdout
            ), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 1)
            self.assertEqual(seen_jobs, ["check"])
            self.assertIn("Trigger errors; skipping workspace jobs.", stdout.getvalue())
            self.assertIn("Summary: downloaded=0", stdout.getvalue())
            self.assertIn("skipped=1", stdout.getvalue())
            self.assertIn("errors=1", stdout.getvalue())

    def test_notifications_duplicate_names_error(self):
        """Errors when notification handler names are duplicated."""
        with tempfile.TemporaryDirectory() as tmp:
            notifications_yaml = (
                "notifications:\n"
                "  - name: work_pushover\n"
                "    handler: apprise\n"
                "    urls:\n"
                "      - pover://work@token\n"
                "  - name: work_pushover\n"
                "    handler: apprise\n"
                "    urls:\n"
                "      - pover://personal@token\n"
            )
            config_path = _write_config_file(
                tmp,
                notifications_yaml=notifications_yaml,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: sample\n"
                    "        plugin: shell\n"
                ),
            )

            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_notifications_reject_workspace_override(self):
        """Errors when a workspace tries to override notifications."""
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    notifications:\n"
                    "      enabled: false\n"
                ),
            )

            with self.assertRaises(ValueError):
                load_config_file(config_path)


class TestWorkspaceFreeSpaceGuard(LoggedTestCase):
    def test_workspace_skips_when_estimated_bytes_exceed_free_space(self):
        class DummyPlugin(Plugin):
            name = "spacey"

            def list_resources(self, job, local_state):
                _ = local_state
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key=f"{job['name']}:artifact",
                            relative_path="artifact.bin",
                            remote_version="v1",
                            meta={"expected_bytes": 200},
                        )
                    ]
                )

        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: sample\n"
                    "        plugin: spacey\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            stdout = io.StringIO()
            stderr = io.StringIO()
            free = mock.Mock(total=1_000, used=900, free=100)
            with mock.patch("src.app.register_plugins", side_effect=_register), mock.patch(
                "src.app.run_typed_job",
                return_value=PluginResult(updated=True, message="done", changed=1, skipped=0),
            ), mock.patch(
                "src.workspace_runtime.shutil.disk_usage", return_value=free
            ), mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            self.assertIn("insufficient free space", stderr.getvalue())
            self.assertIn("Summary: downloaded=0", stdout.getvalue())
            self.assertIn("skipped=1", stdout.getvalue())
            self.assertIn("errors=0", stdout.getvalue())

    def test_workspace_skips_when_below_min_free_space(self):
        class DummyPlugin(Plugin):
            name = "spacey"

            def list_resources(self, job, local_state):
                _ = (job, local_state)
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="sample:artifact",
                            relative_path="artifact.bin",
                            remote_version="v1",
                            meta={"expected_bytes": 100},
                        )
                    ]
                )

        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                global_extra_yaml="workspace_min_free_space: 10GiB\n",
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: sample\n"
                    "        plugin: spacey\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            stdout = io.StringIO()
            stderr = io.StringIO()
            free = mock.Mock(total=1_000, used=900, free=100)
            with mock.patch("src.app.register_plugins", side_effect=_register), mock.patch(
                "src.app.run_typed_job",
                return_value=PluginResult(updated=True, message="done", changed=1, skipped=0),
            ), mock.patch(
                "src.workspace_runtime.shutil.disk_usage", return_value=free
            ), mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            self.assertIn("below configured minimum", stderr.getvalue())
            self.assertIn("Summary: downloaded=0", stdout.getvalue())
            self.assertIn("skipped=1", stdout.getvalue())
            self.assertIn("errors=0", stdout.getvalue())

    def test_later_workspace_runs_after_first_workspace_skip(self):
        class DummyPlugin(Plugin):
            name = "spacey"

            def list_resources(self, job, local_state):
                _ = local_state
                expected_bytes = 200 if job["name"] == "skip-me" else 50
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key=f"{job['name']}:artifact",
                            relative_path="artifact.bin",
                            remote_version="v1",
                            meta={"expected_bytes": expected_bytes},
                        )
                    ]
                )

        with tempfile.TemporaryDirectory() as tmp:
            config_path = os.path.join(tmp, "config.yaml")
            with open(config_path, "w", encoding="utf-8") as handle:
                handle.write(f"workspace_root: {os.path.join(tmp, 'downloads')}\n")
                handle.write(f"state_dir: {os.path.join(tmp, 'state')}\n")
                handle.write(f"temp_dir: {os.path.join(tmp, 'tmp')}\n")
                handle.write("workspaces:\n")
                handle.write("  - name: skip-workspace\n")
                handle.write("    jobs:\n")
                handle.write("      - name: skip-me\n")
                handle.write("        plugin: spacey\n")
                handle.write("  - name: run-workspace\n")
                handle.write("    jobs:\n")
                handle.write("      - name: run-me\n")
                handle.write("        plugin: spacey\n")

            def _register(registry):
                registry.register(DummyPlugin())

            seen_jobs = []

            def _run_job(registry, job_config, state, output_dir):
                _ = (registry, state, output_dir)
                seen_jobs.append(job_config["name"])
                return PluginResult(updated=True, message="done", changed=1, skipped=0)

            stdout = io.StringIO()
            stderr = io.StringIO()
            free = mock.Mock(total=1_000, used=900, free=100)
            with mock.patch("src.app.register_plugins", side_effect=_register), mock.patch(
                "src.app.run_typed_job", side_effect=_run_job
            ), mock.patch(
                "src.workspace_runtime.shutil.disk_usage", return_value=free
            ), mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            self.assertEqual(seen_jobs, ["run-me"])
            self.assertIn("skip-workspace", stderr.getvalue())
            self.assertIn("run-me", stdout.getvalue())

    def test_workspace_skip_sends_notification(self):
        class DummyPlugin(Plugin):
            name = "spacey"

            def list_resources(self, job, local_state):
                _ = (job, local_state)
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="sample:artifact",
                            relative_path="artifact.bin",
                            remote_version="v1",
                            meta={"expected_bytes": 200},
                        )
                    ]
                )

        with tempfile.TemporaryDirectory() as tmp:
            notifications_yaml = (
                "notifications:\n"
                "  - name: work_pushover\n"
                "    handler: apprise\n"
                "    urls:\n"
                "      - pover://work@token\n"
            )
            config_path = _write_config_file(
                tmp,
                notifications_yaml=notifications_yaml,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: sample\n"
                    "        plugin: spacey\n"
                    "        notification_handlers:\n"
                    "          - work_pushover\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            sender_instance = mock.Mock()
            free = mock.Mock(total=1_000, used=900, free=100)
            with mock.patch("src.app.register_plugins", side_effect=_register), mock.patch(
                "src.app.run_typed_job",
                return_value=PluginResult(updated=True, message="done", changed=1, skipped=0),
            ), mock.patch(
                "src.workspace_runtime.shutil.disk_usage", return_value=free
            ), mock.patch(
                "src.app.build_notification_sender", return_value=sender_instance
            ), mock.patch("sys.stdout"), mock.patch("sys.stderr"):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            sender_instance.send.assert_called_once()
            body = sender_instance.send.call_args.kwargs["body"]
            self.assertIn(f"workspace: {WORKSPACE_NAME}", body)
            self.assertIn("filesystem:", body)
            self.assertIn("insufficient free space", body)

    def test_workspace_preflight_groups_same_linux_filesystem_once(self):
        class DummyPlugin(Plugin):
            name = "spacey"

            def list_resources(self, job, local_state):
                _ = (job, local_state)
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="sample:artifact",
                            relative_path="artifact.bin",
                            remote_version="v1",
                            meta={"expected_bytes": 10},
                        )
                    ]
                )

        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: sample\n"
                    "        plugin: spacey\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            stdout = io.StringIO()
            stderr = io.StringIO()
            free = mock.Mock(total=1_000, used=100, free=900)
            with mock.patch("src.app.register_plugins", side_effect=_register), mock.patch(
                "src.app.run_typed_job",
                return_value=PluginResult(updated=False, message="done", changed=0, skipped=0),
            ), mock.patch(
                "src.workspace_runtime.shutil.disk_usage", return_value=free
            ) as disk_usage, mock.patch("sys.stdout", stdout), mock.patch(
                "sys.stderr", stderr
            ):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            self.assertEqual(disk_usage.call_count, 1)

    def test_workspace_admission_groups_same_filesystem_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [
                os.path.join(tmp, "stage", ".tmp"),
                os.path.join(tmp, "downloads", WORKSPACE_NAME),
            ]

            groups = workspace_runtime._group_filesystems(paths)

        self.assertEqual(len(groups), 1)

    def test_workspace_skip_formats_byte_values(self):
        self.assertEqual(workspace_runtime._format_bytes(512), "512B")
        self.assertEqual(workspace_runtime._format_bytes(1024), "1.0KiB")
        self.assertEqual(workspace_runtime._format_bytes(1536), "1.5KiB")

    def test_workspace_skips_on_unknown_size(self):
        class DummyPlugin(Plugin):
            name = "spacey"

            def list_resources(self, job, local_state):
                _ = (job, local_state)
                return ResourceListing(
                    resources=[
                        RemoteResource(
                            key="sample:artifact",
                            relative_path="artifact.bin",
                            remote_version="v1",
                            meta={},
                        )
                    ]
                )

        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                global_extra_yaml="workspace_min_free_space: 1GiB\n",
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: sample\n"
                    "        plugin: spacey\n"
                ),
            )

            def _register(registry):
                registry.register(DummyPlugin())

            stdout = io.StringIO()
            stderr = io.StringIO()
            free = mock.Mock(total=1_000, used=100, free=900)
            with mock.patch("src.app.register_plugins", side_effect=_register), mock.patch(
                "src.workspace_runtime.shutil.disk_usage", return_value=free
            ), mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)
            self.assertIn("free-space estimate incomplete", stderr.getvalue())


class TestWorkspaceArtifacts(LoggedTestCase):
    def _workspace_epochs(self, root: str) -> list[str]:
        workspace_root = os.path.join(root, "downloads", WORKSPACE_NAME)
        if not os.path.isdir(workspace_root):
            return []
        return sorted(
            [
                name
                for name in os.listdir(workspace_root)
                if name.isdigit() and os.path.isdir(os.path.join(workspace_root, name))
            ]
        )

    def test_promotes_epoch_when_artifact_hash_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - artifacts/output.txt\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: build\n"
                    "        plugin: shell\n"
                    "        command: \"printf 'first'\"\n"
                    "        dest: artifacts/output.txt\n"
                ),
            )

            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                first_code = app_main(["--config", config_path])
            self.assertEqual(first_code, 0)
            first_epochs = self._workspace_epochs(tmp)
            self.assertEqual(len(first_epochs), 1)

            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - artifacts/output.txt\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: build\n"
                    "        plugin: shell\n"
                    "        command: \"printf 'second'\"\n"
                    "        dest: artifacts/output.txt\n"
                ),
            )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                second_code = app_main(["--config", config_path, "--ignore-lockfile"])
            self.assertEqual(second_code, 0)

            epochs = self._workspace_epochs(tmp)
            self.assertEqual(len(epochs), 2)
            latest = os.path.join(tmp, "downloads", WORKSPACE_NAME, epochs[-1])
            self.assertTrue(os.path.exists(os.path.join(latest, "logs", "build.stdout.log")))
            with open(
                os.path.join(latest, "artifacts", "output.txt"),
                "r",
                encoding="utf-8",
            ) as handle:
                self.assertEqual(handle.read(), "second")

    def test_skips_promotion_when_artifact_hash_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - artifacts/output.txt\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: build\n"
                    "        plugin: shell\n"
                    "        command: \"printf 'same'\"\n"
                    "        dest: artifacts/output.txt\n"
                ),
            )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                first_code = app_main(["--config", config_path])
                second_code = app_main(["--config", config_path, "--ignore-lockfile"])
            self.assertEqual(first_code, 0)
            self.assertEqual(second_code, 0)
            epochs = self._workspace_epochs(tmp)
            self.assertEqual(len(epochs), 1)

    def test_default_dest_dir_outputs_are_not_deleted_by_temp_cleanup(self):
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

        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: release-assets\n"
                    "        plugin: github_release\n"
                    "        repo: owner/repo\n"
                    "        asset_regex: '\\.zip$'\n"
                ),
            )

            release_payload = {
                "id": 1,
                "tag_name": "v1.0.0",
                "published_at": "2025-01-01T00:00:00Z",
                "assets": [
                    {
                        "name": "app.zip",
                        "updated_at": "2025-01-01T00:00:00Z",
                        "browser_download_url": "https://example.com/app.zip",
                    }
                ],
            }

            def _urlopen(request, timeout=30):
                _ = timeout
                url = request.full_url
                if url.endswith("/releases/latest"):
                    import json

                    return FakeResponse(
                        json.dumps(release_payload).encode("utf-8"),
                        headers={"ETag": '"etag"'},
                    )
                if url.endswith("/app.zip"):
                    return FakeResponse(b"zip-bytes")
                raise AssertionError(f"unexpected URL: {url}")

            with mock.patch("urllib.request.urlopen", side_effect=_urlopen), mock.patch(
                "sys.stderr"
            ), mock.patch("sys.stdout"):
                exit_code = app_main(["--config", config_path])
            self.assertEqual(exit_code, 0)

            epochs = self._workspace_epochs(tmp)
            self.assertEqual(len(epochs), 1)
            out_path = os.path.join(
                tmp,
                "downloads",
                WORKSPACE_NAME,
                epochs[0],
                "release-assets",
                "app.zip",
            )
            self.assertTrue(os.path.exists(out_path))
            with open(out_path, "rb") as handle:
                self.assertEqual(handle.read(), b"zip-bytes")
            self.assertFalse(
                os.path.exists(
                    os.path.join(tmp, "downloads", WORKSPACE_NAME, epochs[0], ".tmp")
                )
            )

    def test_cleans_temp_workspace_after_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - artifacts/output.txt\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: build\n"
                    "        plugin: shell\n"
                    "        command: \"printf 'clean'\"\n"
                    "        dest: artifacts/output.txt\n"
                ),
            )
            with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                first_code = app_main(["--config", config_path])
                second_code = app_main(["--config", config_path, "--ignore-lockfile"])

            self.assertEqual(first_code, 0)
            self.assertEqual(second_code, 0)
            self.assertFalse(os.path.exists(os.path.join(tmp, "tmp", WORKSPACE_NAME)))

    def test_skipped_jobs_do_not_raise_artifact_mismatch_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - bundles/output.tar\n"
                ),
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: bundle\n"
                    "        plugin: html_index_wget_tar\n"
                    "        url: https://example.com/release/\n"
                    "        dir_glob: release-*\n"
                    "        dest: bundles/output.tar\n"
                ),
            )

            with mock.patch(
                "src.app.run_typed_job",
                return_value=PluginResult(
                    updated=False, message="skipped 1 resource(s)", changed=0, skipped=1
                ),
            ), mock.patch(
                "src.app.PluginRegistry.get", return_value=mock.Mock()
            ), mock.patch(
                "sys.stderr"
            ), mock.patch(
                "sys.stdout"
            ):
                exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 0)

    def test_preserves_failed_workspace_when_configured(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml="    keep_failed_builds: true\n",
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: failing-shell\n"
                    "        plugin: shell\n"
                    "        command: \"sh -c 'echo boom 1>&2; exit 1'\"\n"
                    "        dest: shell/fail.txt\n"
                ),
            )
            with mock.patch("time.time", return_value=100):
                with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                    exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 1)
            failed_root = os.path.join(tmp, "downloads", WORKSPACE_NAME, "failed")
            self.assertTrue(os.path.isdir(failed_root))
            archived_runs = sorted(
                entry for entry in os.listdir(failed_root) if entry.isdigit()
            )
            self.assertEqual(archived_runs, ["100"])
            error_log = os.path.join(failed_root, "100", "logs", "errors.log")
            self.assertTrue(os.path.exists(error_log))

    def test_preserves_failed_workspace_when_global_keep_failed_builds_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                global_extra_yaml="keep_failed_builds: true\n",
                jobs_yaml=(
                    "    jobs:\n"
                    "      - name: failing-shell\n"
                    "        plugin: shell\n"
                    "        command: \"sh -c 'echo boom 1>&2; exit 1'\"\n"
                    "        dest: shell/fail.txt\n"
                ),
            )
            with mock.patch("time.time", return_value=101):
                with mock.patch("sys.stderr"), mock.patch("sys.stdout"):
                    exit_code = app_main(["--config", config_path])

            self.assertEqual(exit_code, 1)
            failed_root = os.path.join(tmp, "downloads", WORKSPACE_NAME, "failed")
            self.assertTrue(os.path.isdir(failed_root))
            archived_runs = sorted(
                entry for entry in os.listdir(failed_root) if entry.isdigit()
            )
            self.assertEqual(archived_runs, ["101"])


class TestVersioningValidation(LoggedTestCase):
    def test_artifacts_conflict_with_disable_versioning(self):
        """Rejects disable_versioning when workspace artifacts are configured."""
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                workspace_extra_yaml=(
                    "    artifacts:\n"
                    "      - artifacts/output.txt\n"
                ),
                jobs_yaml=(
                    "    job_defaults:\n"
                    "      plugin: shell\n"
                    "      disable_versioning: true\n"
                    "    jobs:\n"
                    "      - name: build\n"
                    "        command: \"printf 'x'\"\n"
                    "        dest: artifacts/output.txt\n"
                ),
            )

            with self.assertRaises(ValueError):
                load_config_file(config_path)

    def test_versioning_requires_artifacts(self):
        """Rejects explicit versioning when workspace artifacts are not configured."""
        with tempfile.TemporaryDirectory() as tmp:
            config_path = _write_config_file(
                tmp,
                jobs_yaml=(
                    "    job_defaults:\n"
                    "      plugin: shell\n"
                    "      disable_versioning: false\n"
                    "    jobs:\n"
                    "      - name: build\n"
                    "        command: \"printf 'x'\"\n"
                    "        dest: artifacts/output.txt\n"
                ),
            )

            with self.assertRaises(ValueError):
                load_config_file(config_path)


class TestDebugJobLogs(LoggedTestCase):
    def test_prints_logs_in_always_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            stdout_path = os.path.join(tmp, "stdout.log")
            stderr_path = os.path.join(tmp, "stderr.log")
            with open(stdout_path, "w", encoding="utf-8") as handle:
                handle.write("hello stdout\n")
            with open(stderr_path, "w", encoding="utf-8") as handle:
                handle.write("hello stderr\n")

            with mock.patch("sys.stderr") as mocked_stderr:
                _print_job_logs("always", "ok", stdout_path, stderr_path)

            output = "".join(call.args[0] for call in mocked_stderr.write.call_args_list)
            self.assertIn("hello stdout", output)
            self.assertIn("hello stderr", output)

    def test_skips_logs_for_ok_when_on_error_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            stdout_path = os.path.join(tmp, "stdout.log")
            with open(stdout_path, "w", encoding="utf-8") as handle:
                handle.write("hello stdout\n")

            with mock.patch("sys.stderr") as mocked_stderr:
                _print_job_logs("on-error", "ok", stdout_path, None)

            output = "".join(call.args[0] for call in mocked_stderr.write.call_args_list)
            self.assertEqual(output, "")


if __name__ == "__main__":
    unittest.main()
