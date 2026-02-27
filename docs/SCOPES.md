# Config Scope And Precedence

This document explains how values flow from global config to workspace config to job config, and where behavior intentionally differs.

## Base model

Most fields follow this precedence:

`job` > `workspace` > `global` > built-in default

If a field exists at a higher-precedence scope, it overrides lower scopes.

## Environment scope

Environment maps are merged with this precedence:

`job.env` > `workspace.env` > `workspace.env_file` > `global.env` > process env

Notes:

- `workspace.env_file` is optional and loaded per workspace.
- `workspace.env_file` path is absolute, or relative to the main config file directory.
- Workspace env-file keys override global env keys but do not remove keys not mentioned in the file.
- String interpolation uses the merged environment available at that scope.

## Job defaults scope

- `workspace.job_defaults` applies to all jobs in that workspace.
- Workspace defaults are layered on top of inherited global defaults (`frequency`, `timeout`).
- Explicit job fields still win.

## Plugin config scope

`plugin_config` applies defaults before job interpolation:

1. `plugin_config["*"]` applies to every plugin job.
2. `plugin_config["<plugin_name>"]` overlays plugin-specific defaults.
3. explicit job fields override both.

## Fields that do not follow normal scope inheritance

- `notifications`:
  - Defined globally only.
  - Workspaces and jobs cannot define `notifications` blocks.
  - Jobs may select global handlers via `notification_handlers`.

- `enabled`:
  - `workspace.enabled: false` disables all jobs in that workspace.
  - jobs are still itemized as skipped in logs/summary.
  - `job.enabled` is evaluated per job when workspace is enabled.

- `output`:
  - Job-only.
  - `output: false` runs commands/hooks without output artifact versioning flow.

- `artifacts`:
  - Workspace-only promotion filter.
  - Controls whether a staged workspace epoch is promoted.
  - Not inherited from global scope.

- `disable_versioning`:
  - Validation applies across workspace/job defaults/jobs as a combined policy.
  - Cannot conflict with workspace `artifacts` rules.

- `allow_multiple_prunes`:
  - Workspace flag can fan out to jobs that omit the field.
  - CLI `--allow-multiple-prunes` can force-enable for jobs at runtime.

- `otel`:
  - Global runtime config block.
  - Not workspace/job scoped.

- `notifications` and lock controls:
  - lock behavior is CLI/runtime state, not a scoped config value.

## Frequency, timeout, and failed-build retention

These support intentional inheritance:

- `frequency`: job > workspace > global
- `timeout`: job > workspace > global
- `keep_failed_builds`: workspace > global

## Practical rule of thumb

If uncertain, put shared defaults in global scope, workspace-specific behavior in workspace scope, and one-off behavior in job scope. Use this document to check exceptions before relying on inheritance.
