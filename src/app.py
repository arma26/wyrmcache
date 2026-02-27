import argparse
import errno
import glob
import hashlib
import os
import re
import shutil
import sys
import sysconfig
import time
from typing import Any, Dict, List
import atexit

from .core import PluginRegistry, StateStore, job_key_for_config, run_job
from .config_loader import load_config_file, normalize_config
from .notifications import (
    AppriseNotificationPlugin,
    NotificationQueue,
    build_notification_sender,
)
from .otel import (
    init_otel,
    mark_span_error,
    run_span_ids,
    start_span,
)
from .plugins import register_plugins


def _is_job_enabled(config: Dict[str, Any]) -> bool:
    return config.get("enabled", True)


def _is_workspace_enabled(config: Dict[str, Any]) -> bool:
    return config.get("enabled", True)


def _print_summary(total_changed: int, total_skipped: int, errors: int) -> None:
    summary_parts = [
        "Summary:",
        _colorize(f"downloaded={total_changed}", "green") if total_changed else "downloaded=0",
        _colorize(f"skipped={total_skipped}", "yellow") if total_skipped else "skipped=0",
        _colorize(f"errors={errors}", "red") if errors else "errors=0",
    ]
    print(" ".join(summary_parts))


def _print_job_table_header(jobs: List[Dict[str, Any]]) -> tuple[int, int, int, int]:
    name_width = max(
        len("job"),
        max((len(job.get("name", job.get("plugin", "job"))) for job in jobs), default=3),
    ) + 1
    plugin_width = max(
        len("plugin"),
        max((len(job.get("plugin", "")) for job in jobs), default=6),
    ) + 1
    status_width = max(len("status"), len("error"), len("skipped")) + 1
    updated_width = max(len("updated"), len("False")) + 1
    header = (
        f"{'job'.ljust(name_width)} "
        f"{'plugin'.ljust(plugin_width)} "
        f"{'status'.ljust(status_width)} "
        f"{'updated'.ljust(updated_width)} "
        "message"
    )
    print(header)
    return name_width, plugin_width, status_width, updated_width


def _print_disabled_workspace_jobs(workspace: Dict[str, Any]) -> int:
    jobs = workspace.get("jobs", [])
    print(f"Jobs: {len(jobs)}", file=sys.stderr)
    name_width, plugin_width, status_width, updated_width = _print_job_table_header(jobs)
    skipped = 0
    for job in jobs:
        name = job.get("name", job.get("plugin", "job"))
        plugin_name = job.get("plugin", "")
        message = _colorize("Job disabled", "yellow")
        print(
            f"{name.ljust(name_width)} "
            f"{plugin_name.ljust(plugin_width)} "
            f"{'skipped'.ljust(status_width)} "
            f"{'False'.ljust(updated_width)} "
            f"{message}"
        )
        skipped += 1
    return skipped


