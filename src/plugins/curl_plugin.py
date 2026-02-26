import os
import shlex
import subprocess
import tempfile
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from ..core import Plugin, RemoteResource, ResourceListing, _append_log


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
        etag = local_version
        job_env = job.get("env")
        user_agent = str(job.get("user_agent") or "wyrmcache")
        curl_args = _normalize_curl_args(job.get("curl_args"))
        timeout_seconds = _normalize_timeout_seconds(job.get("timeout_seconds", 300))
        remote_version = _fetch_etag(
            url,
            etag,
            job_env,
            user_agent,
            curl_args,
            timeout_seconds,
        )

        resource = RemoteResource(
            key=resource_key,
            relative_path=dest,
            remote_version=remote_version,
            local_version=local_version,
            meta={
                "url": url,
                "env": job_env,
                "user_agent": user_agent,
                "curl_args": curl_args,
                "timeout_seconds": timeout_seconds,
                "stdout_log_path": job.get("stdout_log_path"),
                "stderr_log_path": job.get("stderr_log_path"),
            },
        )
        return ResourceListing(resources=[resource])

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        url = resource.meta["url"]
        cmd = ["curl", "-sS", "-L", "-A", resource.meta.get("user_agent", "wyrmcache")]
        cmd.extend(resource.meta.get("curl_args") or [])
        cmd.extend(["-o", temp_path, url])
        timeout_seconds = resource.meta.get("timeout_seconds", 300)
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
                env=resource.meta.get("env"),
                timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"curl timed out after {timeout_seconds} seconds") from exc
        _append_log(resource.meta.get("stdout_log_path"), result.stdout)
        _append_log(resource.meta.get("stderr_log_path"), result.stderr)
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


def _fetch_etag(
    url: str,
    etag: Optional[str],
    env: Optional[Dict[str, Any]],
    user_agent: str,
    curl_args: list[str],
    timeout_seconds: float,
) -> Optional[str]:
    headers_path = _temp_headers_path()
    try:
        cmd = ["curl", "-sS", "-I", "-L", "-A", user_agent]
        cmd.extend(curl_args)
        cmd.extend(["-D", headers_path, "-o", os.devnull, url])
        if etag:
            cmd.extend(["-H", f"If-None-Match: {etag}"])
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
                env=env,
                timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"curl HEAD timed out after {timeout_seconds} seconds"
            ) from exc
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "curl failed")
        with open(headers_path, "r", encoding="utf-8") as handle:
            headers = handle.read()
    finally:
        _safe_remove(headers_path)

    status = _parse_status(headers)
    if status == 304:
        return etag
    if status and 200 <= status < 300:
        return _extract_header(headers, "etag")
    raise RuntimeError(f"unexpected HTTP status: {status}")


def _temp_headers_path() -> str:
    handle, path = tempfile.mkstemp(prefix=".headers-")
    os.close(handle)
    return path


def _safe_remove(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        return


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


def _normalize_timeout_seconds(timeout_seconds: Any) -> float:
    if isinstance(timeout_seconds, bool):
        raise ValueError("curl plugin timeout_seconds must be a positive number")
    try:
        normalized = float(timeout_seconds)
    except (TypeError, ValueError) as exc:
        raise ValueError("curl plugin timeout_seconds must be a positive number") from exc
    if normalized <= 0:
        raise ValueError("curl plugin timeout_seconds must be a positive number")
    return normalized
