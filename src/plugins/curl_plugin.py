import os
import shlex
import subprocess
import tempfile
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from ..core import (
    Plugin,
    RemoteResource,
    ResourceListing,
    _frequency_seconds,
    resolve_job_cwd,
)
from .common import record_timing, run_logged_subprocess

CURL_TIMING_TEMPLATE = (
    "curl timing phase=__PHASE__ "
    "dns=%{time_namelookup} "
    "connect=%{time_connect} "
    "tls=%{time_appconnect} "
    "ttfb=%{time_starttransfer} "
    "total=%{time_total} "
    "speed=%{speed_download} "
    "http_code=%{http_code}\\n"
)


class CurlPlugin(Plugin):
    name = "curl"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        url = job.get("url")
        if not url:
            raise ValueError("curl plugin requires 'url'")

        dest = job.get("dest")
        if not dest:
            path = urlparse(url).path
            dest = os.path.basename(path) or "download"

        job_name = job.get("name", job.get("plugin", "job"))
        resource_key = f"{job_name}:{url}:{dest}"

        versions = local_state.get("versions", {})
        local_version = versions.get(resource_key)
        job_env = job.get("env")
        job_cwd = resolve_job_cwd(job)
        user_agent = str(job.get("user_agent") or "wyrmcache")
        curl_args = _normalize_curl_args(job.get("curl_args"))
        timeout = _normalize_timeout(job.get("timeout", job.get("timeout_seconds", 300)))
        log_timing = _normalize_log_timing(job.get("log_timing", False))
        remote_version, expected_bytes, head_timing = _fetch_remote_version(
            url,
            local_version,
            job_env,
            user_agent,
            curl_args,
            timeout,
            log_timing,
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
                "url": url,
                "expected_bytes": expected_bytes,
                "env": job_env,
                "user_agent": user_agent,
                "curl_args": curl_args,
                "timeout": timeout,
                "cwd": job_cwd,
                "log_timing": log_timing,
                "otel_timings": {"head": head_timing} if head_timing else {},
                "stdout_log_path": job.get("stdout_log_path"),
                "stderr_log_path": job.get("stderr_log_path"),
            },
        )
        return ResourceListing(resources=[resource])

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        url = resource.meta["url"]
        cmd = ["curl", "-sS", "-L", "-A", resource.meta.get("user_agent", "wyrmcache")]
        cmd.extend(resource.meta.get("curl_args") or [])
        if resource.meta.get("log_timing", False):
            cmd.extend(["-w", CURL_TIMING_TEMPLATE.replace("__PHASE__", "get")])
        cmd.extend(["-o", temp_path, url])
        timeout = resource.meta.get("timeout", 300)
        result, baseline_timing = run_logged_subprocess(
            cmd,
            shell=False,
            text=True,
            env=resource.meta.get("env"),
            timeout=timeout,
            cwd=resource.meta.get("cwd"),
            stdout_log_path=resource.meta.get("stdout_log_path"),
            stderr_log_path=resource.meta.get("stderr_log_path"),
            phase="get",
            timeout_label="curl",
        )
        get_timing = _extract_timing_metrics(result.stdout) or {}
        merged_get_timing = dict(baseline_timing)
        merged_get_timing.update(get_timing)
        record_timing(resource.meta, "get", merged_get_timing)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "curl failed")


def _parse_status(headers: str) -> Optional[int]:
    lines = [line.strip() for line in headers.splitlines() if line.strip()]
    status_line = None
    for line in lines:
        if line.upper().startswith("HTTP/"):
            status_line = line
    if not status_line:
        return None
    parts = status_line.split()
    if len(parts) < 2:
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None


def _extract_header(headers: str, header_name: str) -> Optional[str]:
    header_name = header_name.lower()
    for line in headers.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        if key.strip().lower() == header_name:
            return value.strip()
    return None


