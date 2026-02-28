# File Repo Latest Plugin Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Implement a `file_repo_latest` plugin that selects the newest file per glob from an HTML index, downloads only changed files, and supports `keep_versions` per file.

**Architecture:** Parse the index HTML into links with last-modified timestamps, filter by `file_globs`, pick the most recent per glob, dedupe by basename, and emit one `RemoteResource` per selected file. Each resource’s version is based on `(basename, last_modified)` so only changed files are fetched.

**Tech Stack:** Python stdlib (urllib, html.parser), existing plugin framework in `src/core.py`.

---

### Task 1: Add failing selection tests

**Files:**
- Create: `test/test_file_repo_latest_plugin.py`

**Step 1: Write the failing test**

```python
import os
import tempfile
import unittest
from unittest import mock

from src.core import StateStore, run_job
from src.plugins.file_repo_latest_plugin import FileRepoLatestPlugin
from test.test_base import LoggedTestCase


class _FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status
        self.headers = {}

    def read(self, _size: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestFileRepoLatestPlugin(LoggedTestCase):
    def test_selects_newest_per_glob_and_dedupes(self):
        plugin = FileRepoLatestPlugin()
        job = {
            "plugin": "file_repo_latest",
            "url": "https://download.kiwix.org/zim/stack_exchange/",
            "file_globs": ["ai.stackexchange.com_en_all_*.zim", "ai.stackexchange.com_en_all_2026-02.zim"],
            "dest_dir": "zim",
        }

        index_html = (
            "<html><body>"
            '<a href="ai.stackexchange.com_en_all_2025-12.zim">ai.stackexchange.com_en_all_2025-12.zim</a> 2025-12-12 10:07 99M\n'
            '<a href="ai.stackexchange.com_en_all_2026-02.zim">ai.stackexchange.com_en_all_2026-02.zim</a> 2026-02-01 21:20 100M\n'
            "</body></html>"
        ).encode("utf-8")

        def _urlopen(req, timeout=30):
            _ = timeout
            return _FakeResponse(index_html)

        downloads = []

        def _urlretrieve(url, filename, reporthook=None, data=None):
            _ = reporthook, data
            downloads.append((url, filename))
            with open(filename, "wb") as handle:
                handle.write(b"payload")
            return filename, None

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen), mock.patch(
                "urllib.request.urlretrieve", side_effect=_urlretrieve
            ):
                result = run_job(plugin, job, state, downloads_dir)

            self.assertTrue(result.updated)
            self.assertEqual(len(downloads), 1)
            self.assertTrue(downloads[0][0].endswith("ai.stackexchange.com_en_all_2026-02.zim"))
            self.assertTrue(os.path.exists(os.path.join(downloads_dir, "zim", "ai.stackexchange.com_en_all_2026-02.zim")))
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest test/test_file_repo_latest_plugin.py::TestFileRepoLatestPlugin::test_selects_newest_per_glob_and_dedupes -v`
Expected: FAIL with `ModuleNotFoundError` or `ImportError` for the new plugin.

**Step 3: Write minimal implementation**

Add the plugin file and register it (Tasks 2-4). Keep implementation minimal for this test: parse HTML, pick newest per glob, dedupe by basename, and download with `urllib.request.urlretrieve`.

**Step 4: Run test to verify it passes**

Run: `python -m pytest test/test_file_repo_latest_plugin.py::TestFileRepoLatestPlugin::test_selects_newest_per_glob_and_dedupes -v`
Expected: PASS

**Step 5: Commit**

```bash
jj status
jj commit -m "test: add file_repo_latest selection coverage"
```

---

### Task 2: Add allow-no-matches behavior test

**Files:**
- Modify: `test/test_file_repo_latest_plugin.py`

**Step 1: Write the failing test**

```python
    def test_allow_no_matches(self):
        plugin = FileRepoLatestPlugin()
        job = {
            "plugin": "file_repo_latest",
            "url": "https://download.kiwix.org/zim/stack_exchange/",
            "file_globs": ["missing-*.zim"],
            "allow_no_matches": True,
        }

        index_html = "<html><body></body></html>".encode("utf-8")

        def _urlopen(req, timeout=30):
            _ = timeout
            return _FakeResponse(index_html)

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen):
                result = run_job(plugin, job, state, downloads_dir)

            self.assertFalse(result.updated)
            self.assertEqual(result.message, "no resources")
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest test/test_file_repo_latest_plugin.py::TestFileRepoLatestPlugin::test_allow_no_matches -v`
Expected: FAIL (plugin should currently raise on no matches).

**Step 3: Write minimal implementation**

Update selection logic to allow zero matches when `allow_no_matches` is true.

**Step 4: Run test to verify it passes**

Run: `python -m pytest test/test_file_repo_latest_plugin.py::TestFileRepoLatestPlugin::test_allow_no_matches -v`
Expected: PASS

**Step 5: Commit**

```bash
jj status
jj commit -m "test: cover allow_no_matches"
```

---

### Task 3: Add plugin implementation

**Files:**
- Create: `src/plugins/file_repo_latest_plugin.py`
- Modify: `src/plugins/__init__.py`

**Step 1: Write the failing test**

Add a test for skipping entries without last-modified timestamps.

