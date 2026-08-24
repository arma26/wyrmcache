# Remote Version Awareness Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add configurable, source-aware remote-version resolution, stable fallback history, and read-only source analysis.

**Architecture:** Core owns method-neutral version comparison, the bounded per-resource observation ledger, content-hash fallback, and durable incident intents. Plugins advertise and resolve source-specific methods. The CLI reuses resolver discovery in an analysis context that cannot mutate state or materialize artifacts.

**Tech Stack:** Python standard library, existing PyYAML CLI/configuration, unittest, TLA+ TLC model.

---

### Task 1: Define resolver contracts and state migration

**Files:**
- Modify: `src/core.py`
- Test: `test/test_core.py`

**Step 1:** Add failing tests for legacy `versions` state, method-namespaced observations, and method-specific historical comparisons.

**Step 2:** Add `VersionObservation`, resolver catalog metadata, and a per-resource ledger under plugin state. Preserve legacy `versions` reads without rewriting them until a successful result is saved.

**Step 3:** Add the minimal core comparison path: matching observation values skip before transfer; `local_sha256` compares a temp artifact to the finalized artifact after transfer.

**Step 4:** Run `UV_CACHE_DIR=./.uv-cache make test` and commit the focused core change.

### Task 2: Implement HTTP observation collection and curl resolution

**Files:**
- Modify: `src/plugins/curl_plugin.py`
- Modify: `src/plugins/common.py`
- Modify: `src/config_loader.py`
- Test: `test/test_curl_plugin.py`
- Test: `test/test_config_check.py`

**Step 1:** Write failing scenarios for strong ETag selection, weak/no ETag fallback, `Last-Modified + Content-Length`, explicit method validation, and HEAD-to-range fallback.

**Step 2:** Implement normalized HTTP observation bundles and canonical SHA-256 fingerprints. Record ETag strength and ensure range probes do not transfer the artifact body.

**Step 3:** Expose curl methods: `auto`, `http_etag`, `http_last_modified_length`, `http_last_modified`, `http_observation`, `header`, `command`, and `local_sha256`.

**Step 4:** Run the focused tests, then the full test suite; commit.

### Task 3: Extend direct HTTP-index plugins

**Files:**
- Modify: `src/plugins/page_file_links_plugin.py`
- Modify: `src/plugins/file_repo_latest_plugin.py`
- Modify: `src/plugins/html_index_wget_tar_plugin.py`
- Test: `test/test_page_file_links_plugin.py`
- Test: `test/test_file_repo_latest_plugin.py`
- Test: `test/test_html_index_wget_tar_plugin.py`

**Step 1:** Write failing per-resource resolver tests, including a recorded fallback that skips after ETag loss and a returning ETag that reuses its historical value.

**Step 2:** Reuse the HTTP observation helper for direct files. Preserve index timestamp/selected-directory fingerprints as documented plugin-specific methods.

**Step 3:** Implement archive/index methods without pretending directory metadata is a byte digest; route unresolved cases to local content comparison.

**Step 4:** Run focused scenarios and full tests; commit.

### Task 4: Extend GitHub, Git, wget, and shell resolver catalogs

**Files:**
- Modify: `src/plugins/github_release_plugin.py`
- Modify: `src/plugins/git_plugin.py`
- Modify: `src/plugins/git_shallow_clone_plugin.py`
- Modify: `src/plugins/wget_crawler_plugin.py`
- Modify: `src/plugins/shell_plugin.py`
- Test: `test/test_github_plugin.py`
- Test: `test/test_git_plugin.py`
- Test: `test/test_git_shallow_clone_plugin.py`
- Test: `test/test_wget_crawler_plugin.py`
- Test: `test/test_shell_plugin.py`

**Step 1:** Write failing method-catalog and explicit-override tests for each plugin.

**Step 2:** Implement source IDs: GitHub asset digest/ID/update time, Git ref SHA/ls-remote, crawler output fingerprint, and shell version-command output. Mark methods that cannot pre-transfer skip.

**Step 3:** Run focused scenarios and full tests; commit.

### Task 5: Add hysteresis incidents and notification delivery

**Files:**
- Modify: `src/core.py`
- Modify: `src/workspace_runtime.py`
- Modify: `src/notifications.py`
- Test: `test/test_notifications.py`
- Test: `test/test_core.py`

**Step 1:** Write failing scenarios for degradation, candidate confirmation, preferred-method recovery, persisted notification intent, and restart-safe delivery.

**Step 2:** Persist one incident per resolver change sequence; use the ledger’s historical fallback values before local transfer. Make a confirmed change and its notification intent atomic in state.

**Step 3:** Add notification formatting and at-least-once delivery keyed by stable incident ID.

**Step 4:** Run focused tests and the full suite; commit.

### Task 6: Add `--analyze SOURCE`

**Files:**
- Modify: `src/app.py`
- Create: `src/source_analysis.py`
- Test: `test/test_app.py`
- Test: `test/test_source_analysis.py`

**Step 1:** Write failing HTTP and Git analysis scenarios asserting no state file or artifact output is created.

**Step 2:** Implement protocol routing, read-only observation collection, downgrade explanations, and rendering of a valid YAML job mapping.

**Step 3:** Ensure HTML is reported as an index candidate without inventing user intent; generate a direct curl job for the exact source.

**Step 4:** Run focused tests and the full suite; commit.

### Task 7: Document resolver methods and verify release artifacts

**Files:**
- Modify: `CONFIG.md`
- Modify: `README.md`
- Modify: `docs/plugins/README.md`
- Modify: `docs/plugins/curl.md`
- Modify: `docs/plugins/github_release.md`
- Modify: `docs/plugins/file_repo_latest.md`
- Modify: `docs/plugins/html_index_wget_tar.md`
- Modify: `docs/plugins/page_file_links.md`
- Modify: `docs/plugins/git.md`
- Modify: `docs/plugins/git_shallow_clone.md`
- Modify: `docs/plugins/wget_crawler.md`
- Modify: `docs/plugins/shell.md`
- Test: `test/test_release_metadata.py`

**Step 1:** Document the shared mapping, state-transition behavior, `local_sha256`, every plugin catalog, and `--analyze` output/limitations.

**Step 2:** Regenerate and validate manpages using the repository’s release checks.

**Step 3:** Run `UV_CACHE_DIR=./.uv-cache make test-all` and `UV_CACHE_DIR=./.uv-cache make release-check-clean`; commit documentation and generated metadata only if the repository convention requires it.
