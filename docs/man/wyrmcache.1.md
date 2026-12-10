---
title: wyrmcache
section: 1
header: User Commands
date: February 2026
---

# NAME

wyrmcache - versioned offline asset runner with plugin jobs

# SYNOPSIS

**wyrmcache**
\[CONFIG \| **--config** PATH\]
\[**--allow-multiple-prunes**\]
\[**--ignore-lockfile**\]
\[**--lock** \| **--unlock**\]
\[**--debug-job-logs** off\|on-error\|always\]
\[**--workspace** WORKSPACE\]
\[**--import-assets** WORKSPACE SOURCE_DIR\]
\[**--yes**\]
\[**--post-import-delete**\]
\[**--validate-downloads** DOWNLOAD_DIR\]
\[**--man**\]
\[**--man-config**\]

# DESCRIPTION

**wyrmcache** executes workspace jobs, stages outputs, and promotes versioned epochs when configured artifacts change.

Pass the YAML path as the only argument, or use **--config**, but not both.
With no path, *config.yaml* is used. An executable YAML file can start with
`#!/usr/bin/env wyrmcache` and run directly when wyrmcache is on PATH.

Execution and display options also accept top-level YAML keys, replacing hyphens
with underscores. For example, `workspace: quickstart`, `debug_job_logs: on-error`,
and `ignore_lockfile: false`. Explicit CLI values override YAML, then built-in
defaults. Boolean flags accept a negative **--no-** form to override YAML true.
Config selection itself is CLI-only; YAML does not redirect to another file.
Relative paths still resolve from the current working directory.
See **wyrmcache-config**(5) for all option keys and import safety warnings.

# OPTIONS

**--config** PATH
: Path to the YAML config file. Default: *config.yaml*.

**--allow-multiple-prunes**
: Allow pruning more than one version in a single run.

**--ignore-lockfile**
: Ignore an existing run lockfile.

**--lock**
: Create a manual lockfile and exit.

**--unlock**
: Remove a manual lockfile and exit.

**--debug-job-logs** off\|on-error\|always
: Print per-job stdout/stderr logs to stderr.

**--workspace** WORKSPACE
: Run only the named workspace, skipping all others. Exits with an error if the name does not exist in the config.

**--import-assets** WORKSPACE SOURCE_DIR
: Preview a job-aware local import. Supports `file_repo_latest` and `github_release`.

**--yes**
: Approve and execute an import preview. Required for state-changing imports.

**--post-import-delete**
: After a successful approved import, remove only the matched source files that were
: actually imported.

**--validate-downloads** DOWNLOAD_DIR
: Read-only manifest audit. Scans for `manifest-*.json`, validates `content_md5`,
: prefers an adjacent sibling asset, then `relative_path` resolved from the manifest
: location, only falls back to `final_path` for older manifests, validates manifests
: concurrently, and prints one line per manifest result in sorted order by default.

**--man**
: Print CLI manpage command and installed path, then exit.

**--man-config**
: Print config manpage command and installed path, then exit.

# FILES

**CONFIG.md**
: Extended config reference in the project.

**docs/SCOPES.md**
: Scope inheritance and exception reference.

# SEE ALSO

**wyrmcache-config**(5)
