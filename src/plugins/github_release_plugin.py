import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from ..core import (
    LocalImportCandidate,
    PlannedImportResource,
    Plugin,
    RemoteResource,
    ResourceListing,
    _append_log,
)
from .common import record_timing


def _github_headers(*, accept: Optional[str] = None) -> Dict[str, str]:
    headers = {
        "User-Agent": "wyrmcache",
    }
    if accept:
        headers["Accept"] = accept
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


class GitHubReleasePlugin(Plugin):
    name = "github_release"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        repo = _normalize_repo(job)
        include_prerelease, include_draft = _normalize_release_flags(job)

        dest_dir = job.get("dest_dir") or "."
        asset_patterns = _normalize_asset_patterns(job.get("asset_regex"))
        stdout_log_path = job.get("stdout_log_path")
        stderr_log_path = job.get("stderr_log_path")
        _append_log(
            stdout_log_path,
            (
                "github_release config: "
                f"repo={repo} owner={job.get('owner')} "
                f"dest_dir={dest_dir} asset_regex={job.get('asset_regex') or '(none)'} "
                f"prerelease={include_prerelease} draft={include_draft}"
            ),
        )

        versions = local_state.get("versions", {})
        etag = local_state.get("etag")

        release, api_timing = _fetch_latest_release(
            repo,
            etag,
            include_prerelease=include_prerelease,
            include_draft=include_draft,
            stdout_log_path=stdout_log_path,
            stderr_log_path=stderr_log_path,
        )
        if release is None:
            _append_log(stdout_log_path, "github_release API status: not modified")
            return ResourceListing(resources=[], message="not modified")

        assets = release.get("assets", [])
        resources = []

        for asset in assets:
            name = asset.get("name")
            if not name:
                continue

            updated_at = asset.get("updated_at")
            url = asset.get("browser_download_url")
            if not url:
                continue
            relative_path = os.path.join(dest_dir, name)
            if asset_patterns and not _matches_any_asset_pattern(
                asset_patterns, name, relative_path
            ):
                continue

            resource_key = f"{repo}:{name}"
            expected_bytes = asset.get("size")
            if isinstance(expected_bytes, bool):
                expected_bytes = None
            elif expected_bytes is not None:
                try:
                    expected_bytes = int(expected_bytes)
                except (TypeError, ValueError):
                    expected_bytes = None
                else:
                    if expected_bytes <= 0:
                        expected_bytes = None
            _append_log(
                stdout_log_path,
                f"github_release matched asset: name={name} updated_at={updated_at} url={url}",
            )
            resources.append(
                RemoteResource(
                    key=resource_key,
                    relative_path=relative_path,
                    remote_version=updated_at,
                    local_version=versions.get(resource_key),
                    meta={
                        "url": url,
                        "api_url": asset.get("url"),
                        "asset_name": name,
                        "expected_bytes": expected_bytes,
                        "otel_timings": {},
                        "stdout_log_path": stdout_log_path,
                        "stderr_log_path": stderr_log_path,
                    },
                )
            )
            record_timing(resources[-1].meta, "api", api_timing)

        _append_log(
            stdout_log_path,
            f"github_release matched assets total: {len(resources)}",
        )
        return ResourceListing(
            resources=resources,
            state_updates={"etag": release.get("_etag")},
        )

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        token = os.getenv("GITHUB_TOKEN")
        url = resource.meta.get("api_url") if token and resource.meta.get("api_url") else resource.meta["url"]
        asset_name = resource.meta.get("asset_name", "asset")
        stdout_log_path = resource.meta.get("stdout_log_path")
        stderr_log_path = resource.meta.get("stderr_log_path")
        _append_log(
            stdout_log_path,
            f"github_release download start: asset={asset_name} url={url}",
        )
        accept = "application/octet-stream" if url == resource.meta.get("api_url") else None
        request = urllib.request.Request(url, headers=_github_headers(accept=accept))
        total_bytes = 0
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                with open(temp_path, "wb") as handle:
                    while True:
                        chunk = response.read(1024 * 64)
                        if not chunk:
                            break
                        handle.write(chunk)
                        total_bytes += len(chunk)
        except Exception as exc:
            _append_log(
                stderr_log_path,
                f"github_release download failed: asset={asset_name} error={exc}",
            )
            raise
        elapsed = time.perf_counter() - started
        record_timing(
            resource.meta,
            "download",
            {
            "duration_s": elapsed,
            "bytes": total_bytes,
            "http_code": 200,
            "return_code": 0,
            },
        )
        _append_log(
            stdout_log_path,
            f"github_release download complete: asset={asset_name} bytes={total_bytes}",
        )


