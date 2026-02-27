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
from collections import ChainMap

from .core import PluginRegistry, StateStore, job_key_for_config, run_job
from .notifications import (
    AppriseNotificationPlugin,
    NotificationQueue,
    build_notification_sender,
    normalize_named_notifications,
)
from .otel import (
    init_otel,
    mark_span_error,
    normalize_otel_config,
    run_span_ids,
    start_span,
)
from .plugins import register_plugins


REQUIRED_GLOBAL_KEYS = ("workspace_root", "state_dir", "temp_dir", "workspaces")
REQUIRED_WORKSPACE_KEYS = ("name",)


def load_config_file(path: str) -> Dict[str, Any]:
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - runtime dependency guard
        raise RuntimeError("PyYAML is required. Install with: pip install pyyaml") from exc

    if not os.path.exists(path):
        raise ValueError(f"Config file not found: {path}")
    if os.path.isdir(path):
        raise ValueError(f"Config path must be a file: {path}")

    with open(path, "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError("Config must be a mapping at the top level")

    _validate_global_config(data)

    global_env = _normalize_env(data.get("env"), os.environ)
    base_env = _merge_env(os.environ, global_env)

    workspace_root = _interpolate_config(data["workspace_root"], base_env)
    state_dir = _interpolate_config(data["state_dir"], base_env)
    temp_dir = _interpolate_config(data["temp_dir"], base_env)
    global_frequency = _interpolate_config(data.get("frequency"), base_env)
    global_timeout = _interpolate_config(
        data.get("timeout", data.get("timeout_seconds")),
        base_env,
    )
    global_keep_failed_builds = _interpolate_config(
        data.get("keep_failed_builds", False),
        base_env,
    )
    global_job_defaults = _normalize_global_job_defaults(
        global_frequency,
        global_timeout,
    )
    notifications = normalize_named_notifications(data.get("notifications"))
    plugin_config = _normalize_plugin_config(data.get("plugin_config"))
    otel_config = normalize_otel_config(
        _interpolate_config(data.get("otel"), base_env)
    )

    workspaces = []
    config_dir = os.path.dirname(os.path.abspath(path))
    for index, workspace in enumerate(data["workspaces"]):
        workspaces.append(
            _normalize_workspace_config(
                workspace,
                base_env,
                global_env,
                notifications,
                plugin_config,
                global_job_defaults,
                index,
                config_dir,
            )
        )

    return {
        "workspace_root": workspace_root,
        "state_dir": state_dir,
        "temp_dir": temp_dir,
        "env": global_env,
        "keep_failed_builds": global_keep_failed_builds,
        "notifications": notifications,
        "plugin_config": plugin_config,
        "otel": otel_config,
        "workspaces": workspaces,
    }


def normalize_config(config: Dict[str, Any]) -> Dict[str, Any]:
    job_defaults = config.get("job_defaults", {})
    if job_defaults is None:
        job_defaults = {}
    if not isinstance(job_defaults, dict):
        raise ValueError("Config job_defaults must be a mapping when provided")

    allow_multiple_prunes = bool(config.get("allow_multiple_prunes", False))
    normalized_jobs = _normalize_job_sequence(
        config.get("jobs"),
        "jobs",
        job_defaults,
        allow_multiple_prunes,
    )
    normalized_triggers = _normalize_job_sequence(
        config.get("trigger"),
        "trigger",
        job_defaults,
        allow_multiple_prunes,
    )
    return {
        **config,
        "jobs": normalized_jobs,
        "trigger": normalized_triggers,
        "job_defaults": job_defaults,
    }


def _normalize_job_sequence(
    value: Any,
    field_name: str,
    job_defaults: Dict[str, Any],
    allow_multiple_prunes: bool,
) -> List[Dict[str, Any]]:
    jobs = value
    if jobs is None:
        jobs = []
    if not isinstance(jobs, list):
        raise ValueError(f"Config {field_name} must be a list when provided")

    normalized_jobs = []
    previous_job: Dict[str, Any] | None = None
    for job in jobs:
        if not isinstance(job, dict):
            raise ValueError(f"Each {field_name} entry must be a mapping")
        job_copy = dict(job)
        extra: Dict[str, Any] = {}
        if allow_multiple_prunes and "allow_multiple_prunes" not in job_copy:
            extra["allow_multiple_prunes"] = True
        previous_filtered = {}
        if previous_job:
            previous_filtered = {
                key: value
                for key, value in previous_job.items()
                if key != "notifications"
            }
        merged = dict(ChainMap(job_copy, extra, job_defaults, previous_filtered))
        normalized_jobs.append(merged)
        previous_job = merged
    return normalized_jobs


def _normalize_workspace_config(
    workspace: Dict[str, Any],
    base_env: Dict[str, str],
    global_env: Dict[str, str],
    global_notifications: Dict[str, Dict[str, Any]],
    global_plugin_config: Dict[str, Dict[str, Any]],
    global_job_defaults: Dict[str, Any],
    index: int,
    config_dir: str,
) -> Dict[str, Any]:
    if not isinstance(workspace, dict):
        raise ValueError(f"Workspace {index} must be a mapping")
    _validate_workspace_config(workspace, index)
    if "notifications" in workspace:
        raise ValueError("Workspace notifications are not supported; use global only")

    workspace_env = _normalize_env(workspace.get("env"), base_env)
    workspace_env_file = _load_env_file(
        workspace.get("env_file"),
        config_dir,
        _merge_env(base_env, workspace_env),
    )
    merged_workspace_env = _merge_env(global_env, workspace_env_file)
    merged_workspace_env = _merge_env(merged_workspace_env, workspace_env)

    workspace_job_defaults = workspace.get("job_defaults", {})
    if workspace_job_defaults is None:
        workspace_job_defaults = {}
    if not isinstance(workspace_job_defaults, dict):
        raise ValueError("Config job_defaults must be a mapping when provided")
    inherited_job_defaults = dict(global_job_defaults)
    if "frequency" in workspace:
        inherited_job_defaults["frequency"] = workspace.get("frequency")
    if "timeout" in workspace:
        inherited_job_defaults["timeout"] = workspace.get("timeout")
    elif "timeout_seconds" in workspace:
        inherited_job_defaults["timeout"] = workspace.get("timeout_seconds")
    job_defaults = {**inherited_job_defaults, **workspace_job_defaults}

    normalized = normalize_config({
        **workspace,
        "env": merged_workspace_env,
        "job_defaults": job_defaults,
    })

    workspace_fields: Dict[str, Any] = {}
    for key, value in normalized.items():
        if key in {"jobs", "trigger", "job_defaults", "env"}:
            continue
        workspace_fields[key] = _interpolate_config(value, merged_workspace_env)
    artifacts = _normalize_artifacts(workspace_fields.get("artifacts"))
    workspace_fields["artifacts"] = artifacts

    def normalize_workspace_jobs(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        normalized_entries = []
        for job in entries:
            if "notifications" in job:
                raise ValueError("Job notifications are not supported; use global only")
            job_copy = dict(job)
            _validate_job_config(job_copy)
            job_copy = _apply_plugin_config(job_copy, global_plugin_config)
            job_env = _normalize_env(job_copy.get("env"), merged_workspace_env)
            merged_env = _merge_env(merged_workspace_env, job_env)
            job_copy["env"] = merged_env
            job_copy = _interpolate_config(job_copy, merged_env)
            job_copy["notifications"] = _select_notifications(
                job_copy, global_notifications
            )
            normalized_entries.append(job_copy)
        return normalized_entries

    normalized_jobs = normalize_workspace_jobs(normalized.get("jobs", []))
    normalized_triggers = normalize_workspace_jobs(normalized.get("trigger", []))

    _validate_workspace_versioning(workspace_fields, job_defaults, normalized_jobs)

    return {
        **workspace_fields,
        "name": normalized["name"],
        "env": merged_workspace_env,
        "job_defaults": job_defaults,
        "jobs": normalized_jobs,
        "trigger": normalized_triggers,
        "allow_multiple_prunes": normalized.get("allow_multiple_prunes", False),
    }


def _select_notifications(
    job: Dict[str, Any],
    global_notifications: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    if not global_notifications:
        return []
    handlers = job.get("notification_handlers")
    if handlers is None:
        return list(global_notifications.values())
    if not isinstance(handlers, list) or not all(isinstance(item, str) for item in handlers):
        raise ValueError("notification_handlers must be a list of names")
    selected = []
    for name in handlers:
        if name not in global_notifications:
            raise ValueError(f"Unknown notification handler: {name}")
        selected.append(global_notifications[name])
    return selected


def _validate_global_config(config: Dict[str, Any]) -> None:
    missing = [key for key in REQUIRED_GLOBAL_KEYS if key not in config]
    if missing:
        raise ValueError(
            f"Config missing required keys: {', '.join(missing)}"
        )
    if not isinstance(config.get("workspaces"), list):
        raise ValueError("Config workspaces must be a list")
    if "keep_failed_builds" in config and not isinstance(
        config.get("keep_failed_builds"), bool
    ):
        raise ValueError("Config keep_failed_builds must be a boolean when provided")
    if "frequency" in config and not isinstance(config.get("frequency"), str):
        raise ValueError("Config frequency must be a string when provided")
    if "timeout" in config and isinstance(config.get("timeout"), bool):
        raise ValueError("Config timeout must not be a boolean when provided")
    if "timeout_seconds" in config and isinstance(config.get("timeout_seconds"), bool):
        raise ValueError("Config timeout_seconds must not be a boolean when provided")


def _validate_workspace_config(config: Dict[str, Any], index: int) -> None:
    missing = [key for key in REQUIRED_WORKSPACE_KEYS if key not in config]
    if missing:
        raise ValueError(
            f"Workspace {index} missing required keys: {', '.join(missing)}"
        )
    if "jobs" in config and not isinstance(config.get("jobs"), list):
        raise ValueError("Config jobs must be a list when provided")
    if "trigger" in config and not isinstance(config.get("trigger"), list):
        raise ValueError("Config trigger must be a list when provided")
    if "env_file" in config and not isinstance(config.get("env_file"), str):
        raise ValueError("Workspace env_file must be a string when provided")
    if "keep_failed_builds" in config and not isinstance(
        config.get("keep_failed_builds"), bool
    ):
        raise ValueError("Workspace keep_failed_builds must be a boolean when provided")
    if "enabled" in config and not isinstance(config.get("enabled"), bool):
        raise ValueError("Workspace enabled must be a boolean when provided")
    if "frequency" in config and not isinstance(config.get("frequency"), str):
        raise ValueError("Workspace frequency must be a string when provided")
    if "timeout" in config and isinstance(config.get("timeout"), bool):
        raise ValueError("Workspace timeout must not be a boolean when provided")
    if "timeout_seconds" in config and isinstance(config.get("timeout_seconds"), bool):
        raise ValueError("Workspace timeout_seconds must not be a boolean when provided")


def _validate_job_config(config: Dict[str, Any]) -> None:
    if "enabled" in config and not isinstance(config.get("enabled"), bool):
        raise ValueError("Job enabled must be a boolean when provided")
    if "output" in config and not isinstance(config.get("output"), bool):
        raise ValueError("Job output must be a boolean when provided")
    if "cwd" in config and not isinstance(config.get("cwd"), str):
        raise ValueError("Job cwd must be a string when provided")
    for field in (
        "dry_run",
        "overwrite_destination",
        "overwrite",
        "protect_destination",
        "allow_symlinks",
        "mirror_delete",
        "use_rsync",
        "shallow",
    ):
        if field in config and not isinstance(config.get(field), bool):
            raise ValueError(f"Job {field} must be a boolean when provided")
    for field in ("link_policy", "transfer_mode", "metadata_policy", "sync_mode"):
        if field in config and not isinstance(config.get(field), str):
            raise ValueError(f"Job {field} must be a string when provided")
    if "max_deletes" in config:
        value = config.get("max_deletes")
        if isinstance(value, bool):
            raise ValueError("Job max_deletes must be a non-negative integer when provided")
        try:
            normalized = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Job max_deletes must be a non-negative integer when provided") from exc
        if normalized < 0:
            raise ValueError("Job max_deletes must be a non-negative integer when provided")
    if "rsync_args" in config:
        value = config.get("rsync_args")
        if not isinstance(value, (str, list)):
            raise ValueError("Job rsync_args must be a string or list when provided")
    if "depth" in config:
        value = config.get("depth")
        if isinstance(value, bool):
            raise ValueError("Job depth must be a positive integer when provided")
        try:
            normalized = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Job depth must be a positive integer when provided") from exc
        if normalized <= 0:
            raise ValueError("Job depth must be a positive integer when provided")
    if "frequency_on_failure" in config:
        raise ValueError(
            "Job frequency_on_failure has been removed; use failed_retry instead"
        )
    if "failed_retry" in config:
        value = config.get("failed_retry")
        if isinstance(value, bool):
            raise ValueError("Job failed_retry must be a non-negative integer")
        try:
            normalized = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Job failed_retry must be a non-negative integer") from exc
        if normalized < 0:
            raise ValueError("Job failed_retry must be a non-negative integer")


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


def _normalize_artifacts(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("Workspace artifacts must be a string or list of strings")
    return value


def _normalize_plugin_config(value: Any) -> Dict[str, Dict[str, Any]]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("Config plugin_config must be a mapping when provided")
    normalized: Dict[str, Dict[str, Any]] = {}
    for key, item in value.items():
        if not isinstance(item, dict):
            raise ValueError("Each plugin_config entry must be a mapping")
        normalized[str(key)] = dict(item)
    return normalized


def _apply_plugin_config(
    job: Dict[str, Any],
    plugin_config: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    plugin_name = job.get("plugin")
    if not plugin_name:
        return job
    merged: Dict[str, Any] = {}
    wildcard = plugin_config.get("*")
    if wildcard:
        merged.update(wildcard)
    plugin_specific = plugin_config.get(str(plugin_name))
    if plugin_specific:
        merged.update(plugin_specific)
    if not merged:
        return job
    merged.update(job)
    return merged


def _validate_workspace_versioning(
    workspace_fields: Dict[str, Any],
    job_defaults: Dict[str, Any],
    jobs: List[Dict[str, Any]],
) -> None:
    has_artifacts = bool(workspace_fields.get("artifacts"))
    disable_true_scopes: List[str] = []
    disable_false_scopes: List[str] = []

    def collect(scope: str, item: Dict[str, Any]) -> None:
        if "disable_versioning" not in item:
            return
        value = item.get("disable_versioning")
        if not isinstance(value, bool):
            raise ValueError(f"{scope} disable_versioning must be a boolean when provided")
        if value:
            disable_true_scopes.append(scope)
            return
        disable_false_scopes.append(scope)

    collect("Workspace", workspace_fields)
    collect("Workspace job_defaults", job_defaults)
    for index, job in enumerate(jobs):
        collect(f"Workspace job[{index}]", job)

    if has_artifacts and disable_true_scopes:
        scope = disable_true_scopes[0]
        raise ValueError(
            f"{scope} sets disable_versioning=true, which is not allowed when workspace artifacts are configured"
        )
    if not has_artifacts and disable_false_scopes:
        scope = disable_false_scopes[0]
        raise ValueError(
            f"{scope} sets disable_versioning=false; workspace artifacts are required when versioning is enabled"
        )
    if disable_true_scopes and disable_false_scopes:
        raise ValueError(
            "disable_versioning=true cannot be combined with versioning-enabled settings in the same workspace"
        )


def _normalize_env(value: Any, base_env: Dict[str, str]) -> Dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("Config env must be a mapping when provided")
    normalized: Dict[str, str] = {}
    for key, raw in value.items():
        if raw is None:
            normalized[str(key)] = ""
            continue
        if isinstance(raw, str):
            normalized[str(key)] = _interpolate_string(raw, base_env)
        else:
            normalized[str(key)] = str(raw)
    return normalized


def _load_env_file(
    env_file: Any,
    config_dir: str,
    interpolation_env: Dict[str, str],
) -> Dict[str, str]:
    if env_file is None:
        return {}
    if not isinstance(env_file, str):
        raise ValueError("Workspace env_file must be a string when provided")
    expanded_path = _interpolate_string(env_file, interpolation_env)
    path = expanded_path
    if not os.path.isabs(path):
        path = os.path.join(config_dir, path)
    if not os.path.exists(path):
        raise ValueError(f"Workspace env_file not found: {path}")
    if os.path.isdir(path):
        raise ValueError(f"Workspace env_file must be a file: {path}")
    parsed: Dict[str, str] = {}
    with open(path, "r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, raw_value = line.split("=", 1)
            key = key.strip()
            if not key:
                continue
            value = raw_value.strip()
            if len(value) >= 2 and (
                (value[0] == '"' and value[-1] == '"')
                or (value[0] == "'" and value[-1] == "'")
            ):
                value = value[1:-1]
            parsed[key] = _interpolate_string(value, _merge_env(interpolation_env, parsed))
    return parsed


def _merge_env(base: Dict[str, str], override: Dict[str, str]) -> Dict[str, str]:
    merged = dict(base)
    merged.update(override)
    return merged


def _interpolate_config(value: Any, env: Dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {key: _interpolate_config(val, env) for key, val in value.items()}
    if isinstance(value, list):
        return [_interpolate_config(item, env) for item in value]
    if isinstance(value, str):
        return _interpolate_string(value, env)
    return value


def _interpolate_string(value: str, env: Dict[str, str]) -> str:
    import re

    pattern = re.compile(r"\$\{([^}]+)\}")

    def replace(match: re.Match[str]) -> str:
        token = match.group(1)
        default = None
        if ":-" in token:
            token, default = token.split(":-", 1)
        env_value = env.get(token)
        if env_value is None:
            if default is not None:
                return default
            raise ValueError(f"Missing environment variable: {token}")
        return env_value

    return pattern.sub(replace, value)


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


def _normalize_global_job_defaults(
    frequency: Any,
    timeout: Any,
) -> Dict[str, Any]:
    defaults: Dict[str, Any] = {}
    if frequency is not None:
        defaults["frequency"] = frequency
    if timeout is not None:
        defaults["timeout"] = timeout
    return defaults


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
