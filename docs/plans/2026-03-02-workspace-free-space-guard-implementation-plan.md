# Workspace Free Space Guard Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a workspace-level free-space admission check that skips an entire workspace when estimated writes do not fit or when any relevant filesystem is below a configured minimum free-space threshold, then notifies the user and continues to later workspaces.

**Architecture:** Extend resource listing metadata so plugins can expose `expected_bytes`, add a small workspace preflight layer in the runtime that aggregates required bytes by filesystem for temp and final workspace paths, then gate workspace execution on that admission result. Keep the first pass strict for unknown-size resources, report one workspace-level skip reason, and update user-facing docs for the new config and its limitations.

**Tech Stack:** Python 3.10+, standard library (`os`, `shutil`, `urllib`, `unittest`), existing workspace runtime, plugin listing flow, notification pipeline, markdown docs

---

### Task 1: Add parsing tests for the new global config value

**Files:**
- Modify: `test/test_app.py`
- Modify: `src/config_loader.py`
- Modify: `CONFIG.md`

**Step 1: Write the failing tests**

Add focused tests in `test/test_app.py` that exercise config loading for:

- integer byte input for `workspace_min_free_space`
- human-readable input such as `10GiB`
- invalid values such as `0`, negative values, and malformed units

Example shape:

```python
def test_workspace_min_free_space_accepts_human_size(self):
    config = load_config_file(
        """
        workspace_root: downloads
        state_dir: state
        temp_dir: temp
        workspace_min_free_space: 10GiB
        workspaces: []
        """
    )
    assert config["workspace_min_free_space"] == 10 * 1024 * 1024 * 1024
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest test.test_app.TestConfigFile.test_workspace_min_free_space_accepts_human_size`

Expected: FAIL because the config key is not parsed or validated yet.

**Step 3: Write minimal implementation**

In `src/config_loader.py`:

- add a parser for byte-size strings
- normalize `workspace_min_free_space` into integer bytes during config load
- reject invalid or non-positive values with explicit `ValueError`

Keep the parser small and standard-library only.

**Step 4: Run tests to verify they pass**

Run: `python -m unittest test.test_app.TestConfigFile.test_workspace_min_free_space_accepts_human_size test.test_app.TestConfigFile.test_workspace_min_free_space_rejects_invalid_values`

Expected: PASS

**Step 5: Commit**

```bash
git add test/test_app.py src/config_loader.py
git commit -m "feat: parse workspace free space threshold"
```

### Task 2: Define workspace admission behavior with failing runtime tests

**Files:**
- Modify: `test/test_app.py`
- Modify: `src/workspace_runtime.py`
- Reference: `src/notifications.py`

**Step 1: Write the failing tests**

Add scenario tests that run the workspace flow with mocked filesystem space and mocked plugin listings.

Cover at least:

- workspace skipped when estimated bytes exceed free space on temp filesystem
- workspace skipped when free space is below `workspace_min_free_space`
- later workspace still runs after the first workspace is skipped
- one notification is queued for the skipped workspace

Example shape:

```python
def test_workspace_skips_when_estimated_bytes_exceed_free_space(self):
    free = fake_disk_usage(free_bytes=100)
    listing = ResourceListing(
        resources=[
            RemoteResource(
                key="repo:file.iso",
                relative_path="file.iso",
                remote_version="v1",
                meta={"expected_bytes": 200},
            )
        ]
    )
    with mock.patch("src.workspace_runtime.shutil.disk_usage", return_value=free):
        code = main([...])
    self.assertEqual(code, 0)
    self.assertIn("insufficient free space", stderr.getvalue())
```

**Step 2: Run tests to verify they fail**

Run: `python -m unittest test.test_app.TestConfigFile.test_workspace_skips_when_estimated_bytes_exceed_free_space`

Expected: FAIL because there is no admission guard yet.

**Step 3: Write minimal implementation**

In `src/workspace_runtime.py` add a preflight layer that:

- resolves the relevant workspace paths
- inspects filesystem free space with `shutil.disk_usage`
- reads `expected_bytes` from listed resources
- applies strict unknown-size handling
- returns an admission result before `_execute_workspace_jobs`

Keep the first implementation narrow:

- workspace-level only
- no reservation system
- no retries

**Step 4: Run tests to verify they pass**

