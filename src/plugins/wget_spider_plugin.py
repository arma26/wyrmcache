import hashlib
import subprocess
from typing import Any, Dict

from ..core import Plugin, RemoteResource, ResourceListing


class WgetSpiderPlugin(Plugin):
    name = "wget_spider"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        url = job.get("url")
        if not url:
            raise ValueError("wget_spider plugin requires 'url'")

        dest = job.get("dest")
        if not dest:
            raise ValueError("wget_spider plugin requires 'dest'")
        if _is_abs_path(dest):
            raise ValueError("wget_spider plugin dest must be a relative path")

        job_name = job.get("name", job.get("plugin", "job"))
        resource_key = f"{job_name}:{url}:{dest}"

        versions = local_state.get("versions", {})
        local_version = versions.get(resource_key)

        output = _run_spider(url, job)
        remote_version = hashlib.md5(output).hexdigest()

        resource = RemoteResource(
            key=resource_key,
            relative_path=dest,
            remote_version=remote_version,
            local_version=local_version,
            meta={"url": url, "job": job},
        )
        return ResourceListing(resources=[resource])

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        output = _run_spider(resource.meta["url"], resource.meta["job"])
        with open(temp_path, "wb") as handle:
            handle.write(output)

    def format_error(self, exc: Exception) -> str:
        return f"wget_spider plugin error: {exc}"


def _run_spider(url: str, job: Dict[str, Any]) -> bytes:
    cmd = ["wget", "--spider", "--recursive", "--no-verbose"]
    level = job.get("level")
    if level is not None:
        cmd.extend(["--level", str(level)])
    if job.get("no_parent"):
        cmd.append("--no-parent")
    extra_args = job.get("args")
    if isinstance(extra_args, list):
        cmd.extend([str(arg) for arg in extra_args])
    cmd.append(url)

    result = subprocess.run(cmd, capture_output=True, check=False)
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(stderr or "wget spider failed")
    return result.stdout + result.stderr


def _is_abs_path(path: str) -> bool:
    return path.startswith("/") or path.startswith("\\")
