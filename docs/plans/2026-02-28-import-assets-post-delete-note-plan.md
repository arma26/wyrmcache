# Import Assets Post-Delete Note Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Make every `--import-assets` dry-run preview mention that `--post-import-delete` is available only with an approved import.

**Architecture:** Keep the change in the shared import preview renderer so all dry-run previews emit the same guidance. Lock the behavior with a CLI regression test first, then update the preview message and any user-facing docs that describe the dry-run output.

**Tech Stack:** Python 3, unittest, argparse-based CLI

---

### Task 1: Add the regression test

**Files:**
- Modify: `test/test_app.py`
- Test: `test/test_app.py`

**Step 1: Write the failing test**

```python
def test_import_assets_dry_run_always_mentions_post_import_delete_follow_up(self):
    ...
    self.assertIn("--post-import-delete", stdout.getvalue())
```

**Step 2: Run test to verify it fails**

Run: `UV_CACHE_DIR=./.uv-cache uv run python -m pytest test/test_app.py::TestConfigFile::test_import_assets_dry_run_always_mentions_post_import_delete_follow_up -v`
Expected: FAIL because the default dry-run output does not mention `--post-import-delete`.

**Step 3: Commit**

```bash
jj describe -m "test: cover import-assets dry-run post-delete guidance"
```

### Task 2: Implement the minimal preview change

**Files:**
- Modify: `src/workspace_runtime.py`

**Step 1: Write minimal implementation**

```python
print("Re-run with --yes to approve and execute this import.")
print(
    "Optional: add --post-import-delete with --yes to remove matched source files "
    "after a successful import."
)
```

**Step 2: Run test to verify it passes**

Run: `UV_CACHE_DIR=./.uv-cache uv run python -m pytest test/test_app.py::TestConfigFile::test_import_assets_dry_run_always_mentions_post_import_delete_follow_up -v`
Expected: PASS

**Step 3: Commit**

```bash
jj describe -m "feat: always mention import post-delete follow-up in dry-run preview"
```

### Task 3: Verify related behavior and docs

**Files:**
- Modify: `README.md` if dry-run wording needs clarification
- Modify: `CONFIG.md` if dry-run wording needs clarification
- Test: `test/test_app.py`

**Step 1: Run targeted related tests**

Run: `UV_CACHE_DIR=./.uv-cache uv run python -m pytest test/test_app.py::TestConfigFile::test_import_assets_dry_run_reports_job_matches_without_writing_state test/test_app.py::TestConfigFile::test_import_assets_dry_run_mentions_post_import_delete_approval -v`
Expected: PASS

**Step 2: Update docs only if implementation wording changed materially**

```markdown
Dry-run previews always mention the optional `--post-import-delete` follow-up.
```

**Step 3: Inspect VCS state**

Run: `jj status`
Expected: Only the intended test/code/doc files are modified.
