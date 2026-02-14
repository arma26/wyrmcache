# Config Reference

```yaml
# Path to the state directory (default: ".state")
state_dir: .state

# Base directory for downloads (default: "downloads")
downloads_dir: downloads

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

# List of jobs (required)
jobs:
  # Common job fields
  - name: example-job
    plugin: curl # optional if job_defaults provides it
    keep_versions: 3 # optional, overrides default
    allow_multiple_prunes: false # optional, overrides default
    # minimum run frequency: minute, hour, day, week, month, year
    frequency: hour
    # override frequency if the previous run failed
    frequency_on_failure: minute

    # Optional hooks (shell scripts/commands)
    pre_command: "echo preparing job"
    post_command: "echo finished job"
    # Compare local vs remote after a temp download.
    # Exit 0 to treat as same; 1 to treat as different.
    version_compare_command: "diff -q \"$LOCAL_PATH\" \"$REMOTE_PATH\" >/dev/null"

    # Plugin-specific fields (examples below)

  # curl plugin
  - name: curl-job
    plugin: curl
    url: https://example.com/file.txt
    dest: example/file.txt # relative path under output_dir

  # github_release plugin
  - name: github-job
    plugin: github_release
    repo: owner/repo
    asset_regex: '\.zip$'
    dest_dir: releases/owner-repo

  # shell plugin
  - name: shell-job
    plugin: shell
    command: "date -u +%s"
    version_command: "date -u +%s"
    dest: shell/epoch.txt

  # wget_crawler plugin
  - name: spider-job
    plugin: wget_crawler
    url: https://example.com
    dest: spider/log.txt # optional, defaults to spider.log
    dest_dir: spider # optional, prepends to dest
    # ignore non-zero wget exit codes (default: false)
    ignore_wget_exit_codes: false
    wget_args: "--reject=*.png,*.jpg"

  # git plugin
  - name: git-job
    plugin: git
    url: https://example.com/repo.git
    dest: repos/example.git
```
