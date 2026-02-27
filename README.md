# Wyrmcache

A download archiver with plugin support and version retention.

## Quick Start

- Optional (recommended if you use mise): `mise install`
- Install dependencies (requires network): `uv sync`
- Install optional OpenTelemetry deps only when needed: `uv sync --extra otel`
- Create a config file (required for any run):
  - `cp config.example.yaml config.yaml`
  - Edit `config.yaml` to define globals, workspaces, and jobs.
- Config values can interpolate env vars like `${VAR}` or `${VAR:-default}`.
- Run: `uv run python -m src --config config.yaml`

## Example commands

```bash
# Run with your main config file
uv run python -m src --config config.yaml

# Run with OpenTelemetry instrumentation enabled
uv run opentelemetry-instrument python -m src --config config.yaml

# Run with a custom config file
uv run python -m src --config /path/to/config.yaml

# Run a sample config
uv run python -m src --config test/configs/config.shell.yaml

# Allow multiple prunes in one run (use with care)
uv run python -m src --config config.yaml --allow-multiple-prunes

# Manually lock or unlock, to toggle work if being used in a cron
uv run python -m src --config config.yaml --lock
uv run python -m src --config config.yaml --unlock

# Ignore lockfile and force a run
uv run python -m src --config config.yaml --ignore-lockfile

# Print per-job logs for debugging
uv run python -m src --config config.yaml --debug-job-logs on-error

# Seed a workspace epoch from local files using artifacts/asset filters
uv run python -m src --config config.yaml --import-assets my-workspace ./seed-assets
# Useful to avoid rate limiting or repeated downloads of large assets.

# Validate configs
uv run python -m src.config_check config.yaml
```

Notes:
- Each file in `test/configs/` is a standalone config file.
- `config.shell.yaml` is the fastest offline smoke test in `test/configs/`.
- `config.wget.yaml` can be slow and log 404s; that's expected for public sites.
- The sample configs that fetch from the network (`config.curl.yaml`, `config.github.yaml`,
  `config.git.yaml`, `config.wget.yaml`) require internet access.
- Some plugins require external tools on your PATH:
  - `curl` plugin: `curl`
  - `git` plugin: `git`
  - `wget_crawler` plugin: `wget`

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

Workspaces are versioned by promoted run epoch. Each run executes in
`temp_dir/<workspace-name>/`. If configured artifact hashes changed from the
latest promoted epoch, the staged workspace is moved to
`workspace_root/<workspace-name>/<epoch>/`.

## Workspace layout

Promoted workspace outputs are written under:
`workspace_root/<workspace-name>/<epoch>/`.

Logs are written per run under the promoted epoch:
`workspace_root/<workspace-name>/<epoch>/logs/`.

State and temp data are rooted at the global paths:
- `state_dir/<workspace-name>/state.json`
- `temp_dir/<workspace-name>/` (staging root, always cleaned after each run)

Workspace-level artifacts control promotion. Define `artifacts` as one glob or
a list of globs; these matched files are hashed in staging and compared to the
latest promoted epoch.

## Notifications

Notifications are configured globally as a list of named handlers. Jobs can
select which handlers apply by setting `notification_handlers`.

Apprise is the default notification backend. Configure each handler with `handler`
and `urls` using Apprise destinations (`mailto://...`, `discord://...`, `slack://...`, etc.).
Supported handlers are `apprise`, `stdout`, and `file`.
`notify_on` must be a list; supported values are `all`, `success`, `error`, and
`recovered` (failed-to-passing transition).

## Variable interpolation

Config values support `${VAR}` or `${VAR:-default}`. Missing variables without
defaults raise an error. Environment variables are merged with the following
priority: job > workspace > global.

## Global plugin defaults

You can set global per-plugin defaults with top-level `plugin_config`:

```yaml
plugin_config:
  "*":
    debug: true
  curl:
    user_agent: "Mozilla/5.0 ..."
    timeout_seconds: 300
    curl_args: "--connect-timeout 5"
  html_index_wget_tar:
    user_agent: "Mozilla/5.0 ..."
    wget_args: "--timeout=5 --tries=1"
```

Defaults are merged as: wildcard (`*`) then plugin-specific, then job values.

## OpenTelemetry (optional)

OTel is fully optional at install and runtime.

- Install only if needed: `uv sync --extra otel`
- Keep regular installs lean: `uv sync` (no OTel dependencies)
- Enable in config:

```yaml
otel:
  enabled: true
  service_name: wyrmcache
  instrument_logging: true
```

- Run with the OTel launcher:
  - `uv run opentelemetry-instrument python -m src --config config.yaml`

When enabled, Wyrmcache emits spans for the full run, each workspace, and each job.
If `otel.enabled: true` but optional deps are missing, the app logs a warning and continues.

See [docs/OTEL.md](docs/OTEL.md) for full setup and troubleshooting.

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

Example config files (offline, copy/paste ready):

```yaml
workspace_root: ./downloads
state_dir: ./.state
temp_dir: ./.state/tmp
notifications:
  - name: stdout_notify
    handler: stdout
workspaces:
  - name: demo
    job_defaults:
      plugin: shell
    jobs:
      - name: epoch
        enabled: true
        command: "date -u +%s"
        version_command: "date -u +%s"
        dest: shell/epoch.txt
        notification_handlers:
          - stdout_notify
```

```yaml
workspace_root: ./downloads
state_dir: ./.state
temp_dir: ./.state/tmp
notifications:
  - name: file_notify
    handler: file
    file_path: notifications.log
workspaces:
  - name: demo
    job_defaults:
      plugin: shell
    jobs:
      - name: hour
        enabled: true
        command: "date -u +%H"
        version_command: "date -u +%H"
        dest: shell/hour.txt
        pre_command: "echo preparing shell output"
        post_command: "echo packaged shell output"
        version_compare_command: "diff -q \"$LOCAL_PATH\" \"$REMOTE_PATH\" >/dev/null"
        notification_handlers:
          - file_notify
```

Jobs write into the shared staged workspace root (`temp_dir/<workspace-name>`)
during execution, so jobs can pass outputs to downstream jobs in the same run.
Relative `dest` paths are rooted at that shared workspace.
Set `enabled: false` on a job to skip it explicitly; skipped jobs print `Job disabled`.
Set `output: false` on a command job when you want execution without writing/versioning assets.

## Testing

- Run: `uv run python -m unittest discover -s test`
- Run full release gate: `make test-all && make release-check`

## Plugins

- `curl`: downloads a URL using curl and tracks ETags to avoid re-downloading.
- `github_release`: fetches latest GitHub releases and downloads new/updated assets.
- `git`: mirrors remote git repositories into local storage.
- `shell`: runs shell commands and writes captured output as versioned artifacts.
- `wget_crawler`: crawls sites with wget and stores fetched content for offline use.
- `html_index_wget_tar`: parses an HTML index, selects newest matching directory, downloads with wget, and bundles selected files into a tar.

## TODO

- Add XML and sitemap plugins to crawl and download resources recursively.
- Add job depdenencies for later parallelization and downstream jobs for ETL
