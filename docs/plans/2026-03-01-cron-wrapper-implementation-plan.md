# Cron Wrapper Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a single cron-oriented wrapper script that runs `wyrmcache` through the nearest config repo's `mise.toml`, defaults to dry-run, and writes predictable logs.

**Architecture:** Implement a small `zsh` wrapper in `scripts/` with explicit argument parsing, guard-clause validation, and deterministic logging. Test it with scenario-style shell tests that stub `mise` and assert whether the wrapper adds `--yes`, resolves the repo root from `--config`, and creates logs in the requested location.

**Tech Stack:** `zsh`, existing repo shell-script style under `scripts/`, `unittest` is not needed, shell scenario tests, docs in `README.md` and `docs/OTEL.md`.

---

### Task 1: Define wrapper behavior with failing shell tests

**Files:**
- Create: `scripts/test-run-wyrmcache-cron.sh`
- Create: `scripts/run-wyrmcache-cron.zsh`

**Step 1: Write the failing tests**

Add scenario-style shell tests for:
- missing `--config` exits non-zero
- missing config path exits non-zero
- missing `mise.toml` exits non-zero
- default run omits `--yes`
- `--run` includes `--yes`

**Step 2: Run test to verify it fails**

Run:
```bash
zsh scripts/test-run-wyrmcache-cron.sh
```

Expected: FAIL because the wrapper does not exist yet.

**Step 3: Write minimal implementation**

Create the wrapper with:
- `set -euo pipefail`
- argument parsing for `--config`, `--log-dir`, `--run`
- repo-root discovery by walking upward to `mise.toml`
- `mise exec -- wyrmcache --config ...`

**Step 4: Run test to verify it passes**

Run:
```bash
zsh scripts/test-run-wyrmcache-cron.sh
```

Expected: PASS.

**Step 5: Commit**

```bash
jj commit -m "feat: add cron wrapper dry-run defaults"
```

### Task 2: Add deterministic logging behavior

**Files:**
- Modify: `scripts/run-wyrmcache-cron.zsh`
- Modify: `scripts/test-run-wyrmcache-cron.sh`

**Step 1: Write the failing tests**

Add tests for:
- default log dir resolves to `<config_repo>/logs`
- `--log-dir` overrides the default
- stdout and stderr log files are created/appended

**Step 2: Run test to verify it fails**

Run:
```bash
zsh scripts/test-run-wyrmcache-cron.sh
```

Expected: FAIL because logging behavior is incomplete.

**Step 3: Write minimal implementation**

Implement:
- `mkdir -p` for the log dir
- fixed log filenames
- UTC timestamp prelude for each run
- append redirection that preserves the wrapped command's exit code

**Step 4: Run test to verify it passes**

Run:
```bash
zsh scripts/test-run-wyrmcache-cron.sh
```

Expected: PASS.

**Step 5: Commit**

```bash
jj commit -m "feat: add cron wrapper logging"
```

### Task 3: Document the wrapper

**Files:**
- Modify: `README.md`
- Modify: `docs/OTEL.md`

**Step 1: Write the docs**

Document:
- the wrapper command shape
- the dry-run default and `--run`
- the expectation that `mise.toml` lives in the config repo
- cron usage with `mise`-managed OTel env vars

**Step 2: Verify docs match behavior**

Run:
```bash
zsh scripts/test-run-wyrmcache-cron.sh
```

Expected: PASS and docs align with the implemented flags and paths.

**Step 3: Commit**

```bash
jj commit -m "docs: add cron wrapper usage"
```

### Task 4: Final verification

**Files:**
- Check: `scripts/run-wyrmcache-cron.zsh`
- Check: `scripts/test-run-wyrmcache-cron.sh`
- Check: `README.md`
- Check: `docs/OTEL.md`

**Step 1: Run verification**

Run:
```bash
zsh scripts/test-run-wyrmcache-cron.sh
```

Expected: PASS.

**Step 2: Manual smoke test shape**

Run:
```bash
zsh scripts/run-wyrmcache-cron.zsh --config /path/to/config.yaml
```

Expected: wrapper resolves the config repo, defaults to dry-run, and writes logs.

**Step 3: Commit**

```bash
jj commit -m "test: verify cron wrapper flow"
```
