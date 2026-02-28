import fnmatch
import hashlib
import os
import re
import shlex
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

from ..core import (
    LocalImportCandidate,
    PlannedImportResource,
    Plugin,
    RemoteResource,
    ResourceListing,
    _append_log,
)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/127.0.0.0 Safari/537.36"
)


class FileRepoLatestPlugin(Plugin):
    name = "file_repo_latest"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        url = job.get("url")
        if not url:
            raise ValueError("file_repo_latest plugin requires 'url'")

        file_globs = _normalize_globs(job.get("file_globs"))
        if not file_globs:
            raise ValueError("file_repo_latest plugin requires 'file_globs'")

        dest_dir = job.get("dest_dir")
        if dest_dir and os.path.isabs(dest_dir):
            raise ValueError("file_repo_latest plugin dest_dir must be a relative path")

        allow_no_matches = bool(job.get("allow_no_matches", False))
        user_agent = str(job.get("user_agent") or DEFAULT_USER_AGENT)
        resolve_ip = _normalize_resolve_ip(job.get("resolve_ip"))
        resolve_host = _resolve_host(url)
        curl_args = _normalize_command_args(job.get("curl_args"), "curl_args")

        links = _fetch_links(
            url,
            job.get("index_html_file"),
            user_agent,
            resolve_host,
            resolve_ip,
            curl_args,
            job.get("env"),
            job.get("stdout_log_path"),
            job.get("stderr_log_path"),
            job.get("cwd"),
        )

        selected: Dict[str, Tuple[Tuple[int, ...], str]] = {}
        for pattern in file_globs:
            newest = _select_latest_for_glob(links, url, pattern)
            if not newest:
                continue
            name, file_url, modified_key = newest
            existing = selected.get(name)
            if existing and existing[0] >= modified_key:
                continue
            selected[name] = (modified_key, file_url)

        if not selected:
            if allow_no_matches:
                return ResourceListing(resources=[])
            raise ValueError(f"No files matched file_globs at {url}")

        versions = local_state.get("versions", {})
        job_name = job.get("name", self.name)
        resources: List[RemoteResource] = []
        for name, (modified_key, file_url) in sorted(selected.items()):
            resource_key = f"{job_name}:{url}:{name}"
            local_version = versions.get(resource_key)
            remote_version = hashlib.md5(
                f"{name}|{modified_key}".encode("utf-8")
            ).hexdigest()
            rel_path = os.path.join(dest_dir, name) if dest_dir else name
            resources.append(
                RemoteResource(
                    key=resource_key,
                    relative_path=rel_path,
                    remote_version=remote_version,
                    local_version=local_version,
                    meta={
                        "file_url": file_url,
                        "user_agent": user_agent,
                        "resolve_host": resolve_host,
                        "resolve_ip": resolve_ip,
                        "curl_args": curl_args,
                        "env": job.get("env"),
                        "stdout_log_path": job.get("stdout_log_path"),
                        "stderr_log_path": job.get("stderr_log_path"),
                        "cwd": job.get("cwd"),
                    },
                )
            )

        return ResourceListing(resources=resources)

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        file_url = resource.meta["file_url"]
        user_agent = resource.meta.get("user_agent") or DEFAULT_USER_AGENT
        resolve_host = resource.meta.get("resolve_host")
        resolve_ip = resource.meta.get("resolve_ip")
        curl_args = list(resource.meta.get("curl_args") or [])
        env = resource.meta.get("env")
        stdout_log_path = resource.meta.get("stdout_log_path")
        stderr_log_path = resource.meta.get("stderr_log_path")
        cwd = resource.meta.get("cwd")

        if resolve_ip and resolve_host:
            _download_with_curl(
                file_url,
                temp_path,
                user_agent,
                resolve_host,
                resolve_ip,
                curl_args,
                env,
                stdout_log_path,
                stderr_log_path,
                cwd,
            )
            return

        request = urllib.request.Request(
            file_url,
            headers={"User-Agent": user_agent},
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            with open(temp_path, "wb") as handle:
                while True:
                    chunk = response.read(1024 * 64)
                    if not chunk:
                        break
                    handle.write(chunk)

    def format_error(self, exc: Exception) -> str:
        return f"file_repo_latest plugin error: {exc}"


def _plan_import_resources(
    job: Dict[str, Any],
    local_state: Dict[str, Any],
    candidates: List[LocalImportCandidate],
) -> List[PlannedImportResource]:
    url = job.get("url")
    if not url:
        raise ValueError("file_repo_latest plugin requires 'url'")

    file_globs = _normalize_globs(job.get("file_globs"))
    if not file_globs:
        raise ValueError("file_repo_latest plugin requires 'file_globs'")

    dest_dir = job.get("dest_dir")
    if dest_dir and os.path.isabs(dest_dir):
        raise ValueError("file_repo_latest plugin dest_dir must be a relative path")

    versions = local_state.get("versions", {})
    job_name = job.get("name", FileRepoLatestPlugin.name)
    selected: Dict[str, LocalImportCandidate] = {}
    for pattern in file_globs:
        matches = [
            candidate
            for candidate in candidates
            if fnmatch.fnmatch(candidate.filename, pattern)
        ]
        if not matches:
            continue
        unique_matches = {candidate.filename: candidate for candidate in matches}
        if len(unique_matches) > 1:
            raise ValueError(
                f"ambiguous local matches for file_glob {pattern}: "
                + ", ".join(sorted(unique_matches))
            )
        match = next(iter(unique_matches.values()))
        selected[match.filename] = match

    planned: List[PlannedImportResource] = []
    for name, candidate in sorted(selected.items()):
        resource_key = f"{job_name}:{url}:{name}"
        rel_path = os.path.join(dest_dir, name) if dest_dir else name
        with open(candidate.source_path, "rb") as handle:
            remote_version = hashlib.md5(handle.read()).hexdigest()
        planned.append(
            PlannedImportResource(
                job=job,
                job_type="file_repo_latest",
                source_path=candidate.source_path,
                resource=RemoteResource(
                    key=resource_key,
                    relative_path=rel_path,
                    remote_version=remote_version,
                    local_version=versions.get(resource_key),
                ),
            )
        )
    return planned


@dataclass
class IndexLink:
    href: str
    context: str


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: List[IndexLink] = []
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


def _fetch_links(
    url: str,
    index_html_file: Optional[str],
    user_agent: str,
    resolve_host: Optional[str],
    resolve_ip: Optional[str],
    curl_args: List[str],
    env: Optional[Dict[str, Any]],
    stdout_log_path: Optional[str],
    stderr_log_path: Optional[str],
    cwd: Optional[str],
) -> List[IndexLink]:
    if index_html_file:
        with open(index_html_file, "r", encoding="utf-8") as handle:
            body = handle.read()
        return _parse_links(body)

    if resolve_host and resolve_ip:
        body = _fetch_index_with_curl(
            url,
            user_agent,
            resolve_host,
            resolve_ip,
            curl_args,
            env,
            stdout_log_path,
            stderr_log_path,
            cwd,
        )
        return _parse_links(body)

    request = urllib.request.Request(url, headers={"User-Agent": user_agent})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code != 403:
            raise
        body = _fetch_index_with_curl(
            url,
            user_agent,
            resolve_host,
            resolve_ip,
            curl_args,
            env,
            stdout_log_path,
            stderr_log_path,
            cwd,
        )
    return _parse_links(body)


def _parse_links(body: str) -> List[IndexLink]:
    parser = _LinkParser()
    parser.feed(body)
    return parser.links


def _fetch_index_with_curl(
    url: str,
    user_agent: str,
    resolve_host: Optional[str],
    resolve_ip: Optional[str],
    curl_args: List[str],
    env: Optional[Dict[str, Any]],
    stdout_log_path: Optional[str],
    stderr_log_path: Optional[str],
    cwd: Optional[str],
) -> str:
    cmd = ["curl", "-fsSL", "-A", user_agent]
    if curl_args:
        cmd.extend(curl_args)
    cmd.append(url)
    if resolve_host and resolve_ip:
        cmd.extend(["--resolve", f"{resolve_host}:443:{resolve_ip}"])
        cmd.extend(["--resolve", f"{resolve_host}:80:{resolve_ip}"])
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=_subprocess_env(env),
        cwd=cwd,
    )
    _append_log(stdout_log_path, result.stdout)
    _append_log(stderr_log_path, result.stderr)
    if result.returncode != 0:
        if "403" in (result.stderr or ""):
            raise RuntimeError(
                "curl index fetch returned 403; set index_html_file to use a local snapshot"
            )
        raise RuntimeError(result.stderr.strip() or "curl failed to fetch html index")
    return result.stdout


