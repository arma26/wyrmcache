import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import base64
import errno
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional, List, Tuple

from .job_types import is_core_action_type, job_name_for_config, job_type_for_config
from .otel import get_tracer, mark_span_error, start_span
from .subprocess_wrapper import merge_subprocess_env, run_subprocess


@dataclass
class PluginResult:
    updated: bool
    message: str
    changed: int = 0
    skipped: int = 0


class Plugin:
    name = ""

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> "ResourceListing":
        raise NotImplementedError

    def fetch(self, resource: "RemoteResource", temp_path: str) -> None:
        raise NotImplementedError

    def format_error(self, exc: Exception) -> str:
        return str(exc)

    def after_finalize(
        self,
        resource: "RemoteResource",
        updated: bool,
        final_path: Optional[str],
    ) -> None:
        return

    def after_job(
        self,
        job: Dict[str, Any],
        plugin_state: Dict[str, Any],
    ) -> None:
        return


@dataclass
class RemoteResource:
    key: str
    relative_path: str
    remote_version: Optional[str]
    local_version: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ResourceListing:
    resources: List[RemoteResource]
    message: Optional[str] = None
    state_updates: Dict[str, Any] = field(default_factory=dict)


@dataclass
class LocalImportCandidate:
    source_path: str
    filename: str


@dataclass
class PlannedImportResource:
    job: Dict[str, Any]
    job_type: str
    source_path: str
    resource: RemoteResource


class PluginRegistry:
    def __init__(self) -> None:
        self._plugins: Dict[str, Plugin] = {}

    def register(self, plugin: Plugin) -> None:
        if not plugin.name:
            raise ValueError("Plugin must define a name")
        self._plugins[plugin.name] = plugin

    def get(self, name: str) -> Plugin:
        if name not in self._plugins:
            raise KeyError(f"Unknown plugin: {name}")
        return self._plugins[name]


class StateStore:
    def __init__(self, path: str) -> None:
        self.path = path
        self.data: Dict[str, Any] = {"etags": {}, "plugins": {}}

    def load(self) -> None:
        if os.path.exists(self.path):
            with open(self.path, "r", encoding="utf-8") as handle:
                self.data = json.load(handle)

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(self.data, handle, indent=2, sort_keys=True)
            handle.write("\n")

    def get_etag(self, key: str) -> Optional[str]:
        return self.data.get("etags", {}).get(key)

    def set_etag(self, key: str, value: Optional[str]) -> None:
        if value is None:
            return
        self.data.setdefault("etags", {})[key] = value

    def get_plugin_state(self, plugin: str) -> Dict[str, Any]:
        return self.data.setdefault("plugins", {}).setdefault(plugin, {})


def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def iter_manifest_paths(root: str) -> list[str]:
    manifest_paths: list[str] = []
    for dirpath, _, filenames in os.walk(root):
        for filename in filenames:
            if not filename.startswith("manifest-") or not filename.endswith(".json"):
                continue
            manifest_paths.append(os.path.join(dirpath, filename))
    return sorted(manifest_paths)


def validate_manifest_file(path: str, validation_root: str | None = None) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "manifest_path": path,
        "status": "malformed",
    }
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        result["error"] = str(exc)
        return result

    final_path = data.get("final_path")
    relative_path = data.get("relative_path")
    content_md5 = data.get("content_md5")
    if not isinstance(final_path, str) or not isinstance(content_md5, str):
        result["error"] = "manifest missing final_path or content_md5"
        return result

    result["final_path"] = final_path
    validated_path = final_path
    display_path = final_path
    if validation_root and isinstance(relative_path, str) and relative_path:
        rel_norm = os.path.normpath(relative_path)
        manifest_dir = os.path.dirname(path)
        adjacent_candidate = os.path.join(manifest_dir, os.path.basename(rel_norm))
        if os.path.exists(adjacent_candidate):
            validated_path = adjacent_candidate
        else:
            rel_dir = os.path.dirname(rel_norm)
            base_dir = manifest_dir
            if rel_dir not in {"", "."}:
                depth = len([part for part in rel_dir.split(os.sep) if part and part != "."])
                for _ in range(depth):
                    base_dir = os.path.dirname(base_dir)
            candidate_path = os.path.normpath(os.path.join(base_dir, rel_norm))
            if os.path.commonpath([os.path.abspath(candidate_path), os.path.abspath(validation_root)]) == os.path.abspath(validation_root):
                validated_path = candidate_path
            else:
                validated_path = os.path.join(validation_root, rel_norm)
        display_path = relative_path
    result["validated_path"] = validated_path
    result["display_path"] = display_path
    if not os.path.exists(validated_path):
        result["status"] = "missing"
        return result

    actual_md5 = md5sum(validated_path)
    result["actual_md5"] = actual_md5
    result["expected_md5"] = content_md5
    if actual_md5 != content_md5:
        result["status"] = "mismatch"
        return result

    result["status"] = "ok"
    return result


