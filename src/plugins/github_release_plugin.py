import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

from ..core import Plugin, RemoteResource, ResourceListing


class GitHubReleasePlugin(Plugin):
    name = "github_release"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        repo = job.get("repo")
        if not repo:
            raise ValueError("github_release plugin requires 'repo' like owner/name")

        dest_dir = job.get("dest_dir", repo.replace("/", "-"))
        asset_regex = job.get("asset_regex")
        asset_pattern = re.compile(asset_regex) if asset_regex else None

        versions = local_state.get("versions", {})
        etag = local_state.get("etag")

        release = _fetch_latest_release(repo, etag)
        if release is None:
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
            resources.append(
                RemoteResource(
                    key=resource_key,
                    relative_path=os.path.join(dest_dir, name),
                    remote_version=updated_at,
                    local_version=versions.get(resource_key),
                    meta={"url": url},
                )
            )

        return ResourceListing(
            resources=resources,
            state_updates={"etag": release.get("_etag")},
        )

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        url = resource.meta["url"]
        request = urllib.request.Request(url, headers={"User-Agent": "downloader"})
        with urllib.request.urlopen(request, timeout=60) as response:
            with open(temp_path, "wb") as handle:
                while True:
                    chunk = response.read(1024 * 64)
                    if not chunk:
                        break
                    handle.write(chunk)


def _fetch_latest_release(repo: str, etag: Optional[str]) -> Optional[Dict[str, Any]]:
    url = f"https://api.github.com/repos/{repo}/releases"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "downloader",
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
                return None
            body = response.read().decode("utf-8")
            releases = json.loads(body)
            if not releases:
                return None
            release = max(
                releases,
                key=lambda entry: entry.get("published_at") or entry.get("created_at") or "",
            )
            release["_etag"] = response.headers.get("ETag")
            return release
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            return None
        if exc.code == 404:
            raise RuntimeError(
                f"GitHub API error: 404 (check repo '{repo}')"
            ) from exc
        raise RuntimeError(f"GitHub API error: {exc.code} for {repo}") from exc
