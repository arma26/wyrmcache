# Single Config File Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace directory-based configs with a single required config file and update code, tests, and docs accordingly.

**Architecture:** `--config` loads one YAML file containing required global paths and a list of workspaces. Env merges global/workspace/job with job precedence, used for interpolation and subprocess env. Logs and state use per-workspace paths rooted at global directories.

**Tech Stack:** Python 3, PyYAML, unittest, Makefile.

---

### Task 1: Add failing tests for single-file loading and env inheritance

**Files:**
- Modify: `test/test_app.py`

**Step 1: Write failing test**

```python
    def test_env_inheritance_priority(self):
        data = load_config_file(path)
        job = data["workspaces"][0]["jobs"][0]
        assert job["env"]["KEY"] == "job"
```

**Step 2: Run test to verify it fails**

Run: `uv run python -m unittest test.test_app.TestLoadConfig.test_env_inheritance_priority`
Expected: FAIL (missing loader or incorrect env merge)

**Step 3: Commit**

```bash
jj status
jj commit -m "test: cover env inheritance priority"
```

### Task 2: Implement single-file config loading and validation

**Files:**
- Modify: `src/app.py`
- Modify: `src/config_check.py`

**Step 1: Write minimal implementation**

```python
config = load_config_file(path)
validate_required_keys(config)
```

**Step 2: Run test to verify it passes**

Run: `uv run python -m unittest test.test_app.TestLoadConfig.test_env_inheritance_priority`
Expected: PASS

**Step 3: Commit**

```bash
jj status
jj commit -m "feat: load single config file"
```

### Task 3: Propagate env to interpolation and subprocesses

**Files:**
- Modify: `src/app.py`
- Modify: `src/core.py`
- Modify: `src/plugins/shell_plugin.py`
- Modify: `src/plugins/curl_plugin.py`
- Modify: `src/plugins/git_plugin.py`
- Modify: `src/plugins/wget_crawler_plugin.py`

**Step 1: Write failing test (if needed)**

```python
    def test_job_env_used_for_interpolation(self):
        data = load_config_file(path)
        assert data["workspaces"][0]["jobs"][0]["dest"] == "job"
```

**Step 2: Implement env merge and pass to subprocess**

```python
merged_env = build_env(global_env, workspace_env, job_env)
subprocess.run(cmd, env=merged_env, ...)
```

**Step 3: Run focused tests**

Run: `uv run python -m unittest test.test_app`
Expected: PASS

**Step 4: Commit**

```bash
jj status
jj commit -m "feat: propagate merged env"
```

### Task 4: Update docs and examples to single-file usage

**Files:**
- Modify: `README.md`
- Modify: `CONFIG.md`
- Delete: `config.example/`
- Create: `config.example.yaml`

**Step 1: Update docs**

```text
--config /path/to/config.yaml
```

**Step 2: Add env inheritance example**

```yaml
env:
  SITE: global
workspaces:
  - name: demo
    env:
      SITE: workspace
    jobs:
      - name: crawl
        env:
          SITE: job
```

**Step 3: Commit**

```bash
jj status
jj commit -m "docs: switch to single-file config"
```

### Task 5: Update test configs and end-to-end checks

**Files:**
- Modify: `test/configs/*.yaml`
- Modify: `test/*_test.py`

**Step 1: Update fixtures**

```yaml
workspace_root: /tmp/wyrmcache
state_dir: /tmp/wyrmcache/state
```

**Step 2: Run full test suite**

Run: `make test`
Expected: PASS

**Step 3: Commit**

```bash
jj status
jj commit -m "test: update configs for single-file"
```
