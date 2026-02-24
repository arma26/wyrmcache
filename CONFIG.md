# Config Reference

## Variable interpolation

Both `config.yaml` and `wyrmcache.config.yaml` support `${VAR}` or `${VAR:-default}`.
Missing variables without defaults raise an error.

## Global config (wyrmcache.config.yaml)

This file is required and lives in the project root by default.
You can also pass `--global-config PATH` to load it from another location.

```yaml
# Root directory for finalized downloads (required)
workspace_root: downloads

# Root directory for temporary downloads before moving to workspace_root (required)
temp_root: .state/tmp

# Global notifications (optional)
notifications:
  # enable notifications (default: true)
  enabled: true
  # notify on: all, success, error (default: all)
  notify_on: all
  # handlers: apprise, stdout, file (default: apprise)
  handlers:
    - apprise
  # apprise URLs for push destinations
  urls:
    - pover://user@token
  # file handler output path (default: notifications.log)
  file_path: notifications.log
  # max characters per message (default: 1800)
  max_chars: 1800
  # max lines per message (default: 25)
  max_lines: 25
  # seconds to sleep between notification chunks (default: 0)
  rate_limit_seconds: 0
```

## Global settings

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
    # job-specific notifications (optional; overrides global enable/disable)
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

- `--config PATH`: override config file path (default: `config.yaml`)
- `--global-config PATH`: override global config path (default: `wyrmcache.config.yaml` in `cwd`)
- `--downloads-dir DIR`: override `downloads_dir` from the config
- `--allow-multiple-prunes`: allow pruning more than one version in a single run
- `--ignore-lockfile`: ignore an existing lockfile and run anyway