def _fetch_remote_version(
    url: str,
    local_version: Optional[str],
    env: Optional[Dict[str, Any]],
    user_agent: str,
    curl_args: list[str],
    timeout: Optional[float],
    log_timing: bool,
    stdout_log_path: Optional[str],
    stderr_log_path: Optional[str],
    cwd: Optional[str],
) -> tuple[Optional[str], Optional[int], Optional[Dict[str, float | int | str]]]:
    headers_path = _temp_headers_path()
    try:
        cmd = ["curl", "-sS", "-I", "-L", "-A", user_agent]
        cmd.extend(curl_args)
        if log_timing:
            cmd.extend(["-w", CURL_TIMING_TEMPLATE.replace("__PHASE__", "head")])
        cmd.extend(["-D", headers_path, "-o", os.devnull, url])
        if_none_match, if_modified_since = _conditional_headers(local_version)
        if if_none_match:
            cmd.extend(["-H", f"If-None-Match: {if_none_match}"])
        if if_modified_since:
            cmd.extend(["-H", f"If-Modified-Since: {if_modified_since}"])
        result, baseline_timing = run_logged_subprocess(
            cmd,
            shell=False,
            text=True,
            env=env,
            timeout=timeout,
            cwd=cwd,
            stdout_log_path=stdout_log_path,
            stderr_log_path=stderr_log_path,
            phase="head",
            timeout_label="curl HEAD",
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "curl failed")
        timing = _extract_timing_metrics(result.stdout) or {}
        merged_timing = dict(baseline_timing)
        merged_timing.update(timing)
        with open(headers_path, "r", encoding="utf-8") as handle:
            headers = handle.read()
    finally:
        _safe_remove(headers_path)

    status = _parse_status(headers)
    expected_bytes = _content_length_from_headers(headers)
    if status == 304:
        return local_version, expected_bytes, merged_timing
    if status and 200 <= status < 300:
        return _version_from_headers(headers), expected_bytes, merged_timing
    raise RuntimeError(f"unexpected HTTP status: {status}")


def _conditional_headers(local_version: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    if not local_version:
        return None, None
    if local_version.startswith("lastmodlen:"):
        payload = local_version[len("lastmodlen:") :]
        if "|" in payload:
            return None, payload.split("|", 1)[0]
        return None, payload or None
    if local_version.startswith("lastmod:"):
        payload = local_version[len("lastmod:") :]
        return None, payload or None
    # Backward-compatible behavior: legacy values are treated as ETag.
    return local_version, None


def _version_from_headers(headers: str) -> Optional[str]:
    etag = _extract_header(headers, "etag")
    if etag:
        return etag
    last_modified = _extract_header(headers, "last-modified")
    if not last_modified:
        return None
    content_length = _extract_header(headers, "content-length")
    if content_length:
        return f"lastmodlen:{last_modified}|{content_length}"
    return f"lastmod:{last_modified}"


def _temp_headers_path() -> str:
    handle, path = tempfile.mkstemp(prefix=".headers-")
    os.close(handle)
    return path


def _safe_remove(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        return


def _content_length_from_headers(headers: str) -> Optional[int]:
    raw_length = _extract_header(headers, "content-length")
    if raw_length is None:
        return None
    try:
        content_length = int(raw_length)
    except ValueError:
        return None
    if content_length <= 0:
        return None
    return content_length


def _normalize_curl_args(extra_args: Any) -> list[str]:
    if extra_args is None:
        return []
    if isinstance(extra_args, str):
        return shlex.split(extra_args)
    if isinstance(extra_args, list):
        normalized: list[str] = []
        for arg in extra_args:
            if isinstance(arg, str):
                normalized.extend(shlex.split(arg))
            else:
                normalized.append(str(arg))
        return normalized
    return [str(extra_args)]


def _normalize_timeout(timeout: Any) -> Optional[float]:
    if timeout is None:
        return None
    if isinstance(timeout, bool):
        raise ValueError(
            "curl plugin timeout must be null, 0, a positive number, or frequency syntax (for example: 'minute', '2.5 days')"
        )
    if isinstance(timeout, str):
        try:
            return float(_frequency_seconds(timeout))
        except ValueError as exc:
            raise ValueError(
                "curl plugin timeout must be null, 0, a positive number, or frequency syntax (for example: 'minute', '2.5 days')"
            ) from exc
    try:
        normalized = float(timeout)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "curl plugin timeout must be null, 0, a positive number, or frequency syntax (for example: 'minute', '2.5 days')"
        ) from exc
    if normalized == 0:
        return None
    if normalized < 0:
        raise ValueError(
            "curl plugin timeout must be null, 0, a positive number, or frequency syntax (for example: 'minute', '2.5 days')"
        )
    return normalized


def _normalize_log_timing(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    raise ValueError("curl plugin log_timing must be a boolean when provided")


def _extract_timing_metrics(output: Any) -> Optional[Dict[str, float | int | str]]:
    if not output:
        return None
    text = str(output)
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line.startswith("curl timing "):
            continue
        fields = line.split()
        metrics: Dict[str, float | int | str] = {}
        for field in fields[2:]:
            if "=" not in field:
                continue
            key, value = field.split("=", 1)
            if key == "phase":
                metrics[key] = value
                continue
            if key == "http_code":
                try:
                    metrics[key] = int(value)
                except ValueError:
                    metrics[key] = value
                continue
            try:
                metrics[key] = float(value)
            except ValueError:
                metrics[key] = value
        return metrics
    return None