def atomic_replace(temp_path: str, final_path: str, overwrite: bool = False) -> None:
    if overwrite:
        _atomic_replace_overwrite(temp_path, final_path)
        return
    if os.path.exists(final_path):
        os.remove(temp_path)
        raise FileExistsError(f"Destination exists: {final_path}")
    try:
        os.link(temp_path, final_path)
    except FileExistsError as exc:
        os.remove(temp_path)
        raise FileExistsError(f"Destination exists: {final_path}") from exc
    except OSError as exc:
        if exc.errno in {errno.EXDEV, errno.EOPNOTSUPP, errno.ENOTSUP}:
            try:
                shutil.copy2(temp_path, final_path)
            except OSError as copy_exc:
                os.remove(temp_path)
                raise RuntimeError(
                    f"Failed to move {temp_path} to {final_path}: {copy_exc}"
                ) from copy_exc
            os.remove(temp_path)
            return
        os.remove(temp_path)
        raise RuntimeError(f"Failed to move {temp_path} to {final_path}: {exc}") from exc
    os.remove(temp_path)


def _atomic_replace_overwrite(temp_path: str, final_path: str) -> None:
    try:
        os.replace(temp_path, final_path)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            _safe_unlink(temp_path)
            raise RuntimeError(f"Failed to replace {final_path}: {exc}") from exc
    parent = os.path.dirname(final_path) or "."
    handle, bridge_path = tempfile.mkstemp(prefix=".replace-", dir=parent)
    os.close(handle)
    try:
        shutil.copy2(temp_path, bridge_path)
        os.replace(bridge_path, final_path)
    except OSError as exc:
        _safe_unlink(bridge_path)
        _safe_unlink(temp_path)
        raise RuntimeError(f"Failed to replace {final_path}: {exc}") from exc
    _safe_unlink(temp_path)


def _safe_unlink(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        return


def download_to_temp(path: str, temp_root: Optional[str], job_name: str) -> str:
    if temp_root:
        directory = os.path.join(temp_root, job_name)
    else:
        directory = os.path.dirname(path)
    ensure_dir(directory)
    handle, temp_path = tempfile.mkstemp(prefix="wyrmcache-download-", dir=directory)
    os.close(handle)
    return temp_path


def md5sum(path: str) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 64), b""):
            digest.update(chunk)
    return digest.hexdigest()


def latest_version_path(dest_path: str) -> Optional[str]:
    parent = os.path.dirname(dest_path)
    filename = os.path.basename(dest_path)
    version_dirs = _list_epoch_dirs(parent)
    if not version_dirs:
        return None
    latest = max(version_dirs)
    candidate = os.path.join(parent, str(latest), filename)
    if os.path.exists(candidate):
        return candidate
    return None


def select_versioned_path(
    dest_path: str, temp_path: str, keep_versions: int
) -> Optional[str]:
    latest_path = latest_version_path(dest_path)
    if latest_path and md5sum(latest_path) == md5sum(temp_path):
        return None

    parent = os.path.dirname(dest_path)
    filename = os.path.basename(dest_path)
    epoch = int(time.time())
    while True:
        version_dir = os.path.join(parent, str(epoch))
        if not os.path.exists(version_dir):
            break
        epoch += 1

    ensure_dir(version_dir)
    return os.path.join(version_dir, filename)


def _list_epoch_dirs(parent: str) -> List[int]:
    if not os.path.isdir(parent):
        return []
    epochs = []
    for name in os.listdir(parent):
        if not name.isdigit():
            continue
        path = os.path.join(parent, name)
        if os.path.isdir(path):
            epochs.append(int(name))
    return epochs


def _next_epoch_dir(parent: str) -> str:
    epoch = int(time.time())
    while True:
        version_dir = os.path.join(parent, str(epoch))
        if not os.path.exists(version_dir):
            return version_dir
        epoch += 1


