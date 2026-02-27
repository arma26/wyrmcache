# Core Actions Runtime Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace `file_copy` and `file_move` plugins with core stateless side-effect jobs, while preserving plugin support only for external integrations.

**Architecture:** Introduce a job-type boundary in core runtime: plugin-backed external jobs vs built-in core action jobs. Core action jobs will bypass plugin state, version comparison, and manifest generation, and will instead run through explicit preflight + atomic side-effect handlers. Keep `trigger:` and `jobs:` as the pipeline structure, but move config from `plugin:` to `type:` so runtime dispatch is explicit.

**Tech Stack:** Python standard library, existing runtime/core modules, existing OTel helpers, existing subprocess wrapper.

---

### Task 1: Capture the new config contract in tests

**Files:**
- Modify: `test/test_app.py`
- Modify: `test/test_core.py`
- Modify: `test/test_file_ops_plugin.py`

**Step 1: Write failing config tests for `type:`-based jobs**
- Add tests that accept `type: git_shallow_clone` and `type: file_copy`.
- Add tests that reject `plugin: file_copy` / `plugin: file_move`.
- Add tests that reject versioning keys on core file action jobs.

**Step 2: Run targeted tests to verify failure**
Run: `cd /Users/austin/homespace/wyrmcache/wyrmcache && UV_CACHE_DIR=./.uv-cache uv run --active python -m unittest test.test_app test.test_core -v`
Expected: failures showing missing `type:` support and still-accepted plugin file ops.

**Step 3: Commit**
Use `jj describe` after the red test commit-sized slice is complete.

### Task 2: Introduce core job classification and dispatch

**Files:**
- Modify: `src/core.py`
- Modify: `src/config_loader.py`
- Modify: `src/workspace_runtime.py`
- Modify: `src/plugins/__init__.py`

**Step 1: Write failing runtime tests for core-action dispatch**
- Add tests showing `type: file_copy` and `type: file_move` dispatch without plugin registry lookup.
- Add tests showing `trigger:` rejects core side-effect job types.

**Step 2: Run tests to verify failure**
Run: `cd /Users/austin/homespace/wyrmcache/wyrmcache && UV_CACHE_DIR=./.uv-cache uv run --active python -m unittest test.test_core -v`
Expected: failures around unknown dispatch / missing validation.

**Step 3: Implement minimal classification helpers**
- Add a small helper in `src/core.py` for job type classification.
- Distinguish external plugin job types from core action job types.
- Update normalization/validation in `src/config_loader.py`.
- Update workspace runtime validation so triggers only allow external job types.

**Step 4: Run tests to verify pass**
Run: `cd /Users/austin/homespace/wyrmcache/wyrmcache && UV_CACHE_DIR=./.uv-cache uv run --active python -m unittest test.test_core test.test_app -v`
Expected: pass.

**Step 5: Commit**
`jj describe -m "refactor(runtime): add core action job dispatch alongside plugin jobs"`

### Task 3: Move file copy/move logic from plugin lifecycle to core actions

**Files:**
- Create: `src/core_actions.py`
- Modify: `src/core.py`
- Modify: `src/subprocess_wrapper.py`
- Modify: `test/test_core.py`
- Replace: `test/test_file_ops_plugin.py` with core-action-focused tests, likely `test/test_file_actions.py`

**Step 1: Write failing tests for stateless file actions**
- Add tests proving file actions:
  - do not store `versions`
  - do not emit manifests
  - do perform strict preflight
  - do allow absolute destination roots
  - do preserve dry-run behavior
  - do enforce overwrite/protect semantics
  - do keep mirror delete guards

**Step 2: Run tests to verify failure**
Run: `cd /Users/austin/homespace/wyrmcache/wyrmcache && UV_CACHE_DIR=./.uv-cache uv run --active python -m unittest test.test_core test.test_file_actions -v`
Expected: failure due to current plugin-based file-op lifecycle.

**Step 3: Implement `src/core_actions.py`**
- Move shared file operation logic out of plugin classes.
- Expose explicit handlers for `file_copy` and `file_move`.
- Keep guard clauses and strict preflight.
- Keep atomic temp/replace behavior.
- Route subprocess interactions through `src/subprocess_wrapper.py`.

