# Wyrmcache

A download archiver with plugin support and version retention.

## Quick Start

- Install dependencies: `uv sync`
- Copy `config.example.yaml` to `config.yaml` and edit the jobs.
- Copy `wyrmcache.config.example.yaml` to `wyrmcache.config.yaml` and update workspace/temp roots and notifications.
- Config values can interpolate env vars like `${VAR}` or `${VAR:-default}`.
- Run: `uv run python -m src --config config.yaml`

## Example commands

```bash
# Run with your main config
uv run python -m src --config config.yaml

# Run with a non-default global config path
uv run python -m src --config config.yaml --global-config /path/to/wyrmcache.config.yaml

# Run with the sample configs
uv run python -m src --config test/configs/config.curl.yaml
uv run python -m src --config test/configs/config.shell.yaml
uv run python -m src --config test/configs/config.github.yaml
uv run python -m src --config test/configs/config.git.yaml

# Override downloads directory
uv run python -m src --config config.yaml --downloads-dir download-test

# Allow multiple prunes in one run (use with care)
uv run python -m src --config config.yaml --allow-multiple-prunes

# Manually lock or unlock, to toggle work if being used in a cron
uv run python -m src --config config.yaml --lock
uv run python -m src --config config.yaml --unlock

# Ignore lockfile and force a run
uv run python -m src --config config.yaml --ignore-lockfile

# Validate configs
uv run python -m src.config_check test/configs/config.github.yaml
```

## User stories and intent

Wyrmcache exists to build offline, self-contained backups so an internet outage does not block
installing programs, loading their data, or continuing work with what is already collected.

Scenarios (each should stay backed by tests to prevent regressions and feature creep):

- Keep a few versions of a favorite program while preserving previous releases for rollback.
- Scrape and version a program's documentation site for offline reference.
- Keep an encryption/decryption tool updated alongside encrypted documents, including per-OS builds.
- Enable a full 3-2-1 backup strategy (multiple copies, different media, offsite).
- Run post-download shell commands to encrypt or decrypt artifacts for processing.
- Maintain a grab-and-go storage device with encrypted docs, identity keys, and offline media.
- Replicate data across multiple devices to withstand device failure.
- Notify per job when downloads succeed or fail so offline workflows stay visible.

## Internal data model

Wyrmcache treats each run as data moving through a queue-oriented pipeline:

- Jobs are normalized into explicit data records.
- Plugins produce `ResourceListing` values and `RemoteResource` items.
- Core orchestration applies mostly pure transforms (config normalization,
  interpolation, path resolution, retention decisions) before side effects.
- Side effects (network/filesystem/subprocess) are isolated behind plugin fetch
  and job execution boundaries.

Testing follows the same model: scenario-based tests exercise queue behavior and
regression boundaries, while focused unit tests cover pure helpers and guards.

## Config inheritance

You can define `job_defaults` to apply fields to all jobs. Each job also inherits
missing fields from the previous job by default, so you only need to override
what changes. The configs in `test/configs/` use this to avoid repeating `plugin` for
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
different value per job to keep more or fewer versions. Use `protected_versions`
to pin specific epoch versions so they are never pruned.

## Workspace layout

Downloads are written under `workspace_root` from `wyrmcache.config.yaml` using:
`workspace_root/<job name>/<epoch>/`.

## Notifications

Notifications are configured only in `wyrmcache.config.yaml`. Jobs can opt out with
`notifications: false` or opt in when global notifications are disabled with
`notifications: true`.

## Variable interpolation

Both `config.yaml` and `wyrmcache.config.yaml` support `${VAR}` or `${VAR:-default}`.
Missing variables without defaults raise an error.

## File handling and protections

- Downloads are written to a temporary file and atomically moved into place once
  complete.
- For versioned jobs, each successful download goes into a new epoch-named
  directory and includes a `manifest-<hash>.json` file with provenance metadata.
- Downloaded files and manifests are marked read-only after each job completes.
- When a version is pruned, it is moved into a `.to-be-deleted/` directory under the
  job’s version root rather than being deleted immediately.
- Pruning is guarded: if more than one version would be removed in a single run
  (indicating misconfiguration), the job raises an error and refuses to prune
  unless you pass `--allow-multiple-prunes`.
- To garbage-collect old pruned files, run:
  `sh scripts/purge_to_be_deleted.sh` (dry run; optionally pass a root dir and age in days).
  To delete, add `--no-dry-run --confirm-delete`.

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

- Run: `uv run python -m unittest discover -s test`
- Run full release gate: `make test-all && make release-check`

## Plugins

- `curl`: downloads a URL using curl and tracks ETags to avoid re-downloading.
- `github_release`: fetches latest GitHub releases and downloads new/updated assets.

## TODO

- Add XML and sitemap plugins to crawl and download resources recursively.
- Add job depdenencies for later parallelization and downstream jobs for ETL
