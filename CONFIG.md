# Config Reference

## Variable interpolation

Workspace configs support `${VAR}` or `${VAR:-default}`.
Missing variables without defaults raise an error.

## Config directory

`--config` must point to a directory containing one or more workspace files.
Each file is loaded in alphabetical order. Files are not merged; each file is a
standalone workspace.

## Workspace config

Each workspace file is a YAML mapping with required keys:

- `name` (required): workspace identifier used for logging.
- `workspace_root` (required): root directory for finalized downloads.
- `temp_root` (required): root directory for temp downloads before moving to `workspace_root`.
- `jobs` (required): list of jobs.

Optional keys:

- `state_dir` (default: `.state`)
- `notifications` (optional)
- `allow_multiple_prunes` (default: false)
- `job_defaults` (optional)

Example:

```yaml
name: ember-lark
workspace_root: downloads
temp_root: .state/tmp
state_dir: .state
notifications:
  enabled: true
  notify_on: all
  handlers:
    - apprise
  urls:
    - pover://user@token
  file_path: notifications.log
  max_chars: 1800
  max_lines: 25
  rate_limit_seconds: 0
job_defaults:
  plugin: curl
jobs:
  - name: curl-job
    url: https://example.com/file.txt
```

## Workspace settings

```yaml
# Path to the state directory (default: ".state")
state_dir: .state

# Allow pruning multiple versions in a single run (default: false)
allow_multiple_prunes: false

# Defaults applied to every job (optional)
job_defaults:
  # plugin name to use by default (required unless set per job)
  plugin: curl
  # keep the last N versions (default: 3)
  keep_versions: 3
  # allow pruning multiple versions for this job (default: false)
  allow_multiple_prunes: false
  # disable versioned output (default: false)
  disable_versioning: false
  # protect specific epoch versions from pruning (default: [])
  protected_versions: []
```

## Job settings

```yaml
# List of jobs (required)
jobs:
  # Common job fields
  - name: example-job
    plugin: curl # optional if job_defaults provides it
    keep_versions: 3 # optional, overrides default
    allow_multiple_prunes: false # optional, overrides default
    # disable versioned output (default: false)
    disable_versioning: false
    # protect specific epoch versions from pruning (default: [])
    protected_versions: []
    # control whether epoch directories are used (default: true unless disabled)
    use_epoch_dirs: true
    # override the output directory for this job
    output_dir: downloads/example-job
    # optional directory prefix for relative dest paths
    dest_dir: example-job
    # minimum run frequency: minute, hour, day, week, month, year
    frequency: hour
    # override frequency if the previous run failed
    frequency_on_failure: minute
    # job-specific notifications (optional; overrides workspace enable/disable)
    notifications: false

    # Optional hooks (shell scripts/commands)
    pre_command: "echo preparing job"
    post_command: "echo finished job"
    # Compare local vs remote after a temp download.
    # Exit 0 to treat as same; 1 to treat as different.
    version_compare_command: "diff -q \"$LOCAL_PATH\" \"$REMOTE_PATH\" >/dev/null"
```

## Plugin settings

```yaml
# Plugin-specific fields (examples below)

  # curl plugin
  - name: curl-job
    plugin: curl
    url: https://example.com/file.txt
    dest: example/file.txt # optional, defaults to URL basename
    dest_dir: curl-job # optional, prepends to dest

  # github_release plugin
  - name: github-job
    plugin: github_release
    repo: owner/repo
    asset_regex: '\.zip$' # optional, filter asset names
    dest_dir: releases/owner-repo # optional, defaults to repo name

  # shell plugin
  - name: shell-job
    plugin: shell
    command: "date -u +%s"
    version_command: "date -u +%s" # optional, defaults to command output hash
    dest: shell/epoch.txt # required
    dest_dir: shell-job # optional, prepends to dest

  # wget_crawler plugin
  - name: spider-job
    plugin: wget_crawler
    url: https://example.com
    dest: spider/log.txt # optional, defaults to spider.log
    dest_dir: spider # optional, prepends to dest
    # ignore non-zero wget exit codes (default: false)
    # wget will sometimes cause Make to fail the build
    ignore_wget_exit_codes: false
    # disable versioned output (default: false)
    disable_versioning: false
    # write wget output to a log file alongside dest (default: true)
    wget_log: true
    # full argument string passed to wget
    wget_args: "--reject=*.png,*.jpg"

  # git plugin
  - name: git-job
    plugin: git
    url: https://example.com/repo.git
    dest: repos/example.git
```

## CLI flags

- `--config PATH`: override config directory path (default: `config`)
- `--downloads-dir DIR`: override `workspace_root` from the config
- `--allow-multiple-prunes`: allow pruning more than one version in a single run
- `--ignore-lockfile`: ignore an existing lockfile and run anyway