def _execute_workspace_jobs(
    jobs: List[Dict[str, Any]],
    *,
    workspace_name: str,
    run_stage_dir: str,
    temp_root: str,
    log_root: str,
    error_log_path: str,
    state: StateStore,
    registry: PluginRegistry,
    notification_queue: NotificationQueue,
    args: argparse.Namespace,
    tracer: Any | None,
    name_width: int,
    plugin_width: int,
    status_width: int,
    updated_width: int,
) -> tuple[int, int, int, bool]:
    errors = 0
    total_changed = 0
    total_skipped = 0
    any_updated = False
    for job in jobs:
        job_config = dict(job)
        job_config["temp_root"] = os.path.join(temp_root, ".tmp")
        job_config["output_dir"] = run_stage_dir
        job_config["keep_versions"] = None
        job_config["use_epoch_dirs"] = False
        job_name = job_config.get("name", job_config.get("plugin", "job"))
        job_config["stdout_log_path"] = os.path.join(log_root, f"{job_name}.stdout.log")
        job_config["stderr_log_path"] = os.path.join(log_root, f"{job_name}.stderr.log")
        name = job_name
        if not _is_job_enabled(job):
            message = _colorize("Job disabled", "yellow")
            plugin_name = job.get("plugin", "")
            print(
                f"{name.ljust(name_width)} "
                f"{plugin_name.ljust(plugin_width)} "
                f"{'skipped'.ljust(status_width)} "
                f"{'False'.ljust(updated_width)} "
                f"{message}"
            )
            total_skipped += 1
            continue
        plugin_name = job.get("plugin")
        if not plugin_name:
            print(_colorize(f"Job missing plugin: {name}", "red"), file=sys.stderr)
            errors += 1
            continue
        with start_span(
            tracer,
            "wyrmcache.job",
            {
                "workspace.name": workspace_name,
                "job.name": name,
                "job.plugin": plugin_name,
            },
        ) as job_span:
            failed_retry = int(job_config.get("failed_retry", 0))
            attempt = 0
            try:
                plugin = registry.get(plugin_name)
                job_key = job_key_for_config(job_config)
                plugin_state = state.get_plugin_state(plugin_name)
                previous_outcome = plugin_state.get("last_outcome", {}).get(job_key)
                while True:
                    try:
                        result = run_job(plugin, job_config, state, run_stage_dir)
                        break
                    except Exception:
                        if attempt >= failed_retry:
                            raise
                        attempt += 1
                        print(
                            _colorize(
                                f"Retrying job after failure ({attempt}/{failed_retry})",
                                "yellow",
                            ),
                            file=sys.stderr,
                        )
                message = result.message
                if result.updated:
                    message = _colorize(message, "green")
                elif result.skipped:
                    message = _colorize(message, "yellow")
                print(
                    f"{name.ljust(name_width)} "
                    f"{plugin_name.ljust(plugin_width)} "
                    f"{'ok'.ljust(status_width)} "
                    f"{str(result.updated).ljust(updated_width)} "
                    f"{message}"
                )
                _print_job_logs(
                    args.debug_job_logs,
                    "ok",
                    job_config.get("stdout_log_path"),
                    job_config.get("stderr_log_path"),
                )
                if result.updated:
                    any_updated = True
                total_changed += result.changed
                total_skipped += result.skipped
                plugin_state.setdefault("last_outcome", {})[job_key] = "ok"
                transition = _status_transition(previous_outcome, "ok")
                state.save()
                notification_queue.enqueue(
                    job_config,
                    result=result,
                    error=None,
                    transition=transition,
                )
                if job_span is not None:
                    job_span.set_attribute("job.updated", result.updated)
                    job_span.set_attribute("job.skipped", result.skipped)
                    job_span.set_attribute("job.changed", result.changed)
                    job_span.set_attribute("job.retry_count", attempt)
            except Exception as exc:
                if job_span is not None:
                    mark_span_error(job_span, exc)
                    job_span.set_attribute("job.retry_count", attempt)
                error_text = _colorize(str(exc), "red")
                print(
                    f"{name.ljust(name_width)} "
                    f"{(plugin_name or '').ljust(plugin_width)} "
                    f"{'error'.ljust(status_width)} "
                    f"{'False'.ljust(updated_width)} "
                    f"{error_text}",
                    file=sys.stderr,
                )
                if job.get("frequency"):
                    job_key = job_key_for_config(job_config)
                    plugin_state = state.get_plugin_state(plugin_name)
                    plugin_state.setdefault("last_status", {})[job_key] = "error"
                    plugin_state.setdefault("last_run", {})[job_key] = time.time()
                else:
                    job_key = job_key_for_config(job_config)
                    plugin_state = state.get_plugin_state(plugin_name)
                previous_outcome = plugin_state.get("last_outcome", {}).get(job_key)
                plugin_state.setdefault("last_outcome", {})[job_key] = "error"
                transition = _status_transition(previous_outcome, "error")
                with open(error_log_path, "a", encoding="utf-8") as handle:
                    handle.write(
                        f"job={name} plugin={plugin_name} status=error error={exc}\n"
                    )
                _print_job_logs(
                    args.debug_job_logs,
                    "error",
                    job_config.get("stdout_log_path"),
                    job_config.get("stderr_log_path"),
                )
                state.save()
                notification_queue.enqueue(
                    job_config,
                    result=None,
                    error=exc,
                    transition=transition,
                )
                errors += 1
    return errors, total_changed, total_skipped, any_updated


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


