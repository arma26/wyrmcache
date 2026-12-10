import os
import re
from collections import ChainMap
from typing import Any, Dict, List

from .job_types import CORE_ACTION_TYPES, LEGACY_CORE_ACTION_TYPES, job_type_for_config
from .notifications import normalize_named_notifications
from .otel import normalize_otel_config

REQUIRED_GLOBAL_KEYS = ("workspace_root", "state_dir", "temp_dir", "workspaces")
REQUIRED_WORKSPACE_KEYS = ("name",)
CLI_CONFIG_TYPES = {
    "allow_multiple_prunes": bool,
    "ignore_lockfile": bool,
    "lock": bool,
    "unlock": bool,
    "debug_job_logs": str,
    "import_assets": list,
    "validate_downloads": str,
    "yes": bool,
    "post_import_delete": bool,
    "man": bool,
    "man_config": bool,
    "man_plugins": bool,
    "workspace": str,
    "help": bool,
    "version": bool,
}
VERSIONED_JOB_FIELDS = {
    "keep_versions",
    "protected_versions",
    "allow_multiple_prunes",
    "disable_versioning",
    "use_epoch_dirs",
}
BYTE_SIZE_PATTERN = re.compile(r"^(?P<count>\d+)(?P<unit>KiB|MiB|GiB|TiB)?$")
BYTE_SIZE_UNITS = {
    "KiB": 1024,
    "MiB": 1024**2,
    "GiB": 1024**3,
    "TiB": 1024**4,
}


def load_config_file(path: str) -> Dict[str, Any]:
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - runtime dependency guard
        raise RuntimeError("PyYAML is required. Install with: pip install pyyaml") from exc

    if not os.path.exists(path):
        raise ValueError(f"Config file not found: {path}")
    if os.path.isdir(path):
        raise ValueError(f"Config path must be a file: {path}")

    class ConfigLoader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            self.flatten_mapping(node)
            for key, _ in node.value:
                # Keep option names such as `yes` as strings, without changing
                # YAML boolean values or enabling arbitrary object construction.
                if key.tag == "tag:yaml.org,2002:bool":
                    key.tag = "tag:yaml.org,2002:str"
            return super().construct_mapping(node, deep=deep)

    with open(path, "r", encoding="utf-8") as handle:
        data = yaml.load(handle, Loader=ConfigLoader) or {}
    if not isinstance(data, dict):
        raise ValueError("Config must be a mapping at the top level")

    _validate_global_config(data)

    global_env = _normalize_env(data.get("env"), os.environ)
    base_env = _merge_env(os.environ, global_env)
    cli_options = _normalize_cli_options(data, base_env)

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
    workspace_min_free_space = _parse_positive_byte_size(
        _interpolate_config(data.get("workspace_min_free_space"), base_env),
        field_name="workspace_min_free_space",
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
        "workspace_min_free_space": workspace_min_free_space,
        "notifications": notifications,
        "plugin_config": plugin_config,
        "otel": otel_config,
        "workspaces": workspaces,
        **cli_options,
    }


def _normalize_cli_options(data: Dict[Any, Any], env: Dict[str, str]) -> Dict[str, Any]:
    options = {}
    for key, expected_type in CLI_CONFIG_TYPES.items():
        if key not in data:
            continue
        value = _interpolate_config(data[key], env)
        if not isinstance(value, expected_type):
            raise ValueError(f"Config {key} must be a {expected_type.__name__}")
        if key == "debug_job_logs" and value not in ("off", "on-error", "always"):
            raise ValueError("Config debug_job_logs must be off, on-error, or always")
        if key == "import_assets" and (
            len(value) != 2 or not all(isinstance(item, str) and item for item in value)
        ):
            raise ValueError("Config import_assets must contain [WORKSPACE, SOURCE_DIR] strings")
        options[key] = value
    return options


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
        job_copy = _normalize_job_entry(job, field_name)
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


def _normalize_job_entry(job: Any, field_name: str) -> Dict[str, Any]:
    if not isinstance(job, dict):
        raise ValueError(f"Each {field_name} entry must be a mapping")
    if "type" in job or "plugin" in job:
        return dict(job)
    if len(job) != 1:
        return dict(job)
    job_type, raw_config = next(iter(job.items()))
    if not isinstance(raw_config, dict):
        return dict(job)
    if not isinstance(job_type, str) or not job_type.strip():
        raise ValueError(f"Each {field_name} keyed job must have a non-empty string key")
    job_copy = dict(raw_config)
    job_copy["type"] = job_type.strip()
    return job_copy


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
    _validate_trigger_job_types(normalized_triggers)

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
    job_type = _normalize_job_type(config)
    if job_type is not None:
        config["type"] = job_type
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
    _validate_core_action_job_fields(config)


def _normalize_job_type(config: Dict[str, Any]) -> str | None:
    job_type = config.get("type")
    plugin_name = config.get("plugin")
    if job_type is not None and not isinstance(job_type, str):
        raise ValueError("Job type must be a string when provided")
    if plugin_name is not None and not isinstance(plugin_name, str):
        raise ValueError("Job plugin must be a string when provided")
    normalized_type = job_type_for_config(config)
    if not normalized_type:
        return None
    if plugin_name in CORE_ACTION_TYPES | LEGACY_CORE_ACTION_TYPES:
        raise ValueError(
            f"Job plugin '{plugin_name}' is now a core action; use type: {'copy' if plugin_name == 'file_copy' else 'move' if plugin_name == 'file_move' else plugin_name}"
        )
    if normalized_type in LEGACY_CORE_ACTION_TYPES:
        raise ValueError(
            f"Job type '{normalized_type}' has been renamed; use type: {'copy' if normalized_type == 'file_copy' else 'move'}"
        )
    return normalized_type


def _validate_core_action_job_fields(config: Dict[str, Any]) -> None:
    job_type = config.get("type")
    if job_type not in CORE_ACTION_TYPES:
        return
    for field in VERSIONED_JOB_FIELDS:
        if field in config:
            raise ValueError(
                f"Job type '{job_type}' does not support versioning field '{field}'"
            )


def _validate_trigger_job_types(jobs: List[Dict[str, Any]]) -> None:
    for job in jobs:
        job_type = job.get("type")
        if job_type in CORE_ACTION_TYPES:
            raise ValueError(
                f"Workspace trigger job type '{job_type}' is not allowed; triggers must use external job types"
            )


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
    plugin_name = job.get("type", job.get("plugin"))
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


def _parse_positive_byte_size(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"Config {field_name} must be a positive byte size")
    if isinstance(value, int):
        if value <= 0:
            raise ValueError(f"Config {field_name} must be a positive byte size")
        return value
    if not isinstance(value, str):
        raise ValueError(f"Config {field_name} must be a positive byte size")

    match = BYTE_SIZE_PATTERN.fullmatch(value.strip())
    if not match:
        raise ValueError(
            f"Config {field_name} must be an integer bytes value or a binary size like 10GiB"
        )

    count = int(match.group("count"))
    if count <= 0:
        raise ValueError(f"Config {field_name} must be a positive byte size")
    unit = match.group("unit")
    multiplier = BYTE_SIZE_UNITS.get(unit, 1)
    return count * multiplier


def _interpolate_string(value: str, env: Dict[str, str]) -> str:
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
