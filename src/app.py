import argparse
import importlib.metadata
import os
import sys
import sysconfig
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from .config_loader import CLI_CONFIG_TYPES, load_config_file, normalize_config
from .core import PluginRegistry, iter_manifest_paths, run_job, run_typed_job, validate_manifest_file
from .job_types import job_type_for_config
from .notifications import build_notification_sender
from .otel import get_tracer, init_otel, run_span_ids, start_span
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


def _import_workspace_assets(
    config: dict[str, Any],
    workspace_name: str,
    source_dir: str,
    *,
    execute: bool,
    post_import_delete: bool,
) -> int:
    _sync_runtime_bindings()
    return workspace_runtime._import_workspace_assets(
        config,
        workspace_name,
        source_dir,
        execute=execute,
        post_import_delete=post_import_delete,
        tracer=get_tracer(),
    )


def _validate_downloads(download_dir: str, tracer: Any | None = None) -> int:
    if not os.path.isdir(download_dir):
        print(_colorize(f"Download dir not found: {download_dir}", "red"), file=sys.stderr)
        return 2

    with start_span(
        tracer,
        "wyrmcache.validate_downloads",
        {"validation.root": download_dir},
    ) as validate_span:
        if validate_span is not None:
            validate_span.set_attribute("validation.root", download_dir)
        manifest_paths = iter_manifest_paths(download_dir)
        max_workers = min(8, max(1, len(manifest_paths)))
        results: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [
                executor.submit(validate_manifest_file, path, download_dir)
                for path in manifest_paths
            ]
            for future in as_completed(futures):
                results.append(future.result())
        results.sort(key=lambda item: item["manifest_path"])
        counts = {
            "ok": 0,
            "missing": 0,
            "mismatch": 0,
            "malformed": 0,
        }
        for result in results:
            counts[result["status"]] += 1

        for result in results:
            print(
                f"{os.path.basename(result['manifest_path'])}: {result['status']} "
                f"({result.get('display_path', result.get('final_path', 'no final_path'))})"
            )
        print(
            "Summary: "
            f"ok={counts['ok']} "
            f"missing={counts['missing']} "
            f"mismatch={counts['mismatch']} "
            f"malformed={counts['malformed']}"
        )
        exit_code = 1 if counts["missing"] or counts["mismatch"] or counts["malformed"] else 0
        if validate_span is not None:
            validate_span.set_attribute("validation.manifest_count", len(manifest_paths))
            validate_span.set_attribute("validation.max_workers", max_workers)
            validate_span.set_attribute("validation.ok", counts["ok"])
            validate_span.set_attribute("validation.missing", counts["missing"])
            validate_span.set_attribute("validation.mismatch", counts["mismatch"])
            validate_span.set_attribute("validation.malformed", counts["malformed"])
            validate_span.set_attribute("validation.exit_code", exit_code)
        return exit_code


