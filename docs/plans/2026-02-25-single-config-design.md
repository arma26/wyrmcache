# Single Config File Design

## Goal
Replace the config directory model with a single config file that can live anywhere and be named anything. The config file defines required global paths and a list of workspaces. Workspaces contain all workspace-specific settings. Environment variables are merged with clear precedence. Logs are written per workspace and per run in epoch directories. Documentation and tests reflect the new model.

## Non-Goals
- No backward-compatible directory-based config loading.
- No named notification handlers yet.
- No artifacts glob yet.

## Requirements
- `--config` must point to a single file.
- Required global keys: `workspace_root`, `state_dir`, `temp_dir`, `workspaces`.
- `workspaces` is a list, each entry requires `name`.
- Global notifications only. Jobs/workspaces do not override notification settings.
- Environment variables are allowed at global/workspace/job levels. Merge priority: job > workspace > global.
- Env vars are used for interpolation and injected into subprocesses.
- One temp dir per workspace shared by that workspace’s jobs, rooted at global `temp_dir`.
- Logs go under `workspace_root/<workspace-name>/<epoch>/logs/`.
- Remove `config.example/` directory in favor of `config.example.yaml`.
- Add test for env inheritance priority: job overrides workspace, workspace overrides global.

## Data Model
Top-level keys:
- `workspace_root` (string, required)
- `state_dir` (string, required)
- `temp_dir` (string, required)
- `env` (mapping, optional)
- `notifications` (mapping, optional)
- `workspaces` (list of mappings, required)

Workspace keys:
- `name` (string, required)
- `env` (mapping, optional)
- `jobs` (list of mappings, optional)

Job keys:
- `name` (string, required)
- `env` (mapping, optional)
- `plugin` (string, required)
- plugin-specific fields

## Loading and Validation
- Error if `--config` is missing or points to a directory.
- Top-level must be a mapping. Required keys must exist.
- `workspaces` must be a list of mappings; each workspace must have `name`.
- Use YAML parser that supports anchors/aliases; no extra implementation needed.

## Runtime Paths
For each workspace:
- downloads: `workspace_root/<workspace-name>/downloads`
- state: `state_dir/<workspace-name>/state.json`
- temp: `temp_dir/<workspace-name>/`
- logs: `workspace_root/<workspace-name>/<epoch>/logs/<job>.stdout.log` and `.stderr.log`

## Env Propagation
- Merge env in order: global -> workspace -> job.
- Use merged env for interpolation of `${VAR}` and `${VAR:-default}` and inject into subprocesses.

## Docs and Examples
- Update `README.md` and `CONFIG.md` to single-file usage and required global keys.
- Provide a `config.example.yaml` in repo root.
- Add an env inheritance example in docs.

## Testing
- Update unit tests to validate single-file config loading.
- Add a dedicated test for env inheritance priority.
- Update test configs in `test/configs/` to single-file format.

## Open Reminders
- Add named notification handlers.
- Add `artifacts` glob for versioning.
