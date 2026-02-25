import argparse
import os
import sys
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
    notifications = normalize_named_notifications(data.get("notifications"))

    workspaces = []
    for index, workspace in enumerate(data["workspaces"]):
        workspaces.append(
            _normalize_workspace_config(
                workspace,
                base_env,
                global_env,
                notifications,
                index,
            )
        )

    return {
        "workspace_root": workspace_root,
        "state_dir": state_dir,
        "temp_dir": temp_dir,
        "env": global_env,
        "notifications": notifications,
        "workspaces": workspaces,
    }


def normalize_config(config: Dict[str, Any]) -> Dict[str, Any]:
    job_defaults = config.get("job_defaults", {})
    if job_defaults is None:
        job_defaults = {}
    if not isinstance(job_defaults, dict):
        raise ValueError("Config job_defaults must be a mapping when provided")

    jobs = config.get("jobs", [])
    if jobs is None:
        jobs = []
    if not isinstance(jobs, list):
        raise ValueError("Config jobs must be a list when provided")

    normalized_jobs = []
    previous_job: Dict[str, Any] | None = None
    allow_multiple_prunes = bool(config.get("allow_multiple_prunes", False))
    for job in jobs:
        if not isinstance(job, dict):
            raise ValueError("Each job must be a mapping")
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

    return {**config, "jobs": normalized_jobs, "job_defaults": job_defaults}