```python
    def test_skips_entries_without_last_modified(self):
        plugin = FileRepoLatestPlugin()
        job = {
            "plugin": "file_repo_latest",
            "url": "https://download.kiwix.org/zim/stack_exchange/",
            "file_globs": ["*.zim"],
        }

        index_html = (
            "<html><body>"
            '<a href="a.zim">a.zim</a> 2026-02-01 12:00 10M\n'
            '<a href="b.zim">b.zim</a>\n'
            "</body></html>"
        ).encode("utf-8")

        def _urlopen(req, timeout=30):
            _ = timeout
            return _FakeResponse(index_html)

        downloads = []

        def _urlretrieve(url, filename, reporthook=None, data=None):
            _ = reporthook, data
            downloads.append(url)
            with open(filename, "wb") as handle:
                handle.write(b"payload")
            return filename, None

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            with mock.patch("urllib.request.urlopen", side_effect=_urlopen), mock.patch(
                "urllib.request.urlretrieve", side_effect=_urlretrieve
            ):
                result = run_job(plugin, job, state, downloads_dir)

            self.assertTrue(result.updated)
            self.assertEqual(downloads, ["https://download.kiwix.org/zim/stack_exchange/a.zim"])
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest test/test_file_repo_latest_plugin.py::TestFileRepoLatestPlugin::test_skips_entries_without_last_modified -v`
Expected: FAIL

**Step 3: Write minimal implementation**

```python
# src/plugins/file_repo_latest_plugin.py
import fnmatch
import hashlib
import os
import shlex
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

from ..core import Plugin, RemoteResource, ResourceListing, resolve_job_cwd
from .common import record_timing, run_logged_subprocess

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/127.0.0.0 Safari/537.36"
)


class FileRepoLatestPlugin(Plugin):
    name = "file_repo_latest"

    def list_resources(self, job: Dict[str, Any], local_state: Dict[str, Any]) -> ResourceListing:
        # validate job
        # fetch index
        # parse links and last_modified
        # select newest per glob
        # dedupe by basename
        # build resources
        return ResourceListing(resources=[])

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        # download resource.meta["file_url"] to temp_path
        raise NotImplementedError

    def format_error(self, exc: Exception) -> str:
        return f"file_repo_latest plugin error: {exc}"
```

Implement helpers:
- `_fetch_links` (reuse logic from `html_index_wget_tar_plugin` for urlopen/curl fallback and `index_html_file`)
- `_parse_links` (HTML parser as in existing plugin)
- `_extract_modified_key` (reuse function from existing plugin)
- `_normalize_globs`, `_normalize_command_args`, `_normalize_resolve_ip`, `_resolve_host`
- `_select_latest_for_glob` (returns newest link by last_modified)

Use `remote_version = md5(f"{basename}|{last_modified}")`.

Ensure `allow_no_matches` gates empty results.

Add registration in `src/plugins/__init__.py`.

**Step 4: Run tests to verify they pass**

Run: `python -m pytest test/test_file_repo_latest_plugin.py -v`
Expected: PASS

**Step 5: Commit**

```bash
jj status
jj commit -m "feat: add file_repo_latest plugin"
```

---

### Task 4: Add optional local snapshot test

**Files:**
- Modify: `test/test_file_repo_latest_plugin.py`

**Step 1: Write the failing test**

```python
    def test_snapshot_index_file_if_present(self):
        snapshot = os.path.expanduser("~/hs/tmp/2026-02-24/Index of _zim_stack_exchange.html")
        if not os.path.exists(snapshot):
            self.skipTest("snapshot file not available")
        plugin = FileRepoLatestPlugin()
        job = {
            "plugin": "file_repo_latest",
            "url": "https://download.kiwix.org/zim/stack_exchange/",
            "file_globs": ["*.zim"],
            "index_html_file": snapshot,
            "allow_no_matches": True,
        }

        with tempfile.TemporaryDirectory() as tmp:
            state = StateStore(os.path.join(tmp, "state.json"))
            downloads_dir = os.path.join(tmp, "downloads")
            result = run_job(plugin, job, state, downloads_dir)

        self.assertFalse(result.updated)
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest test/test_file_repo_latest_plugin.py::TestFileRepoLatestPlugin::test_snapshot_index_file_if_present -v`
Expected: FAIL if plugin doesn’t respect `index_html_file`.

**Step 3: Write minimal implementation**

Ensure `list_resources` uses `index_html_file` when provided, without network access.

**Step 4: Run test to verify it passes**

Run: `python -m pytest test/test_file_repo_latest_plugin.py::TestFileRepoLatestPlugin::test_snapshot_index_file_if_present -v`
Expected: PASS (or SKIP if file missing)

**Step 5: Commit**

```bash
jj status
jj commit -m "test: allow snapshot index coverage"
```

---

### Task 5: Documentation touch-ups

**Files:**
- Modify: `CONFIG.md` (or `README.md` if plugin docs live there)

**Step 1: Write the failing test**

No test required.

**Step 2: Update docs**

Add a short section documenting `file_repo_latest` job options and an example config for Kiwix.

**Step 3: Commit**

```bash
jj status
jj commit -m "docs: add file_repo_latest config example"
```