Run: `python -m unittest test.test_app.TestConfigFile.test_workspace_skips_when_estimated_bytes_exceed_free_space test.test_app.TestConfigFile.test_workspace_skips_when_below_min_free_space test.test_app.TestConfigFile.test_workspace_skip_sends_notification`

Expected: PASS

**Step 5: Commit**

```bash
git add test/test_app.py src/workspace_runtime.py
git commit -m "feat: add workspace free space admission guard"
```

### Task 3: Expose size hints from `github_release`

**Files:**
- Modify: `src/plugins/github_release_plugin.py`
- Modify: `test/test_github_plugin.py`

**Step 1: Write the failing test**

Add a unit test that verifies `list_resources()` stores asset size metadata on each `RemoteResource`.

Example shape:

```python
def test_list_resources_sets_expected_bytes_from_asset_size():
    plugin = GitHubReleasePlugin()
    listing = plugin.list_resources(job, local_state={})
    assert listing.resources[0].meta["expected_bytes"] == 12345
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest test.test_github_plugin.TestGitHubReleasePlugin.test_list_resources_sets_expected_bytes_from_asset_size`

Expected: FAIL because `expected_bytes` is not populated.

**Step 3: Write minimal implementation**

In `src/plugins/github_release_plugin.py`:

- read the asset `size` field from the GitHub API payload
- normalize it to an integer when valid
- store it as `resource.meta["expected_bytes"]`

**Step 4: Run test to verify it passes**

Run: `python -m unittest test.test_github_plugin.TestGitHubReleasePlugin.test_list_resources_sets_expected_bytes_from_asset_size`

Expected: PASS

**Step 5: Commit**

```bash
git add src/plugins/github_release_plugin.py test/test_github_plugin.py
git commit -m "feat: expose github release asset sizes"
```

### Task 4: Expose size hints from `curl`

**Files:**
- Modify: `src/plugins/curl_plugin.py`
- Modify: `test/test_curl_plugin.py`

**Step 1: Write the failing test**

Add a unit test that verifies header inspection stores `expected_bytes` when `Content-Length` is present.

Example shape:

```python
def test_list_resources_sets_expected_bytes_from_content_length():
    listing = plugin.list_resources(job, local_state={})
    assert listing.resources[0].meta["expected_bytes"] == 123
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest test.test_curl_plugin.TestCurlPlugin.test_list_resources_sets_expected_bytes_from_content_length`

Expected: FAIL because the plugin currently uses `Content-Length` only for version tagging.

**Step 3: Write minimal implementation**

In `src/plugins/curl_plugin.py`:

- parse `Content-Length` as an integer when valid
- attach it to `RemoteResource.meta["expected_bytes"]`
- keep existing versioning behavior unchanged

**Step 4: Run test to verify it passes**

Run: `python -m unittest test.test_curl_plugin.TestCurlPlugin.test_list_resources_sets_expected_bytes_from_content_length`

Expected: PASS

**Step 5: Commit**

```bash
git add src/plugins/curl_plugin.py test/test_curl_plugin.py
git commit -m "feat: expose curl content length estimates"
```

### Task 5: Add shared helpers for byte-size parsing, filesystem grouping, and reporting

**Files:**
- Modify: `src/workspace_runtime.py`
- Modify: `test/test_app.py`

**Step 1: Write the failing tests**

Add small focused tests for:

- grouping multiple relevant paths on the same filesystem
- formatting byte values for skip messages
- strict unknown-size admission failure

Example shape:

```python
def test_workspace_admission_groups_same_filesystem_once(self):
    result = _group_filesystems(["/tmp/a", "/tmp/b"])
    self.assertEqual(len(result), 1)
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest test.test_app.TestConfigFile.test_workspace_admission_groups_same_filesystem_once`

Expected: FAIL because the helpers do not exist yet.

**Step 3: Write minimal implementation**

In `src/workspace_runtime.py` add small helpers for:

- byte formatting
- filesystem identity lookup
- per-filesystem aggregation
- unknown-size contributor tracking

Prefer guard clauses and explicit error results.

**Step 4: Run tests to verify they pass**

Run: `python -m unittest test.test_app.TestConfigFile.test_workspace_admission_groups_same_filesystem_once test.test_app.TestConfigFile.test_workspace_skips_on_unknown_size`

Expected: PASS

**Step 5: Commit**

