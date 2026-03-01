# `--workspace` CLI Flag Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a `--workspace NAME` flag to the wyrmcache CLI that limits execution to a single named workspace.

**Architecture:** Add one argparse argument in `src/app.py`. Before the main workspace loop, validate that the named workspace exists in the config and error if not. Inside the loop, skip workspaces whose name doesn't match. Existing enabled/disabled logic still applies to the matched workspace.

**Tech Stack:** Python 3, argparse, unittest + mock (existing test patterns in `test/test_app.py`)

---

### Task 1: Tests for `--workspace` flag

**Files:**
- Modify: `test/test_app.py` (add to `TestConfigFile` class, after existing tests around line 830)

**Step 1: Write the failing tests**

Add these two test methods to the `TestConfigFile` class in `test/test_app.py`:

```python
def test_workspace_flag_runs_only_named_workspace(self):
    with tempfile.TemporaryDirectory() as tmp:
        # Write a config with TWO workspaces
        path = os.path.join(tmp, "config.yaml")
        workspace_root = os.path.join(tmp, "downloads")
        state_dir = os.path.join(tmp, "state")
        temp_dir = os.path.join(tmp, "tmp")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(f"workspace_root: {workspace_root}\n")
            handle.write(f"state_dir: {state_dir}\n")
            handle.write(f"temp_dir: {temp_dir}\n")
            handle.write("workspaces:\n")
            handle.write("  - name: alpha\n")
            handle.write("    jobs: []\n")
            handle.write("  - name: beta\n")
            handle.write("    jobs: []\n")

        ran = []
        original_run_workspace = app_module._run_workspace

        def tracking_run_workspace(workspace, config, args, tracer=None):
            ran.append(workspace["name"])
            return 0

        with mock.patch("src.app._run_workspace", side_effect=tracking_run_workspace):
            with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
                exit_code = app_main(["--config", path, "--workspace", "alpha"])

        self.assertEqual(exit_code, 0)
        self.assertEqual(ran, ["alpha"])

def test_workspace_flag_errors_on_unknown_name(self):
    with tempfile.TemporaryDirectory() as tmp:
        config_path = _write_config_file(tmp)
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch("src.app._run_workspace", side_effect=AssertionError("should not run")):
            with mock.patch("sys.stdout", stdout), mock.patch("sys.stderr", stderr):
                exit_code = app_main(["--config", config_path, "--workspace", "nonexistent"])
        self.assertEqual(exit_code, 2)
        self.assertIn("nonexistent", stderr.getvalue())
```

You also need to add this import near the top of `test/test_app.py` (after the existing imports):

```python
import src.app as app_module
```

**Step 2: Run the tests to verify they fail**

```bash
cd /Users/austin/hs/wyrmcache/wyrmcache
python -m pytest test/test_app.py::TestConfigFile::test_workspace_flag_runs_only_named_workspace test/test_app.py::TestConfigFile::test_workspace_flag_errors_on_unknown_name -v
```

Expected: Both tests FAIL (argparse will reject `--workspace` as unrecognised).

**Step 3: Commit the failing tests**

```bash
git add test/test_app.py
git commit -m "test: add failing tests for --workspace CLI flag"
```

---

### Task 2: Implement the `--workspace` flag

**Files:**
- Modify: `src/app.py`

There are three small changes, all in `main()`.

**Step 1: Add the argparse argument**

In `main()`, after the `--man-plugins` argument block (around line 256) and before `args = parser.parse_args(argv)`, add:

```python
parser.add_argument(
    "--workspace",
    metavar="WORKSPACE",
    help="Run only the named workspace",
)
```

**Step 2: Add validation before the workspace loop**

After the `args.import_assets` block (around line 322) and before `exit_code = 0`, add:

```python
if args.workspace:
    available = [str(w.get("name", "")) for w in config.get("workspaces", [])]
    if args.workspace not in available:
        names = ", ".join(available) if available else "(none)"
        print(
            _colorize(
                f"Unknown workspace: '{args.workspace}'. Available: {names}",
                "red",
            ),
            file=sys.stderr,
        )
        return 2
```

**Step 3: Add the loop filter**

Inside the `for workspace in config["workspaces"]:` loop (around line 334), add a skip at the very top of the loop body, before the `_is_workspace_enabled` check:

```python
for workspace in config["workspaces"]:
    if args.workspace and workspace.get("name") != args.workspace:
        continue
    workspace_name = workspace.get("name", "workspace")
    # ... rest of existing loop body unchanged
```

**Step 4: Run the tests to verify they pass**

```bash
cd /Users/austin/hs/wyrmcache/wyrmcache
python -m pytest test/test_app.py::TestConfigFile::test_workspace_flag_runs_only_named_workspace test/test_app.py::TestConfigFile::test_workspace_flag_errors_on_unknown_name -v
```

Expected: Both tests PASS.

**Step 5: Run the full test suite**

```bash
python -m pytest test/test_app.py -v
```

Expected: All existing tests still PASS.

**Step 6: Commit the implementation**

```bash
git add src/app.py
git commit -m "feat: add --workspace flag to run a single named workspace"
```

---

### Task 3: Merge to main

**Step 1: Switch to main and merge**

```bash
git checkout main
git merge --no-ff feature/single-workspace-flag -m "feat: add --workspace flag to run a single named workspace"
```

**Step 2: Verify**

```bash
python -m pytest test/test_app.py -v
```

Expected: All tests pass on main.
