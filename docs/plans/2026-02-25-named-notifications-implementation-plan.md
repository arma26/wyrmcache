# Named Notification Handlers Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Support named notification handler instances and per-job selection via `notification_handlers`.

**Architecture:** Replace global `notifications` mapping with a list of named configs. Normalize into a dict keyed by name. Jobs can specify `notification_handlers` to override which named configs apply. Validation errors for missing/duplicate names and unknown references.

**Tech Stack:** Python 3, PyYAML, unittest.

---

### Task 1: Add failing tests for named handlers and overrides

**Files:**
- Modify: `test/test_app.py`

**Step 1: Write failing tests**

```python
    def test_notifications_job_override_selects_named_handlers(self):
        ...
        self.assertIn("job: sample", body)
```

```python
    def test_notifications_unknown_handler_errors(self):
        with self.assertRaises(ValueError):
            load_config_file(path)
```

```python
    def test_notifications_duplicate_names_error(self):
        with self.assertRaises(ValueError):
            load_config_file(path)
```

**Step 2: Run tests to verify they fail**

Run: `uv run python -m unittest test.test_app.TestNotifications`
Expected: FAIL (missing named handler support)

**Step 3: Commit**

```bash
jj status
jj commit -m "test: cover named notification handlers"
```

### Task 2: Implement named handler parsing and validation

**Files:**
- Modify: `src/notifications.py`
- Modify: `src/app.py`

**Step 1: Implement handler normalization**

```python
handlers = normalize_named_notifications(config.get("notifications"))
```

**Step 2: Wire job overrides**

```python
job_config["notifications"] = select_notifications(global_map, job_config)
```

**Step 3: Run tests**

Run: `uv run python -m unittest test.test_app.TestNotifications`
Expected: PASS

**Step 4: Commit**

```bash
jj status
jj commit -m "feat: add named notification handlers"
```

### Task 3: Update docs and examples

**Files:**
- Modify: `README.md`
- Modify: `CONFIG.md`
- Modify: `config.example.yaml`

**Step 1: Add named handler examples**

```yaml
notifications:
  - name: work_pushover
    handler: apprise
    urls: [pover://user@token]
  - name: personal_pushover
    handler: apprise
    urls: [pover://user@token]

workspaces:
  - name: demo
    jobs:
      - name: work
        notification_handlers: [work_pushover]
```

**Step 2: Commit**

```bash
jj status
jj commit -m "docs: document named notification handlers"
```

### Task 4: Run full tests

**Step 1: Run suite**

Run: `make test`
Expected: PASS

**Step 2: Commit (if needed)**

```bash
jj status
jj commit -m "test: verify named notification handlers"
```
