import hashlib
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


class ShellPlugin(Plugin):
    name = "shell"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        command = job.get("command")
        if not command:
            raise ValueError("shell plugin requires 'command'")

        dest = job.get("dest")
        if not dest:
            raise ValueError("shell plugin requires 'dest'")
        if _is_abs_path(dest):
            raise ValueError("shell plugin dest must be a relative path")

        job_name = job.get("name", job.get("plugin", "job"))
        resource_key = f"{job_name}:{command}:{dest}"

        versions = local_state.get("versions", {})
        local_version = versions.get(resource_key)
        job_env = job.get("env")
        job_cwd = resolve_job_cwd(job)
        remote_version, version_timing = _fetch_version(
            job.get("version_command"),
            job_env,
            job.get("stdout_log_path"),
            job.get("stderr_log_path"),
            job_cwd,
        )

        resource = RemoteResource(
            key=resource_key,
            relative_path=dest,
            remote_version=remote_version,
            local_version=local_version,
            meta={
                "command": command,
                "env": job_env,
                "cwd": job_cwd,
                "otel_timings": {"version_command": version_timing} if version_timing else {},
                "stdout_log_path": job.get("stdout_log_path"),
                "stderr_log_path": job.get("stderr_log_path"),
            },
        )
        return ResourceListing(resources=[resource])

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        command = resource.meta["command"]
        _log_subprocess_command(resource.meta.get("stdout_log_path"), command, shell=True)
        started = time.perf_counter()
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            check=False,
            env=resource.meta.get("env"),
            cwd=resource.meta.get("cwd"),
        )
        elapsed = time.perf_counter() - started
        timings = resource.meta.setdefault("otel_timings", {})
        timings["command"] = {
            "duration_s": elapsed,
            "return_code": result.returncode,
        }
        _append_log(resource.meta.get("stdout_log_path"), result.stdout)
        _append_log(resource.meta.get("stderr_log_path"), result.stderr)
        if result.returncode != 0:
            stderr = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(stderr or "shell command failed")
        with open(temp_path, "wb") as handle:
            handle.write(result.stdout)

    def format_error(self, exc: Exception) -> str:
        return f"shell plugin error: {exc}"


def _fetch_version(
    version_command: Optional[str],
    env: Optional[Dict[str, Any]],
    stdout_log_path: Optional[str],
    stderr_log_path: Optional[str],
    cwd: Optional[str],
) -> tuple[Optional[str], Optional[Dict[str, float | int]]]:
    if not version_command:
        return None, None
    _log_subprocess_command(stdout_log_path, version_command, shell=True)
    started = time.perf_counter()
    result = subprocess.run(
        version_command,
        shell=True,
        capture_output=True,
        check=False,
        env=env,
        cwd=cwd,
    )
    _append_log(stdout_log_path, result.stdout)
    _append_log(stderr_log_path, result.stderr)
    elapsed = time.perf_counter() - started
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(stderr or "shell version command failed")
    return hashlib.md5(result.stdout).hexdigest(), {
        "duration_s": elapsed,
        "return_code": result.returncode,
    }


def _is_abs_path(path: str) -> bool:
    return path.startswith("/") or path.startswith("\\")
