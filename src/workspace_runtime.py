import argparse
import atexit
import os
import shutil
import sys
import time
from typing import Any, Dict, List

from .core import (
    LocalImportCandidate,
    PlannedImportResource,
    PluginRegistry,
    PluginResult,
    StateStore,
    job_key_for_config,
    resolve_job_config,
    run_imported_resource,
    run_typed_job,
)
from .job_types import is_core_action_type, job_name_for_config, job_type_for_config
from .notifications import (
    AppriseNotificationPlugin,
    NotificationQueue,
    build_notification_sender,
)
from .otel import mark_span_error, start_span
from .plugins import register_plugins
from .plugins.file_repo_latest_plugin import _plan_import_resources as _plan_file_repo_imports
from .plugins.github_release_plugin import _plan_import_resources as _plan_github_imports
from .workspace_reporting import (
    _print_disabled_workspace_jobs,
    _print_job_table_header,
    _print_summary,
)
from .workspace_helpers import (
    _archive_failed_workspace,
    _artifacts_changed,
    _colorize,
    _find_workspace,
    _iter_relative_files,
    _latest_epoch_dir,
    _next_epoch_dir,
    _print_job_logs,
    _promote_workspace,
    _read_lockfile,
    _release_lock,
    _status_transition,
    _workspace_keep_failed_builds,
)


def _is_job_enabled(config: Dict[str, Any]) -> bool:
    return config.get("enabled", True)


def _is_workspace_enabled(config: Dict[str, Any]) -> bool:
    return config.get("enabled", True)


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
        job_config, name = _prepare_workspace_job_config(
            job,
            run_stage_dir=run_stage_dir,
            temp_root=temp_root,
            log_root=log_root,
        )
        if not _is_job_enabled(job):
            _print_disabled_job_row(
                name=name,
                plugin_name=job_type_for_config(job) or "",
                name_width=name_width,
                plugin_width=plugin_width,
                status_width=status_width,
                updated_width=updated_width,
            )
            total_skipped += 1
            continue
        plugin_name = job_type_for_config(job)
        if not plugin_name:
            print(_colorize(f"Job missing type: {name}", "red"), file=sys.stderr)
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
            plugin_state: Dict[str, Any] | None = None
            job_key: str | None = None
            previous_outcome: Any = None
            try:
                (
                    result,
                    attempt,
                    plugin_state,
                    job_key,
                    previous_outcome,
                ) = _run_job_with_retries(
                    plugin_name=plugin_name,
                    registry=registry,
                    job_config=job_config,
                    state=state,
                    run_stage_dir=run_stage_dir,
                    failed_retry=failed_retry,
                )
                changed, skipped, updated = _record_job_success(
                    result=result,
                    attempt=attempt,
                    previous_outcome=previous_outcome,
                    job_key=job_key,
                    plugin_state=plugin_state,
                    state=state,
                    notification_queue=notification_queue,
                    job_config=job_config,
                    name=name,
                    plugin_name=plugin_name,
                    name_width=name_width,
                    plugin_width=plugin_width,
                    status_width=status_width,
                    updated_width=updated_width,
                    debug_job_logs=args.debug_job_logs,
                    job_span=job_span,
                )
                total_changed += changed
                total_skipped += skipped
                any_updated = any_updated or updated
            except Exception as exc:
                if job_span is not None:
                    mark_span_error(job_span, exc)
                    job_span.set_attribute("job.retry_count", attempt)
                _record_job_failure(
                    exc=exc,
                    job=job,
                    job_config=job_config,
                    plugin_name=plugin_name,
                    state=state,
                    notification_queue=notification_queue,
                    error_log_path=error_log_path,
                    name=name,
                    name_width=name_width,
                    plugin_width=plugin_width,
                    status_width=status_width,
                    updated_width=updated_width,
                    debug_job_logs=args.debug_job_logs,
                )
                errors += 1
    return errors, total_changed, total_skipped, any_updated