def _validate_destination_preflight(config: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    temp_root = config.get("temp_dir")
    if not temp_root:
        return errors

    temp_root_abs = os.path.abspath(str(temp_root))
    for workspace in config.get("workspaces", []):
        if not _is_workspace_enabled(workspace):
            continue
        workspace_name = str(workspace.get("name", "workspace"))
        output_dir = os.path.join(temp_root_abs, workspace_name)
        for field_name in ("trigger", "jobs"):
            for job in workspace.get(field_name, []):
                if not job.get("enabled", True):
                    continue
                job_type = job_type_for_config(job)
                if job_type not in {"copy", "move"}:
                    continue
                job_name = str(job.get("name", job_type))
                dest_prefix = str(job.get("dest_dir", ".")).strip() or "."
                try:
                    resolved = _resolve_preflight_dest_root(output_dir, dest_prefix)
                except ValueError as exc:
                    errors.append(
                        f"{workspace_name}/{job_name}: {exc}"
                    )
                    continue
                create_dest_dir = bool(job.get("create_dest_dir", False))
                if os.path.isabs(dest_prefix):
                    target = resolved if not create_dest_dir else os.path.dirname(resolved)
                else:
                    target = temp_root_abs
                if target is None:
                    errors.append(
                        f"{workspace_name}/{job_name}: destination unavailable "
                        f"(resolved={resolved}, dest_dir={dest_prefix})"
                    )
                    continue
                error = _validate_existing_directory(target)
                if error:
                    errors.append(
                        f"{workspace_name}/{job_name}: destination unavailable "
                        f"(resolved={resolved}, checked={target}): {error}"
                    )
    return errors


def _resolve_preflight_dest_root(output_dir: str, dest_prefix: str) -> str:
    output_dir_abs = os.path.abspath(output_dir)
    if os.path.isabs(dest_prefix):
        return os.path.abspath(dest_prefix)
    dest_root = os.path.abspath(os.path.join(output_dir_abs, dest_prefix))
    if os.path.commonpath([output_dir_abs, dest_root]) != output_dir_abs:
        raise ValueError(f"resolved destination escapes output_dir: {dest_prefix}")
    return dest_root


def _validate_existing_directory(path: str) -> str | None:
    if not os.path.exists(path):
        return f"path does not exist: {path}"
    if not os.path.isdir(path):
        return f"path is not a directory: {path}"
    if not os.access(path, os.W_OK | os.X_OK):
        return f"path is not writable/executable: {path}"
    return None


def main(argv: list[str] | None = None) -> int:
    try:
        _version = importlib.metadata.version("wyrmcache")
    except importlib.metadata.PackageNotFoundError:
        _version = "unknown"
    parser = argparse.ArgumentParser(description=f"Wyrmcache {_version} — lean downloader with plugin architecture")
    parser.add_argument("config_path", nargs="?", metavar="CONFIG", help="Path to config file")
    parser.add_argument(
        "--config", help="Path to config file (default: config.yaml)"
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {_version}"
    )
    parser.add_argument("--no-help", dest="help", action="store_false", help="Override help: true in YAML")
    parser.add_argument("--no-version", dest="version", action="store_false", help="Override version: true in YAML")
    parser.add_argument(
        "--allow-multiple-prunes",
        action=argparse.BooleanOptionalAction,
        help="Allow pruning more than one version in a single run",
    )
    parser.add_argument(
        "--ignore-lockfile",
        action=argparse.BooleanOptionalAction,
        help="Ignore an existing lockfile and run anyway",
    )
    parser.add_argument(
        "--lock",
        action=argparse.BooleanOptionalAction,
        help="Create a manual lockfile and exit without running jobs",
    )
    parser.add_argument(
        "--unlock",
        action=argparse.BooleanOptionalAction,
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
        "--validate-downloads",
        metavar="DOWNLOAD_DIR",
        help="Validate downloaded files against manifest content hashes",
    )
    parser.add_argument(
        "--yes",
        action=argparse.BooleanOptionalAction,
        help="Execute destructive or state-changing import actions without dry-run preview",
    )
    parser.add_argument(
        "--post-import-delete",
        action=argparse.BooleanOptionalAction,
        help="Remove successfully imported source files after an approved import run",
    )
    parser.add_argument(
        "--man",
        action=argparse.BooleanOptionalAction,
        help="Show CLI manpage location and usage, then exit",
    )
    parser.add_argument(
        "--man-config",
        action=argparse.BooleanOptionalAction,
        help="Show config manpage location and usage, then exit",
    )
    parser.add_argument(
        "--man-plugins",
        action=argparse.BooleanOptionalAction,
        help="Show plugin manpage location and plugin docs path, then exit",
    )
    parser.add_argument(
        "--workspace",
        metavar="WORKSPACE",
        help="Run only the named workspace",
    )
    parser.set_defaults(**{
        key: False for key, value_type in CLI_CONFIG_TYPES.items() if value_type is bool
    })
    args = parser.parse_args(argv)
    if args.config_path is not None and args.config is not None:
        parser.error("Use either CONFIG or --config, not both")
    args.config = args.config or args.config_path or "config.yaml"
    if args.man or args.man_config or args.man_plugins:
        _print_manpage_help(
            show_cli=args.man,
            show_config=args.man_config,
            show_plugins=args.man_plugins,
        )
        return 0

    config = None
    if os.path.exists(args.config) or not args.validate_downloads:
        try:
            config = load_config_file(args.config)
        except ValueError as exc:
            print(_colorize(str(exc), "red"), file=sys.stderr)
            return 2
        config_path = args.config
        # argparse only replaces namespace values for options explicitly supplied.
        args = parser.parse_args(
            argv,
            namespace=argparse.Namespace(**{
                key: config[key] for key in CLI_CONFIG_TYPES if key in config
            }),
        )
        args.config = config_path
        if getattr(args, "help", False):
            parser.print_help()
            return 0
        if getattr(args, "version", False):
            print(f"{parser.prog} {_version}")
            return 0
        if args.man or args.man_config or args.man_plugins:
            _print_manpage_help(args.man, args.man_config, args.man_plugins)
            return 0

    if args.lock and args.unlock:
        print(_colorize("Cannot use --lock and --unlock together", "red"), file=sys.stderr)
        return 2
    if args.import_assets and (args.lock or args.unlock or args.validate_downloads):
        print(
            _colorize(
                "Cannot use --import-assets with --lock, --unlock, or --validate-downloads",
                "red",
            ),
            file=sys.stderr,
        )
        return 2
    if args.validate_downloads and (args.lock or args.unlock):
        print(
            _colorize("Cannot use --validate-downloads with --lock or --unlock", "red"),
            file=sys.stderr,
        )
        return 2
    if args.validate_downloads:
        tracer = init_otel(config.get("otel", {})) if config is not None else None
        return _validate_downloads(args.validate_downloads, tracer)
    assert config is not None
    tracer = init_otel(config.get("otel", {}))
    destination_errors = _validate_destination_preflight(config)
    if destination_errors:
        print(_colorize("Destination preflight failed:", "red"), file=sys.stderr)
        for error in destination_errors:
            print(_colorize(f"- {error}", "red"), file=sys.stderr)
        return 2
    if args.import_assets:
        workspace_name, source_dir = args.import_assets
        return _import_workspace_assets(
            config,
            workspace_name,
            source_dir,
            execute=args.yes,
            post_import_delete=args.post_import_delete,
        )

    if args.workspace:
        available = [str(w.get("name", "")) for w in config.get("workspaces", [])]
        if args.workspace not in available:
            names = ", ".join(available) if available else "(none)"
            print(
                _colorize(
                    f"Unknown workspace: '{args.workspace}'. Available: {names}",
                    "red",
                ),
                file=sys.stderr,
            )
            return 2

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
            if args.workspace and workspace.get("name") != args.workspace:
                continue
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