def prune_versions(
    parent: str,
    filename: str,
    keep_versions: int,
    allow_multiple: bool = False,
    protected_versions: Optional[List[int]] = None,
) -> None:
    if keep_versions <= 0:
        return
    version_dirs = sorted(_list_epoch_dirs(parent))
    protected = set(protected_versions or [])
    prunable = [epoch for epoch in version_dirs if epoch not in protected]
    if len(prunable) <= keep_versions:
        return
    excess = len(prunable) - keep_versions
    if excess > 1 and not allow_multiple:
        raise RuntimeError(
            f"refusing to prune {excess} versions under {parent}; check keep_versions"
        )
    trash_root = os.path.join(parent, ".to-be-deleted")
    for epoch in prunable[:excess]:
        version_dir = os.path.join(parent, str(epoch))
        if os.path.isdir(version_dir):
            ensure_dir(trash_root)
            trash_target = os.path.join(trash_root, str(epoch))
            if os.path.exists(trash_target):
                trash_target = os.path.join(trash_root, f"{epoch}-{int(time.time())}")
            shutil.move(version_dir, trash_target)


def finalize_download(
    temp_path: str,
    dest_path: str,
    keep_versions: Optional[int],
    base_version_root: Optional[str],
    base_relative_path: Optional[str],
    allow_multiple_prunes: bool = False,
    protected_versions: Optional[List[int]] = None,
    overwrite_existing: bool = False,
) -> Tuple[bool, Optional[str]]:
    final_path = dest_path
    if keep_versions:
        final_path = select_versioned_path(dest_path, temp_path, keep_versions)
        if final_path is None:
            os.remove(temp_path)
            return False, None
    elif base_version_root and base_relative_path:
        latest_path = latest_versioned_file(base_version_root, base_relative_path)
        if latest_path and md5sum(latest_path) == md5sum(temp_path):
            os.remove(temp_path)
            _remove_if_empty(os.path.dirname(dest_path))
            return False, None

    try:
        atomic_replace(temp_path, final_path, overwrite=overwrite_existing)
    except FileExistsError:
        return False, final_path

    if keep_versions:
        prune_versions(
            os.path.dirname(dest_path),
            os.path.basename(dest_path),
            keep_versions,
            allow_multiple=allow_multiple_prunes,
            protected_versions=protected_versions,
        )
    return True, final_path


