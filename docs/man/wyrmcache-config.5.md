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

`plugin`
: Plugin name (for example: curl, github_release, git, shell, file_copy, file_move).

`enabled`, `output`
: Execution and output controls.

`frequency`, `timeout`, `failed_retry`
: Scheduling and retry behavior.

`dest`, `dest_dir`, `cwd`
: Output and execution path controls (plugin-dependent).

# PRECEDENCE

Default precedence is:

job > workspace > global > built-in default

Environment precedence is:

job.env > workspace.env > workspace.env_file > global.env > process env

# EXCEPTIONS

Some values are not inherited normally. See `docs/SCOPES.md` for exact exception behavior, including notifications, artifacts, disable_versioning, and runtime lock controls.

# SEE ALSO

**wyrmcache**(1), **CONFIG.md**