def _prepare_workspace_job_config(
    job: Dict[str, Any],
    *,
    run_stage_dir: str,
    temp_root: str,
    log_root: str,
) -> tuple[Dict[str, Any], str]:
    job_config = dict(job)
    job_config["temp_root"] = os.path.join(temp_root, ".tmp")
    job_config["output_dir"] = run_stage_dir
    job_config["keep_versions"] = None
    job_config["use_epoch_dirs"] = False
    job_name = job_name_for_config(job_config)
    job_config["stdout_log_path"] = os.path.join(log_root, f"{job_name}.stdout.log")
    job_config["stderr_log_path"] = os.path.join(log_root, f"{job_name}.stderr.log")
    return job_config, job_name


def _print_disabled_job_row(
    *,
    name: str,
    plugin_name: str,
    name_width: int,
    plugin_width: int,
    status_width: int,
    updated_width: int,
) -> None:
    message = _colorize("Job disabled", "yellow")
    print(
        f"{name.ljust(name_width)} "
        f"{plugin_name.ljust(plugin_width)} "
        f"{'skipped'.ljust(status_width)} "
        f"{'False'.ljust(updated_width)} "
        f"{message}"
    )


def _run_job_with_retries(
    *,
    plugin_name: str,
    registry: PluginRegistry,
    job_config: Dict[str, Any],
    state: StateStore,
    run_stage_dir: str,
    failed_retry: int,
) -> tuple[Any, int, Dict[str, Any], str, Any]:
    job_key = job_key_for_config(job_config)
    plugin_state = state.get_plugin_state(plugin_name)
    previous_outcome = plugin_state.get("last_outcome", {}).get(job_key)
    attempt = 0
    while True:
        try:
            result = run_typed_job(registry, job_config, state, run_stage_dir)
            return result, attempt, plugin_state, job_key, previous_outcome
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


def _record_job_success(
    *,
    result: Any,
    attempt: int,
    previous_outcome: Any,
    job_key: str,
    plugin_state: Dict[str, Any],
    state: StateStore,
    notification_queue: NotificationQueue,
    job_config: Dict[str, Any],
    name: str,
    plugin_name: str,
    name_width: int,
    plugin_width: int,
    status_width: int,
    updated_width: int,
    debug_job_logs: str,
    job_span: Any,
) -> tuple[int, int, bool]:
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
        debug_job_logs,
        "ok",
        job_config.get("stdout_log_path"),
        job_config.get("stderr_log_path"),
    )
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
    return result.changed, result.skipped, bool(result.updated)