def write_manifest(
    final_path: str,
    job_config: Dict[str, Any],
    resource: RemoteResource,
    plugin_name: str,
    local_version: Optional[str],
    remote_version: Optional[str],
) -> str:
    """Write a per-resource manifest alongside the downloaded file."""
    manifest_key = f"{resource.key}:{resource.relative_path}"
    manifest_name = f"manifest-{hashlib.md5(manifest_key.encode('utf-8')).hexdigest()}.json"
    manifest_path = os.path.join(os.path.dirname(final_path), manifest_name)
    effective_local = local_version if local_version is not None else remote_version
    payload = {
        "job_name": job_name_for_config(job_config),
        "plugin": plugin_name,
        "resource_key": resource.key,
        "relative_path": resource.relative_path,
        "final_path": final_path,
        "downloaded_at": int(time.time()),
        "local_version": effective_local,
        "remote_version": remote_version,
        "content_md5": md5sum(final_path),
        "config_keep_versions": job_config.get("keep_versions"),
        "job_config_b64": base64.b64encode(
            json.dumps(job_config, sort_keys=True).encode("utf-8")
        ).decode("ascii"),
    }
    with open(manifest_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return manifest_path


def make_read_only(path: str) -> None:
    """Mark a file as read-only."""
    try:
        os.chmod(path, 0o444)
    except OSError:
        return


def _remove_if_empty(path: str) -> None:
    try:
        os.rmdir(path)
    except OSError:
        return


def latest_versioned_file(base_root: str, relpath: str) -> Optional[str]:
    version_dirs = sorted(_list_epoch_dirs(base_root), reverse=True)
    for epoch in version_dirs:
        candidate = os.path.join(base_root, str(epoch), relpath)
        if os.path.exists(candidate):
            return candidate
    return None


def _normalize_protected_versions(values: Any) -> List[int]:
    if values is None:
        return []
    if isinstance(values, (str, int)):
        values = [values]
    if not isinstance(values, list):
        raise ValueError("protected_versions must be a list of epoch values")
    normalized: List[int] = []
    for value in values:
        if isinstance(value, int):
            normalized.append(value)
            continue
        if isinstance(value, str) and value.isdigit():
            normalized.append(int(value))
            continue
        raise ValueError("protected_versions must contain epoch integers")
    return normalized


def resolve_job_config(job: Dict[str, Any], downloads_dir: str) -> Dict[str, Any]:
    """Return a normalized job config with defaults and output paths applied."""
    job_config = dict(job)
    protected_versions = _normalize_protected_versions(job_config.get("protected_versions"))
    keep_versions = job_config.get("keep_versions", 3)
    if keep_versions is not None:
        try:
            keep_versions = int(keep_versions)
        except (TypeError, ValueError) as exc:
            raise ValueError("keep_versions must be an integer") from exc
        if keep_versions <= 0:
            keep_versions = None
    job_config["keep_versions"] = keep_versions
    job_config["protected_versions"] = protected_versions
    if job_config.get("disable_versioning"):
        job_config["keep_versions"] = None
        job_config["use_epoch_dirs"] = False
    if "allow_multiple_prunes" not in job_config:
        job_config["allow_multiple_prunes"] = False

    name = job_name_for_config(job_config)
    plugin_name = job_type_for_config(job_config)
    use_epoch_dirs = job_config.get("use_epoch_dirs", True)
    if plugin_name in {"git", "git_shallow_clone"}:
        use_epoch_dirs = False
    if job_config.get("disable_versioning"):
        use_epoch_dirs = False
    job_config["use_epoch_dirs"] = use_epoch_dirs
    if "output_dir" not in job_config:
        if not use_epoch_dirs:
            job_config["output_dir"] = os.path.join(downloads_dir, name)
            job_config["keep_versions"] = None
        elif keep_versions:
            job_config["output_dir"] = os.path.join(downloads_dir, name)
        else:
            job_config["base_output_dir"] = os.path.join(downloads_dir, name)
            epoch = int(time.time())
            job_config["output_dir"] = os.path.join(
                job_config["base_output_dir"], str(epoch)
            )
    if (
        plugin_name == "wget_crawler"
        and job_config.get("keep_versions")
        and not job_config.get("disable_versioning")
    ):
        version_root = job_config.get("output_dir", os.path.join(downloads_dir, name))
        version_dir = _next_epoch_dir(version_root)
        job_config["version_root"] = version_root
        job_config["output_dir"] = version_dir
        job_config["output_dir_is_versioned"] = True
        job_config["prune_keep_versions"] = job_config.get("keep_versions")
        job_config["keep_versions"] = None
        job_config["use_epoch_dirs"] = False
    output_dir = job_config.get("output_dir")
    if (
        "dest_dir" not in job_config
        and output_dir
        and not job_config.get("output_dir_is_versioned")
    ):
        if os.path.basename(output_dir) != name:
            job_config["dest_dir"] = name
    return job_config


def run_job(plugin: Plugin, job: Dict[str, Any], state: StateStore, downloads_dir: str) -> PluginResult:
    return _run_plugin_job(plugin, job, state, downloads_dir)


def run_imported_resource(
    plugin: Plugin,
    planned: PlannedImportResource,
    state: StateStore,
    downloads_dir: str,
) -> PluginResult:
    job_config = resolve_job_config(planned.job, downloads_dir)
    command_cwd = resolve_job_cwd(job_config)
    job_env = job_config.get("env")
    plugin_state = state.get_plugin_state(plugin.name)
    versions = dict(plugin_state.get("versions", {}))
    resource = planned.resource
    if resource.remote_version is None:
        resource.remote_version = md5sum(planned.source_path)
    local_version = resource.local_version or versions.get(resource.key)
    try:
        updated_flag, skipped_flag, _, _ = _materialize_resource(
            plugin=plugin,
            job_config=job_config,
            resource=resource,
            local_version=local_version,
            versions=versions,
            job_env=job_env,
            command_cwd=command_cwd,
            materialize=lambda temp_path: shutil.copy2(planned.source_path, temp_path),
        )
    finally:
        _cleanup_temp_root(
            job_config.get("temp_root"),
            job_name_for_config(job_config),
        )

    plugin_state["versions"] = versions
    _update_job_run_status(
        plugin_state,
        job_config,
        _effective_frequency(job_config, plugin_state),
        "ok",
    )
    plugin.after_job(job_config, plugin_state)
    if updated_flag:
        return PluginResult(updated=True, message="downloaded 1 resource(s)", changed=1)
    if skipped_flag:
        return PluginResult(updated=False, message="skipped 1 resource(s)", skipped=1)
    return PluginResult(updated=False, message="no new resources")


def run_typed_job(
    registry: PluginRegistry,
    job: Dict[str, Any],
    state: StateStore,
    downloads_dir: str,
) -> PluginResult:
    job_type = job_type_for_config(job)
    if not job_type:
        raise ValueError("Job missing type")
    if is_core_action_type(job_type):
        from .core_actions import run_core_action_job

        return run_core_action_job(job, state, downloads_dir)
    plugin = registry.get(job_type)
    job_config = dict(job)
    job_config.setdefault("type", job_type)
    job_config.setdefault("plugin", job_type)
    return _run_plugin_job(plugin, job_config, state, downloads_dir)


def _run_plugin_job(plugin: Plugin, job: Dict[str, Any], state: StateStore, downloads_dir: str) -> PluginResult:
    """Execute a job using the plugin workflow and update state."""
    job_config = resolve_job_config(job, downloads_dir)
    command_cwd = resolve_job_cwd(job_config)
    job_env = job_config.get("env")
    plugin_state = state.get_plugin_state(plugin.name)
    versions = dict(plugin_state.get("versions", {}))
    local_state = dict(plugin_state)
    local_state["versions"] = dict(versions)
    job_frequency = _effective_frequency(job_config, plugin_state)
    if job_frequency and _should_skip_frequency(job_config, plugin_state, job_frequency):
        return PluginResult(
            updated=False,
            message=f"skipped by frequency ({job_frequency})",
            skipped=1,
        )
    _run_command(
        job_config.get("pre_command"),
        "pre_command",
        job_config.get("stdout_log_path"),
        job_config.get("stderr_log_path"),
        job_env,
        command_cwd,
    )
    if job_config.get("output", True) is False:
        command = job_config.get("command")
        if not command:
            raise ValueError("output=false requires a job command")
        _run_command(
            command,
            "command",
            job_config.get("stdout_log_path"),
            job_config.get("stderr_log_path"),
            job_env,
            command_cwd,
        )
        _update_job_run_status(plugin_state, job_config, job_frequency, "ok")
        _run_command(
            job_config.get("post_command"),
            "post_command",
            job_config.get("stdout_log_path"),
            job_config.get("stderr_log_path"),
            job_env,
            command_cwd,
        )
        _cleanup_temp_root(
            job_config.get("temp_root"),
            job_name_for_config(job_config),
        )
        return PluginResult(updated=False, message="executed without output")
    try:
        listing = plugin.list_resources(job_config, local_state)
    except Exception as exc:
        raise RuntimeError(plugin.format_error(exc)) from exc
    plugin_state.update(listing.state_updates)

    if not listing.resources:
        return PluginResult(
            updated=False,
            message=listing.message or "no resources",
        )

    updated = 0
    skipped = 0
    tracer = get_tracer()
    for resource in listing.resources:
        local_version = resource.local_version or versions.get(resource.key)
        with start_span(
            tracer,
            "wyrmcache.download",
            {
                "plugin.name": plugin.name,
                "resource.key": resource.key,
                "resource.relative_path": resource.relative_path,
            },
        ) as download_span:
            try:
                abs_dest_path = resolve_resource_path(
                    job_config,
                    resource.relative_path,
                )
                base_root, relpath = _base_version_parts(
                    abs_dest_path,
                    job_config.get("base_output_dir"),
                    job_config.get("output_dir"),
                )
                if resource.remote_version is not None and local_version == resource.remote_version:
                    if download_span is not None:
                        download_span.set_attribute("download.updated", False)
                        download_span.set_attribute("download.skipped", True)
                        download_span.set_attribute("download.skip_reason", "version_match")
                    skipped += 1
                    continue

                ensure_dir(os.path.dirname(abs_dest_path))
                temp_root = job_config.get("temp_root")
                job_name = job_name_for_config(job_config)
                updated_flag, skipped_flag, final_path, finalize_attrs = _materialize_resource(
                    plugin=plugin,
                    job_config=job_config,
                    resource=resource,
                    local_version=local_version,
                    versions=versions,
                    job_env=job_env,
                    command_cwd=command_cwd,
                    materialize=lambda temp_path: _fetch_plugin_resource(
                        plugin,
                        resource,
                        temp_path,
                    ),
                )
                _set_plugin_timing_attributes(download_span, resource.meta.get("otel_timings"))
                if updated_flag:
                    updated += 1
                if skipped_flag:
                    skipped += 1
                if download_span is not None:
                    download_span.set_attribute("download.updated", updated_flag)
                    download_span.set_attribute("download.skipped", not updated_flag)
                    if skipped_flag and not updated_flag:
                        download_span.set_attribute("download.skip_reason", "version_compare")
                    if final_path:
                        download_span.set_attribute("download.final_path", final_path)
                    for key, value in finalize_attrs.items():
                        download_span.set_attribute(key, value)
            except Exception as exc:
                if download_span is not None:
                    mark_span_error(download_span, exc)
                raise

    plugin_state["versions"] = versions
    _update_job_run_status(plugin_state, job_config, job_frequency, "ok")

    _run_command(
        job_config.get("post_command"),
        "post_command",
        job_config.get("stdout_log_path"),
        job_config.get("stderr_log_path"),
        job_env,
        command_cwd,
    )
    _cleanup_temp_root(
        job_config.get("temp_root"),
        job_name_for_config(job_config),
    )
    plugin.after_job(job_config, plugin_state)
    if updated:
        if skipped:
            return PluginResult(
                updated=True,
                message=f"downloaded {updated} resource(s), skipped {skipped}",
                changed=updated,
                skipped=skipped,
            )
        return PluginResult(
            updated=True,
            message=f"downloaded {updated} resource(s)",
            changed=updated,
        )
    if skipped:
        return PluginResult(
            updated=False,
            message=f"skipped {skipped} resource(s)",
            skipped=skipped,
        )
    return PluginResult(updated=False, message="no new resources")


def _fetch_plugin_resource(plugin: Plugin, resource: RemoteResource, temp_path: str) -> None:
    try:
        plugin.fetch(resource, temp_path)
    except Exception as exc:
        raise RuntimeError(plugin.format_error(exc)) from exc


def _materialize_resource(
    *,
    plugin: Plugin,
    job_config: Dict[str, Any],
    resource: RemoteResource,
    local_version: Optional[str],
    versions: Dict[str, Any],
    job_env: Optional[Dict[str, Any]],
    command_cwd: Optional[str],
    materialize: Callable[[str], None],
) -> tuple[bool, bool, Optional[str], Dict[str, Any]]:
    abs_dest_path = resolve_resource_path(
        job_config,
        resource.relative_path,
    )
    base_root, relpath = _base_version_parts(
        abs_dest_path,
        job_config.get("base_output_dir"),
        job_config.get("output_dir"),
    )
    if resource.remote_version is not None and local_version == resource.remote_version:
        return False, True, None, {
            "download.finalize.updated": False,
            "download.manifest_written": False,
            "download.pruned_versions": False,
            "download.overwrite_existing": bool(job_config.get("overwrite_destination", False)),
        }

    ensure_dir(os.path.dirname(abs_dest_path))
    temp_root = job_config.get("temp_root")
    job_name = job_name_for_config(job_config)
    temp_path = download_to_temp(abs_dest_path, temp_root, job_name)
    materialize(temp_path)

    if _version_override_says_same(
        job_config.get("version_compare_command"),
        local_version,
        resource.remote_version,
        base_root,
        relpath,
        temp_path,
        job_config.get("stdout_log_path"),
        job_config.get("stderr_log_path"),
        job_env,
        command_cwd,
    ):
        os.remove(temp_path)
        return False, True, None, {
            "download.finalize.updated": False,
            "download.manifest_written": False,
            "download.pruned_versions": False,
            "download.overwrite_existing": bool(job_config.get("overwrite_destination", False)),
        }

    updated_flag, final_path = finalize_download(
        temp_path,
        abs_dest_path,
        job_config.get("keep_versions"),
        base_root,
        relpath,
        allow_multiple_prunes=job_config.get("allow_multiple_prunes", False),
        protected_versions=job_config.get("protected_versions"),
        overwrite_existing=job_config.get("overwrite_destination", False),
    )
    manifest_written = False
    pruned_versions = False
    if updated_flag:
        if final_path:
            manifest_path = write_manifest(
                final_path,
                job_config,
                resource,
                plugin.name,
                local_version,
                resource.remote_version,
            )
            make_read_only(final_path)
            make_read_only(manifest_path)
            manifest_written = True
        prune_keep = job_config.get("prune_keep_versions")
        if prune_keep:
            prune_versions(
                job_config.get("version_root", os.path.dirname(abs_dest_path)),
                os.path.basename(abs_dest_path),
                prune_keep,
                allow_multiple=job_config.get("allow_multiple_prunes", False),
                protected_versions=job_config.get("protected_versions"),
            )
            pruned_versions = True
    if resource.remote_version is not None:
        versions[resource.key] = resource.remote_version
    plugin.after_finalize(resource, updated_flag, final_path)
    return updated_flag, not updated_flag, final_path, {
        "download.finalize.updated": updated_flag,
        "download.manifest_written": manifest_written,
        "download.pruned_versions": pruned_versions,
        "download.overwrite_existing": bool(job_config.get("overwrite_destination", False)),
    }


def _base_version_parts(
    dest_path: str, base_output_dir: Optional[str], output_dir: Optional[str]
) -> Tuple[Optional[str], Optional[str]]:
    if not base_output_dir or not output_dir:
        return None, None
    try:
        rel = os.path.relpath(dest_path, output_dir)
    except ValueError:
        return None, None
    if rel.startswith(".."):
        return None, None
    return base_output_dir, rel


def resolve_resource_path(job_config: Dict[str, Any], relative_path: str) -> str:
    """Build an absolute path for a resource from a relative path."""
    if os.path.isabs(relative_path):
        return relative_path
    output_dir = job_config.get("output_dir")
    if not output_dir:
        raise ValueError("Job output_dir is required for relative paths")
    return os.path.abspath(os.path.join(output_dir, relative_path))


def _append_log(path: Optional[str], data: Any) -> None:
    if not path or data is None:
        return
    if data == "":
        return
    directory = os.path.dirname(path)
    if directory:
        ensure_dir(directory)
    if isinstance(data, bytes):
        text = data.decode("utf-8", errors="replace")
    else:
        text = str(data)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(text)
        if not text.endswith("\n"):
            handle.write("\n")


def _format_command(command: Any, shell: bool) -> str:
    if shell and isinstance(command, str):
        return command
    if isinstance(command, (list, tuple)):
        parts = [str(item) for item in command]
        return shlex.join(parts)
    return str(command)


def _log_subprocess_command(
    stdout_log_path: Optional[str],
    command: Any,
    shell: bool = False,
) -> None:
    _append_log(stdout_log_path, f"command: {_format_command(command, shell)}")


def _cleanup_temp_root(temp_root: Optional[str], job_name: str) -> None:
    if not temp_root or not job_name:
        return
    root = os.path.abspath(temp_root)
    job_root = os.path.abspath(os.path.join(temp_root, job_name))
    if os.path.commonpath([root, job_root]) != root:
        return
    if not os.path.exists(job_root):
        return
    try:
        os.rmdir(job_root)
    except OSError:
        shutil.rmtree(job_root, ignore_errors=True)
    current = os.path.dirname(job_root)
    while current.startswith(root):
        try:
            os.rmdir(current)
        except OSError:
            return
        if current == root:
            return
        current = os.path.dirname(current)


def _run_command(
    command: Optional[str],
    label: str,
    stdout_log_path: Optional[str] = None,
    stderr_log_path: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    cwd: Optional[str] = None,
) -> None:
    """Run a shell command and raise if it fails."""
    if not command:
        return
    _log_subprocess_command(stdout_log_path, command, shell=True)
    result = run_subprocess(
        command,
        shell=True,
        capture_output=True,
        text=True,
        check=False,
        env=env,
        cwd=cwd,
    )
    _append_log(stdout_log_path, result.stdout)
    _append_log(stderr_log_path, result.stderr)
    if result.returncode != 0:
        stderr = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"{label} failed: {stderr or 'command failed'}")


