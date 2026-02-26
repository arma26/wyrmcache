import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from ..core import Plugin, RemoteResource, ResourceListing, _append_log


class GitHubReleasePlugin(Plugin):
    name = "github_release"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        repo = _normalize_repo(job)

        dest_dir = job.get("dest_dir") or "."
        asset_regex = job.get("asset_regex")
        asset_pattern = re.compile(asset_regex) if asset_regex else None
        stdout_log_path = job.get("stdout_log_path")
        stderr_log_path = job.get("stderr_log_path")
        _append_log(
            stdout_log_path,
            (
                "github_release config: "
                f"repo={repo} owner={job.get('owner')} "
                f"dest_dir={dest_dir} asset_regex={asset_regex or '(none)'}"
            ),
        )

        versions = local_state.get("versions", {})
        etag = local_state.get("etag")

        release = _fetch_latest_release(
            repo,
            etag,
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
            if asset_pattern and not asset_pattern.search(name):
                continue

            updated_at = asset.get("updated_at")
            url = asset.get("browser_download_url")
            if not url:
                continue

            resource_key = f"{repo}:{name}"
            _append_log(
                stdout_log_path,
                f"github_release matched asset: name={name} updated_at={updated_at} url={url}",
            )
            resources.append(
                RemoteResource(
                    key=resource_key,
                    relative_path=os.path.join(dest_dir, name),
                    remote_version=updated_at,
                    local_version=versions.get(resource_key),
                    meta={
                        "url": url,
                        "asset_name": name,
                        "stdout_log_path": stdout_log_path,
                        "stderr_log_path": stderr_log_path,
                    },
                )
            )

        _append_log(
            stdout_log_path,
            f"github_release matched assets total: {len(resources)}",
        )
        return ResourceListing(
            resources=resources,
            state_updates={"etag": release.get("_etag")},
        )

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        url = resource.meta["url"]
        asset_name = resource.meta.get("asset_name", "asset")
        stdout_log_path = resource.meta.get("stdout_log_path")
        stderr_log_path = resource.meta.get("stderr_log_path")
        _append_log(
            stdout_log_path,
            f"github_release download start: asset={asset_name} url={url}",
        )
        request = urllib.request.Request(url, headers={"User-Agent": "wyrmcache"})
        total_bytes = 0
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
        _append_log(
            stdout_log_path,
            f"github_release download complete: asset={asset_name} bytes={total_bytes}",
        )


def _fetch_latest_release(
    repo: str,
    etag: Optional[str],
    stdout_log_path: Optional[str] = None,
    stderr_log_path: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    url = f"https://api.github.com/repos/{repo}/releases"
    _append_log(stdout_log_path, f"github_release API endpoint: {url}")
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "wyrmcache",
    }
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if etag:
        headers["If-None-Match"] = etag

    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            if response.status == 304:
                _append_log(stdout_log_path, "github_release API response: 304 not modified")
                return None
            body = response.read().decode("utf-8")
            releases = json.loads(body)
            if not releases:
                _append_log(stdout_log_path, "github_release API response: no releases")
                return None
            release = max(
                releases,
                key=lambda entry: entry.get("published_at") or entry.get("created_at") or "",
            )
            _append_log(
                stdout_log_path,
                f"github_release selected release: tag={release.get('tag_name')} id={release.get('id')}",
            )
            release["_etag"] = response.headers.get("ETag")
            return release
    except urllib.error.HTTPError as exc:
        _append_log(
            stderr_log_path,
            f"github_release API error: code={exc.code} repo={repo}",
        )
        if exc.code == 304:
            return None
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