def _record_job_failure(
    *,
    exc: Exception,
    job: Dict[str, Any],
    job_config: Dict[str, Any],
    plugin_name: str,
    state: StateStore,
    notification_queue: NotificationQueue,
    error_log_path: str,
    name: str,
    name_width: int,
    plugin_width: int,
    status_width: int,
    updated_width: int,
    debug_job_logs: str,
) -> None:
    error_text = _colorize(str(exc), "red")
    print(
        f"{name.ljust(name_width)} "
        f"{(plugin_name or '').ljust(plugin_width)} "
        f"{'error'.ljust(status_width)} "
        f"{'False'.ljust(updated_width)} "
        f"{error_text}",
        file=sys.stderr,
    )
    job_key = job_key_for_config(job_config)
    plugin_state = state.get_plugin_state(plugin_name)
    if job.get("frequency"):
        plugin_state.setdefault("last_status", {})[job_key] = "error"
        plugin_state.setdefault("last_run", {})[job_key] = time.time()
    previous_outcome = plugin_state.get("last_outcome", {}).get(job_key)
    plugin_state.setdefault("last_outcome", {})[job_key] = "error"
    transition = _status_transition(previous_outcome, "error")
    with open(error_log_path, "a", encoding="utf-8") as handle:
        handle.write(
            f"job={name} plugin={plugin_name} status=error error={exc}\n"
        )
    _print_job_logs(
        debug_job_logs,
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


def _print_trigger_skipped_jobs(
    jobs: List[Dict[str, Any]],
    *,
    reason: str,
) -> int:
    print(f"Jobs: {len(jobs)}", file=sys.stderr)
    name_width, plugin_width, status_width, updated_width = _print_job_table_header(jobs)
    skipped = 0
    for job in jobs:
        name = job_name_for_config(job)
        plugin_name = job_type_for_config(job) or ""
        message = _colorize(reason, "yellow")
        print(
            f"{name.ljust(name_width)} "
            f"{plugin_name.ljust(plugin_width)} "
            f"{'skipped'.ljust(status_width)} "
            f"{'False'.ljust(updated_width)} "
            f"{message}"
        )
        skipped += 1
    return skipped


def _workspace_notification_job_config(
    workspace_name: str,
    jobs: List[Dict[str, Any]],
    details: Dict[str, Any],
) -> Dict[str, Any]:
    notifications = []
    seen_ids: set[int] = set()
    for job in jobs:
        for config in job.get("notifications") or []:
            if id(config) in seen_ids:
                continue
            seen_ids.add(id(config))
            notifications.append(config)
    return {
        "name": workspace_name,
        "notification_scope": "workspace",
        "notifications": notifications,
        **details,
    }


def _existing_path_for_disk_usage(path: str) -> str:
    current = os.path.abspath(path)
    while not os.path.exists(current):
        parent = os.path.dirname(current)
        if parent == current:
            return current
        current = parent
    return current


def _filesystem_identity(path: str) -> int:
    return os.stat(path).st_dev


def _group_filesystems(paths: List[str]) -> List[tuple[str, str]]:
    grouped: List[tuple[str, str]] = []
    seen_filesystems: set[int] = set()
    for raw_path in paths:
        usage_path = _existing_path_for_disk_usage(raw_path)
        filesystem_id = _filesystem_identity(usage_path)
        if filesystem_id in seen_filesystems:
            continue
        seen_filesystems.add(filesystem_id)
        grouped.append((raw_path, usage_path))
    return grouped


def _format_bytes(value: int) -> str:
    if value < 1024:
        return f"{value}B"
    units = ("KiB", "MiB", "GiB", "TiB")
    size = float(value)
    for unit in units:
        size /= 1024.0
        if size < 1024.0 or unit == units[-1]:
            return f"{size:.1f}{unit}"
    return f"{value}B"


def _workspace_preflight_reason(
    *,
    workspace_name: str,
    workspace_base: str,
    run_stage_dir: str,
    temp_root: str,
    jobs: List[Dict[str, Any]],
    state: StateStore,
    registry: PluginRegistry,
    config: Dict[str, Any],
    notification_queue: NotificationQueue,
) -> tuple[str | None, int, Dict[str, Any]]:
    min_free_bytes = config.get("workspace_min_free_space")
    known_bytes = 0
    unknown_resources = 0
    planned_jobs = [
        job
        for job in jobs
        if _is_job_enabled(job) and job.get("output", True) is not False
    ]
    for job in planned_jobs:
        job_type = job_type_for_config(job)
        if not job_type or is_core_action_type(job_type):
            continue
        plugin = registry.get(job_type)
        if not isinstance(getattr(plugin, "name", None), str):
            continue
        prepared_job, _ = _prepare_workspace_job_config(
            job,
            run_stage_dir=run_stage_dir,
            temp_root=temp_root,
            log_root=os.path.join(run_stage_dir, "logs"),
        )
        job_config = resolve_job_config(prepared_job, run_stage_dir)
        plugin_state = state.get_plugin_state(plugin.name)
        local_state = dict(plugin_state)
        local_state["versions"] = dict(plugin_state.get("versions", {}))
        listing = plugin.list_resources(job_config, local_state)
        resources = getattr(listing, "resources", None)
        if not isinstance(resources, list):
            continue
        for resource in resources:
            expected_bytes = resource.meta.get("expected_bytes")
            if isinstance(expected_bytes, bool):
                expected_bytes = None
            if isinstance(expected_bytes, int) and expected_bytes > 0:
                known_bytes += expected_bytes
                continue
            unknown_resources += 1

    if known_bytes == 0 and min_free_bytes is None:
        return None, len(planned_jobs), {}
    if unknown_resources:
        return (
            f"workspace skipped: free-space estimate incomplete for {unknown_resources} resource(s)",
            len(planned_jobs),
            {},
        )

    checked_paths = [
        (display_path, shutil.disk_usage(usage_path))
        for display_path, usage_path in _group_filesystems(
            [os.path.join(temp_root, ".tmp"), workspace_base]
        )
    ]

    for display_path, usage in checked_paths:
        if min_free_bytes is not None and usage.free < min_free_bytes:
            return (
                "workspace skipped: "
                f"below configured minimum free space for {display_path} "
                f"(free={_format_bytes(usage.free)} minimum={_format_bytes(min_free_bytes)})",
                len(planned_jobs),
                {
                    "filesystem_path": display_path,
                    "free_bytes": usage.free,
                    "min_free_bytes": min_free_bytes,
                },
            )
        if known_bytes > 0 and usage.free < known_bytes:
            return (
                "workspace skipped: "
                f"insufficient free space for {display_path} "
                f"(free={_format_bytes(usage.free)} required={_format_bytes(known_bytes)})",
                len(planned_jobs),
                {
                    "filesystem_path": display_path,
                    "free_bytes": usage.free,
                    "required_bytes": known_bytes,
                },
            )
    return None, len(planned_jobs), {}


def _handle_manual_lock_commands(
    args: argparse.Namespace,
    *,
    state_dir: str,
    lock_path: str,
) -> int | None:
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

    return None


def _acquire_workspace_lock(
    args: argparse.Namespace,
    *,
    state_dir: str,
    lock_path: str,
) -> int | None:
    if args.ignore_lockfile:
        return None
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
    return None


def _send_notifications(
    notification_plugin: AppriseNotificationPlugin,
    notification_queue: NotificationQueue,
) -> None:
    try:
        notification_plugin.send(notification_queue)
    except Exception as exc:
        print(_colorize(f"Notification error: {exc}", "red"), file=sys.stderr)


def _handle_trigger_phase(
    *,
    triggers: List[Dict[str, Any]],
    jobs: List[Dict[str, Any]],
    workspace_name: str,
    run_stage_dir: str,
    temp_root: str,
    log_root: str,
    error_log_path: str,
    state: StateStore,
    registry: PluginRegistry,
    notification_queue: NotificationQueue,
    notification_plugin: AppriseNotificationPlugin,
    args: argparse.Namespace,
    tracer: Any | None,
    workspace_span: Any,
    total_changed: int,
    total_skipped: int,
) -> tuple[int, int, int, bool]:
    if not triggers:
        return 0, total_changed, total_skipped, False

    print(f"Triggers: {len(triggers)}", file=sys.stderr)
    name_width, plugin_width, status_width, updated_width = _print_job_table_header(triggers)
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
        name_width=name_width,
        plugin_width=plugin_width,
        status_width=status_width,
        updated_width=updated_width,
    )
    total_changed += trigger_changed
    total_skipped += trigger_skipped
    if trigger_errors:
        print("Trigger errors; skipping workspace jobs.")
        total_skipped += _print_trigger_skipped_jobs(
            jobs,
            reason="Skipped by trigger error",
        )
        return trigger_errors, total_changed, total_skipped, True
    if trigger_active:
        return 0, total_changed, total_skipped, False

    print("No trigger activity; skipping workspace jobs.")
    total_skipped += _print_trigger_skipped_jobs(
        jobs,
        reason="Skipped by trigger",
    )
    _print_summary(total_changed, total_skipped, 0)
    _send_notifications(notification_plugin, notification_queue)
    if workspace_span is not None:
        workspace_span.set_attribute("workspace.trigger_active", False)
        workspace_span.set_attribute("workspace.exit_code", 0)
        workspace_span.set_attribute("workspace.errors", 0)
        workspace_span.set_attribute("workspace.downloaded", total_changed)
        workspace_span.set_attribute("workspace.skipped", total_skipped)
    return 0, total_changed, total_skipped, True


