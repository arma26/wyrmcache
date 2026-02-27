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

# SEE ALSO

**wyrmcache**(1), **CONFIG.md**
