import hashlib
import os
import shutil
import subprocess
import time
from typing import Any, Dict, Optional

from ..core import (
    Plugin,
    RemoteResource,
    ResourceListing,
    _append_log,
    _log_subprocess_command,
    resolve_job_cwd,
)


class GitPlugin(Plugin):
    name = "git"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        url = job.get("url")
        if not url:
            raise ValueError("git plugin requires 'url'")

        dest = job.get("dest")
        if not dest:
            raise ValueError("git plugin requires 'dest'")
        if _is_abs_path(dest):
            raise ValueError("git plugin dest must be a relative path")

        job_name = job.get("name", job.get("plugin", "job"))
        resource_key = f"{job_name}:{url}:{dest}"
        shallow, depth = _normalize_shallow_options(job)

        versions = local_state.get("versions", {})
        local_version = versions.get(resource_key)
        job_env = job.get("env")
        job_cwd = resolve_job_cwd(job)
        ls_remote, ls_remote_timing = _run_ls_remote(
            url,
            job_env,
            job.get("stdout_log_path"),
            job_cwd,
        )
        remote_version = hashlib.md5(ls_remote).hexdigest()

        resource = RemoteResource(
            key=resource_key,
            relative_path=os.path.join(dest, ".mirror-status"),
            remote_version=remote_version,
            local_version=local_version,
            meta={
                "url": url,
                "ls_remote": ls_remote,
                "env": job_env,
                "cwd": job_cwd,
                "shallow": shallow,
                "depth": depth,
                "otel_timings": {"ls_remote": ls_remote_timing} if ls_remote_timing else {},
                "stdout_log_path": job.get("stdout_log_path"),
                "stderr_log_path": job.get("stderr_log_path"),
            },
        )
        return ResourceListing(resources=[resource])

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        url = resource.meta["url"]
        shallow = bool(resource.meta.get("shallow", False))
        depth = resource.meta.get("depth")
        repo_dir = os.path.dirname(temp_path)
        head_path = os.path.join(repo_dir, "HEAD")
        if not os.path.exists(head_path):
            if os.path.exists(repo_dir):
                shutil.rmtree(repo_dir)
            os.makedirs(os.path.dirname(repo_dir), exist_ok=True)
            clone_cmd = _build_clone_cmd(url, repo_dir, shallow, depth)
            _log_subprocess_command(
                resource.meta.get("stdout_log_path"),
                clone_cmd,
                shell=False,
            )
            started = time.perf_counter()
            result = subprocess.run(
                clone_cmd,
                capture_output=True,
                text=True,
                check=False,
                env=resource.meta.get("env"),
                cwd=resource.meta.get("cwd"),
            )
            elapsed = time.perf_counter() - started
            phase = "clone"
        else:
            _log_subprocess_command(
                resource.meta.get("stdout_log_path"),
                _build_update_cmd(repo_dir, shallow, depth),
                shell=False,
            )
            started = time.perf_counter()
            result = subprocess.run(
                _build_update_cmd(repo_dir, shallow, depth),
                capture_output=True,
                text=True,
                check=False,
                env=resource.meta.get("env"),
                cwd=resource.meta.get("cwd"),
            )
            elapsed = time.perf_counter() - started
            phase = "update"
        timings = resource.meta.setdefault("otel_timings", {})
        timings[phase] = {
            "duration_s": elapsed,
            "return_code": result.returncode,
        }
        _append_log(resource.meta.get("stdout_log_path"), result.stdout)
        _append_log(resource.meta.get("stderr_log_path"), result.stderr)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "git fetch failed")

        os.makedirs(repo_dir, exist_ok=True)
        with open(temp_path, "wb") as handle:
            handle.write(resource.meta.get("ls_remote", b""))

    def format_error(self, exc: Exception) -> str:
        return f"git plugin error: {exc}"


def _run_ls_remote(
    url: str,
    env: Optional[Dict[str, Any]],
    stdout_log_path: Optional[str],
    cwd: Optional[str],
) -> tuple[bytes, Dict[str, float | int]]:
    _log_subprocess_command(stdout_log_path, ["git", "ls-remote", url], shell=False)
    started = time.perf_counter()
    result = subprocess.run(
        ["git", "ls-remote", url],
        capture_output=True,
        check=False,
        env=env,
        cwd=cwd,
    )
    elapsed = time.perf_counter() - started
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(stderr or "git ls-remote failed")
    return result.stdout, {
        "duration_s": elapsed,
        "return_code": result.returncode,
    }


def _is_abs_path(path: str) -> bool:
    return path.startswith("/") or path.startswith("\\")


def _normalize_shallow_options(job: Dict[str, Any]) -> tuple[bool, Optional[int]]:
    shallow_value = job.get("shallow", False)
    if not isinstance(shallow_value, bool):
        raise ValueError("git plugin shallow must be a boolean when provided")

    depth_value = job.get("depth")
    if depth_value is None:
        if shallow_value:
            return True, 1
        return False, None
    if isinstance(depth_value, bool):
        raise ValueError("git plugin depth must be a positive integer when provided")
    try:
        depth = int(depth_value)
    except (TypeError, ValueError) as exc:
        raise ValueError("git plugin depth must be a positive integer when provided") from exc
    if depth <= 0:
        raise ValueError("git plugin depth must be a positive integer when provided")
    return True, depth


def _build_clone_cmd(url: str, repo_dir: str, shallow: bool, depth: Optional[int]) -> list[str]:
    if not shallow:
        return ["git", "clone", "--mirror", url, repo_dir]
    depth_value = depth if depth is not None else 1
    return [
        "git",
        "clone",
        "--bare",
        "--depth",
        str(depth_value),
        "--no-single-branch",
        url,
        repo_dir,
    ]


def _build_update_cmd(repo_dir: str, shallow: bool, depth: Optional[int]) -> list[str]:
    if not shallow:
        return ["git", "-C", repo_dir, "remote", "update", "--prune"]
    depth_value = depth if depth is not None else 1
    return [
        "git",
        "-C",
        repo_dir,
        "fetch",
        "--prune",
        "--tags",
        "--force",
        "--depth",
        str(depth_value),
        "origin",
    ]
