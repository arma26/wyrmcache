# Offline Config Examples Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Update README and CONFIG examples to be fully copy-pasteable and runnable without network access.

**Architecture:** Replace existing example blocks with offline-only configs using shell jobs and stdout/file notification handlers. Ensure examples include required global keys and demonstrate named notification handlers.

**Tech Stack:** Markdown, YAML.

---

### Task 1: Update README example config

**Files:**
- Modify: `README.md`

**Step 1: Replace example config with offline full example**

```yaml
workspace_root: ./downloads
state_dir: ./.state
temp_dir: ./.state/tmp
notifications:
  - name: stdout_notify
    handler: stdout
workspaces:
  - name: demo
    job_defaults:
      plugin: shell
    jobs:
      - name: epoch
        command: "date -u +%s"
        version_command: "date -u +%s"
        dest: shell/epoch.txt
        notification_handlers:
          - stdout_notify
```

**Step 2: Add a second offline example (file handler)**

```yaml
notifications:
  - name: file_notify
    handler: file
    file_path: notifications.log
```

**Step 3: Commit**

```bash
jj status
jj commit -m "docs: refresh offline README examples"
```

### Task 2: Update CONFIG.md examples

**Files:**
- Modify: `CONFIG.md`

**Step 1: Replace global example with offline runnable config**

```yaml
workspace_root: ./downloads
state_dir: ./.state
temp_dir: ./.state/tmp
notifications:
  - name: stdout_notify
    handler: stdout
workspaces:
  - name: demo
    job_defaults:
      plugin: shell
    jobs:
      - name: epoch
        command: "date -u +%s"
        version_command: "date -u +%s"
        dest: shell/epoch.txt
```

**Step 2: Update notifications example to use offline handlers**

```yaml
notifications:
  - name: file_notify
    handler: file
    file_path: notifications.log
```

**Step 3: Commit**

```bash
jj status
jj commit -m "docs: refresh offline CONFIG examples"
```

### Task 3: Verify formatting

**Step 1: Quick scan for YAML validity**

Run: `rg -n "notifications:" README.md CONFIG.md`
Expected: Example blocks render correctly

**Step 2: Commit (if needed)**

```bash
jj status
jj commit -m "docs: finalize offline example updates"
```
