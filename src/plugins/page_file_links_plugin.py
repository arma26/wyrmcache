import fnmatch
import os
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

from ..core import Plugin, RemoteResource, ResourceListing


class PageFileLinksPlugin(Plugin):
    name = "page_file_links"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        url = job.get("url")
        if not url:
            raise ValueError("page_file_links plugin requires 'url'")
        file_globs = _normalize_globs(job.get("file_globs"))
        if not file_globs:
            raise ValueError("page_file_links plugin requires 'file_globs'")
        dest_dir = job.get("dest_dir")
        if dest_dir and os.path.isabs(dest_dir):
            raise ValueError("page_file_links plugin dest_dir must be a relative path")

        links = _fetch_links(url, job.get("index_html_file"))
        selected: Dict[str, str] = {}
        for href in links:
            file_url = urllib.parse.urljoin(url, href)
            basename = os.path.basename(urllib.parse.urlparse(file_url).path)
            if not basename:
                continue
            if not any(fnmatch.fnmatch(basename, pattern) for pattern in file_globs):
                continue
            existing = selected.get(basename)
            if existing and existing != file_url:
                raise ValueError(f"ambiguous basename collision for {basename}")
            selected[basename] = file_url

        if not selected:
            if job.get("allow_no_matches", False):
                return ResourceListing(resources=[])
            raise ValueError(f"No files matched file_globs at {url}")

        resources: List[RemoteResource] = []
        for basename, file_url in sorted(selected.items()):
            relative_path = _resource_relative_path(job, dest_dir, basename)
            resources.append(
                RemoteResource(
                    key=f"{job.get('name', self.name)}:{file_url}",
                    relative_path=relative_path,
                    remote_version=None,
                    local_version=local_state.get("versions", {}).get(
                        f"{job.get('name', self.name)}:{file_url}"
                    ),
                    meta={"file_url": file_url},
                )
            )
        return ResourceListing(resources=resources)

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        request = urllib.request.Request(resource.meta["file_url"])
        with urllib.request.urlopen(request, timeout=60) as response:
            with open(temp_path, "wb") as handle:
                while True:
                    chunk = response.read(1024 * 64)
                    if not chunk:
                        break
                    handle.write(chunk)

    def format_error(self, exc: Exception) -> str:
        return f"page_file_links plugin error: {exc}"


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if tag.lower() != "a":
            return
        for key, value in attrs:
            if key.lower() == "href" and value:
                self.links.append(value)
                return


def _normalize_globs(value: Any) -> List[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str) and item]
    return []


def _fetch_links(url: str, index_html_file: Optional[str]) -> List[str]:
    if index_html_file:
        with open(index_html_file, "r", encoding="utf-8") as handle:
            body = handle.read()
    else:
        request = urllib.request.Request(url)
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8", errors="replace")
    parser = _LinkParser()
    parser.feed(body)
    return parser.links


def _resource_relative_path(
    job: Dict[str, Any],
    dest_dir: Optional[str],
    basename: str,
) -> str:
    if job.get("keep_versions"):
        if dest_dir:
            return os.path.join(dest_dir, basename, basename)
        return os.path.join(basename, basename)
    if dest_dir:
        return os.path.join(dest_dir, basename)
    return basename