def _finalize_workspace_run(
    *,
    errors: int,
    total_changed: int,
    run_stage_dir: str,
    workspace_base: str,
    artifacts: List[Any],
    workspace: Dict[str, Any],
    config: Dict[str, Any],
    workspace_span: Any,
) -> int:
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


def _prepare_import_stage_dir(
    *,
    temp_root: str,
    workspace_name: str,
) -> str:
    stage_name = f"import-{int(time.time())}"
    run_stage_dir = os.path.join(temp_root, workspace_name, stage_name)
    if os.path.exists(run_stage_dir):
        shutil.rmtree(run_stage_dir, ignore_errors=True)
    os.makedirs(run_stage_dir, exist_ok=True)
    return run_stage_dir


def _iter_import_candidates(source_path: str) -> List[LocalImportCandidate]:
    candidates: List[LocalImportCandidate] = []
    if os.path.isfile(source_path):
        candidates.append(
            LocalImportCandidate(
                source_path=source_path,
                filename=os.path.basename(source_path),
            )
        )
        return candidates
    for relpath in _iter_relative_files(source_path):
        absolute_path = os.path.join(source_path, relpath)
        candidates.append(
            LocalImportCandidate(
                source_path=absolute_path,
                filename=os.path.basename(relpath),
            )
        )
    return candidates


