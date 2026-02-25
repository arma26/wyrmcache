# Config Directory Only Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace single-file config and separate global config with a single config directory that contains one or more workspace config files merged in alphabetical order.

**Architecture:** The CLI `--config` must point to a directory. Each `.yaml`/`.yml` file in that directory defines exactly one workspace. Files are loaded in alphabetical order, each producing a workspace object; the app then runs each workspace sequentially. There is no global config and no file-based `--config` support.

**Tech Stack:** Python 3, PyYAML, standard library only.

---

### Task 1: Define workspace config schema + loader tests

**Files:**
- Modify: `test/test_app.py`

**Step 1: Write failing tests for directory-only config**
- Add tests that:
  - `--config` pointing at a file errors with a clear message.
  - A config directory with two files loads two workspaces in alphabetical order.
  - A workspace file missing required keys (`workspace_root`, `temp_root`, `jobs`) errors.

**Step 2: Run tests to verify they fail**
Run: `uv run python -m unittest test.test_app`
Expected: failures for missing loader behavior.

### Task 2: Implement directory loader and workspace execution

**Files:**
- Modify: `src/app.py`
- Modify: `src/config_check.py`

**Step 1: Add a directory-only loader**
- Implement `load_config_dir(path: str) -> List[Dict[str, Any]]`.
- Validate that `path` exists and is a directory.
- Load `.yaml`/`.yml` files sorted by filename.
- For each file:
  - Load YAML mapping.
  - Validate required workspace keys: `name`, `workspace_root`, `temp_root`, `jobs`.
  - Normalize config fields (reuse `normalize_config` for job defaults/jobs).

**Step 2: Remove global config**
- Delete `load_global_config` usage.
- Remove `--global-config` CLI flag and references.
- Use workspace-level `workspace_root`, `temp_root`, and `notifications` for each run.

**Step 3: Execute each workspace**
- Iterate over loaded workspaces in order.
- For each workspace:
  - Apply `state_dir` default if missing.
  - Resolve `downloads_dir` from workspace `workspace_root` unless `--downloads-dir` override is provided.
  - Use workspace-level `notifications` for job notifications.

**Step 4: Update `config_check`**
- Accept a config directory path.
- Validate each workspace file individually and return per-file errors.

**Step 5: Run tests**
Run: `uv run python -m unittest test.test_app`
Expected: all tests pass.

### Task 3: Update fixtures and sample configs

**Files:**
- Modify: `test/configs/*`
- Modify: `README.md`
- Modify: `CONFIG.md`
- Create: `config.example/00-workspace.yaml`
- Remove or deprecate: `wyrmcache.config.example.yaml`

**Step 1: Convert sample configs to workspace format**
- Each file should define one workspace, including `name`, `workspace_root`, `temp_root`, `jobs`, and optional `job_defaults`.

**Step 2: Update documentation**
- `README.md`: explain `--config` directory requirement, sample config directory structure, and updated commands.
- `CONFIG.md`: remove global config section; document workspace schema and merge behavior.

**Step 3: Add new example config directory**
- Create `config.example/00-workspace.yaml` that mirrors the simplest working workspace.

**Step 4: Update tests that write temp configs**
- Adjust helper functions in `test/*_test.py` to write a workspace file in a temp directory and pass that directory to the app.

**Step 5: Run full test suite**
Run: `make test`
Expected: PASS.

### Task 4: Cleanup and validation

**Files:**
- Modify: `.gitignore` (if needed)

**Step 1: Remove deprecated references**
- Ensure no mention of `--global-config` remains.
- Ensure file-based `config.yaml` instructions are removed.

**Step 2: Final tests**
Run: `make test`
Expected: PASS.

**Step 3: Commit**
```bash
git add README.md CONFIG.md src/app.py src/config_check.py test config.example

git commit -m "Switch to directory-only workspace config"
```

---

Plan complete and saved to `docs/plans/2026-02-25-config-dir-implementation-plan.md`.

Execution options:
1. Parallel Session (separate) using `superpowers:executing-plans` in a new session.

Which approach?
