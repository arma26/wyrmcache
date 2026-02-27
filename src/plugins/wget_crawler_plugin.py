import hashlib
import os
import shlex
import subprocess
import time
from typing import Any, Dict, List

from ..core import (
    Plugin,
    RemoteResource,
    ResourceListing,
    ensure_dir,
    _append_log,
    _log_subprocess_command,
    resolve_job_cwd,
)


class WgetCrawlerPlugin(Plugin):
    name = "wget_crawler"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        url = job.get("url")
        if not url:
            raise ValueError("wget_crawler plugin requires 'url'")

        dest = job.get("dest") or "spider.log"
        dest_dir = job.get("dest_dir")
        if dest_dir:
            if _is_abs_path(dest_dir):
                raise ValueError("wget_crawler plugin dest_dir must be a relative path")
            dest = os.path.join(dest_dir, dest)
        if _is_abs_path(dest):
            raise ValueError("wget_crawler plugin dest must be a relative path")

        job_name = job.get("name", job.get("plugin", "job"))
        resource_key = f"{job_name}:{url}:{dest}"

        versions = local_state.get("versions", {})
        local_version = versions.get(resource_key)

        job_with_log = dict(job)
        if job.get("wget_log", True):
            job_with_log["wget_log_path"] = os.path.join(
                job.get("output_dir", "."), _log_path_for_dest(dest)
            )
        _ensure_output_dirs(job_with_log, dest)
        output, spider_timing = _run_spider(url, job_with_log)
        remote_version = hashlib.md5(output).hexdigest()

        resource = RemoteResource(
            key=resource_key,
            relative_path=dest,
            remote_version=remote_version,
            local_version=local_version,
            meta={
                "url": url,
                "job": job,
                "otel_timings": {"spider": spider_timing} if spider_timing else {},
                "stdout_log_path": job.get("stdout_log_path"),
                "stderr_log_path": job.get("stderr_log_path"),
            },
        )
        return ResourceListing(resources=[resource])

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        job = dict(resource.meta["job"])
        if job.get("wget_log", True):
            job["wget_log_path"] = os.path.join(
                job.get("output_dir", "."), _log_path_for_dest(resource.relative_path)
            )
        _ensure_output_dirs(job, resource.relative_path)
        output, spider_timing = _run_spider(resource.meta["url"], job)
        timings = resource.meta.setdefault("otel_timings", {})
        timings["spider"] = spider_timing
        _append_log(resource.meta.get("stdout_log_path"), output)
        with open(temp_path, "wb") as handle:
            handle.write(output)

    def format_error(self, exc: Exception) -> str:
        return f"wget_crawler plugin error: {exc}"


def _run_spider(url: str, job: Dict[str, Any]) -> tuple[bytes, Dict[str, float | int]]:
    cmd = ["wget", "--no-verbose"]
    extra_args = _normalize_wget_args(job.get("wget_args", job.get("args")))
    cmd.extend(extra_args)
    cmd.append(url)

    cwd = resolve_job_cwd(job, default_cwd=job.get("output_dir"))
    _log_subprocess_command(job.get("stdout_log_path"), cmd, shell=False)
    started = time.perf_counter()
    result = subprocess.run(
        cmd,
        capture_output=True,
        check=False,
        cwd=cwd,
        env=job.get("env"),
    )
    elapsed = time.perf_counter() - started
    log_path = job.get("wget_log_path")
    if log_path:
        try:
            with open(log_path, "wb") as handle:
                handle.write(result.stdout + result.stderr)
        except OSError as exc:
            if not job.get("ignore_wget_exit_codes"):
                raise RuntimeError(f"failed to write wget log: {exc}") from exc
    if result.returncode != 0:
        if not job.get("ignore_wget_exit_codes"):
            stderr = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(stderr or "wget spider failed")
    return result.stdout + result.stderr, {
        "duration_s": elapsed,
        "return_code": result.returncode,
    }


def _is_abs_path(path: str) -> bool:
    return path.startswith("/") or path.startswith("\\")


def _normalize_wget_args(extra_args: Any) -> List[str]:
    if extra_args is None:
        return []
    if isinstance(extra_args, str):
        return shlex.split(extra_args)
    if isinstance(extra_args, list):
        normalized: List[str] = []
        for arg in extra_args:
            if isinstance(arg, str):
                normalized.extend(shlex.split(arg))
            else:
                normalized.append(str(arg))
        return normalized
    return [str(extra_args)]


def _log_path_for_dest(dest: str) -> str:
    if dest.endswith(".log"):
        return dest[: -len(".log")] + ".wget.log"
    return dest + ".log"


def _ensure_output_dirs(job: Dict[str, Any], dest: str) -> None:
    output_dir = job.get("output_dir")
    if not output_dir:
        return
    ensure_dir(output_dir)
    subdir = os.path.dirname(dest)
    if subdir:
        ensure_dir(os.path.join(output_dir, subdir))