def _planner_for_job_type(job_type: str):
    planners = {
        "file_repo_latest": _plan_file_repo_imports,
        "github_release": _plan_github_imports,
    }
    return planners.get(job_type)


def _plan_workspace_imports(
    *,
    workspace: Dict[str, Any],
    source_dir: str,
    run_stage_dir: str,
    temp_root: str,
    log_root: str,
    state: StateStore,
) -> tuple[List[tuple[Dict[str, Any], List[PlannedImportResource]]], int]:
    candidates = _iter_import_candidates(source_dir)
    planned_jobs: List[tuple[Dict[str, Any], List[PlannedImportResource]]] = []
    skipped_jobs = 0
    import_capable_jobs = 0
    for job in workspace.get("jobs", []):
        if not _is_job_enabled(job):
            skipped_jobs += 1
            continue
        job_type = job_type_for_config(job)
        if not job_type:
            continue
        planner = _planner_for_job_type(job_type)
        if planner is None:
            skipped_jobs += 1
            continue
        import_capable_jobs += 1
        prepared_job, _ = _prepare_workspace_job_config(
            job,
            run_stage_dir=run_stage_dir,
            temp_root=temp_root,
            log_root=log_root,
        )
        job_config = resolve_job_config(prepared_job, run_stage_dir)
        plugin_state = state.get_plugin_state(job_type)
        planned = planner(job_config, plugin_state, candidates)
        if planned:
            planned_jobs.append((job_config, planned))
    if import_capable_jobs == 0:
        raise ValueError("Workspace has no import-capable jobs")
    return planned_jobs, skipped_jobs


def _print_import_preview(
    *,
    workspace_name: str,
    planned_jobs: List[tuple[Dict[str, Any], List[PlannedImportResource]]],
    skipped_jobs: int,
) -> None:
    print(f"Workspace: {workspace_name}", file=sys.stderr)
    print("Import dry-run preview:")
    total_matches = 0
    for job_config, planned in planned_jobs:
        print(f"- {job_name_for_config(job_config)}: {len(planned)} match(es)")
        for planned_resource in planned:
            print(
                f"  {os.path.basename(planned_resource.source_path)} -> "
                f"{planned_resource.resource.relative_path}"
            )
        total_matches += len(planned)
    print(f"Summary: matched={total_matches} skipped_jobs={skipped_jobs} errors=0")
    print("Re-run with --yes to approve and execute this import.")
    print(
        "Optional: add --post-import-delete with --yes to remove matched source files "
        "after a successful import."
    )


def _delete_import_sources(planned_jobs: List[tuple[Dict[str, Any], List[PlannedImportResource]]]) -> None:
    deleted_paths: set[str] = set()
    for _, planned_resources in planned_jobs:
        for planned in planned_resources:
            if planned.source_path in deleted_paths:
                continue
            if os.path.isfile(planned.source_path):
                os.remove(planned.source_path)
                deleted_paths.add(planned.source_path)


