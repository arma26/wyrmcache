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
    merge_notifications,
    normalize_notifications,
)
from .plugins import register_plugins


REQUIRED_WORKSPACE_KEYS = ("name", "workspace_root", "temp_root", "jobs")


def load_workspace_config(path: str) -> Dict[str, Any]:
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - runtime dependency guard
        raise RuntimeError("PyYAML is required. Install with: pip install pyyaml") from exc

    with open(path, "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError("Config must be a mapping at the top level")
    config = _interpolate_config(data)
    _validate_workspace_config(config, path)
    return normalize_config(config)


def load_config_dir(path: str) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        raise ValueError(f"Config directory not found: {path}")
    if not os.path.isdir(path):
        raise ValueError(f"Config path must be a directory: {path}")

    entries = sorted(
        entry
        for entry in os.listdir(path)
        if entry.endswith(".yaml") or entry.endswith(".yml")
    )
    if not entries:
        raise ValueError(f"Config directory has no .yaml/.yml files: {path}")

    workspaces: List[Dict[str, Any]] = []
    for entry in entries:
        workspace_path = os.path.join(path, entry)
        workspace = load_workspace_config(workspace_path)
        workspaces.append(workspace)
    return workspaces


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


def _validate_workspace_config(config: Dict[str, Any], path: str) -> None:
    missing = [key for key in REQUIRED_WORKSPACE_KEYS if key not in config]
    if missing:
        raise ValueError(
            f"Workspace config {path} missing required keys: {', '.join(missing)}"
        )
    if not isinstance(config.get("jobs"), list):
        raise ValueError("Config jobs must be a list when provided")


def _interpolate_config(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _interpolate_config(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_interpolate_config(item) for item in value]
    if isinstance(value, str):
        return _interpolate_string(value)
    return value


def _interpolate_string(value: str) -> str:
    import re

    pattern = re.compile(r"\$\{([^}]+)\}")

    def replace(match: re.Match[str]) -> str:
        token = match.group(1)
        default = None
        if ":-" in token:
            token, default = token.split(":-", 1)
        env_value = os.getenv(token)
        if env_value is None:
            if default is not None:
                return default
            raise ValueError(f"Missing environment variable: {token}")
        return env_value

    return pattern.sub(replace, value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wyrmcache with plugins")
    parser.add_argument(
        "--config", default="config", help="Path to config directory"
    )
    parser.add_argument(
        "--downloads-dir",
        default=None,
        help="Override downloads directory from the config",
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
        workspaces = load_config_dir(args.config)
    except ValueError as exc:
        print(_colorize(str(exc), "red"), file=sys.stderr)
        return 2

    exit_code = 0
    for workspace in workspaces:
        code = _run_workspace(workspace, args)
        if code > exit_code:
            exit_code = code
    return exit_code


def _run_workspace(workspace: Dict[str, Any], args: argparse.Namespace) -> int:
    error_log_path = "errors.log"

    workspace_name = workspace.get("name", "workspace")
    print(f"Workspace: {workspace_name}", file=sys.stderr)

    workspace_root = workspace.get("workspace_root")
    if not workspace_root:
        print(_colorize("Workspace missing workspace_root", "red"), file=sys.stderr)
        return 2
    temp_root = workspace.get("temp_root")
    if not temp_root:
        print(_colorize("Workspace missing temp_root", "red"), file=sys.stderr)
        return 2

    global_notifications = normalize_notifications(workspace.get("notifications"))
    downloads_dir = workspace_root
    if args.downloads_dir:
        downloads_dir = args.downloads_dir
    if args.allow_multiple_prunes:
        workspace["allow_multiple_prunes"] = True
    state_dir = workspace.get("state_dir", ".state")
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

    state = StateStore(os.path.join(state_dir, "state.json"))
    state.load()

    registry = PluginRegistry()
    register_plugins(registry)

    errors = 0
    total_changed = 0
    total_skipped = 0
    log_root = os.path.join(state_dir, "logs")
    notification_queue = NotificationQueue()
    notification_plugin = AppriseNotificationPlugin(
        build_notification_sender(global_notifications)
    )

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
        job_config["notifications"] = merge_notifications(
            global_notifications, job.get("notifications")
        )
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
