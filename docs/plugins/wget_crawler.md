# wget_crawler plugin

Runs `wget` recursive crawl and stores crawl output/log as a versioned artifact.

## Required fields

- `plugin: wget_crawler`
- `url`

## Optional fields

- `dest`: destination log artifact path. Default: `spider.log`.
- `dest_dir`: optional relative prefix for `dest`.
- `wget_args` (or `args`): string or list of extra wget arguments.
- `wget_log`: boolean. Default: `true`.
  - Writes a sidecar wget log under output dir.
- `ignore_wget_exit_codes`: boolean. Default: `false`.
  - When true, non-zero wget exit does not fail the job.
- `env`: subprocess environment.
- `cwd`: working directory for wget subprocesses. Absolute path, or relative to job `output_dir`.
  - Defaults to `output_dir` when not set.

## Behavior

- Executes wget with:
  - `--no-verbose`
  - target URL
  - optional extra args
- Uses command output hash as remote version.
- Writes combined output (`stdout + stderr`) to artifact.

## OTel

- `plugin.timing.spider.*`

## Edge cases

- Absolute `dest`/`dest_dir` are rejected.
- If `wget_log` write fails and `ignore_wget_exit_codes` is false, job fails.
- `ignore_wget_exit_codes=true` can hide partial crawls; use with care.

## Incompatible or conflicting options

- `wget_log`/`ignore_wget_exit_codes` should be booleans.
- `output: false` bypasses plugin transfer logic.

