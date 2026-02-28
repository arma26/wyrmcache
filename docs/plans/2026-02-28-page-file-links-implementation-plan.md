# Page File Links Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a `page_file_links` plugin that reads one HTML page, selects direct file links by basename glob, downloads only new or changed files, and versions each matched file independently without deleting files that disappear from the page.

**Architecture:** Implement a new HTML-backed plugin alongside `file_repo_latest` and `github_release`. Reuse existing HTML fetch/parsing helpers where practical, but keep the plugin semantics distinct: all matched files are tracked, not "latest per glob" and not page-level crawl logs. Let core keep handling per-file finalize, manifests, and `keep_versions`.

**Tech Stack:** Python 3.10+, `unittest`, existing plugin/core pipeline in `src/core.py`, `src/plugins/`, docs in `README.md`, `CONFIG.md`, and `docs/plugins/`.

---

### Task 1: Define plugin selection behavior with failing tests

**Files:**
- Create: `test/test_page_file_links_plugin.py`
- Modify: `src/plugins/__init__.py`

**Step 1: Write the failing tests**

Add scenario-style tests covering:
- matching direct file links from one page by basename glob
- resolving relative links against the page URL
- rejecting ambiguous basename collisions
- allowing zero matches only when `allow_no_matches=true`

**Step 2: Run test to verify it fails**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_page_file_links_plugin -v
```

Expected: FAIL because `page_file_links` does not exist yet.

**Step 3: Write minimal implementation**

Create the plugin module and registration stubs needed for the tests to import and instantiate `page_file_links`.

**Step 4: Run test to verify it passes**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_page_file_links_plugin -v
```

Expected: PASS for the new selection tests.

**Step 5: Commit**

```bash
jj commit -m "test: define page_file_links selection behavior"
```

### Task 2: Implement page parsing and resource planning

**Files:**
- Create: `src/plugins/page_file_links_plugin.py`
- Modify: `src/plugins/__init__.py`
- Test: `test/test_page_file_links_plugin.py`

**Step 1: Write the next failing tests**

Add focused tests for:
- basename glob matching with multiple file types on the page
- deterministic `resource.key` and `relative_path`
- deduplication and ambiguity errors when two distinct URLs share one basename

**Step 2: Run test to verify it fails**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_page_file_links_plugin -v
```

Expected: FAIL because resource planning is incomplete.

**Step 3: Write minimal implementation**

Implement:
- HTML loading from `url` or `index_html_file`
- link extraction
- relative URL resolution
- basename glob filtering
- `RemoteResource` creation for each matched file

Keep helpers small. Match on basename only.

**Step 4: Run test to verify it passes**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_page_file_links_plugin -v
```

Expected: PASS.

**Step 5: Commit**

```bash
jj commit -m "feat: add page_file_links resource planning"
```

### Task 3: Implement per-file fetch and version flow

**Files:**
- Modify: `src/plugins/page_file_links_plugin.py`
- Modify: `test/test_page_file_links_plugin.py`
- Check: `src/core.py`

**Step 1: Write the failing tests**

Add tests showing:
- matched files download to the expected relative path
- unchanged files are skipped on later runs
- changed content for the same basename is treated as updated

**Step 2: Run test to verify it fails**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_page_file_links_plugin -v
```

Expected: FAIL because fetch/version behavior is incomplete.

**Step 3: Write minimal implementation**

Implement plugin fetch behavior using the same direct-download helper style as other plugins. Keep per-file version semantics aligned with core state updates:
- stable per-resource key by absolute URL
- file content or simple metadata-backed version detection
- no page-level crawl log artifact

**Step 4: Run test to verify it passes**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_page_file_links_plugin -v
```

Expected: PASS.

**Step 5: Commit**

```bash
jj commit -m "feat: add page_file_links download flow"
```

### Task 4: Verify keep_versions behavior per file

**Files:**
- Modify: `test/test_page_file_links_plugin.py`
- Check: `src/core.py`

**Step 1: Write the failing test**

Add a scenario test where one basename changes across multiple runs and `keep_versions: 2` keeps only the latest two versions for that file while another unchanged file is skipped.

**Step 2: Run test to verify it fails**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_page_file_links_plugin.TestPageFileLinksPlugin.test_keep_versions_prunes_per_file_history -v
```

Expected: FAIL until the plugin emits resources in a way core can version per file correctly.

**Step 3: Write minimal implementation**

Adjust only what is necessary so core finalization produces the intended per-file history layout. Do not add deletion behavior for files missing from later page fetches.

**Step 4: Run test to verify it passes**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_page_file_links_plugin.TestPageFileLinksPlugin.test_keep_versions_prunes_per_file_history -v
```

Expected: PASS.

**Step 5: Commit**

```bash
jj commit -m "test: cover page_file_links per-file retention"
```

### Task 5: Document the plugin

**Files:**
- Modify: `README.md`
- Modify: `CONFIG.md`
- Create: `docs/plugins/page_file_links.md`
- Modify: `docs/plugins/README.md`
- Modify: `docs/man/wyrmcache-plugins.7` (generated)
- Modify: `docs/man/wyrmcache-overview.7` (generated)
- Modify: `docs/man/wyrmcache-plugin-page-file-links.7` (generated)

**Step 1: Write the docs**

Document:
- single-page-only behavior
- basename glob matching
- per-file additive retention
- no deletion on page removals
- example config for a PDF listing page

**Step 2: Regenerate manpages**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run --with pypandoc-binary python scripts/generate_manpages.py
```

Expected: generated docs include the new plugin manpage.

**Step 3: Verify docs-related tests/checks if any**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_page_file_links_plugin -v
```

Expected: PASS.

**Step 4: Commit**

```bash
jj commit -m "docs: add page_file_links plugin documentation"
```

### Task 6: Final verification

**Files:**
- Check only

**Step 1: Run targeted tests**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_page_file_links_plugin -v
```

Expected: PASS.

**Step 2: Run broader plugin/app coverage**

Run:
```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_app test.test_core test.test_page_file_links_plugin -q
```

Expected: PASS.

**Step 3: Run release packaging check if docs/manpages changed**

Run:
```bash
UV_CACHE_DIR=./.uv-cache make release-check-clean
```

Expected: PASS.

**Step 4: Commit if verification regenerated tracked artifacts**

```bash
jj commit -m "chore: refresh generated docs for page_file_links"
```