def _run_workspace(
    workspace: Dict[str, Any],
    config: Dict[str, Any],
    args: argparse.Namespace,
    tracer: Any | None = None,
) -> int:
    workspace_name = workspace.get("name", "workspace")
    print(f"Workspace: {workspace_name}", file=sys.stderr)
    with start_span(
        tracer,
        "wyrmcache.workspace",
        {"workspace.name": workspace_name},
    ) as workspace_span:
        try:
            return _run_workspace_inner(
                workspace,
                config,
                args,
                workspace_name,
                tracer,
                workspace_span,
            )
        except Exception as exc:
            if workspace_span is not None:
                mark_span_error(workspace_span, exc)
            raise


def _run_workspace_inner(
    workspace: Dict[str, Any],
    config: Dict[str, Any],
    args: argparse.Namespace,
    workspace_name: str,
    tracer: Any | None,
    workspace_span: Any,
) -> int:

    workspace_root = config.get("workspace_root")
    if not workspace_root:
        print(_colorize("Config missing workspace_root", "red"), file=sys.stderr)
        return 2
    state_root = config.get("state_dir")
    if not state_root:
        print(_colorize("Config missing state_dir", "red"), file=sys.stderr)
        return 2
    temp_root_base = config.get("temp_dir")
    if not temp_root_base:
        print(_colorize("Config missing temp_dir", "red"), file=sys.stderr)
        return 2

    workspace_base = os.path.join(workspace_root, workspace_name)
    run_stage_dir = os.path.join(temp_root_base, workspace_name)
    state_dir = os.path.join(state_root, workspace_name)
    temp_root = run_stage_dir
    log_root = os.path.join(run_stage_dir, "logs")
    error_log_path = os.path.join(log_root, "errors.log")
    if os.path.exists(run_stage_dir):
        shutil.rmtree(run_stage_dir, ignore_errors=True)
    os.makedirs(log_root, exist_ok=True)

    if args.allow_multiple_prunes:
        for job in workspace.get("jobs", []):
            if "allow_multiple_prunes" not in job:
                job["allow_multiple_prunes"] = True

    lock_path = os.path.join(state_dir, "wyrmcache.lock")

    if args.lock:
        os.makedirs(state_dir, exist_ok=True)
        if os.path.exists(lock_path):
            existing = _read_lockfile(lock_path)
            if existing == "manual":
                print(f"Manual lockfile already exists: {lock_path}", file=sys.stderr)
                return 0
            print(_colorize(f"Lockfile already exists: {lock_path}", "red"), file=sys.stderr)
            return 2
        with open(lock_path, "w", encoding="utf-8") as handle:
            handle.write("manual")
        print(f"Created manual lockfile: {lock_path}", file=sys.stderr)
        return 0
    if args.unlock:
        if not os.path.exists(lock_path):
            print(_colorize(f"Lockfile not found: {lock_path}", "red"), file=sys.stderr)
            return 2
        existing = _read_lockfile(lock_path)
        if existing != "manual":
            print(
                _colorize(
                    f"Refusing to unlock non-manual lockfile: {lock_path}",
                    "red",
                ),
                file=sys.stderr,
            )
            return 2
        os.remove(lock_path)
        print(f"Removed manual lockfile: {lock_path}", file=sys.stderr)
        return 0
    if not args.ignore_lockfile:
        try:
            os.makedirs(state_dir, exist_ok=True)
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(str(os.getpid()))
        except FileExistsError:
            existing = _read_lockfile(lock_path)
            if existing == "manual":
                message = f"Manual lockfile present: {lock_path} (skipping run)"
                print(_colorize(message, "yellow"), file=sys.stderr)
                print(message)
                return 0
            message = f"Lockfile exists: {lock_path} (use --ignore-lockfile to override)"
            print(_colorize(message, "red"), file=sys.stderr)
            print(message)
            return 2
        atexit.register(_release_lock, lock_path)

    print(f"Workspace dir: {workspace_base}", file=sys.stderr)
    print(f"Staging dir: {run_stage_dir}", file=sys.stderr)
    print(f"State dir: {state_dir}", file=sys.stderr)
    print(f"Temp dir: {temp_root}", file=sys.stderr)
    print(f"Logs dir: {log_root}", file=sys.stderr)

    state = StateStore(os.path.join(state_dir, "state.json"))
    state.load()

    registry = PluginRegistry()
    register_plugins(registry)

    errors = 0
    total_changed = 0
    total_skipped = 0
    notification_queue = NotificationQueue()
    notification_plugin = AppriseNotificationPlugin(build_notification_sender)

    triggers = workspace.get("trigger", [])
    jobs = workspace.get("jobs", [])
    artifacts = workspace.get("artifacts", [])
    if triggers:
        print(f"Triggers: {len(triggers)}", file=sys.stderr)
        trigger_name_width, trigger_plugin_width, trigger_status_width, trigger_updated_width = _print_job_table_header(triggers)
        trigger_errors, trigger_changed, trigger_skipped, trigger_active = _execute_workspace_jobs(
            triggers,
            workspace_name=workspace_name,
            run_stage_dir=run_stage_dir,
            temp_root=temp_root,
            log_root=log_root,
            error_log_path=error_log_path,
            state=state,
            registry=registry,
            notification_queue=notification_queue,
            args=args,
            tracer=tracer,
            name_width=trigger_name_width,
            plugin_width=trigger_plugin_width,
            status_width=trigger_status_width,
            updated_width=trigger_updated_width,
        )
        errors += trigger_errors
        total_changed += trigger_changed
        total_skipped += trigger_skipped
        if errors:
            print("Trigger errors; skipping workspace jobs.")
            print(f"Jobs: {len(jobs)}", file=sys.stderr)
            name_width, plugin_width, status_width, updated_width = _print_job_table_header(jobs)
            for job in jobs:
                name = job.get("name", job.get("plugin", "job"))
                plugin_name = job.get("plugin", "")
                message = _colorize("Skipped by trigger error", "yellow")
                print(
                    f"{name.ljust(name_width)} "
                    f"{plugin_name.ljust(plugin_width)} "
                    f"{'skipped'.ljust(status_width)} "
                    f"{'False'.ljust(updated_width)} "
                    f"{message}"
                )
                total_skipped += 1
            jobs = []
        if errors == 0 and not trigger_active:
            print("No trigger activity; skipping workspace jobs.")
            print(f"Jobs: {len(jobs)}", file=sys.stderr)
            name_width, plugin_width, status_width, updated_width = _print_job_table_header(jobs)
            for job in jobs:
                name = job.get("name", job.get("plugin", "job"))
                plugin_name = job.get("plugin", "")
                message = _colorize("Skipped by trigger", "yellow")
                print(
                    f"{name.ljust(name_width)} "
                    f"{plugin_name.ljust(plugin_width)} "
                    f"{'skipped'.ljust(status_width)} "
                    f"{'False'.ljust(updated_width)} "
                    f"{message}"
                )
                total_skipped += 1
            _print_summary(total_changed, total_skipped, errors)
            try:
                notification_plugin.send(notification_queue)
            except Exception as exc:
                print(_colorize(f"Notification error: {exc}", "red"), file=sys.stderr)
            if workspace_span is not None:
                workspace_span.set_attribute("workspace.trigger_active", False)
                workspace_span.set_attribute("workspace.exit_code", 0)
                workspace_span.set_attribute("workspace.errors", errors)
                workspace_span.set_attribute("workspace.downloaded", total_changed)
                workspace_span.set_attribute("workspace.skipped", total_skipped)
            shutil.rmtree(run_stage_dir, ignore_errors=True)
            return 0
    print(f"Jobs: {len(jobs)}", file=sys.stderr)
    name_width, plugin_width, status_width, updated_width = _print_job_table_header(jobs)
    job_errors, job_changed, job_skipped, _ = _execute_workspace_jobs(
        jobs,
        workspace_name=workspace_name,
        run_stage_dir=run_stage_dir,
        temp_root=temp_root,
        log_root=log_root,
        error_log_path=error_log_path,
        state=state,
        registry=registry,
        notification_queue=notification_queue,
        args=args,
        tracer=tracer,
        name_width=name_width,
        plugin_width=plugin_width,
        status_width=status_width,
        updated_width=updated_width,
    )
    errors += job_errors
    total_changed += job_changed
    total_skipped += job_skipped

    _print_summary(total_changed, total_skipped, errors)

    try:
        notification_plugin.send(notification_queue)
    except Exception as exc:
        print(_colorize(f"Notification error: {exc}", "red"), file=sys.stderr)

    try:
        if errors:
            if _workspace_keep_failed_builds(workspace, config):
                failed_dir = _archive_failed_workspace(run_stage_dir, workspace_base)
                print(f"Preserved failed workspace in: {failed_dir}")
                if workspace_span is not None:
                    workspace_span.set_attribute("workspace.failed_preserved", True)
            if workspace_span is not None:
                workspace_span.set_attribute("workspace.exit_code", 1)
            return 1

        if total_changed == 0:
            print("No resources updated; skipping promotion.")
            if workspace_span is not None:
                workspace_span.set_attribute("workspace.exit_code", 0)
            return 0

        latest_epoch_dir = _latest_epoch_dir(workspace_base)
        should_promote = _artifacts_changed(
            run_stage_dir,
            latest_epoch_dir,
            artifacts,
        )
        if not should_promote:
            print("No artifact changes; skipping promotion.")
            if workspace_span is not None:
                workspace_span.set_attribute("workspace.exit_code", 0)
            return 0

        run_epoch = _next_epoch_dir(workspace_base)
        target_epoch_dir = os.path.join(workspace_base, run_epoch)
        shutil.rmtree(os.path.join(run_stage_dir, ".tmp"), ignore_errors=True)
        _promote_workspace(run_stage_dir, target_epoch_dir)
        print(f"Promoted workspace epoch: {target_epoch_dir}")
        if workspace_span is not None:
            workspace_span.set_attribute("workspace.exit_code", 0)
            workspace_span.set_attribute("workspace.promoted", True)
        return 0
    finally:
        if workspace_span is not None:
            workspace_span.set_attribute("workspace.errors", errors)
            workspace_span.set_attribute("workspace.downloaded", total_changed)
            workspace_span.set_attribute("workspace.skipped", total_skipped)
        shutil.rmtree(run_stage_dir, ignore_errors=True)