def _normalize_workspace_config(
    workspace: Dict[str, Any],
    base_env: Dict[str, str],
    global_env: Dict[str, str],
    global_notifications: Dict[str, Dict[str, Any]],
    index: int,
) -> Dict[str, Any]:
    if not isinstance(workspace, dict):
        raise ValueError(f"Workspace {index} must be a mapping")
    _validate_workspace_config(workspace, index)
    if "notifications" in workspace:
        raise ValueError("Workspace notifications are not supported; use global only")

    workspace_env = _normalize_env(workspace.get("env"), base_env)
    merged_workspace_env = _merge_env(global_env, workspace_env)

    job_defaults = workspace.get("job_defaults", {})
    if job_defaults is None:
        job_defaults = {}
    if not isinstance(job_defaults, dict):
        raise ValueError("Config job_defaults must be a mapping when provided")

    normalized = normalize_config({
        **workspace,
        "env": merged_workspace_env,
        "job_defaults": job_defaults,
    })

    workspace_fields: Dict[str, Any] = {}
    for key, value in normalized.items():
        if key in {"jobs", "job_defaults", "env"}:
            continue
        workspace_fields[key] = _interpolate_config(value, merged_workspace_env)

    normalized_jobs = []
    for job in normalized.get("jobs", []):
        if "notifications" in job:
            raise ValueError("Job notifications are not supported; use global only")
        job_env = _normalize_env(job.get("env"), merged_workspace_env)
        merged_env = _merge_env(merged_workspace_env, job_env)
        job_copy = dict(job)
        job_copy["env"] = merged_env
        job_copy = _interpolate_config(job_copy, merged_env)
        job_copy["notifications"] = _select_notifications(
            job_copy, global_notifications
        )
        normalized_jobs.append(job_copy)

    return {
        **workspace_fields,
        "name": normalized["name"],
        "env": merged_workspace_env,
        "job_defaults": job_defaults,
        "jobs": normalized_jobs,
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


def _validate_workspace_config(config: Dict[str, Any], index: int) -> None:
    missing = [key for key in REQUIRED_WORKSPACE_KEYS if key not in config]
    if missing:
        raise ValueError(
            f"Workspace {index} missing required keys: {', '.join(missing)}"
        )
    if "jobs" in config and not isinstance(config.get("jobs"), list):
        raise ValueError("Config jobs must be a list when provided")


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
    args = parser.parse_args(argv)

    if args.lock and args.unlock:
        print(_colorize("Cannot use --lock and --unlock together", "red"), file=sys.stderr)
        return 2

    try:
        config = load_config_file(args.config)
    except ValueError as exc:
        print(_colorize(str(exc), "red"), file=sys.stderr)
        return 2

    exit_code = 0
    for workspace in config["workspaces"]:
        code = _run_workspace(workspace, config, args)
        if code > exit_code:
            exit_code = code
    return exit_code


def _run_workspace(
    workspace: Dict[str, Any],
    config: Dict[str, Any],
    args: argparse.Namespace,
) -> int:
    workspace_name = workspace.get("name", "workspace")
    print(f"Workspace: {workspace_name}", file=sys.stderr)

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
    downloads_dir = os.path.join(workspace_base, "downloads")
    state_dir = os.path.join(state_root, workspace_name)
    temp_root = os.path.join(temp_root_base, workspace_name)

    run_epoch = _next_epoch_dir(workspace_base)
    log_root = os.path.join(workspace_base, run_epoch, "logs")
    error_log_path = os.path.join(log_root, "errors.log")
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

    print(f"Downloads dir: {downloads_dir}", file=sys.stderr)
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

    jobs = workspace.get("jobs", [])
    print(f"Jobs: {len(jobs)}", file=sys.stderr)
    name_width = max(
        len("job"),
        max((len(job.get("name", job.get("plugin", "job"))) for job in jobs), default=3),
    ) + 1
    plugin_width = max(
        len("plugin"),
        max((len(job.get("plugin", "")) for job in jobs), default=6),
    ) + 1
    status_width = max(len("status"), len("error")) + 1
    updated_width = max(len("updated"), len("False")) + 1
    header = (
        f"{'job'.ljust(name_width)} "
        f"{'plugin'.ljust(plugin_width)} "
        f"{'status'.ljust(status_width)} "
        f"{'updated'.ljust(updated_width)} "
        "message"
    )
    print(header)
    for job in jobs:
        job_config = dict(job)
        job_config["temp_root"] = temp_root
        job_name = job_config.get("name", job_config.get("plugin", "job"))
        job_config["stdout_log_path"] = os.path.join(log_root, f"{job_name}.stdout.log")
        job_config["stderr_log_path"] = os.path.join(log_root, f"{job_name}.stderr.log")
        name = job_name
        plugin_name = job.get("plugin")
        if not plugin_name:
            print(_colorize(f"Job missing plugin: {name}", "red"), file=sys.stderr)
            errors += 1
            continue
        try:
            plugin = registry.get(plugin_name)
            result = run_job(plugin, job_config, state, downloads_dir)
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
            total_changed += result.changed
            total_skipped += result.skipped
            state.save()
            notification_queue.enqueue(job_config, result=result, error=None)
        except Exception as exc:
            error_text = _colorize(str(exc), "red")
            print(
                f"{name.ljust(name_width)} "
                f"{(plugin_name or '').ljust(plugin_width)} "
                f"{'error'.ljust(status_width)} "
                f"{'False'.ljust(updated_width)} "
                f"{error_text}",
                file=sys.stderr,
            )
            if job.get("frequency") or job.get("frequency_on_failure"):
                job_key = job_key_for_config(job_config)
                plugin_state = state.get_plugin_state(plugin_name)
                plugin_state.setdefault("last_status", {})[job_key] = "error"
                plugin_state.setdefault("last_run", {})[job_key] = time.time()
            with open(error_log_path, "a", encoding="utf-8") as handle:
                handle.write(
                    f"job={name} plugin={plugin_name} status=error error={exc}\n"
                )
            notification_queue.enqueue(job_config, result=None, error=exc)
            errors += 1

    summary_parts = [
        "Summary:",
        _colorize(f"downloaded={total_changed}", "green") if total_changed else "downloaded=0",
        _colorize(f"skipped={total_skipped}", "yellow") if total_skipped else "skipped=0",
        _colorize(f"errors={errors}", "red") if errors else "errors=0",
    ]
    summary = " ".join(summary_parts)
    print(summary)

    try:
        notification_plugin.send(notification_queue)
    except Exception as exc:
        print(_colorize(f"Notification error: {exc}", "red"), file=sys.stderr)
    return 1 if errors else 0


def _next_epoch_dir(parent: str) -> str:
    epoch = int(time.time())
    while True:
        candidate = os.path.join(parent, str(epoch))
        if not os.path.exists(candidate):
            return str(epoch)
        epoch += 1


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
