# Job-Aware Import Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace the current workspace-level asset import behavior with a job-aware local import flow that can seed `file_repo_latest` and `github_release` jobs from a local directory while preserving normal state, manifest, versioning, and finalize behavior.

**Architecture:** Keep import orchestration in core runtime, not as a plugin. Add a small internal planning layer for import-capable job types that maps local files onto the same canonical resources those jobs normally produce, then replace only the acquisition step with a local copy into the temp file and reuse the existing finalize/state pipeline unchanged.

**Tech Stack:** Python 3.10+, `unittest`, existing `src/app.py`, `src/workspace_runtime.py`, `src/core.py`, `src/plugins/file_repo_latest_plugin.py`, `src/plugins/github_release_plugin.py`

---

### Task 1: Define import behavior with failing runtime tests

**Files:**
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/test/test_app.py`
- Reference: `/Users/austin/hs/wyrmcache/wyrmcache/src/workspace_runtime.py`

**Step 1: Write the failing tests**

Add tests covering:

```python
def test_import_assets_dry_run_reports_job_matches_without_writing_state():
    ...

def test_import_assets_yes_imports_file_repo_latest_using_normal_job_state_keys():
    ...

def test_import_assets_yes_imports_github_release_using_asset_regex():
    ...

def test_import_assets_fails_on_ambiguous_match():
    ...
```

Minimum assertions:
- default import is dry-run and prints a preview
- `--yes` performs the import
- `file_repo_latest` import updates the same plugin state entry that a normal run would update
- workspace manifest exists after a successful import-backed run
- ambiguous local matches fail with a clear error before finalize

**Step 2: Run tests to verify they fail**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest \
  test.test_app.TestConfigFile.test_import_assets_dry_run_reports_job_matches_without_writing_state \
  test.test_app.TestConfigFile.test_import_assets_yes_imports_file_repo_latest_using_normal_job_state_keys \
  test.test_app.TestConfigFile.test_import_assets_yes_imports_github_release_using_asset_regex \
  test.test_app.TestConfigFile.test_import_assets_fails_on_ambiguous_match -v
```

Expected: FAIL because the current import flow only does workspace-level file copies and does not plan job-aware imports.

**Step 3: Commit the red tests**

```bash
jj commit -m "test: define job-aware import behavior"
```

### Task 2: Add core import planning structures

**Files:**
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/src/core.py`
- Create or Modify: `/Users/austin/hs/wyrmcache/wyrmcache/src/workspace_runtime.py`
- Reference: `/Users/austin/hs/wyrmcache/wyrmcache/src/job_types.py`

**Step 1: Write the failing unit test for import-backed finalize reuse**

Add a focused unit test showing that a planned imported resource can be copied into the normal temp/finalize path and still update plugin state/versioning like a regular run:

```python
def test_run_imported_resource_reuses_finalize_and_state_updates():
    ...
```

**Step 2: Run test to verify it fails**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest \
  test.test_core.TestStateStore.test_run_imported_resource_reuses_finalize_and_state_updates -v
```

Expected: FAIL because no import execution path exists in core/runtime.

**Step 3: Write minimal implementation**

Add small internal structures, not a new plugin API:

```python
@dataclass
class LocalImportCandidate:
    source_path: str
    filename: str

@dataclass
class PlannedImportResource:
    job: dict[str, Any]
    job_type: str
    source_path: str
    resource: RemoteResource
```

Add a helper that executes a `RemoteResource` by copying `source_path` into the temp path, then reuses the normal finalize/state update path.

**Step 4: Run unit test to verify it passes**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest \
  test.test_core.TestStateStore.test_run_imported_resource_reuses_finalize_and_state_updates -v
```

Expected: PASS

**Step 5: Commit**

```bash
jj commit -m "refactor: add core import execution path"
```

### Task 3: Implement file_repo_latest import planning

**Files:**
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/src/plugins/file_repo_latest_plugin.py`
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/test/test_file_repo_latest_plugin.py`
- Reference: `/Users/austin/hs/wyrmcache/wyrmcache/src/core.py`

**Step 1: Write the failing plugin tests**

Add tests for local import planning:

```python
def test_plan_import_resources_matches_local_files_by_file_glob():
    ...

def test_plan_import_resources_dedupes_overlapping_globs():
    ...

def test_plan_import_resources_rejects_ambiguous_local_matches():
    ...
```

**Step 2: Run tests to verify they fail**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_file_repo_latest_plugin -v
```

Expected: FAIL because `file_repo_latest` has no local import planning path.

**Step 3: Write minimal implementation**

Add an internal helper to `file_repo_latest_plugin.py` that:
- scans local filenames
- applies `file_globs`
- creates the same `RemoteResource` key and relative path shape as normal `list_resources()`
- uses a file-content version hash for imported files so unchanged imported seeds skip cleanly on later runs