def _plan_import_resources(
    job: Dict[str, Any],
    local_state: Dict[str, Any],
    candidates: list[LocalImportCandidate],
) -> list[PlannedImportResource]:
    repo = _normalize_repo(job)
    dest_dir = job.get("dest_dir") or "."
    asset_patterns = _normalize_asset_patterns(job.get("asset_regex"))
    versions = local_state.get("versions", {})
    matched_candidates: list[LocalImportCandidate] = []
    for candidate in candidates:
        relative_path = os.path.join(dest_dir, candidate.filename)
        if asset_patterns and not _matches_any_asset_pattern(
            asset_patterns, candidate.filename, relative_path
        ):
            continue
        matched_candidates.append(candidate)
    if len(matched_candidates) > 1:
        raise ValueError(
            "ambiguous local matches for github_release asset_regex: "
            + ", ".join(sorted(candidate.filename for candidate in matched_candidates))
        )
    planned: list[PlannedImportResource] = []
    for candidate in matched_candidates:
        relative_path = os.path.join(dest_dir, candidate.filename)
        resource_key = f"{repo}:{candidate.filename}"
        planned.append(
            PlannedImportResource(
                job=job,
                job_type="github_release",
                source_path=candidate.source_path,
                resource=RemoteResource(
                    key=resource_key,
                    relative_path=relative_path,
                    remote_version=str(int(os.path.getmtime(candidate.source_path))),
                    local_version=versions.get(resource_key),
                ),
            )
        )
    return planned


def _fetch_latest_release(
    repo: str,
    etag: Optional[str],
    include_prerelease: bool = False,
    include_draft: bool = False,
    stdout_log_path: Optional[str] = None,
    stderr_log_path: Optional[str] = None,
) -> tuple[Optional[Dict[str, Any]], Optional[Dict[str, float | int]]]:
    use_latest_endpoint = not include_prerelease and not include_draft
    if use_latest_endpoint:
        url = f"https://api.github.com/repos/{repo}/releases/latest"
    else:
        url = f"https://api.github.com/repos/{repo}/releases"
    _append_log(stdout_log_path, f"github_release API endpoint: {url}")
    headers = _github_headers(accept="application/vnd.github+json")
    if etag:
        headers["If-None-Match"] = etag

    request = urllib.request.Request(url, headers=headers)
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            elapsed = time.perf_counter() - started
            if response.status == 304:
                _append_log(stdout_log_path, "github_release API response: 304 not modified")
                return None, {"duration_s": elapsed, "http_code": 304}
            body = response.read().decode("utf-8")
            payload = json.loads(body)
            if not payload:
                _append_log(stdout_log_path, "github_release API response: no releases")
                return None
            if isinstance(payload, list):
                releases = payload
                if not use_latest_endpoint:
                    releases = [
                        entry
                        for entry in releases
                        if bool(entry.get("prerelease")) == include_prerelease
                        and bool(entry.get("draft")) == include_draft
                    ]
                    if not releases:
                        _append_log(
                            stdout_log_path,
                            "github_release API response: no releases after prerelease/draft filter",
                        )
                        return None
                release = max(
                    releases,
                    key=lambda entry: entry.get("published_at") or entry.get("created_at") or "",
                )
            else:
                release = payload
            _append_log(
                stdout_log_path,
                f"github_release selected release: tag={release.get('tag_name')} id={release.get('id')}",
            )
            release["_etag"] = response.headers.get("ETag")
            return release, {"duration_s": elapsed, "http_code": response.status}
    except urllib.error.HTTPError as exc:
        elapsed = time.perf_counter() - started
        _append_log(
            stderr_log_path,
            f"github_release API error: code={exc.code} repo={repo}",
        )
        if exc.code == 304:
            return None, {"duration_s": elapsed, "http_code": 304}
        if exc.code == 404:
            raise RuntimeError(
                f"GitHub API error: 404 (check repo '{repo}')"
            ) from exc
        raise RuntimeError(f"GitHub API error: {exc.code} for {repo}") from exc


def _normalize_repo(job: Dict[str, Any]) -> str:
    repo_value = job.get("repo")
    owner_value = job.get("owner")
    repo = str(repo_value).strip() if repo_value is not None else ""
    owner = str(owner_value).strip() if owner_value is not None else ""
    if repo and "/" in repo:
        return repo
    if owner and repo:
        return f"{owner}/{repo}"
    raise ValueError(
        "github_release plugin requires repo in 'owner/name' form or owner + repo"
    )


def _normalize_release_flags(job: Dict[str, Any]) -> tuple[bool, bool]:
    prerelease = job.get("prerelease", False)
    draft = job.get("draft", False)
    if not isinstance(prerelease, bool):
        raise ValueError("github_release prerelease must be a boolean when provided")
    if not isinstance(draft, bool):
        raise ValueError("github_release draft must be a boolean when provided")
    return prerelease, draft


def _normalize_asset_patterns(value: Any) -> list[re.Pattern[str]]:
    if value is None:
        return []
    values: list[str]
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, list):
        values = []
        for item in value:
            if not isinstance(item, str):
                raise ValueError("github_release asset_regex list must contain strings")
            values.append(item)
    else:
        raise ValueError("github_release asset_regex must be a string or list of strings")
    patterns: list[re.Pattern[str]] = []
    for item in values:
        patterns.append(re.compile(item))
    return patterns


def _matches_any_asset_pattern(
    patterns: list[re.Pattern[str]],
    name: str,
    relative_path: str,
) -> bool:
    for pattern in patterns:
        if pattern.search(name) or pattern.search(relative_path):
            return True
    return False