def _next_epoch_dir(parent: str) -> str:
    epoch = int(time.time())
    while True:
        candidate = os.path.join(parent, str(epoch))
        if not os.path.exists(candidate):
            return str(epoch)
        epoch += 1


def _latest_epoch_dir(parent: str) -> str | None:
    if not os.path.isdir(parent):
        return None
    epochs = [name for name in os.listdir(parent) if name.isdigit()]
    if not epochs:
        return None
    latest = max(int(name) for name in epochs)
    candidate = os.path.join(parent, str(latest))
    if os.path.isdir(candidate):
        return candidate
    return None


def _artifacts_changed(
    staged_root: str,
    latest_root: str | None,
    artifacts: List[str],
) -> bool:
    if not artifacts:
        return True
    staged_hashes = _hash_artifacts(staged_root, artifacts)
    if not staged_hashes:
        raise RuntimeError("No artifacts matched configured workspace globs")
    if latest_root is None:
        return True
    latest_hashes = _hash_artifacts(latest_root, artifacts)
    return staged_hashes != latest_hashes


def _hash_artifacts(root: str, artifacts: List[str]) -> Dict[str, str]:
    files: Dict[str, str] = {}
    for pattern in artifacts:
        matches = glob.glob(os.path.join(root, pattern), recursive=True)
        for path in matches:
            if not os.path.isfile(path):
                continue
            relpath = os.path.relpath(path, root)
            files[relpath] = _md5sum(path)
    return dict(sorted(files.items()))


