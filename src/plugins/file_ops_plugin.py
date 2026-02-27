from __future__ import annotations

import fnmatch
import hashlib
import os
import shlex
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

from ..core import Plugin, RemoteResource, ResourceListing, _append_log
from ..subprocess_wrapper import run_subprocess
from .common import record_timing


def _normalize_globs(value: Any, field_name: str) -> list[str]:
    if value is None:
        return ["**/*"] if field_name == "include" else []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return value
    raise ValueError(f"{field_name} must be a string or list of strings")


def _coerce_bool(value: Any, field_name: str, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise ValueError(f"{field_name} must be a boolean when provided")


def _normalize_rsync_args(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return shlex.split(value)
    if isinstance(value, list):
        normalized: list[str] = []
        for item in value:
            if isinstance(item, str):
                normalized.extend(shlex.split(item))
            else:
                normalized.append(str(item))
        return normalized
    raise ValueError("rsync_args must be a string or list")


def _normalize_link_policy(value: Any, allow_symlinks_fallback: bool) -> str:
    if value is None:
        return "follow" if allow_symlinks_fallback else "reject"
    policy = str(value).strip().lower()
    if policy not in {"reject", "follow"}:
        raise ValueError("link_policy must be one of: reject, follow")
    return policy


def _normalize_transfer_mode(value: Any) -> str:
    if value is None:
        return "copy"
    mode = str(value).strip().lower()
    if mode not in {"copy", "hardlink"}:
        raise ValueError("transfer_mode must be one of: copy, hardlink")
    return mode


def _normalize_metadata_policy(value: Any) -> str:
    if value is None:
        return "preserve"
    policy = str(value).strip().lower()
    if policy not in {"preserve", "minimal"}:
        raise ValueError("metadata_policy must be one of: preserve, minimal")
    return policy


def _normalize_sync_mode(value: Any) -> str:
    if value is None:
        return "present"
    mode = str(value).strip().lower()
    if mode not in {"present", "mirror"}:
        raise ValueError("sync_mode must be one of: present, mirror")
    return mode


def _normalize_optional_non_negative_int(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a non-negative integer when provided")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{field_name} must be a non-negative integer when provided"
        ) from exc
    if number < 0:
        raise ValueError(f"{field_name} must be a non-negative integer when provided")
    return number


def _normalize_mode(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an octal string like '0644'")
    text = str(value).strip()
    if not text:
        raise ValueError(f"{field_name} must be an octal string like '0644'")
    if text.startswith("0o"):
        text = text[2:]
    if any(ch not in "01234567" for ch in text):
        raise ValueError(f"{field_name} must be an octal string like '0644'")
    return int(text, 8)


def _prepare_destination_root(
    dest_root: str,
    *,
    create_dest_dir: bool,
    dir_mode: int | None,
) -> None:
    if os.path.isdir(dest_root):
        return
    if not create_dest_dir:
        raise ValueError(f"destination root must exist as a directory: {dest_root}")
    parent = os.path.dirname(dest_root) or os.path.sep
    if not os.path.isdir(parent):
        raise ValueError(f"destination root parent must exist as a directory: {parent}")
    if not os.access(parent, os.W_OK | os.X_OK):
        raise PermissionError(
            f"destination root parent is not writable/executable: {parent}"
        )
    os.mkdir(dest_root)
    if dir_mode is not None:
        os.chmod(dest_root, dir_mode)


def _collect_matching_files(
    source_dir: str,
    include_globs: list[str],
    exclude_globs: list[str],
    link_policy: str,
) -> list[tuple[str, str]]:
    source_root = Path(source_dir).resolve()
    if not source_root.exists():
        raise ValueError(f"source_dir does not exist: {source_dir}")
    if not source_root.is_dir():
        raise ValueError(f"source_dir must be a directory: {source_dir}")
    if not os.access(source_root, os.R_OK | os.X_OK):
        raise PermissionError(f"source_dir is not readable/executable: {source_dir}")

    matches: dict[str, str] = {}
    for pattern in include_globs:
        for path in source_root.glob(pattern):
            if not path.is_file():
                continue
            if path.is_symlink() and link_policy == "reject":
                continue
            relpath = path.relative_to(source_root).as_posix()
            matches[relpath] = str(path)

    filtered: list[tuple[str, str]] = []
    for relpath, full in sorted(matches.items()):
        if any(fnmatch.fnmatch(relpath, pattern) for pattern in exclude_globs):
            continue
        filtered.append((relpath, full))
    return filtered


def _file_version(path: str) -> str:
    stat = os.stat(path)
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 64), b""):
            digest.update(chunk)
    return f"md5:{digest.hexdigest()}|size:{stat.st_size}|mtime_ns:{stat.st_mtime_ns}"


def _check_readable_file(path: str, link_policy: str) -> None:
    if not os.path.exists(path):
        raise FileNotFoundError(f"source file missing: {path}")
    if not os.path.isfile(path):
        raise ValueError(f"source path is not a regular file: {path}")
    if os.path.islink(path):
        if link_policy == "reject":
            raise ValueError(f"source file must not be a symlink: {path}")
        real = os.path.realpath(path)
        if not os.path.exists(real):
            raise FileNotFoundError(f"symlink target missing: {path}")
        if not os.path.isfile(real):
            raise ValueError(f"symlink target must be a regular file: {path}")
        if not os.access(real, os.R_OK):
            raise PermissionError(f"symlink target is not readable: {path}")
    if not os.access(path, os.R_OK):
        raise PermissionError(f"source file is not readable: {path}")


def _check_destination_access(path: str, protect_destination: bool) -> None:
    abs_path = os.path.abspath(path)
    parent = os.path.dirname(abs_path)
    existing_parent = parent
    while existing_parent and not os.path.exists(existing_parent):
        next_parent = os.path.dirname(existing_parent)
        if next_parent == existing_parent:
            break
        existing_parent = next_parent
    if not os.path.isdir(existing_parent):
        raise ValueError(f"destination parent is not a directory: {existing_parent}")
    if not os.access(existing_parent, os.W_OK | os.X_OK):
        raise PermissionError(
            f"destination parent is not writable/executable: {existing_parent}"
        )
    if protect_destination and os.path.exists(abs_path):
        raise FileExistsError(f"destination exists and is protected: {abs_path}")


def _resolve_destination_root(output_dir: str, dest_prefix: str) -> str:
    output_dir_abs = os.path.abspath(output_dir)
    if os.path.isabs(dest_prefix):
        return os.path.abspath(dest_prefix)
    dest_root = os.path.abspath(os.path.join(output_dir_abs, dest_prefix))
    if os.path.commonpath([output_dir_abs, dest_root]) != output_dir_abs:
        raise ValueError(f"resolved destination escapes output_dir: {dest_prefix}")
    return dest_root


def _validate_destination_root(dest_root: str) -> None:
    if not os.path.isdir(dest_root):
        raise ValueError(f"destination root must exist as a directory: {dest_root}")
    if not os.access(dest_root, os.W_OK | os.X_OK):
        raise PermissionError(
            f"destination root is not writable/executable: {dest_root}"
        )


def _copy_with_strategy(
    source_path: str,
    temp_path: str,
    prefer_rsync: bool,
    rsync_args: list[str],
    transfer_mode: str,
    metadata_policy: str,
) -> Dict[str, Any]:
    started = time.perf_counter()
    if transfer_mode == "hardlink":
        try:
            os.link(source_path, temp_path)
            return {
                "duration_s": time.perf_counter() - started,
                "method": "hardlink",
            }
        except OSError:
            transfer_mode = "copy"
    if transfer_mode != "copy":
        raise ValueError(f"unknown transfer_mode: {transfer_mode}")

    if prefer_rsync and shutil.which("rsync"):
        rsync_flavor = _detect_rsync_flavor()
        cmd = ["rsync", "-a"]
        if metadata_policy == "minimal":
            if rsync_flavor != "openrsync":
                cmd.extend(["--no-times", "--no-perms"])
        cmd.extend(rsync_args)
        cmd.extend(["--", source_path, temp_path])
        try:
            run_subprocess(cmd, check=True, capture_output=True, text=True)
            return {
                "duration_s": time.perf_counter() - started,
                "method": "rsync",
            }
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or "").lower()
            if "unknown option" not in stderr and "illegal option" not in stderr:
                raise

    if shutil.which("cp"):
        cmd = ["cp"]
        if metadata_policy == "preserve":
            cmd.append("-p")
        cmd.extend(["--", source_path, temp_path])
        run_subprocess(cmd, check=True, capture_output=True, text=True)
        return {
            "duration_s": time.perf_counter() - started,
            "method": "cp",
        }

    if metadata_policy == "preserve":
        shutil.copy2(source_path, temp_path)
    else:
        shutil.copyfile(source_path, temp_path)
    return {
        "duration_s": time.perf_counter() - started,
        "method": "python",
    }


