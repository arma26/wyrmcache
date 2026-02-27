import argparse
import os
import sys
import sysconfig
from typing import Any

from .config_loader import load_config_file, normalize_config
from .core import PluginRegistry, run_job, run_typed_job
from .notifications import build_notification_sender
from .otel import init_otel, run_span_ids, start_span
from .plugins import register_plugins
from . import workspace_runtime


def _sync_runtime_bindings() -> None:
    workspace_runtime.run_job = run_job
    workspace_runtime.run_typed_job = run_typed_job
    workspace_runtime.register_plugins = register_plugins
    workspace_runtime.PluginRegistry = PluginRegistry
    workspace_runtime.build_notification_sender = build_notification_sender


def _colorize(text: str, color: str) -> str:
    return workspace_runtime._colorize(text, color)


def _is_workspace_enabled(config: dict[str, Any]) -> bool:
    return workspace_runtime._is_workspace_enabled(config)


def _print_disabled_workspace_jobs(workspace: dict[str, Any]) -> int:
    return workspace_runtime._print_disabled_workspace_jobs(workspace)


def _print_summary(total_changed: int, total_skipped: int, errors: int) -> None:
    workspace_runtime._print_summary(total_changed, total_skipped, errors)


def _print_job_logs(mode: str, status: str, stdout_log_path: Any, stderr_log_path: Any) -> None:
    workspace_runtime._print_job_logs(mode, status, stdout_log_path, stderr_log_path)


def _run_workspace(
    workspace: dict[str, Any],
    config: dict[str, Any],
    args: argparse.Namespace,
    tracer: Any | None = None,
) -> int:
    _sync_runtime_bindings()
    return workspace_runtime._run_workspace(workspace, config, args, tracer)


def _import_workspace_assets(config: dict[str, Any], workspace_name: str, source_dir: str) -> int:
    _sync_runtime_bindings()
    return workspace_runtime._import_workspace_assets(config, workspace_name, source_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wyrmcache with plugins")
    parser.add_argument(
        "--config", default="config.yaml", help="Path to config file"
    )
    parser.add_argument(
        "--allow-multiple-prunes",
        action="store_true",
        help="Allow pruning more than one version in a single run",
    )
    parser.add_argument(
        "--ignore-lockfile",
        action="store_true",
        help="Ignore an existing lockfile and run anyway",
    )
    parser.add_argument(
        "--lock",
        action="store_true",
        help="Create a manual lockfile and exit without running jobs",
    )
    parser.add_argument(
        "--unlock",
        action="store_true",
        help="Remove a manual lockfile and exit without running jobs",
    )
    parser.add_argument(
        "--debug-job-logs",
        choices=["off", "on-error", "always"],
        default="off",
        help="Print job stdout/stderr logs to stderr",
    )
    parser.add_argument(
        "--import-assets",
        nargs=2,
        metavar=("WORKSPACE", "SOURCE_DIR"),
        help="Seed a workspace epoch from existing files in SOURCE_DIR",
    )
    parser.add_argument(
        "--man",
        action="store_true",
        help="Show CLI manpage location and usage, then exit",
    )
    parser.add_argument(
        "--man-config",
        action="store_true",
        help="Show config manpage location and usage, then exit",
    )
    parser.add_argument(
        "--man-plugins",
        action="store_true",
        help="Show plugin manpage location and plugin docs path, then exit",
    )
    args = parser.parse_args(argv)
    if args.man or args.man_config or args.man_plugins:
        _print_manpage_help(
            show_cli=args.man,
            show_config=args.man_config,
            show_plugins=args.man_plugins,
        )
        return 0

    if args.lock and args.unlock:
        print(_colorize("Cannot use --lock and --unlock together", "red"), file=sys.stderr)
        return 2
    if args.import_assets and (args.lock or args.unlock):
        print(
            _colorize("Cannot use --import-assets with --lock or --unlock", "red"),
            file=sys.stderr,
        )
        return 2

    try:
        config = load_config_file(args.config)
    except ValueError as exc:
        print(_colorize(str(exc), "red"), file=sys.stderr)
        return 2
    if args.import_assets:
        workspace_name, source_dir = args.import_assets
        return _import_workspace_assets(config, workspace_name, source_dir)

    tracer = init_otel(config.get("otel", {}))

    exit_code = 0
    run_ids: tuple[str, str] | None = None
    with start_span(
        tracer,
        "wyrmcache.run",
        {
            "config.path": args.config,
            "workspace.count": len(config["workspaces"]),
        },
    ) as run_span:
        for workspace in config["workspaces"]:
            workspace_name = workspace.get("name", "workspace")
            if not _is_workspace_enabled(workspace):
                print(f"Workspace: {workspace_name}", file=sys.stderr)
                print(_colorize("Workspace disabled", "yellow"))
                skipped = _print_disabled_workspace_jobs(workspace)
                _print_summary(total_changed=0, total_skipped=skipped, errors=0)
                continue
            code = _run_workspace(workspace, config, args, tracer)
            if code > exit_code:
                exit_code = code
        if run_span is not None:
            run_span.set_attribute("run.exit_code", exit_code)
            run_ids = run_span_ids(run_span)
    if run_ids is not None:
        trace_id, _ = run_ids
        print(f"Trace ID: {trace_id}")
    return exit_code


def _print_manpage_help(show_cli: bool, show_config: bool, show_plugins: bool) -> None:
    data_root = sysconfig.get_path("data")
    if show_cli:
        cli_path = os.path.join(data_root, "share", "man", "man1", "wyrmcache.1")
        print("CLI manpage:")
        print(f"  man wyrmcache")
        print(f"  Installed path: {cli_path}")
    if show_config:
        config_path = os.path.join(data_root, "share", "man", "man5", "wyrmcache-config.5")
        print("Config manpage:")
        print("  man 5 wyrmcache-config")
        print(f"  Installed path: {config_path}")
    if show_plugins:
        plugin_path = os.path.join(data_root, "share", "man", "man7", "wyrmcache-plugins.7")
        plugin_docs_path = os.path.join(data_root, "share", "doc", "wyrmcache", "plugins")
        print("Plugins manpage:")
        print("  man 7 wyrmcache-plugins")
        print(f"  Installed path: {plugin_path}")
        print("Plugin markdown docs:")
        print(f"  Installed path: {plugin_docs_path}")
