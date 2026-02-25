# Single Config File Design

**Goal:** Replace directory-based workspace configs with a single YAML config file that defines global settings and a list of workspaces, with env propagation and per-run logs in epoch directories.

## Overview

The program will accept a single `--config` path to a YAML file that contains global settings and a `workspaces` list. Global settings are not overridable per workspace. Each workspace includes its own jobs and optional overrides for notifications and env. Execution is sequential (workspace order, then job order). All logs for a run are written into the run’s epoch directory under `workspace_root/<workspace-name>/<epoch>/logs/`.

## Config Schema

```yaml
workspace_root: /data/wyrmcache/workspaces
state_dir: /data/wyrmcache/state
temp_dir: /data/wyrmcache/tmp
notifications:
  enabled: true
  handlers: [apprise]
  urls:
    - pover://user@token
env:
  GLOBAL_VAR: value

workspaces:
  - name: docs
    notifications:
      enabled: false
    env:
      SITE: example.com
    jobs:
      - name: crawl
        plugin: wget_crawler
        env:
          SITE: example.org
        url: https://${SITE}/
```

Rules:
- `--config` must point to this file; no directory scanning.
- `name` is required for each workspace.
- `workspace_root`, `state_dir`, `temp_dir` are global-only.
- `env` exists at global/workspace/job and merges with priority job > workspace > global.
- `env` is used for `${VAR}` interpolation and injected into subprocess environments.

## Directory Layout (Runtime)

```
workspace_root/
  <workspace-name>/
    <epoch>/
      artifacts...
      logs/
        <job>.stdout.log
        <job>.stderr.log

state_dir/
  <workspace-name>/
    state.json

temp_dir/
  <workspace-name>/
    <job>/...   # shared per-workspace temp root
```

Notes:
- Config file can live anywhere; not under `workspace_root`.
- Each run creates a new epoch directory; logs are stored inside that epoch.

## Execution + Notifications

- Workspaces run in list order.
- Jobs run in workspace order.
- Notifications: global defaults apply; workspace/job can override `enabled`, handlers, and urls. Job overrides win.

## Open Reminders

- Add named notification handlers (e.g., work vs personal pushover).
- Add `artifacts` glob for versioning selection.