def _md5sum(path: str) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 64), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _print_job_logs(
    mode: str,
    status: str,
    stdout_log_path: Any,
    stderr_log_path: Any,
) -> None:
    if mode == "off":
        return
    if mode == "on-error" and status != "error":
        return
    paths = [
        ("stdout", stdout_log_path),
        ("stderr", stderr_log_path),
    ]
    for label, path in paths:
        if not path:
            continue
        print(f"--- job {label} log: {path}", file=sys.stderr)
        if not os.path.exists(path):
            print("(missing)", file=sys.stderr)
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                content = handle.read().rstrip()
        except OSError as exc:
            print(f"(failed to read: {exc})", file=sys.stderr)
            continue
        if content:
            print(content, file=sys.stderr)
        else:
            print("(empty)", file=sys.stderr)


def _promote_workspace(staged_root: str, target_root: str) -> None:
    os.makedirs(os.path.dirname(target_root), exist_ok=True)
    try:
        os.replace(staged_root, target_root)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.move(staged_root, target_root)


def _import_workspace_assets(
    config: Dict[str, Any],
    workspace_name: str,
    source_dir: str,
) -> int:
    workspace = _find_workspace(config.get("workspaces", []), workspace_name)
    if workspace is None:
        print(_colorize(f"Workspace not found: {workspace_name}", "red"), file=sys.stderr)
        return 2
    if not os.path.isdir(source_dir):
        print(_colorize(f"Import source dir not found: {source_dir}", "red"), file=sys.stderr)
        return 2

    workspace_root = config.get("workspace_root")
    temp_root = config.get("temp_dir")
    if not workspace_root or not temp_root:
        print(_colorize("Config missing workspace_root or temp_dir", "red"), file=sys.stderr)
        return 2

    workspace_base = os.path.join(workspace_root, workspace_name)
    stage_name = f"import-{int(time.time())}"
    run_stage_dir = os.path.join(temp_root, workspace_name, stage_name)
    if os.path.exists(run_stage_dir):
        shutil.rmtree(run_stage_dir, ignore_errors=True)
    os.makedirs(run_stage_dir, exist_ok=True)

    artifacts = workspace.get("artifacts", [])
    asset_patterns = _collect_job_asset_patterns(workspace)
    artifact_matches = _collect_artifact_matches(source_dir, artifacts)
    imported = 0
    skipped = 0
    try:
        for relpath in _iter_relative_files(source_dir):
            if not _matches_import_filters(
                relpath,
                artifact_matches,
                asset_patterns,
            ):
                skipped += 1
                continue
            src_path = os.path.join(source_dir, relpath)
            dest_path = os.path.join(run_stage_dir, relpath)
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            shutil.copy2(src_path, dest_path)
            imported += 1

        print(f"Workspace: {workspace_name}", file=sys.stderr)
        if imported == 0:
            print(_colorize("No matching assets to import", "yellow"))
            print(f"Summary: imported=0 skipped={skipped} errors=0")
            return 0

        latest_epoch_dir = _latest_epoch_dir(workspace_base)
        should_promote = _artifacts_changed(
            run_stage_dir,
            latest_epoch_dir,
            artifacts,
        )
        if not should_promote:
            print("No artifact changes; skipping promotion.")
            print(f"Summary: imported={imported} skipped={skipped} errors=0")
            return 0

        run_epoch = _next_epoch_dir(workspace_base)
        target_epoch_dir = os.path.join(workspace_base, run_epoch)
        _promote_workspace(run_stage_dir, target_epoch_dir)
        print(f"Imported workspace epoch: {target_epoch_dir}")
        print(f"Summary: imported={imported} skipped={skipped} errors=0")
        return 0
    finally:
        shutil.rmtree(run_stage_dir, ignore_errors=True)


