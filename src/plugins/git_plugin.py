import hashlib
import os
import shutil
import subprocess
import time
from typing import Any, Dict, Optional

from ..core import Plugin, RemoteResource, ResourceListing, _append_log, _log_subprocess_command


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

        versions = local_state.get("versions", {})
        local_version = versions.get(resource_key)
        job_env = job.get("env")
        ls_remote, ls_remote_timing = _run_ls_remote(
            url,
            job_env,
            job.get("stdout_log_path"),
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
                "otel_timings": {"ls_remote": ls_remote_timing} if ls_remote_timing else {},
                "stdout_log_path": job.get("stdout_log_path"),
                "stderr_log_path": job.get("stderr_log_path"),
            },
        )
        return ResourceListing(resources=[resource])

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        url = resource.meta["url"]
        repo_dir = os.path.dirname(temp_path)
        head_path = os.path.join(repo_dir, "HEAD")
        if not os.path.exists(head_path):
            if os.path.exists(repo_dir):
                shutil.rmtree(repo_dir)
            os.makedirs(os.path.dirname(repo_dir), exist_ok=True)
            _log_subprocess_command(
                resource.meta.get("stdout_log_path"),
                ["git", "clone", "--mirror", url, repo_dir],
                shell=False,
            )
            started = time.perf_counter()
            result = subprocess.run(
                ["git", "clone", "--mirror", url, repo_dir],
                capture_output=True,
                text=True,
                check=False,
                env=resource.meta.get("env"),
            )
            elapsed = time.perf_counter() - started
            phase = "clone"
        else:
            _log_subprocess_command(
                resource.meta.get("stdout_log_path"),
                ["git", "-C", repo_dir, "remote", "update", "--prune"],
                shell=False,
            )
            started = time.perf_counter()
            result = subprocess.run(
                ["git", "-C", repo_dir, "remote", "update", "--prune"],
                capture_output=True,
                text=True,
                check=False,
                env=resource.meta.get("env"),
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
            raise RuntimeError(result.stderr.strip() or "git mirror failed")

        os.makedirs(repo_dir, exist_ok=True)
        with open(temp_path, "wb") as handle:
            handle.write(resource.meta.get("ls_remote", b""))

    def format_error(self, exc: Exception) -> str:
        return f"git plugin error: {exc}"


def _run_ls_remote(
    url: str,
    env: Optional[Dict[str, Any]],
    stdout_log_path: Optional[str],
) -> tuple[bytes, Dict[str, float | int]]:
    _log_subprocess_command(stdout_log_path, ["git", "ls-remote", url], shell=False)
    started = time.perf_counter()
    result = subprocess.run(
        ["git", "ls-remote", url], capture_output=True, check=False, env=env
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