def _detect_rsync_flavor() -> str:
    try:
        result = run_subprocess(
            ["rsync", "--version"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return "unknown"
    banner = f"{result.stdout}\n{result.stderr}".lower()
    if "openrsync" in banner:
        return "openrsync"
    if "rsync version" in banner:
        return "gnu"
    return "unknown"


def _atomic_remove(path: str) -> Dict[str, Any]:
    started = time.perf_counter()
    directory = os.path.dirname(path)
    handle, tombstone = tempfile.mkstemp(prefix=".moved-", dir=directory)
    os.close(handle)
    os.remove(tombstone)
    os.replace(path, tombstone)
    os.remove(tombstone)
    return {
        "duration_s": time.perf_counter() - started,
        "method": "atomic_rename_unlink",
    }


def _managed_destination_deletes(
    dest_root: str,
    include_globs: list[str],
    exclude_globs: list[str],
    source_relpaths: set[str],
) -> list[str]:
    dest_root = os.path.abspath(dest_root)
    if dest_root == os.path.sep:
        raise ValueError("refusing mirror delete on filesystem root")
    if not os.path.isdir(dest_root):
        return []
    deletes: list[str] = []
    for dirpath, _, filenames in os.walk(dest_root):
        for name in filenames:
            abs_path = os.path.join(dirpath, name)
            rel_under_root = os.path.relpath(abs_path, dest_root).replace(os.sep, "/")
            rel_path_obj = Path(rel_under_root)
            include_all = include_globs == ["**/*"]
            if not include_all and not any(rel_path_obj.match(pat) for pat in include_globs):
                continue
            if any(rel_path_obj.match(pat) for pat in exclude_globs):
                continue
            if rel_under_root in source_relpaths:
                continue
            deletes.append(abs_path)
    deletes.sort()
    return deletes


def _resolve_destination_root(output_dir: str, dest_prefix: str) -> str:
    output_dir_abs = os.path.abspath(output_dir)
    if os.path.isabs(dest_prefix):
        return os.path.abspath(dest_prefix)
    dest_root = os.path.abspath(os.path.join(output_dir_abs, dest_prefix))
    if os.path.commonpath([output_dir_abs, dest_root]) != output_dir_abs:
        raise ValueError(f"resolved destination escapes output_dir: {dest_prefix}")
    return dest_root


def _validate_destination_root(dest_root: str) -> None:
    if not os.path.isdir(dest_root):
        raise ValueError(f"destination root must exist as a directory: {dest_root}")
    if not os.access(dest_root, os.W_OK | os.X_OK):
        raise PermissionError(
            f"destination root is not writable/executable: {dest_root}"
        )


class _BaseFilePlugin(Plugin):
    plugin_name = ""
    move_after_finalize = False

    @property
    def name(self) -> str:
        return self.plugin_name

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        source_dir_raw = job.get("source_dir")
        if not source_dir_raw or not isinstance(source_dir_raw, str):
            raise ValueError(f"{self.name} plugin requires 'source_dir'")
        include_globs = _normalize_globs(job.get("include"), "include")
        exclude_globs = _normalize_globs(job.get("exclude"), "exclude")

        overwrite_destination = _coerce_bool(
            job.get("overwrite_destination", job.get("overwrite")),
            "overwrite_destination",
            False,
        )
        protect_destination = _coerce_bool(
            job.get("protect_destination"),
            "protect_destination",
            not overwrite_destination,
        )
        dry_run = _coerce_bool(job.get("dry_run"), "dry_run", False)
        link_policy = _normalize_link_policy(
            job.get("link_policy"),
            _coerce_bool(job.get("allow_symlinks"), "allow_symlinks", False),
        )
        prefer_rsync = _coerce_bool(job.get("use_rsync"), "use_rsync", True)
        create_dest_dir = _coerce_bool(
            job.get("create_dest_dir"),
            "create_dest_dir",
            False,
        )
        file_mode = _normalize_mode(job.get("file_mode"), "file_mode")
        dir_mode = _normalize_mode(job.get("dir_mode"), "dir_mode")
        rsync_args = _normalize_rsync_args(job.get("rsync_args"))
        transfer_mode = _normalize_transfer_mode(job.get("transfer_mode"))
        metadata_policy = _normalize_metadata_policy(job.get("metadata_policy"))
        sync_mode = _normalize_sync_mode(job.get("sync_mode"))
        mirror_delete = _coerce_bool(job.get("mirror_delete"), "mirror_delete", False)
        max_deletes = _normalize_optional_non_negative_int(
            job.get("max_deletes"), "max_deletes"
        )
        if overwrite_destination and protect_destination:
            raise ValueError(
                "overwrite_destination=true conflicts with protect_destination=true"
            )
        if transfer_mode == "hardlink" and not self.move_after_finalize:
            raise ValueError(
                "transfer_mode=hardlink is only supported for move"
            )
        dest_prefix = job.get("dest_dir", ".")
        if not isinstance(dest_prefix, str):
            raise ValueError("dest_dir must be a string when provided")
        dest_prefix = dest_prefix.strip() or "."
        output_dir = job.get("output_dir")
        if not output_dir or not isinstance(output_dir, str):
            raise ValueError("output_dir is required")
        if os.path.isabs(source_dir_raw):
            source_dir = source_dir_raw
        else:
            source_dir = os.path.join(output_dir, source_dir_raw)

        files = _collect_matching_files(
            source_dir,
            include_globs,
            exclude_globs,
            link_policy,
        )
        dest_root = _resolve_destination_root(output_dir, dest_prefix)
        _prepare_destination_root(
            dest_root,
            create_dest_dir=create_dest_dir,
            dir_mode=dir_mode,
        )
        _validate_destination_root(dest_root)
        versions = local_state.get("versions", {})
        resources: List[RemoteResource] = []
        planned_create = 0
        planned_update = 0
        planned_skipped = 0
        source_relpaths: set[str] = set()

        for relpath, source_path in files:
            source_relpaths.add(relpath)
            preflight_started = time.perf_counter()
            if os.path.isabs(dest_prefix):
                abs_dest = os.path.abspath(os.path.join(dest_root, relpath))
                relative_dest = abs_dest
            else:
                relative_dest = os.path.normpath(os.path.join(dest_prefix, relpath))
                abs_dest = os.path.join(output_dir, relative_dest)
            _check_readable_file(source_path, link_policy)
            _check_destination_access(abs_dest, protect_destination)
            preflight_ms = (time.perf_counter() - preflight_started) * 1000.0

            key = f"{self.name}:{source_path}:{relative_dest}"
            remote_version = _file_version(source_path)
            local_version = versions.get(key)
            if local_version == remote_version:
                planned_skipped += 1
            elif os.path.exists(abs_dest):
                planned_update += 1
            else:
                planned_create += 1

            if dry_run:
                continue
            preflight_timing = {
                "duration_ms": preflight_ms,
            }
            resources.append(
                RemoteResource(
                    key=key,
                    relative_path=relative_dest,
                    remote_version=remote_version,
                    local_version=local_version,
                    meta={
                        "source_path": source_path,
                        "prefer_rsync": prefer_rsync,
                        "protect_destination": protect_destination,
                        "overwrite_destination": overwrite_destination,
                        "link_policy": link_policy,
                        "rsync_args": rsync_args,
                        "transfer_mode": transfer_mode,
                        "metadata_policy": metadata_policy,
                        "file_mode": file_mode,
                        "otel_timings": {},
                    },
                )
            )
            record_timing(resources[-1].meta, "preflight", preflight_timing)

        planned_deletes: list[str] = []
        if sync_mode == "mirror":
            planned_deletes = _managed_destination_deletes(
                dest_root,
                include_globs,
                exclude_globs,
                source_relpaths,
            )
            if planned_deletes and not mirror_delete:
                raise ValueError(
                    "sync_mode=mirror requires mirror_delete=true when destination deletes are needed"
                )
            if max_deletes is not None and len(planned_deletes) > max_deletes:
                raise ValueError(
                    f"planned deletes ({len(planned_deletes)}) exceed max_deletes ({max_deletes})"
                )

        if dry_run:
            return ResourceListing(
                resources=[],
                message=(
                    "dry-run: "
                    f"would_create={planned_create} "
                    f"would_update={planned_update} "
                    f"would_delete={len(planned_deletes)} "
                    f"unchanged={planned_skipped}"
                ),
            )

        state_updates: Dict[str, Any] = {}
        if planned_deletes:
            state_updates["_pending_mirror_deletes"] = planned_deletes

        message = (
            f"planned {len(resources)} file(s) "
            f"(create={planned_create} update={planned_update} delete={len(planned_deletes)} unchanged={planned_skipped})"
        )
        return ResourceListing(resources=resources, state_updates=state_updates, message=message)

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        source_path = resource.meta["source_path"]
        transfer_timing = _copy_with_strategy(
            source_path,
            temp_path,
            resource.meta.get("prefer_rsync", True),
            resource.meta.get("rsync_args") or [],
            resource.meta.get("transfer_mode", "copy"),
            resource.meta.get("metadata_policy", "preserve"),
        )
        record_timing(resource.meta, "transfer", transfer_timing)

    def after_finalize(
        self,
        resource: RemoteResource,
        updated: bool,
        final_path: str | None,
    ) -> None:
        _ = final_path
        if not self.move_after_finalize or not updated:
            return
        source_path = resource.meta["source_path"]
        if not os.path.exists(source_path):
            return
        cleanup_timing = _atomic_remove(source_path)
        record_timing(resource.meta, "cleanup", cleanup_timing)

    def after_job(
        self,
        job: Dict[str, Any],
        plugin_state: Dict[str, Any],
    ) -> None:
        pending = plugin_state.pop("_pending_mirror_deletes", [])
        if not pending:
            return
        stdout_log_path = job.get("stdout_log_path")
        total = len(pending)
        _append_log(stdout_log_path, f"mirror delete plan: {total} file(s)")
        for path in pending:
            _atomic_remove(path)
            _append_log(stdout_log_path, f"mirror deleted: {path}")

    def format_error(self, exc: Exception) -> str:
        return f"{self.name} plugin error: {exc}"


class FileCopyPlugin(_BaseFilePlugin):
    plugin_name = "copy"
    move_after_finalize = False


class FileMovePlugin(_BaseFilePlugin):
    plugin_name = "move"
    move_after_finalize = True
