# Downloader

A lean Python downloader with a plugin architecture for fetching resources only when new versions are detected.

## Quick Start

- Install dependencies: `uv sync`
- Copy `config.example.yaml` to `config.yaml` and edit the jobs.
- Run: `uv run python -m src --config config.yaml`

## Config inheritance

You can define `job_defaults` to apply fields to all jobs. Each job also inherits
missing fields from the previous job by default, so you only need to override
what changes. The configs in `configs/` use this to avoid repeating `plugin` for
each job.

## Job hooks

Each job can define optional scripts:

- `pre_command`: runs before the job lists or downloads resources.
- `post_command`: runs after the job completes.
- `version_compare_command`: runs after a temp download and can override the
  version comparison. It receives `LOCAL_PATH`, `REMOTE_PATH`, `LOCAL_VERSION`,
  and `REMOTE_VERSION` in the environment. Exit `0` to treat the files as the
  same, `1` to treat them as different.

## Version retention

Jobs default to `keep_versions: 3` unless overridden. Set `keep_versions` to a
different value per job to keep more or fewer versions.

## Full config reference

See `CONFIG.md` for the full, commented config reference and defaults.

Example:

```yaml
job_defaults:
  plugin: shell
  dest: out.txt
jobs:
  - name: first
  - name: second
```

Jobs write to `downloads/<job name>/` by default unless you set `dest`, `dest_dir`, or absolute paths.

## Testing

- Run: `uv run python -m unittest discover -s tests`
- Run in parallel: `make test-parallel`

## Plugins

- `curl`: downloads a URL using curl and tracks ETags to avoid re-downloading.
- `github_release`: fetches latest GitHub releases and downloads new/updated assets.

## TODO

- Add XML and sitemap plugins to crawl and download resources recursively.
