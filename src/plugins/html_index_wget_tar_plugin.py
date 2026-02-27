import fnmatch
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

from ..core import (
    Plugin,
    RemoteResource,
    ResourceListing,
    _append_log,
    _log_subprocess_command,
    resolve_job_cwd,
)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/127.0.0.0 Safari/537.36"
)


class HtmlIndexWgetTarPlugin(Plugin):
    name = "html_index_wget_tar"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        index_url = job.get("url")
        if not index_url:
            raise ValueError("html_index_wget_tar plugin requires 'url'")

        dest = job.get("dest") or f"{job.get('name', self.name)}.tar"
        if os.path.isabs(dest):
            raise ValueError("html_index_wget_tar plugin dest must be a relative path")

        dir_glob = str(job.get("dir_glob") or "*")
        artifact_globs = _normalize_globs(job.get("artifact_globs"))
        user_agent = str(job.get("user_agent") or DEFAULT_USER_AGENT)
        resolve_ip = _normalize_resolve_ip(job.get("resolve_ip"))
        resolve_host = _resolve_host(index_url)
        curl_args = _normalize_command_args(job.get("curl_args"), "curl_args")
        wget_args = _normalize_command_args(job.get("wget_args"), "wget_args")
        job_cwd = resolve_job_cwd(job)

        links, index_timing = _fetch_links(
            index_url,
            job.get("index_html_file"),
            job.get("env"),
            user_agent,
            job.get("stdout_log_path"),
            job.get("stderr_log_path"),
            resolve_host,
            resolve_ip,
            curl_args,
            job_cwd,
        )
        selected_name, selected_url = _select_newest_dir(links, index_url, dir_glob)
        if not selected_name:
            raise ValueError(
                f"No directory links matched dir_glob '{dir_glob}' at {index_url}"
            )

        versions = local_state.get("versions", {})
        job_name = job.get("name", self.name)
        resource_key = f"{job_name}:{index_url}:{dir_glob}:{dest}"
        local_version = versions.get(resource_key)
        remote_version = hashlib.md5(selected_name.encode("utf-8")).hexdigest()

        return ResourceListing(
            resources=[
                RemoteResource(
                    key=resource_key,
                    relative_path=dest,
                    remote_version=remote_version,
                    local_version=local_version,
                    meta={
                        "selected_dir": selected_name,
                        "selected_url": selected_url,
                        "artifact_globs": artifact_globs,
                        "env": job.get("env"),
                        "user_agent": user_agent,
                        "stdout_log_path": job.get("stdout_log_path"),
                        "stderr_log_path": job.get("stderr_log_path"),
                        "resolve_host": resolve_host,
                        "resolve_ip": resolve_ip,
                        "wget_args": wget_args,
                        "cwd": job_cwd,
                        "otel_timings": {"index_fetch": index_timing} if index_timing else {},
                    },
                )
            ]
        )

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        selected_url = resource.meta["selected_url"]
        artifact_globs = resource.meta.get("artifact_globs") or []
        env = resource.meta.get("env")
        user_agent = str(resource.meta.get("user_agent") or DEFAULT_USER_AGENT)
        stdout_log_path = resource.meta.get("stdout_log_path")
        stderr_log_path = resource.meta.get("stderr_log_path")
        resolve_host = resource.meta.get("resolve_host")
        resolve_ip = resource.meta.get("resolve_ip")
        wget_args = list(resource.meta.get("wget_args") or [])
        cwd = resource.meta.get("cwd")

        staging_root = tempfile.mkdtemp(prefix=".html-index-wget-")
        try:
            wget_timing = _wget_directory(
                selected_url,
                staging_root,
                artifact_globs,
                env,
                user_agent,
                stdout_log_path,
                stderr_log_path,
                resolve_host,
                resolve_ip,
                wget_args,
                cwd,
            )
            files = _collect_files(staging_root, artifact_globs)
            if not files:
                raise RuntimeError("No artifacts downloaded for selected directory")
            tar_started = time.perf_counter()
            _write_tar(temp_path, staging_root, files)
            tar_elapsed = time.perf_counter() - tar_started
            timings = resource.meta.setdefault("otel_timings", {})
            timings["wget"] = wget_timing
            timings["tar"] = {
                "duration_s": tar_elapsed,
                "file_count": len(files),
            }
        finally:
            shutil.rmtree(staging_root, ignore_errors=True)

    def format_error(self, exc: Exception) -> str:
        return f"html_index_wget_tar plugin error: {exc}"


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: List["IndexLink"] = []
        self._current_index: Optional[int] = None

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if tag.lower() != "a":
            return
        for key, value in attrs:
            if key.lower() == "href" and value:
                self.links.append(IndexLink(href=value, context=""))
                self._current_index = len(self.links) - 1
                return

    def handle_data(self, data: str) -> None:
        if self._current_index is None:
            return
        if not data:
            return
        self.links[self._current_index].context += data


@dataclass
class IndexLink:
    href: str
    context: str