def _set_plugin_timing_attributes(
    span: Any,
    timings: Any,
) -> None:
    if span is None or not isinstance(timings, dict):
        return
    for phase, metrics in timings.items():
        if not isinstance(phase, str) or not isinstance(metrics, dict):
            continue
        for key, value in metrics.items():
            if key == "phase":
                continue
            if isinstance(value, (bool, int, float, str)):
                span.set_attribute(f"plugin.timing.{phase}.{key}", value)


def _version_override_says_same(
    command: Optional[str],
    local_version: Optional[str],
    remote_version: Optional[str],
    base_root: Optional[str],
    relpath: Optional[str],
    temp_path: str,
    stdout_log_path: Optional[str] = None,
    stderr_log_path: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    cwd: Optional[str] = None,
) -> bool:
    """Return True when the override command treats local/remote as the same."""
    if not command:
        return False
    local_path = None
    if base_root and relpath:
        local_path = latest_versioned_file(base_root, relpath)
    if not local_path or not os.path.exists(local_path):
        return False

    merged_env = merge_subprocess_env(env)
    merged_env["LOCAL_PATH"] = local_path
    merged_env["REMOTE_PATH"] = temp_path
    if local_version is not None:
        merged_env["LOCAL_VERSION"] = local_version
    if remote_version is not None:
        merged_env["REMOTE_VERSION"] = remote_version
    _log_subprocess_command(stdout_log_path, command, shell=True)
    result = run_subprocess(
        command,
        shell=True,
        env=merged_env,
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
    )
    _append_log(stdout_log_path, result.stdout)
    _append_log(stderr_log_path, result.stderr)
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    raise RuntimeError(f"version_compare_command failed with {result.returncode}")