```bash
git add src/workspace_runtime.py test/test_app.py
git commit -m "refactor: add workspace free space helpers"
```

### Task 6: Wire the workspace skip reason into notifications and operator output

**Files:**
- Modify: `src/workspace_runtime.py`
- Modify: `src/notifications.py`
- Modify: `test/test_notifications.py`
- Modify: `test/test_app.py`

**Step 1: Write the failing tests**

Add tests that verify:

- skipped workspace emits one notification
- notification text includes workspace name and limiting filesystem details
- stderr output is concise and workspace-level

Example shape:

```python
def test_free_space_skip_notification_contains_workspace_and_bytes():
    payload = build_notification_payload(...)
    assert "workspace-a" in payload["body"]
    assert "required" in payload["body"]
```

**Step 2: Run test to verify it fails**

Run: `python -m unittest test.test_notifications.TestNotifications.test_free_space_skip_notification_contains_workspace_and_bytes`

Expected: FAIL because no such event exists yet.

**Step 3: Write minimal implementation**

In `src/workspace_runtime.py` and `src/notifications.py`:

- add one workspace-level notification path for admission skips
- ensure the message includes workspace, reason, free bytes, and threshold details

Avoid creating a separate notification per resource.

**Step 4: Run test to verify it passes**

Run: `python -m unittest test.test_notifications.TestNotifications.test_free_space_skip_notification_contains_workspace_and_bytes`

Expected: PASS

**Step 5: Commit**

```bash
git add src/workspace_runtime.py src/notifications.py test/test_notifications.py test/test_app.py
git commit -m "feat: notify on workspace free space skips"
```

### Task 7: Document the config, behavior, and limitations

**Files:**
- Modify: `CONFIG.md`
- Modify: `README.md`
- Modify: `docs/man/wyrmcache-config.5.md`
- Modify: `docs/man/wyrmcache-overview.7`

**Step 1: Write the failing doc checks**

Add or update any existing doc-oriented checks if present. If there is no dedicated doc test, define the verification command as a targeted grep plus the existing manpage generation or validation command used by the repo.

Commands to prepare:

- `rg -n "workspace_min_free_space|free space|best-effort|limitations" CONFIG.md README.md docs/man`

**Step 2: Run doc checks to verify they fail**

Run: `rg -n "workspace_min_free_space|free space|best-effort|limitations" CONFIG.md README.md docs/man`

Expected: no matches for the new option or the new limitations note.

**Step 3: Write minimal documentation**

Update docs to cover:

- `workspace_min_free_space` syntax and semantics
- workspace skip behavior
- notification behavior
- limitations of estimating destination availability

Be explicit that checks are per filesystem, snapshot-based, and best-effort.

**Step 4: Run doc checks to verify they pass**

Run: `rg -n "workspace_min_free_space|best-effort|snapshot|filesystem" CONFIG.md README.md docs/man`

Expected: PASS with relevant matches in each updated document.

**Step 5: Commit**

```bash
git add CONFIG.md README.md docs/man/wyrmcache-config.5.md docs/man/wyrmcache-overview.7
git commit -m "docs: add workspace free space guard guidance"
```

### Task 8: Run focused verification for the full feature

**Files:**
- No code changes required
- Reference: `test/test_app.py`
- Reference: `test/test_github_plugin.py`
- Reference: `test/test_curl_plugin.py`
- Reference: `test/test_notifications.py`

**Step 1: Run the focused test suite**

Run:

```bash
python -m unittest \
  test.test_app \
  test.test_github_plugin \
  test.test_curl_plugin \
  test.test_notifications
```

Expected: PASS

**Step 2: Run any repo-specific validation for docs/manpages**

Run the existing project check that validates manpage sources if one exists. If the repo expects local uv cache for tooling, use:

```bash
UV_CACHE_DIR=./.uv-cache uv run python scripts/check_wheel_manpages.py
```

Expected: PASS

**Step 3: Review git diff for unintended machine-specific paths**

Run:

```bash
git diff --check
git diff --cached -- docs/plans CONFIG.md README.md docs/man src test
```

Expected: no whitespace errors, no committed machine-specific absolute paths, no stray artifacts

**Step 4: Commit the final verification state**

```bash
git add src test CONFIG.md README.md docs/man
git commit -m "test: verify workspace free space guard"
```