def _fetch_links(
    url: str,
    index_html_file: Optional[str] = None,
    env: Optional[Dict[str, Any]] = None,
    user_agent: str = DEFAULT_USER_AGENT,
    stdout_log_path: Optional[str] = None,
    stderr_log_path: Optional[str] = None,
    resolve_host: Optional[str] = None,
    resolve_ip: Optional[str] = None,
    curl_args: Optional[List[str]] = None,
    cwd: Optional[str] = None,
) -> tuple[List[IndexLink], Optional[Dict[str, float | int]]]:
    started = time.perf_counter()
    if index_html_file:
        with open(index_html_file, "r", encoding="utf-8") as handle:
            body = handle.read()
    elif resolve_host and resolve_ip:
        body, curl_timing = _fetch_index_with_curl(
            url,
            env,
            user_agent,
            stdout_log_path,
            stderr_log_path,
            resolve_host,
            resolve_ip,
            curl_args or [],
            cwd,
        )
        return _parse_links(body), curl_timing
    else:
        request = urllib.request.Request(url, headers={"User-Agent": user_agent})
        try:
            request_started = time.perf_counter()
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read().decode("utf-8", errors="replace")
                elapsed = time.perf_counter() - request_started
                timing = {"duration_s": elapsed, "http_code": response.status}
        except urllib.error.HTTPError as exc:
            if exc.code != 403:
                raise
            body, curl_timing = _fetch_index_with_curl(
                url,
                env,
                user_agent,
                stdout_log_path,
                stderr_log_path,
                resolve_host,
                resolve_ip,
                curl_args or [],
                cwd,
            )
            return _parse_links(body), curl_timing
        return _parse_links(body), timing
    elapsed = time.perf_counter() - started
    return _parse_links(body), {"duration_s": elapsed, "http_code": 200}


def _parse_links(body: str) -> List[IndexLink]:
    parser = _LinkParser()
    parser.feed(body)
    return parser.links


def _select_newest_dir(
    links: List[IndexLink], base_url: str, dir_glob: str
) -> Tuple[Optional[str], Optional[str]]:
    candidates: List[Tuple[Tuple[int, ...], str, str]] = []
    for link in links:
        href = link.href
        parsed = urllib.parse.urlparse(href)
        path = parsed.path or href
        name = path.rstrip("/").split("/")[-1]
        if not href.endswith("/") and not path.endswith("/"):
            continue
        if not fnmatch.fnmatch(name, dir_glob):
            continue
        version = _extract_modified_key(link.context) or _extract_date_key(name)
        if version is None:
            continue
        absolute = urllib.parse.urljoin(base_url, href)
        if not absolute.endswith("/"):
            absolute += "/"
        candidates.append((version, name, absolute))
    if not candidates:
        return None, None
    candidates.sort(key=lambda item: item[0])
    _, newest_name, newest_url = candidates[-1]
    return newest_name, newest_url


def _extract_date_key(value: str) -> Optional[Tuple[int, ...]]:
    patterns = [
        re.compile(r"(\d{4})[-_]?(\d{2})[-_]?(\d{2})[-_]?(\d{2})?[-_]?(\d{2})?[-_]?(\d{2})?"),
    ]
    for pattern in patterns:
        match = pattern.search(value)
        if not match:
            continue
        year = int(match.group(1))
        month = int(match.group(2))
        day = int(match.group(3))
        hour = int(match.group(4) or 0)
        minute = int(match.group(5) or 0)
        second = int(match.group(6) or 0)
        return (year, month, day, hour, minute, second)
    return None


def _extract_modified_key(value: str) -> Optional[Tuple[int, ...]]:
    month_map = {
        "jan": 1,
        "feb": 2,
        "mar": 3,
        "apr": 4,
        "may": 5,
        "jun": 6,
        "jul": 7,
        "aug": 8,
        "sep": 9,
        "oct": 10,
        "nov": 11,
        "dec": 12,
    }
    apache_match = re.search(
        r"(\d{2})-([A-Za-z]{3})-(\d{4})\s+(\d{2}):(\d{2})",
        value,
    )
    if apache_match:
        day = int(apache_match.group(1))
        month = month_map.get(apache_match.group(2).lower())
        year = int(apache_match.group(3))
        hour = int(apache_match.group(4))
        minute = int(apache_match.group(5))
        if month:
            return (year, month, day, hour, minute, 0)

    iso_match = re.search(
        r"(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2})(?::(\d{2}))?",
        value,
    )
    if iso_match:
        year = int(iso_match.group(1))
        month = int(iso_match.group(2))
        day = int(iso_match.group(3))
        hour = int(iso_match.group(4))
        minute = int(iso_match.group(5))
        second = int(iso_match.group(6) or 0)
        return (year, month, day, hour, minute, second)

    return None