def _find_workspace(workspaces: List[Dict[str, Any]], name: str) -> Dict[str, Any] | None:
    for workspace in workspaces:
        if workspace.get("name") == name:
            return workspace
    return None


def _iter_relative_files(root: str) -> List[str]:
    files: List[str] = []
    for dirpath, _, filenames in os.walk(root):
        for filename in filenames:
            absolute_path = os.path.join(dirpath, filename)
            if not os.path.isfile(absolute_path):
                continue
            relpath = os.path.relpath(absolute_path, root)
            files.append(relpath)
    return sorted(files)


def _collect_job_asset_patterns(workspace: Dict[str, Any]) -> List[re.Pattern[str]]:
    patterns: List[re.Pattern[str]] = []
    for job in workspace.get("jobs", []):
        raw = job.get("asset_regex")
        if raw is None:
            continue
        values: List[str]
        if isinstance(raw, str):
            values = [raw]
        elif isinstance(raw, list) and all(isinstance(item, str) for item in raw):
            values = raw
        else:
            raise ValueError(
                "Job asset_regex must be a string or list of strings when provided"
            )
        for value in values:
            patterns.append(re.compile(value))
    return patterns


def _matches_import_filters(
    relpath: str,
    artifact_matches: set[str],
    asset_patterns: List[re.Pattern[str]],
) -> bool:
    relpath_posix = relpath.replace(os.sep, "/")
    name = os.path.basename(relpath_posix)
    if artifact_matches and relpath_posix not in artifact_matches:
        return False
    if asset_patterns:
        if not any(pattern.search(name) or pattern.search(relpath_posix) for pattern in asset_patterns):
            return False
    return True