**Step 4: Integrate core actions into `run_job` flow**
- Bypass plugin registry for core action types.
- Skip plugin state version tracking.
- Skip manifest generation.
- Keep stdout/stderr logging and OTel timing where relevant.

**Step 5: Run tests to verify pass**
Run: `cd /Users/austin/homespace/wyrmcache/wyrmcache && UV_CACHE_DIR=./.uv-cache uv run --active python -m unittest test.test_core test.test_file_actions -v`
Expected: pass.

**Step 6: Commit**
`jj describe -m "refactor(file-actions): move copy and move into stateless core actions"`

### Task 4: Remove old plugin surface for file operations

**Files:**
- Modify: `src/plugins/__init__.py`
- Modify: `src/plugins/file_ops_plugin.py`
- Modify: any imports/tests that still reference old plugin classes

**Step 1: Write failing tests for removal of file-op plugins**
- Add tests that registry no longer registers `file_copy` / `file_move` plugins.
- Add tests that direct plugin use is not part of supported runtime path.

**Step 2: Run tests to verify failure**
Run: `cd /Users/austin/homespace/wyrmcache/wyrmcache && UV_CACHE_DIR=./.uv-cache uv run --active python -m unittest test.test_core -v`
Expected: failure while old registry entries still exist.

**Step 3: Remove old registrations and trim obsolete module code**
- Stop registering file-op plugins.
- Either delete the old module or reduce it to transitional/internal helpers if still needed.
- Ensure no production code depends on plugin instances for file actions.

**Step 4: Run tests to verify pass**
Run: `cd /Users/austin/homespace/wyrmcache/wyrmcache && UV_CACHE_DIR=./.uv-cache uv run --active python -m unittest test.test_core test.test_app -v`
Expected: pass.

**Step 5: Commit**
`jj describe -m "refactor(plugins): remove file operation plugins from registry"`

### Task 5: Update docs and examples to match the new model

**Files:**
- Modify: `README.md`
- Modify: `CONFIG.md`
- Modify: `docs/plugins/README.md`
- Modify: `docs/plugins/file_copy.md`
- Modify: `docs/plugins/file_move.md`
- Modify: `docs/SCOPES.md`
- Modify: relevant manpage markdown in `docs/man/`

**Step 1: Write doc-facing tests or assertions where practical**
- If there are config-check tests or README example tests, update/add them first.
- Otherwise rely on config loader tests plus example config validation.

**Step 2: Update docs**
- Explain the new distinction:
  - plugins extend external integrations
  - core actions are built-in side effects
- Replace `plugin:` examples with `type:` examples.
- Document that file actions are stateless and reject versioning fields.
- Fix the Dropbox example to use source-relative include globs.

**Step 3: Add explicit future-work notes**
Document these planned core features so they are not lost:
- `compress` / `extract` as future core side-effect jobs
- `path_watch` or equivalent trigger for arbitrary local path modification detection

**Step 4: Run config/doc validation**
Run: `cd /Users/austin/homespace/wyrmcache/wyrmcache && UV_CACHE_DIR=./.uv-cache uv run --active python -m src.config_check ../config/00-workspace.yaml`
Expected: pass with updated schema after config migration.

**Step 5: Commit**
`jj describe -m "docs: redefine plugins vs core actions and update examples"`

### Task 6: Full verification and cleanup

**Files:**
- Review all modified files

**Step 1: Run targeted suites**
Run:
- `cd /Users/austin/homespace/wyrmcache/wyrmcache && UV_CACHE_DIR=./.uv-cache uv run --active python -m unittest test.test_app test.test_core test.test_git_shallow_clone_plugin -v`
- `cd /Users/austin/homespace/wyrmcache/wyrmcache && UV_CACHE_DIR=./.uv-cache uv run --active python -m unittest discover -s test`

**Step 2: Run full project verification**
Run: `cd /Users/austin/homespace/wyrmcache/wyrmcache && UV_CACHE_DIR=./.uv-cache make test`
Expected: all tests pass.

**Step 3: Inspect working copy**
Run:
- `cd /Users/austin/homespace/wyrmcache/wyrmcache && jj status`
- `cd /Users/austin/homespace/wyrmcache/wyrmcache && jj diff`

**Step 4: Final commit message**
`jj describe -m "refactor(runtime): move file operations into stateless core actions"`