Keep this logic separate from live HTML index discovery.

**Step 4: Run tests to verify they pass**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_file_repo_latest_plugin -v
```

Expected: PASS

**Step 5: Commit**

```bash
jj commit -m "feat: add file_repo_latest local import planning"
```

### Task 4: Implement github_release import planning

**Files:**
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/src/plugins/github_release_plugin.py`
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/test/test_github_plugin.py`

**Step 1: Write the failing plugin tests**

Add tests for local import classification using `asset_regex`:

```python
def test_plan_import_resources_matches_local_assets_by_regex():
    ...

def test_plan_import_resources_skips_non_matching_files():
    ...
```

**Step 2: Run tests to verify they fail**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_github_plugin -v
```

Expected: FAIL because `github_release` cannot yet plan import resources from local files.

**Step 3: Write minimal implementation**

Add an internal import planner that:
- walks candidate local files
- applies the same `asset_regex` matching rules
- creates canonical `RemoteResource` entries using the same relative path scheme as normal github release downloads

Do not make live GitHub API calls during import planning.

**Step 4: Run tests to verify they pass**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_github_plugin -v
```

Expected: PASS

**Step 5: Commit**

```bash
jj commit -m "feat: add github_release local import planning"
```

### Task 5: Replace the workspace-level import flow with job-aware import orchestration

**Files:**
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/src/app.py`
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/src/workspace_runtime.py`
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/test/test_app.py`

**Step 1: Write the failing orchestration tests**

Extend app-level tests to cover:
- dry-run summary grouped by job
- `--yes` required to actually import
- no state/manifest changes on dry-run
- correct state updates and manifest generation on real import
- unsupported job types ignored unless nothing in the workspace is import-capable, in which case error clearly

**Step 2: Run tests to verify they fail**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_app -q
```

Expected: FAIL at the new import assertions.

**Step 3: Write minimal implementation**

CLI changes:

```python
parser.add_argument(
    "--yes",
    action="store_true",
    help="Execute destructive or state-changing import actions without dry-run preview",
)
```

Runtime changes:
- keep `--import-assets WORKSPACE SOURCE_DIR`
- change default behavior to dry-run preview
- require `--yes` to execute imports
- recursively scan `SOURCE_DIR`
- ask each supported job type to classify files
- error on ambiguous matches
- on `--yes`, route matched files through the normal temp/finalize/state path
- preserve normal workspace manifest/epoch promotion behavior

**Step 4: Run tests to verify they pass**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_app -q
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_core -q
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_file_repo_latest_plugin -v
UV_CACHE_DIR=./.uv-cache uv run python -m unittest test.test_github_plugin -v
```

Expected: PASS

**Step 5: Commit**

```bash
jj commit -m "feat: add job-aware local import flow"
```

### Task 6: Update user-facing docs

**Files:**
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/README.md`
- Modify: `/Users/austin/hs/wyrmcache/wyrmcache/CONFIG.md`
- Optionally Modify: `/Users/austin/hs/wyrmcache/wyrmcache/docs/plugins/file_repo_latest.md`
- Optionally Modify: `/Users/austin/hs/wyrmcache/wyrmcache/docs/plugins/github_release.md`

**Step 1: Write the doc changes**

Document:
- dry-run-by-default import behavior
- `--yes` execution mode
- job-aware import support for `file_repo_latest` and `github_release`
- ambiguity handling
- example of importing from `~/Downloads` into a workspace such as `stackexchange-zims`

**Step 2: Verify docs are accurate against the final CLI**

Run:

```bash
rg -n "import-assets|--yes|file_repo_latest|github_release" README.md CONFIG.md docs/plugins
```

Expected: all references align with the implemented behavior.

**Step 3: Commit**

```bash
jj commit -m "docs: describe job-aware local imports"
```

### Task 7: Final verification and release prep

**Files:**
- No new files expected

**Step 1: Run the full verification set**

Run:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest discover -s test -q
```

Expected: PASS

**Step 2: Smoke-test the intended workflow**

Run against a real config:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m src \
  --config /Volumes/Sharge/wyrmcache/config/00-workspace.yaml \
  --import-assets stackexchange-zims ~/Downloads
```

Expected: dry-run preview only

Then:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m src \
  --config /Volumes/Sharge/wyrmcache/config/00-workspace.yaml \
  --import-assets stackexchange-zims ~/Downloads \
  --yes
```

Expected: imported files land in the normal staged/promotion flow, and state/manifest reflect the imported resources.

**Step 3: Commit final cleanup if needed**

```bash
jj commit -m "test: verify job-aware local imports end-to-end"
```
