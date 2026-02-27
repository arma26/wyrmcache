# Plugin Structure Reimplementation Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Rework plugin internals for cleaner shared structure while preserving behavior, then apply targeted plugin-level improvements in isolated slices.

**Architecture:** Introduce a small shared helper layer for repeated plugin orchestration concerns (subprocess execution/timing/logging/result normalization), then migrate each plugin onto that layer one at a time. Keep workspace orchestration in `src/app.py`, plugin-specific behavior in plugin modules, and enforce parity with focused unit tests before each migration.

**Tech Stack:** Python 3.14, unittest, setuptools/uv, existing OTel helpers in `src/otel.py` and runtime flow in `src/core.py`.

---

### Task 1: Baseline Contract Capture For Shared Plugin Behavior

**Files:**
- Modify: `test/test_core.py`
- Modify: `test/test_shell_plugin.py`
- Modify: `test/test_curl_plugin.py`

**Step 1: Write failing tests for shared behavior contracts**
- Add tests that assert consistent command logging, stdout/stderr capture behavior, and timing attribute shape.

**Step 2: Run tests to verify failures**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_core test.test_shell_plugin test.test_curl_plugin`
Expected: FAIL on new contract tests.

**Step 3: Add minimal compatibility shims (if needed) without refactor**
- Add minimal assertions/helpers only to stabilize expected contract definition.

**Step 4: Run tests to verify pass**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_core test.test_shell_plugin test.test_curl_plugin`
Expected: PASS.

**Step 5: Commit**
`jj describe -m "test: lock shared plugin command/timing/logging contracts"`

### Task 2: Introduce Shared Plugin Helper Module

**Files:**
- Create: `src/plugins/common.py`
- Modify: `src/plugins/__init__.py`
- Test: `test/test_core.py`

**Step 1: Write failing tests for helper functions**
- Add tests for helper behavior: command construction normalization, timing dict output, log append consistency, and timeout/error conversion.

**Step 2: Run tests to verify failure**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_core`
Expected: FAIL for missing helper behavior.

**Step 3: Implement minimal shared helpers**
- Add small focused helpers in `src/plugins/common.py`.
- Avoid plugin-specific logic in helper module.

**Step 4: Run tests to verify pass**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_core`
Expected: PASS.

**Step 5: Commit**
`jj describe -m "refactor: add shared plugin execution helpers"`

### Task 3: Refactor file_copy/file_move To Shared Structure

**Files:**
- Modify: `src/plugins/file_ops_plugin.py`
- Modify: `test/test_file_ops_plugin.py`
- Modify: `docs/plugins/file_copy.md`
- Modify: `docs/plugins/file_move.md`

**Step 1: Write failing tests for parity + structure-sensitive behavior**
- Assert preflight failures, dry-run reporting, mirror delete guards, overwrite protection, and rsync fallback semantics remain unchanged.

**Step 2: Run tests to verify failure**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_file_ops_plugin`
Expected: FAIL.

**Step 3: Refactor plugin to consume shared helpers**
- Reduce duplicated command/timing/logging code.
- Keep file safety semantics intact.

**Step 4: Run tests to verify pass**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_file_ops_plugin`
Expected: PASS.

**Step 5: Commit**
`jj describe -m "refactor(file_ops): migrate to shared execution helpers"`

### Task 4: Refactor curl Plugin

**Files:**
- Modify: `src/plugins/curl_plugin.py`
- Modify: `test/test_curl_plugin.py`
- Modify: `docs/plugins/curl.md`

**Step 1: Add failing tests for timeout/logging/timing parity**
**Step 2: Run failing tests**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_curl_plugin`
Expected: FAIL.

**Step 3: Migrate curl to shared helpers**
**Step 4: Re-run tests**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_curl_plugin`
Expected: PASS.

**Step 5: Commit**
`jj describe -m "refactor(curl): unify subprocess/timing flow with shared helpers"`

### Task 5: Refactor git Plugin (including shallow clone behavior)

**Files:**
- Modify: `src/plugins/git_plugin.py`
- Modify: `test/test_git_plugin.py`
- Modify: `docs/plugins/git.md`

**Step 1: Add failing tests for shallow/depth command parity and error consistency**
**Step 2: Run failing tests**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_git_plugin`
Expected: FAIL.

**Step 3: Migrate git plugin to shared helpers**
**Step 4: Re-run tests**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_git_plugin`
Expected: PASS.

**Step 5: Commit**
`jj describe -m "refactor(git): align clone/fetch execution with shared helper layer"`

### Task 6: Refactor github_release Plugin

**Files:**
- Modify: `src/plugins/github_release_plugin.py`
- Modify: `test/test_github_plugin.py`
- Modify: `docs/plugins/github_release.md`

**Step 1: Add failing tests for endpoint selection/filtering/logging parity**
**Step 2: Run failing tests**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_github_plugin`
Expected: FAIL.

**Step 3: Migrate logging/timing/command surfaces to shared structure where applicable**
**Step 4: Re-run tests**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_github_plugin`
Expected: PASS.

**Step 5: Commit**
`jj describe -m "refactor(github_release): standardize observability and execution flow"`

### Task 7: Refactor wget/html-index Plugins

**Files:**
- Modify: `src/plugins/wget_crawler_plugin.py`
- Modify: `src/plugins/html_index_wget_tar_plugin.py`
- Modify: `test/test_wget_crawler_plugin.py`
- Modify: `test/test_html_index_wget_tar_plugin.py`
- Modify: `docs/plugins/wget_crawler.md`
- Modify: `docs/plugins/html_index_wget_tar.md`

**Step 1: Add failing tests for selection/download/logging/timing parity**
**Step 2: Run failing tests**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_wget_crawler_plugin test.test_html_index_wget_tar_plugin`
Expected: FAIL.

**Step 3: Migrate both plugins onto shared helper patterns**
**Step 4: Re-run tests**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_wget_crawler_plugin test.test_html_index_wget_tar_plugin`
Expected: PASS.

**Step 5: Commit**
`jj describe -m "refactor(wget): unify crawler/index plugins around shared execution primitives"`

### Task 8: Refactor shell Plugin And Validate End-To-End

**Files:**
- Modify: `src/plugins/shell_plugin.py`
- Modify: `test/test_shell_plugin.py`
- Modify: `docs/plugins/shell.md`

**Step 1: Add failing tests for command-only and output semantics under shared structure**
**Step 2: Run failing tests**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_shell_plugin`
Expected: FAIL.

**Step 3: Migrate shell plugin and remove any remaining duplication**
**Step 4: Re-run tests**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest test.test_shell_plugin`
Expected: PASS.

**Step 5: Commit**
`jj describe -m "refactor(shell): align shell execution semantics with shared plugin structure"`

### Task 9: Full Verification And Documentation Consistency

**Files:**
- Modify: `CONFIG.md` (if shared-structure behavior docs changed)
- Modify: `README.md` (if operational guidance changed)

**Step 1: Run full targeted suites**
Run: `UV_CACHE_DIR=./.uv-cache ./.venv/bin/python -m unittest discover -s test`
Expected: PASS.

**Step 2: Run release validation**
Run: `UV_CACHE_DIR=./.uv-cache make release-check`
Expected: PASS.

**Step 3: Inspect working tree and capture final diff**
Run: `jj status && jj diff --summary`
Expected: only intended files modified.

**Step 4: Final commit message**
`jj describe -m "refactor: reimplement plugin stack with shared execution structure and per-plugin cleanup"`

**Step 5: Create fresh empty working commit**
Run: `jj new -m "(empty)"`
Expected: clean working copy on empty head.