def _promote_import_if_changed(
    *,
    workspace_base: str,
    run_stage_dir: str,
    artifacts: List[Any],
) -> str | None:
    latest_epoch_dir = _latest_epoch_dir(workspace_base)
    should_promote = _artifacts_changed(
        run_stage_dir,
        latest_epoch_dir,
        artifacts,
    )
    if not should_promote:
        return None
    run_epoch = _next_epoch_dir(workspace_base)
    target_epoch_dir = os.path.join(workspace_base, run_epoch)
    _promote_workspace(run_stage_dir, target_epoch_dir)
    return target_epoch_dir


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
    lock_exit = _handle_manual_lock_commands(args, state_dir=state_dir, lock_path=lock_path)
    if lock_exit is not None:
        return lock_exit
    lock_exit = _acquire_workspace_lock(args, state_dir=state_dir, lock_path=lock_path)
    if lock_exit is not None:
        return lock_exit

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
    preflight_reason, preflight_skipped, preflight_details = _workspace_preflight_reason(
        workspace_name=workspace_name,
        workspace_base=workspace_base,
        run_stage_dir=run_stage_dir,
        temp_root=temp_root,
        jobs=[*triggers, *jobs],
        state=state,
        registry=registry,
        config=config,
        notification_queue=notification_queue,
    )
    if preflight_reason is not None:
        print(_colorize(f"{workspace_name}: {preflight_reason}", "yellow"), file=sys.stderr)
        notification_queue.enqueue(
            _workspace_notification_job_config(
                workspace_name,
                [*triggers, *jobs],
                preflight_details,
            ),
            result=PluginResult(
                updated=False,
                message=preflight_reason,
                changed=0,
                skipped=preflight_skipped,
            ),
            error=None,
        )
        _print_summary(0, preflight_skipped, 0)
        _send_notifications(notification_plugin, notification_queue)
        if workspace_span is not None:
            workspace_span.set_attribute("workspace.exit_code", 0)
            workspace_span.set_attribute("workspace.downloaded", 0)
            workspace_span.set_attribute("workspace.skipped", preflight_skipped)
        shutil.rmtree(run_stage_dir, ignore_errors=True)
        return 0
    trigger_errors, total_changed, total_skipped, trigger_done = _handle_trigger_phase(
        triggers=triggers,
        jobs=jobs,
        workspace_name=workspace_name,
        run_stage_dir=run_stage_dir,
        temp_root=temp_root,
        log_root=log_root,
        error_log_path=error_log_path,
        state=state,
        registry=registry,
        notification_queue=notification_queue,
        notification_plugin=notification_plugin,
        args=args,
        tracer=tracer,
        workspace_span=workspace_span,
        total_changed=total_changed,
        total_skipped=total_skipped,
    )
    errors += trigger_errors
    if trigger_done:
        if trigger_errors == 0:
            shutil.rmtree(run_stage_dir, ignore_errors=True)
            return 0
        jobs = []
    if trigger_errors:
        jobs = []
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

    _send_notifications(notification_plugin, notification_queue)

    try:
        return _finalize_workspace_run(
            errors=errors,
            total_changed=total_changed,
            run_stage_dir=run_stage_dir,
            workspace_base=workspace_base,
            artifacts=artifacts,
            workspace=workspace,
            config=config,
            workspace_span=workspace_span,
        )
    finally:
        if workspace_span is not None:
            workspace_span.set_attribute("workspace.errors", errors)
            workspace_span.set_attribute("workspace.downloaded", total_changed)
            workspace_span.set_attribute("workspace.skipped", total_skipped)
        shutil.rmtree(run_stage_dir, ignore_errors=True)