def _normalize_globs(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError("artifact_globs must be a string or list of strings")
    return value


def _fetch_index_with_curl(
    url: str,
    env: Optional[Dict[str, Any]],
    user_agent: str,
    stdout_log_path: Optional[str],
    stderr_log_path: Optional[str],
    resolve_host: Optional[str] = None,
    resolve_ip: Optional[str] = None,
    curl_args: Optional[List[str]] = None,
    cwd: Optional[str] = None,
) -> tuple[str, Dict[str, float | int]]:
    cmd = ["curl", "-fsSL", "-A", user_agent]
    if curl_args:
        cmd.extend(curl_args)
    cmd.append(url)
    if resolve_host and resolve_ip:
        cmd.extend(["--resolve", f"{resolve_host}:443:{resolve_ip}"])
        cmd.extend(["--resolve", f"{resolve_host}:80:{resolve_ip}"])
    _log_subprocess_command(stdout_log_path, cmd, shell=False)
    started = time.perf_counter()
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        env=_subprocess_env(env),
        cwd=cwd,
    )
    elapsed = time.perf_counter() - started
    _append_log(stdout_log_path, result.stdout)
    _append_log(stderr_log_path, result.stderr)
    if result.returncode != 0:
        if "403" in (result.stderr or ""):
            raise RuntimeError(
                "curl index fetch returned 403; set index_html_file to use a local snapshot"
            )
        raise RuntimeError(result.stderr.strip() or "curl failed to fetch html index")
    return result.stdout, {
        "duration_s": elapsed,
        "return_code": result.returncode,
    }


def _wget_directory(
    url: str,
    output_dir: str,
    artifact_globs: List[str],
    env: Optional[Dict[str, Any]],
    user_agent: str,
    stdout_log_path: Optional[str],
    stderr_log_path: Optional[str],
    resolve_host: Optional[str],
    resolve_ip: Optional[str],
    wget_args: List[str],
    cwd: Optional[str],
) -> Dict[str, float | int]:
    wget_bin = _resolve_wget_binary()
    cmd = [
        wget_bin,
        "--no-verbose",
        "--user-agent",
        user_agent,
        "--recursive",
        "--no-parent",
        "--no-host-directories",
        "-P",
        output_dir,
    ]
    if wget_args:
        cmd.extend(wget_args)
    if artifact_globs:
        cmd.extend(["--accept", ",".join(artifact_globs)])
    target_url = url
    if resolve_host and resolve_ip:
        parsed = urllib.parse.urlparse(url)
        port = f":{parsed.port}" if parsed.port else ""
        target_url = urllib.parse.urlunparse(
            parsed._replace(netloc=f"{resolve_ip}{port}")
        )
        cmd.extend(["--header", f"Host: {resolve_host}"])
        cmd.append("--no-check-certificate")
    cmd.append(target_url)
    _log_subprocess_command(stdout_log_path, cmd, shell=False)
    started = time.perf_counter()
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        env=_subprocess_env(env),
        cwd=cwd,
    )
    elapsed = time.perf_counter() - started
    _append_log(stdout_log_path, result.stdout)
    _append_log(stderr_log_path, result.stderr)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "wget failed")
    return {
        "duration_s": elapsed,
        "return_code": result.returncode,
    }


def _resolve_wget_binary() -> str:
    path_bin = shutil.which("wget")
    if path_bin:
        return path_bin
    brew_bin = "/opt/homebrew/bin/wget"
    if os.path.exists(brew_bin):
        return brew_bin
    return "wget"


def _subprocess_env(env: Optional[Dict[str, Any]]) -> Dict[str, str]:
    merged = dict(os.environ)
    if not env:
        return merged
    for key, value in env.items():
        if value is None:
            continue
        merged[str(key)] = str(value)
    return merged


def _resolve_host(url: str) -> Optional[str]:
    host = urllib.parse.urlparse(url).hostname
    return host or None


def _normalize_resolve_ip(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text


def _normalize_command_args(value: Any, field_name: str) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return shlex.split(value)
    if isinstance(value, list):
        normalized: List[str] = []
        for item in value:
            if isinstance(item, str):
                normalized.extend(shlex.split(item))
            else:
                normalized.append(str(item))
        return normalized
    raise ValueError(f"{field_name} must be a string or list")


def _collect_files(root: str, artifact_globs: List[str]) -> List[str]:
    files: List[str] = []
    for dirpath, _, filenames in os.walk(root):
        for filename in filenames:
            path = os.path.join(dirpath, filename)
            rel = os.path.relpath(path, root)
            if _skip_wget_artifact(rel):
                continue
            if artifact_globs and not _matches_globs(rel, artifact_globs):
                continue
            files.append(rel)
    files.sort()
    return files


def _skip_wget_artifact(path: str) -> bool:
    basename = os.path.basename(path)
    return basename.startswith("index.html")


def _matches_globs(path: str, globs: List[str]) -> bool:
    return any(fnmatch.fnmatch(path, pattern) for pattern in globs)


def _write_tar(dest_path: str, root: str, files: List[str]) -> None:
    with tarfile.open(dest_path, "w") as archive:
        for rel in files:
            archive.add(os.path.join(root, rel), arcname=rel)