def _download_with_curl(
    url: str,
    temp_path: str,
    user_agent: str,
    resolve_host: str,
    resolve_ip: str,
    curl_args: List[str],
    env: Optional[Dict[str, Any]],
    stdout_log_path: Optional[str],
    stderr_log_path: Optional[str],
    cwd: Optional[str],
) -> None:
    cmd = ["curl", "-fsSL", "-A", user_agent, "-o", temp_path]
    if curl_args:
        cmd.extend(curl_args)
    cmd.append(url)
    cmd.extend(["--resolve", f"{resolve_host}:443:{resolve_ip}"])
    cmd.extend(["--resolve", f"{resolve_host}:80:{resolve_ip}"])
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=_subprocess_env(env),
        cwd=cwd,
    )
    _append_log(stdout_log_path, result.stdout)
    _append_log(stderr_log_path, result.stderr)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "curl failed to download file")


def _select_latest_for_glob(
    links: List[IndexLink], base_url: str, file_glob: str
) -> Optional[Tuple[str, str, Tuple[int, ...]]]:
    candidates: List[Tuple[Tuple[int, ...], str, str]] = []
    for link in links:
        href = link.href
        parsed = urllib.parse.urlparse(href)
        path = parsed.path or href
        name = path.rstrip("/").split("/")[-1]
        if href.endswith("/") or path.endswith("/"):
            continue
        if not fnmatch.fnmatch(name, file_glob):
            continue
        modified_key = _extract_modified_key(link.context)
        if modified_key is None:
            continue
        absolute = urllib.parse.urljoin(base_url, href)
        candidates.append((modified_key, name, absolute))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    modified, name, absolute = candidates[-1]
    return name, absolute, modified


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
        raise ValueError("file_globs must be a string or list of strings")
    return value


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


def _normalize_resolve_ip(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text


def _resolve_host(url: str) -> Optional[str]:
    host = urllib.parse.urlparse(url).hostname
    return host or None


def _subprocess_env(env: Optional[Dict[str, Any]]) -> Dict[str, str]:
    merged = dict(os.environ)
    if not env:
        return merged
    for key, value in env.items():
        if value is None:
            continue
        merged[str(key)] = str(value)
    return merged
