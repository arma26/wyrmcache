import io
import importlib.metadata
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import yaml

from src.app import main
from src.config_loader import CLI_CONFIG_TYPES, load_config_file


class TestExecutableConfig(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="wyrmcache-cli-"))
        self.path = self.root / "executable config.yaml"

    def write_config(self, extra=""):
        self.path.write_text(
            "#!/usr/bin/env wyrmcache\n"
            f"workspace_root: {self.root / 'downloads'}\n"
            f"state_dir: {self.root / 'state'}\n"
            f"temp_dir: {self.root / 'tmp'}\n"
            + extra
            + "workspaces:\n"
            "  - name: first\n"
            "    enabled: false\n"
            "    jobs: []\n"
            "  - name: second\n"
            "    enabled: false\n"
            "    jobs: []\n",
            encoding="utf-8",
        )
        return str(self.path)

    def run_main(self, argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
            code = main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_config_path_is_the_only_argument(self):
        path = self.write_config()
        code, _, stderr = self.run_main([path])
        self.assertEqual(code, 0)
        self.assertIn("Workspace: first", stderr)
        self.assertIn("Workspace: second", stderr)

    def test_yaml_selects_workspace_and_cli_overrides_it(self):
        path = self.write_config("workspace: second\n")
        code, _, stderr = self.run_main([path])
        self.assertEqual(code, 0)
        self.assertNotIn("Workspace: first", stderr)
        self.assertIn("Workspace: second", stderr)
        code, _, stderr = self.run_main([path, "--workspace", "first"])
        self.assertEqual(code, 0)
        self.assertIn("Workspace: first", stderr)
        self.assertNotIn("Workspace: second", stderr)

    def test_yaml_runtime_options_reach_workspace(self):
        options = {
            "allow_multiple_prunes": True,
            "ignore_lockfile": True,
            "lock": True,
            "unlock": False,
            "debug_job_logs": "always",
            "yes": True,
            "post_import_delete": True,
        }
        path = self.write_config(yaml.safe_dump(options))
        with mock.patch("src.app._is_workspace_enabled", return_value=True), mock.patch(
            "src.app._run_workspace", return_value=0
        ) as run:
            code, _, _ = self.run_main([path])
        self.assertEqual(code, 0)
        args = run.call_args.args[2]
        for key, value in options.items():
            with self.subTest(key=key):
                self.assertEqual(getattr(args, key), value)

    def test_cli_can_disable_yaml_boolean(self):
        path = self.write_config("ignore_lockfile: true\n")
        with mock.patch("src.app._is_workspace_enabled", return_value=True), mock.patch(
            "src.app._run_workspace", return_value=0
        ) as run:
            code, _, _ = self.run_main([path, "--no-ignore-lockfile"])
        self.assertEqual(code, 0)
        self.assertFalse(run.call_args.args[2].ignore_lockfile)

    def test_yaml_mode_conflicts_fail_before_running(self):
        for settings in (
            "lock: true\nunlock: true\n",
            "lock: true\nimport_assets: [first, seed]\n",
            "unlock: true\nvalidate_downloads: downloads\n",
            "import_assets: [first, seed]\nvalidate_downloads: downloads\n",
        ):
            with self.subTest(settings=settings):
                path = self.write_config(settings)
                with mock.patch("src.app._run_workspace") as run:
                    code, _, stderr = self.run_main([path])
                self.assertEqual(code, 2)
                self.assertIn("Cannot use", stderr)
                run.assert_not_called()

    def test_yaml_import_options_reach_import_handler(self):
        path = self.write_config(
            'import_assets: [first, "seed directory"]\n'
            '"yes": true\npost_import_delete: true\n'
        )
        with mock.patch("src.app._import_workspace_assets", return_value=0) as run:
            code, _, _ = self.run_main([path])
        self.assertEqual(code, 0)
        self.assertEqual(run.call_args.args[1:], ("first", "seed directory"))
        self.assertEqual(run.call_args.kwargs, {"execute": True, "post_import_delete": True})

    def test_yaml_validation_runs_read_only_handler(self):
        path = self.write_config('validate_downloads: "download directory"\n')
        with mock.patch("src.app._validate_downloads", return_value=1) as validate:
            code, _, _ = self.run_main([path])
        self.assertEqual(code, 1)
        self.assertEqual(validate.call_args.args[0], "download directory")

    def test_yaml_documentation_actions(self):
        for key, expected in (
            ("help", "usage:"),
            ("version", importlib.metadata.version("wyrmcache")),
            ("man", "CLI manpage:"),
            ("man_config", "Config manpage:"),
            ("man_plugins", "Plugins manpage:"),
        ):
            with self.subTest(key=key):
                path = self.write_config(f"{key}: true\n")
                code, stdout, _ = self.run_main([path])
                self.assertEqual(code, 0)
                self.assertIn(expected, stdout)

    def test_cli_can_disable_yaml_help_and_version(self):
        for key in ("help", "version"):
            with self.subTest(key=key):
                path = self.write_config(f"{key}: true\n")
                code, _, stderr = self.run_main([path, f"--no-{key}"])
                self.assertEqual(code, 0)
                self.assertIn("Workspace: first", stderr)

    def test_all_cli_options_have_yaml_equivalents(self):
        parser_init = argparse.ArgumentParser.__init__
        parsers = []

        def capture_parser(parser, *args, **kwargs):
            parser_init(parser, *args, **kwargs)
            parsers.append(parser)

        with mock.patch.object(argparse.ArgumentParser, "__init__", capture_parser):
            with self.assertRaises(SystemExit) as error:
                self.run_main(["--help"])
        self.assertEqual(error.exception.code, 0)
        option_keys = {action.dest for action in parsers[0]._actions}
        self.assertEqual(option_keys - {"config", "config_path"}, set(CLI_CONFIG_TYPES))

    def test_yaml_option_values_use_global_environment(self):
        path = self.write_config("env:\n  SELECTED: second\nworkspace: ${SELECTED}\n")
        code, _, stderr = self.run_main([path])
        self.assertEqual(code, 0)
        self.assertIn("Workspace: second", stderr)
        self.assertNotIn("Workspace: first", stderr)

    def test_yaml_options_reject_invalid_types_and_choices(self):
        for settings in (
            'lock: "false"\n',
            'ignore_lockfile: 1\n',
            'workspace: [first]\n',
            'debug_job_logs: sometimes\n',
            'validate_downloads: false\n',
            'import_assets: first\n',
            'import_assets: [first]\n',
            'import_assets: [first, 42]\n',
            '"yes": "true"\n',
        ):
            with self.subTest(settings=settings):
                path = self.write_config(settings)
                with self.assertRaises(ValueError):
                    load_config_file(path)

    def test_unquoted_yaml_yes_is_supported(self):
        path = self.write_config("yes: true\n")
        self.assertIs(load_config_file(path)["yes"], True)

    def test_other_yaml_boolean_keys_do_not_approve_imports(self):
        for key in ("on", "true", "1"):
            with self.subTest(key=key):
                path = self.write_config(f"{key}: true\n")
                self.assertFalse(load_config_file(path).get("yes", False))

    def test_boolean_defaults_remain_false(self):
        path = self.write_config()
        with mock.patch("src.app._is_workspace_enabled", return_value=True), mock.patch(
            "src.app._run_workspace", return_value=0
        ) as run:
            code, _, _ = self.run_main([path])
        self.assertEqual(code, 0)
        for name in ("allow_multiple_prunes", "ignore_lockfile", "lock", "unlock", "yes", "post_import_delete"):
            with self.subTest(name=name):
                self.assertIs(getattr(run.call_args.args[2], name), False)

    @unittest.skipIf(os.name == "nt", "Unix shebang execution")
    def test_yaml_executes_via_shebang(self):
        path = self.write_config("workspace: second\n")
        self.path.chmod(0o700)
        # Use a console-entry-point shim, without requiring an installed wheel.
        import sys
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        command = bin_dir / "wyrmcache"
        command.write_text(
            f"#!{sys.executable}\nfrom src.app import main\nraise SystemExit(main())\n",
            encoding="utf-8",
        )
        command.chmod(0o700)
        env = {**os.environ, "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", "")}
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        result = subprocess.run([path], cwd=self.root, env=env, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Workspace: second", result.stderr)
        self.assertNotIn("Workspace: first", result.stderr)

    def test_positional_and_flag_config_are_rejected_together(self):
        path = self.write_config()
        with self.assertRaises(SystemExit) as error:
            self.run_main([path, "--config", path])
        self.assertEqual(error.exception.code, 2)