def _collect_artifact_matches(root: str, artifacts: List[str]) -> set[str]:
    if not artifacts:
        return set()
    matches: set[str] = set()
    for pattern in artifacts:
        for path in glob.glob(os.path.join(root, pattern), recursive=True):
            if not os.path.isfile(path):
                continue
            relpath = os.path.relpath(path, root).replace(os.sep, "/")
            matches.add(relpath)
    return matches


def _archive_failed_workspace(staged_root: str, workspace_root: str) -> str:
    failed_root = os.path.join(workspace_root, "failed")
    os.makedirs(failed_root, exist_ok=True)
    failed_epoch = _next_epoch_dir(failed_root)
    failed_target = os.path.join(failed_root, failed_epoch)
    _promote_workspace(staged_root, failed_target)
    return failed_target


def _workspace_keep_failed_builds(workspace: Dict[str, Any], config: Dict[str, Any]) -> bool:
    if "keep_failed_builds" in workspace:
        return bool(workspace.get("keep_failed_builds"))
    return bool(config.get("keep_failed_builds", False))


def _release_lock(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        return


def _read_lockfile(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _colorize(text: str, color: str) -> str:
    colors = {
        "red": "\x1b[31m",
        "green": "\x1b[32m",
        "yellow": "\x1b[33m",
    }
    reset = "\x1b[0m"
    prefix = colors.get(color)
    if not prefix:
        return text
    return f"{prefix}{text}{reset}"


def _status_transition(previous: Any, current: str) -> str | None:
    if previous == "error" and current == "ok":
        return "failed_to_passing"
    return None