def _effective_frequency(job_config: Dict[str, Any], plugin_state: Dict[str, Any]) -> Optional[str]:
    """Return the configured frequency for this job."""
    job_frequency = job_config.get("frequency")
    if not job_frequency:
        return None
    return job_frequency


def _should_skip_frequency(
    job_config: Dict[str, Any], plugin_state: Dict[str, Any], frequency: str
) -> bool:
    """Return True when the last run is too recent for the frequency."""
    job_key = job_key_for_config(job_config)
    last_run = plugin_state.get("last_run", {}).get(job_key)
    if last_run is None:
        return False
    min_interval = _frequency_seconds(frequency)
    return (time.time() - last_run) < min_interval


def _update_job_run_status(
    plugin_state: Dict[str, Any],
    job_config: Dict[str, Any],
    frequency: Optional[str],
    status: str,
) -> None:
    """Persist last run time and status when frequency tracking is enabled."""
    if not frequency:
        return
    job_key = job_key_for_config(job_config)
    plugin_state.setdefault("last_run", {})[job_key] = time.time()
    plugin_state.setdefault("last_status", {})[job_key] = status


def _frequency_seconds(value: str) -> int:
    """Convert frequency value to minimum seconds between runs."""
    normalized = value.strip().lower()
    match = re.match(r"^(\d+(?:\.\d+)?)?\s*([a-z]+)$", normalized)
    if not match:
        raise ValueError(f"Unknown frequency: {value}")
    amount_text, unit_text = match.groups()
    amount = float(amount_text) if amount_text else 1.0
    if amount <= 0:
        raise ValueError(f"Unknown frequency: {value}")
    aliases = {
        "min": "minute",
        "mins": "minute",
        "minute": "minute",
        "minutes": "minute",
        "hour": "hour",
        "hours": "hour",
        "day": "day",
        "days": "day",
        "week": "week",
        "weeks": "week",
        "month": "month",
        "months": "month",
        "year": "year",
        "years": "year",
    }
    unit = aliases.get(unit_text)
    if not unit:
        raise ValueError(f"Unknown frequency: {value}")
    base = {
        "minute": 60,
        "hour": 60 * 60,
        "day": 60 * 60 * 24,
        "week": 60 * 60 * 24 * 7,
        "month": 60 * 60 * 24 * 30,
        "year": 60 * 60 * 24 * 365,
    }[unit]
    return int(amount * base)


def job_key_for_config(job_config: Dict[str, Any]) -> str:
    """Return a stable key for job frequency tracking."""
    job_type = job_type_for_config(job_config) or "job"
    return f"{job_type}:{job_name_for_config(job_config)}"


def resolve_job_cwd(
    job_config: Dict[str, Any],
    default_cwd: Optional[str] = None,
) -> Optional[str]:
    raw_value = job_config.get("cwd")
    if raw_value is None:
        return default_cwd
    if not isinstance(raw_value, str):
        raise ValueError("cwd must be a string when provided")
    text = raw_value.strip()
    if not text:
        return default_cwd
    if os.path.isabs(text):
        return text
    output_dir = job_config.get("output_dir")
    if output_dir:
        return os.path.abspath(os.path.join(output_dir, text))
    return os.path.abspath(text)