def _import_workspace_assets(
    config: Dict[str, Any],
    workspace_name: str,
    source_dir: str,
    *,
    execute: bool,
    post_import_delete: bool,
    tracer: Any | None = None,
) -> int:
    workspace = _find_workspace(config.get("workspaces", []), workspace_name)
    if workspace is None:
        print(_colorize(f"Workspace not found: {workspace_name}", "red"), file=sys.stderr)
        return 2
    if not os.path.isdir(source_dir) and not os.path.isfile(source_dir):
        print(
            _colorize(f"Import source path not found: {source_dir}", "red"),
            file=sys.stderr,
        )
        return 2

    workspace_root = config.get("workspace_root")
    temp_root = config.get("temp_dir")
    state_root = config.get("state_dir")
    if not workspace_root or not temp_root or not state_root:
        print(
            _colorize("Config missing workspace_root, state_dir, or temp_dir", "red"),
            file=sys.stderr,
        )
        return 2

    workspace_base = os.path.join(workspace_root, workspace_name)
    run_stage_dir = _prepare_import_stage_dir(
        temp_root=temp_root,
        workspace_name=workspace_name,
    )
    artifacts = workspace.get("artifacts", [])
    state = StateStore(os.path.join(state_root, workspace_name, "state.json"))
    state.load()
    log_root = os.path.join(run_stage_dir, "logs")
    os.makedirs(log_root, exist_ok=True)
    registry = PluginRegistry()
    register_plugins(registry)
    source_kind = "file" if os.path.isfile(source_dir) else "directory"
    with start_span(
        tracer,
        "wyrmcache.import",
        {
            "workspace.name": workspace_name,
            "import.execute": execute,
            "import.post_delete": post_import_delete,
            "import.source_kind": source_kind,
        },
    ) as import_span:
        if import_span is not None:
            import_span.set_attribute("workspace.name", workspace_name)
            import_span.set_attribute("import.execute", execute)
            import_span.set_attribute("import.post_delete", post_import_delete)
            import_span.set_attribute("import.source_kind", source_kind)
        try:
            planned_jobs, skipped_jobs = _plan_workspace_imports(
                workspace=workspace,
                source_dir=source_dir,
                run_stage_dir=run_stage_dir,
                temp_root=temp_root,
                log_root=log_root,
                state=state,
            )
            matched_resources = sum(len(planned) for _, planned in planned_jobs)
            if import_span is not None:
                import_span.set_attribute("import.matched_jobs", len(planned_jobs))
                import_span.set_attribute("import.matched_resources", matched_resources)
            if not planned_jobs:
                print(f"Workspace: {workspace_name}", file=sys.stderr)
                print(_colorize("No matching assets to import", "yellow"))
                print(f"Summary: matched=0 skipped_jobs={skipped_jobs} errors=0")
                if import_span is not None:
                    import_span.set_attribute("import.imported", 0)
                    import_span.set_attribute("import.promoted", False)
                return 0
            if not execute:
                _print_import_preview(
                    workspace_name=workspace_name,
                    planned_jobs=planned_jobs,
                    skipped_jobs=skipped_jobs,
                )
                if import_span is not None:
                    import_span.set_attribute("import.imported", 0)
                    import_span.set_attribute("import.promoted", False)
                return 0

            imported = 0
            print(f"Workspace: {workspace_name}", file=sys.stderr)
            for job_config, planned_resources in planned_jobs:
                plugin = registry.get(job_type_for_config(job_config) or "")
                for planned in planned_resources:
                    result = run_imported_resource(
                        plugin,
                        PlannedImportResource(
                            job=job_config,
                            job_type=planned.job_type,
                            source_path=planned.source_path,
                            resource=planned.resource,
                        ),
                        state,
                        run_stage_dir,
                    )
                    imported += result.changed

            promoted = _promote_import_if_changed(
                workspace_base=workspace_base,
                run_stage_dir=run_stage_dir,
                artifacts=artifacts,
            )
            if import_span is not None:
                import_span.set_attribute("import.imported", imported)
                import_span.set_attribute("import.promoted", promoted is not None)
            if promoted is None:
                print("No artifact changes; skipping promotion.")
                print(f"Summary: imported={imported} skipped_jobs={skipped_jobs} errors=0")
                return 0

            state.save()
            if post_import_delete:
                _delete_import_sources(planned_jobs)
            print(f"Imported workspace epoch: {promoted}")
            print(f"Summary: imported={imported} skipped_jobs={skipped_jobs} errors=0")
            return 0
        except Exception as exc:
            if import_span is not None:
                mark_span_error(import_span, exc)
            print(_colorize(str(exc), "red"), file=sys.stderr)
            return 2
        finally:
            shutil.rmtree(run_stage_dir, ignore_errors=True)
