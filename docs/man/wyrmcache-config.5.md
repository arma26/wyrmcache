---
title: wyrmcache-config
section: 5
header: File Formats
date: February 2026
---

# NAME

wyrmcache-config - YAML configuration format for wyrmcache

# SYNOPSIS

*config.yaml* with required global keys and a `workspaces` list.

# DESCRIPTION

Wyrmcache reads one YAML config that defines global paths, environment defaults, and one or more workspaces containing jobs.

# REQUIRED GLOBAL KEYS

`workspace_root`
: Final promoted output root.

`state_dir`
: Persistent state root.

`temp_dir`
: Workspace staging root.

`workspace_min_free_space`
: Optional free-space floor checked before a workspace starts. Accepts integer bytes or binary sizes such as `500MiB`, `10GiB`, or `2TiB`.

`workspaces`
: List of workspace mappings.

# WORKSPACE KEYS

`name`
: Workspace identifier.

`enabled`
: Optional boolean. If false, workspace jobs are skipped and itemized.

`env`, `env_file`
: Workspace environment values and optional dotenv file.

`frequency`, `timeout`, `keep_failed_builds`
: Workspace-level defaults inherited by jobs where applicable.

`jobs`
: List of job mappings.

# JOB KEYS

`curl`, `github_release`, `git`, `git_shallow_clone`, `shell`, `copy`, `move`, `wget_crawler`, `html_index_wget_tar`
: Each job item is a single-key mapping whose key is the job kind and whose value is the nested job config.

`name`
: Job identifier inside the nested job config.

`enabled`, `output`
: Execution and output controls inside the nested job config.

`frequency`, `timeout`, `failed_retry`
: Scheduling and retry behavior.

`dest`, `dest_dir`, `cwd`
: Output and execution path controls (plugin-dependent).

`create_dest_dir`, `file_mode`, `dir_mode`
: Core file action controls for `copy` and `move`.

# PRECEDENCE

Default precedence is:

job > workspace > global > built-in default

Environment precedence is:

job.env > workspace.env > workspace.env_file > global.env > process env

# EXCEPTIONS

Some values are not inherited normally. See `docs/SCOPES.md` for exact exception behavior, including notifications, artifacts, disable_versioning, and runtime lock controls.

# FREE-SPACE ADMISSION

Before a workspace runs, wyrmcache performs a best-effort free-space admission check across the filesystems used for workspace temp and promoted output paths.

A workspace is skipped when:

- estimated writes do not fit on a relevant filesystem
- a relevant filesystem is below `workspace_min_free_space`
- size estimation is incomplete for guarded resources

The check is per filesystem, not per raw path string, so multiple configured paths on the same Linux filesystem are grouped together.

# LIMITATIONS

- remote size metadata can be missing or inaccurate
- free space is a snapshot and can change after preflight
- passing admission is not a reservation and does not guarantee promotion will succeed later

# SEE ALSO

**wyrmcache**(1), **CONFIG.md**
