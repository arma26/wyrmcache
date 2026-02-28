# Download Validation And Import Docs Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a read-only CLI option that validates downloaded files against stored manifests, and update user-facing docs to explain both the new validation command and the current import behavior clearly.

**Architecture:** Extend the main CLI with a manifest-audit mode that recursively scans a download directory for `manifest-*.json`, trusts each manifest’s `final_path`, verifies the recorded `content_md5`, and exits non-zero on any invalid result. Update README, CONFIG, and plugin/import docs so the validation command and current import limitations are explicit.

**Tech Stack:** Python 3.10+, `argparse`, `json`, `hashlib`, existing `src/app.py`, `src/core.py`, `unittest`, Markdown docs in `README.md`, `CONFIG.md`, and `docs/plugins/*.md`

---

### Task 1: Define CLI validation behavior with failing tests

**Files:**
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/test/test_app.py`
- Reference: `/Users/austin/hs/wyrmcache/wyrmcache/src/core.py`

**Step 1: Write the failing tests**

Add tests for:

```python
def test_validate_downloads_reports_success_for_matching_manifest():
    ...

def test_validate_downloads_reports_missing_file():
    ...

def test_validate_downloads_reports_hash_mismatch():
    ...

def test_validate_downloads_reports_malformed_manifest():
    ...
```

Assertions:
- validation is read-only
- success case returns `0`
- missing, mismatched, or malformed cases return `1`
- output includes a concise summary and detailed lines only for failures

**Step 2: Run tests to verify they fail**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest \
  test.test_app.TestConfigFile.test_validate_downloads_reports_success_for_matching_manifest \
  test.test_app.TestConfigFile.test_validate_downloads_reports_missing_file \
  test.test_app.TestConfigFile.test_validate_downloads_reports_hash_mismatch \
  test.test_app.TestConfigFile.test_validate_downloads_reports_malformed_manifest -v
```

Expected: FAIL because the CLI does not yet support `--validate-downloads`.

**Step 3: Commit the red tests**

```bash
jj commit -m "test: define download validation cli behavior"
```

### Task 2: Implement manifest validation helpers

**Files:**
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/src/core.py`
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/test/test_core.py`

**Step 1: Write the failing helper tests**

Add core tests for helper functions such as:

```python
def test_validate_manifest_file_reports_ok():
    ...

def test_validate_manifest_file_reports_missing_target():
    ...

def test_validate_manifest_file_reports_md5_mismatch():
    ...

def test_validate_manifest_file_reports_malformed_json():
    ...
```

**Step 2: Run tests to verify they fail**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest \
  test.test_core.TestStateStore.test_validate_manifest_file_reports_ok \
  test.test_core.TestStateStore.test_validate_manifest_file_reports_missing_target \
  test.test_core.TestStateStore.test_validate_manifest_file_reports_md5_mismatch \
  test.test_core.TestStateStore.test_validate_manifest_file_reports_malformed_json -v
```

Expected: FAIL because no manifest validation helpers exist yet.

**Step 3: Write minimal implementation**

Add small helpers in `src/core.py`, for example:

```python
def iter_manifest_paths(root: str) -> list[str]:
    ...

def validate_manifest_file(path: str) -> dict[str, Any]:
    ...
```

Behavior:
- find `manifest-*.json` recursively
- parse `final_path` and `content_md5`
- trust `final_path`
- return a normalized result with status `ok`, `missing`, `mismatch`, or `malformed`

**Step 4: Run tests to verify they pass**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_core -q
```

Expected: PASS

**Step 5: Commit**

```bash
jj commit -m "feat: add manifest validation helpers"
```

### Task 3: Add the CLI command

**Files:**
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/src/app.py`
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/test/test_app.py`

**Step 1: Write the failing CLI integration tests**

Add CLI-level tests for:
- directory missing returns `2`
- all manifests valid returns `0`
- any invalid manifests return `1`
- summary-only success output
- per-manifest detail printed only for failures

**Step 2: Run tests to verify they fail**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_app -q
```

Expected: FAIL at the new validation assertions.

**Step 3: Write minimal implementation**

Add an option such as:

```python
parser.add_argument(
    "--validate-downloads",
    metavar="DOWNLOAD_DIR",
    help="Validate downloaded files against manifest content hashes",
)
```

Execution path:
- incompatible with lock/import actions
- run after config loading only if needed for config-derived paths, or independently if path-only is simpler
- call manifest validation helpers
- print summary
- return `0`/`1`/`2` as defined

**Step 4: Run tests to verify they pass**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_app -q
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_core -q
```

Expected: PASS

**Step 5: Commit**

```bash
jj commit -m "feat: add download validation cli"
```

### Task 4: Update import docs thoroughly

**Files:**
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/README.md`
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/CONFIG.md`
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/docs/plugins/file_repo_latest.md`
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/docs/plugins/github_release.md`
- Optionally Modify: `/Users/austin/hs/wyrmcache/wyrmcache/docs/plugins/README.md`

**Step 1: Write the documentation changes**

Document explicitly:
- import is dry-run by default
- `--yes` is required to execute imports
- supported import-aware job types
- unsupported job types
- selector-based matching rules per supported job type
- ambiguity behavior
- state/manifest/versioning expectations
- current limitations if plugin support is inconsistent

**Step 2: Verify docs reflect actual behavior**

Run:

```bash
rg -n "import-assets|--yes|file_repo_latest|github_release|unsupported|dry-run" \
  README.md CONFIG.md docs/plugins
```

Expected: all import docs are explicit and non-hand-wavy.

**Step 3: Commit**

```bash
jj commit -m "docs: clarify import behavior and limitations"
```

### Task 5: Document the validation command

**Files:**
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/README.md`
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/CONFIG.md`
- Optionally Modify: `/Users/austin/hs/wyrmcache/wyrmcache/docs/man/wyrmcache.1.md`

**Step 1: Write the docs**

Add:
- CLI option description for `--validate-downloads`
- example command
- summary of return codes
- note that validation trusts `final_path` and is read-only

**Step 2: Verify references**

Run:

```bash
rg -n "validate-downloads|manifest|content_md5" README.md CONFIG.md docs/man
```

Expected: command is discoverable from top-level docs.

**Step 3: Commit**

```bash
jj commit -m "docs: add download validation command"
```

### Task 6: Final verification

**Files:**
- No new files expected

**Step 1: Run verification**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest discover -s test -q
```

Expected: PASS

**Step 2: Smoke-test the validation command**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m src --validate-downloads /path/to/downloads
```

Expected:
- `0` for an all-valid tree
- `1` for any missing, mismatched, or malformed manifest entries

**Step 3: Commit any final cleanup**

```bash
jj commit -m "test: verify download validation and import docs"
```
