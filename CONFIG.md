# Config Reference

For inheritance/precedence behavior and scope exceptions, see [docs/SCOPES.md](docs/SCOPES.md).

## CLI flags

- `--config PATH`: path to config file (default: `config.yaml`)
- `--allow-multiple-prunes`: allow pruning more than one version in a single run
- `--ignore-lockfile`: ignore an existing lockfile and run anyway
- `--lock`: create a manual lockfile and exit without running jobs
- `--unlock`: remove a manual lockfile and exit without running jobs
- `--debug-job-logs {off,on-error,always}`: print per-job stdout/stderr logs to stderr
- `--import-assets WORKSPACE SOURCE_DIR`: preview a job-aware local import from `SOURCE_DIR`
- `--yes`: execute a state-changing import action instead of the default dry-run preview
- `--post-import-delete`: remove successfully imported source files after an approved import run
- `--validate-downloads DOWNLOAD_DIR`: validate downloaded files against manifest content hashes
  - `--import-assets` currently supports `file_repo_latest` and `github_release`.
  - `SOURCE_DIR` may be a directory or a single file path.
  - Unsupported job types are ignored during import planning.
  - If the workspace has no import-capable jobs, import fails.
  - Preview output is grouped by job and does not write state, manifests, or workspace epochs.
  - `--yes` routes matched local files through the normal finalize/state pipeline.
  - `--post-import-delete` only removes matched source files after a successful promoted import.
  - Ambiguous local matches fail before finalize.
  - `--validate-downloads` is read-only and prefers sibling or `relative_path` resolution over legacy `final_path`.

For the full import workflow and examples, see [docs/importing-assets.md](docs/importing-assets.md).

## Variable interpolation

Config values support `${VAR}` or `${VAR:-default}`.
Missing variables without defaults raise an error.
Environment variables are merged with priority: job > workspace > global.

## Config file

Pass a single YAML file as `wyrmcache config.yaml` or
`wyrmcache --config config.yaml`. Do not supply both forms. With no path,
`config.yaml` is used. The file contains required global settings and a list of
workspaces. A first line of `#!/usr/bin/env wyrmcache` is a YAML comment and lets
an executable config run directly when `wyrmcache` is installed on `PATH`.

## CLI options in YAML

Every execution or display option can also be a top-level YAML key. Replace
hyphens with underscores; do not include leading `--`.

| YAML key | Value | CLI equivalent |
| --- | --- | --- |
| `allow_multiple_prunes` | boolean | `--allow-multiple-prunes` |
| `ignore_lockfile` | boolean | `--ignore-lockfile` |
| `lock` | boolean | `--lock` |
| `unlock` | boolean | `--unlock` |
| `debug_job_logs` | `"off"`, `on-error`, or `always` | `--debug-job-logs` |
| `workspace` | workspace name string | `--workspace` |
| `import_assets` | `[WORKSPACE, SOURCE_DIR]`, two strings | `--import-assets` |
| `validate_downloads` | directory string | `--validate-downloads` |
| `"yes"` | boolean | `--yes` |
| `post_import_delete` | boolean | `--post-import-delete` |
| `man` | boolean | `--man` |
| `man_config` | boolean | `--man-config` |
| `man_plugins` | boolean | `--man-plugins` |
| `help` | boolean | `--help` |
| `version` | boolean | `--version` |

Precedence is **explicit CLI > YAML > built-in default**. Existing boolean flags
also accept their negative form (`--no-lock`, `--no-yes`,
`--no-post-import-delete`, etc.) to override YAML `true`. Help and version retain
their immediate CLI exit behavior. The `config` selector is a bootstrap argument,
not a YAML redirect: the file must be selected before its contents can be read.

Use YAML booleans (`true`/`false`), not quoted boolean strings. Quote `"off"`:
PyYAML otherwise treats it as a boolean. Quoting the `"yes"` key is recommended;
the unquoted `yes` spelling is also supported. Option values support the same
global environment interpolation as other config values. Invalid types, log
modes, and import argument counts are errors before any jobs run.

```yaml
#!/usr/bin/env wyrmcache
workspace_root: ./downloads
state_dir: ./.state
temp_dir: ./.state/tmp
workspace: quickstart
debug_job_logs: on-error
ignore_lockfile: false
workspaces:
  - name: quickstart
    jobs: []
```

After `chmod +x config.yaml`, run `./config.yaml`, or override a setting with
`./config.yaml --debug-job-logs always`. Relative paths retain their existing
current-working-directory semantics; executing a config does not change directories.

The same mode conflicts apply regardless of where an option was supplied.
**A config containing `"yes": true` approves state-changing imports, and
`post_import_delete: true` additionally requests deletion after a successful
import.** These are active instructions, not metadata; only execute trusted
configs. Import remains a dry-run unless approved by YAML or CLI.

## Local import behavior

`--import-assets WORKSPACE SOURCE_DIR` walks a source directory, or treats a single
source file as one candidate, and asks each import-capable job in the target workspace
to classify local files as if they were normal remote resources. For the complete
workflow, examples, and failure behavior, see [docs/importing-assets.md](docs/importing-assets.md).

- `file_repo_latest`: matches local filenames against `file_globs`
- `github_release`: matches local filenames against `asset_regex`
- all other job types: currently ignored for import planning

The import path is job-aware, not source-tree-aware. Imported files land in the same
workspace-relative paths and use the same plugin state keys that normal runs use.
Successful imports also write the same manifests and version state updates that normal
runs would write.

Current limitations:

- only `file_repo_latest` and `github_release` can classify local files
- filename matching is selector-based; source subdirectories are not preserved unless the
  selected job would normally produce them
- ambiguity is fatal; the importer does not prompt for tie-breaking

## Download validation behavior

`--validate-downloads DOWNLOAD_DIR` recursively scans `DOWNLOAD_DIR` for `manifest-*.json`,
loads `content_md5`, and validates the current file content hash.

- the command is read-only
- if the asset sits next to the manifest, that sibling file is validated first
- otherwise `relative_path` is resolved from the manifest's location inside `DOWNLOAD_DIR`
- `final_path` is only a fallback for older manifests without `relative_path`
- output is verbose by default and prints one line per manifest result
- manifests are validated concurrently, but printed results stay sorted by manifest path
- failure output includes one line per invalid manifest plus the summary

Example:

```bash
uv run python -m src --validate-downloads ./downloads
```

## Global config

Required keys:

- `workspace_root` (required): root directory for finalized downloads.
- `state_dir` (required): root directory for state and lockfiles.
- `temp_dir` (required): root directory for temp downloads before moving to `workspace_root`. On macOS/ExFAT, keep temporary filenames non-dot-prefixed even when this directory is visible: metadata-preserving copies can carry a temporary file's hidden flag to the final asset. See the Data Continuity Guide's **Known issue: ExFAT assets hidden in Finder** section for diagnosis and version history.
- `workspaces` (required): list of workspace mappings.

Optional keys:

- `env` (optional): global environment variables.
- `frequency` (optional): default job frequency for all workspaces/jobs unless overridden.
- `timeout` (optional): default job timeout for all workspaces/jobs unless overridden.
- `keep_failed_builds` (optional bool): preserve failed workspace staging runs globally.
- `workspace_min_free_space` (optional int/string): skip a workspace when any relevant filesystem is below this free-space floor. Accepts integer bytes or binary sizes like `500MiB`, `10GiB`, `2TiB`.
- `notifications` (optional): list of named notification handlers.
- `plugin_config` (optional): mapping of plugin names to default fields applied to jobs.
- `otel` (optional): OpenTelemetry runtime settings.

Example (offline, copy/paste ready):

```yaml
workspace_root: ./downloads
state_dir: ./.state
temp_dir: ./.state/tmp
plugin_config:
  "*":
    debug: true
  curl:
    user_agent: "Mozilla/5.0 ..."
    curl_args: "--connect-timeout 5"
  html_index_wget_tar:
    user_agent: "Mozilla/5.0 ..."
    wget_args:
      - "--timeout=5"
      - "--tries=1"
notifications:
  - name: stdout_notify
    handler: stdout
otel:
  enabled: false
  service_name: wyrmcache
  instrument_logging: true
workspaces:
  - name: demo
    job_defaults:
      plugin: shell
    jobs:
      - name: epoch
        command: "date -u +%s"
        version_command: "date -u +%s"
        dest: shell/epoch.txt
        notification_handlers:
          - stdout_notify
```

`workspace_min_free_space` is a workspace admission floor, not a reservation. It is checked against the filesystems used for workspace temp and final paths, not each raw path independently. Omit it to disable the minimum-free-space check.

The free-space guard is best-effort and snapshot-based:

- remote size estimates may be missing or inaccurate
- multiple configured paths may resolve to the same filesystem
- free space can change after preflight and before promotion
- a workspace may still fail later if another process consumes disk space or an upstream source misreports size

`plugin_config` behavior:

- Keys are plugin names (for example `curl`, `html_index_wget_tar`) and optional `*` wildcard.
- `*` applies to all plugins.
- Plugin-specific entries override `*` defaults.
- Job-level fields still win over `plugin_config` defaults.

`otel` behavior:

- `enabled` (default `false`): turn instrumentation on/off.
- `service_name` (optional string): used for `OTEL_SERVICE_NAME` when not already set in env.
- `instrument_logging` (default `true`): enables Python logging auto-instrumentation.

OTel dependencies are bundled in the default install and wheel path.
See `docs/OTEL.md` for run commands, exporter env setup, and troubleshooting.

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
        command: "date -u +%H"
        version_command: "date -u +%H"
        dest: shell/hour.txt
        pre_command: "echo preparing shell output"
        post_command: "echo packaged shell output"
        version_compare_command: "diff -q \"$LOCAL_PATH\" \"$REMOTE_PATH\" >/dev/null"
        notification_handlers:
          - file_notify
```

## Workspace config

Each workspace entry is a YAML mapping with required keys:

- `name` (required): workspace identifier used for logging and paths.

Optional keys:

- `env` (optional)
- `env_file` (optional): path to a dotenv-style file for workspace env overrides.
- `trigger` (optional list): one or more trigger jobs evaluated before `jobs`.
- `allow_multiple_prunes` (default: false)
- `frequency` (optional): default frequency for jobs in this workspace.
- `timeout` (optional): default timeout for jobs in this workspace.
- `keep_failed_builds` (optional bool): preserve failed staging runs for this workspace.
- `artifacts` (optional string or list of glob strings)
- `job_defaults` (optional)
- `jobs` (optional list; defaults to empty)

Workspace settings:

```yaml
workspaces:
  - name: ember-lark
    enabled: true # optional, defaults to true; set false to skip the workspace
    env_file: ./workspace.env # optional; relative to config file path
    env:
      REGION: west
    artifacts:
      - artifacts/*.json
      - reports/**/*.csv
    allow_multiple_prunes: false
    trigger:
      - name: upstream-check
        plugin: github_release
        owner: FreeCAD
        repo: FreeCAD
        asset_regex: \\.AppImage$
    job_defaults:
      plugin: curl
      keep_versions: 3
      allow_multiple_prunes: false
      disable_versioning: false
      protected_versions: []

`artifacts` controls workspace promotion. Each run stages outputs in
`temp_dir/<workspace-name>/`, hashes files matching the configured globs, and
promotes to `workspace_root/<workspace-name>/<epoch>/` only when those hashes
change versus the latest promoted epoch. If no artifacts are configured, every
successful run is promoted.

`env_file` values are loaded on top of inherited global environment, so keys in
the workspace env file override global values while all other global keys remain
available. Precedence is: job `env` > workspace `env` > workspace `env_file` > global `env`.

`trigger` jobs use the same schema and execution model as `jobs`, but they run first
as a gate. Trigger semantics are OR-based:

- if any trigger job updates, normal `jobs` run
- if no trigger jobs update, normal `jobs` are skipped for that workspace
```

## Job settings

```yaml
workspaces:
  - name: ember-lark
    jobs:
      - name: example-job
        enabled: true # optional, defaults to true; set false to skip the job
        output: true # optional, defaults to true; set false to run command without writing/versioning assets
        plugin: curl # optional if job_defaults provides it
        keep_versions: 3 # optional, overrides default
        allow_multiple_prunes: false # optional, overrides default
        disable_versioning: false
        protected_versions: []
        use_epoch_dirs: true
        output_dir: downloads/example-job
        cwd: repo # optional; absolute path or relative to output_dir for command-executing plugins and hook commands
        dest_dir: example-job
        frequency: hour
        failed_retry: 1
        env:
          SITE: job

        pre_command: "echo preparing job"
        post_command: "echo finished job"
        version_compare_command: "diff -q \"$LOCAL_PATH\" \"$REMOTE_PATH\" >/dev/null"
```

`output: false` is intended for command-only jobs (cron-like tasks) where you want
execution and logs but no downloaded/versioned artifact output.

Default precedence for shared job settings is: job field > workspace field > global field.

`failed_retry` is a non-negative integer. It retries a failed job immediately in
the same run (`failed_retry: 1` means one retry after the first failure).

`frequency` controls the minimum time between successful job attempts. If the
job ran more recently than the configured interval, the job is skipped for that run.
You can use either just a unit (`day`) or a numeric + unit (`2 days`, `2.5 days`).

Frequency values:

- `minute` (`min`, `mins`, `minutes`)
- `hour` (`hours`)
- `day` (`days`)
- `week` (`weeks`)
- `month` (`months`) - treated as 30 days
- `year` (`years`) - treated as 365 days

Notes:

- Frequency is checked per job key (job name + plugin context).
- `failed_retry` happens within the same run and does not bypass `frequency` on later runs.
- If a run is skipped by frequency, no plugin fetch/download work is performed.

Example:

```yaml
jobs:
  - name: quick-check
    plugin: shell
    command: "curl -fsS https://example.com/healthz"
    dest: checks/healthz.txt
    frequency: minute
    failed_retry: 2
```

## Notifications

Notifications are configured as a list of named handlers at the global level.
Jobs select which handlers apply with `notification_handlers`. If omitted, all
global handlers apply.

```yaml
notifications:
  - name: stdout_notify
    handler: stdout
  - name: file_notify
    handler: file
    file_path: notifications.log

workspaces:
  - name: demo
    job_defaults:
      plugin: shell
    jobs:
      - name: stdout-only
        command: "date -u +%s"
        version_command: "date -u +%s"
        dest: shell/epoch.txt
        notification_handlers:
          - stdout_notify
      - name: file-only
        command: "date -u +%H"
        version_command: "date -u +%H"
        dest: shell/hour.txt
        notification_handlers:
          - file_notify
```

Each notification handler supports:

- `name` (required)
- `handler` (required: `apprise`, `stdout`, `file`)
- `urls` (optional, list)
- `notify_on` (optional list: `all`, `success`, `error`, `recovered`)
- `enabled` (optional)
- `max_chars`, `max_lines`, `rate_limit_seconds` (optional)
- `file_path` (optional, for `file` handler)

## Plugin settings

```yaml
# Plugin-specific fields (examples below)

  # curl plugin
  - name: curl-job
    plugin: curl
    url: https://example.com/file.txt
    dest: example/file.txt # optional, defaults to URL basename
    cwd: repo # optional; absolute path, or relative to output_dir
    dest_dir: curl-job # optional, prepends to dest
    timeout: 300 # optional; number means seconds, frequency syntax also supported ("minute", "2.5 days"); set null or 0 to disable timeout
    log_timing: true # optional, default false; logs curl timing breakdown and adds curl timing attributes to OTel download spans
    user_agent: "Mozilla/5.0 ..."
    curl_args: "--connect-timeout 5 --retry 2"

  # github_release plugin
  - name: github-job
    plugin: github_release
    repo: owner/repo # or use owner + repo fields below
    owner: owner # optional when repo is just the repo name
    prerelease: false # optional; if true, uses /releases endpoint and filters prereleases
    draft: false # optional; if true, uses /releases endpoint and filters drafts
    asset_regex: '\.zip$' # optional, filter assets (regex string or list of regex strings)
    dest_dir: releases/owner-repo # optional, defaults to workspace root (.)

  # shell plugin
  - name: shell-job
    plugin: shell
    command: "date -u +%s"
    version_command: "date -u +%s" # optional, defaults to command output hash
    cwd: repo # optional; absolute path, or relative to output_dir
    dest: shell/epoch.txt # required
    dest_dir: shell-job # optional, prepends to dest

  # wget_crawler plugin
  - name: spider-job
    plugin: wget_crawler
    url: https://example.com
    cwd: repo # optional; absolute path, or relative to output_dir (defaults to output_dir)
    dest: spider/log.txt # optional, defaults to spider.log
    dest_dir: spider # optional, prepends to dest
    ignore_wget_exit_codes: false
    disable_versioning: false
    wget_log: true
    wget_args: "--reject=*.png,*.jpg"

  # html_index_wget_tar plugin
  - name: html-index-job
    plugin: html_index_wget_tar
    url: "https://download.blender.org/release/"
    cwd: repo # optional; absolute path, or relative to output_dir
    dir_glob: "Blender*"
    # optional: local html snapshot to avoid live index fetch
    index_html_file: "/path/to/index.html"
    # optional: glob(s) applied in wget --accept and tar filtering
    artifact_globs:
      - "*blender-*.md5"
    # optional: custom user agent
    user_agent: "Mozilla/5.0 ..."
    # optional: DNS override for index curl and wget download
    resolve_ip: "1.1.1.1"
    # optional: extra args for index curl (string or list)
    curl_args: "--connect-timeout 5"
    # optional: extra args for wget download (string or list)
    wget_args:
      - "--timeout=5"
      - "--tries=1"
    dest: bundles/blender-release.tar

  # file_repo_latest plugin
  - file_repo_latest:
      name: kiwix-latest
      url: "https://download.kiwix.org/zim/stack_exchange/"
      file_globs:
        - "ai.stackexchange.com_en_all_*.zim"
        - "ham.stackexchange.com_en_all_*.zim"
        - "unix.stackexchange.com_en_all_*.zim"
      # optional: local html snapshot to avoid live index fetch
      index_html_file: "/path/to/Index of _zim_stack_exchange.html"
      # optional: allow no matches (default false)
      allow_no_matches: false
      # optional: custom user agent
      user_agent: "Mozilla/5.0 ..."
      # optional: DNS override for index curl and file download
      resolve_ip: "1.1.1.1"
      # optional: extra args for index curl (string or list)
      curl_args: "--connect-timeout 5"
      # optional: subdir under output_dir for flattened downloads
      dest_dir: kiwix

`file_repo_latest` parses an HTML file index, filters links by `file_globs`, and
selects the newest match per glob using the last-modified timestamp found in the
listing context. This is useful for sources like Kiwix where each site publishes
date-stamped files in a directory index and you only want the latest version per site.

  # page_file_links plugin
  - page_file_links:
      name: docs-page
      url: "https://example.com/downloads/index.html"
      file_globs:
        - "guide-*.pdf"
        - "appendix-*.pdf"
      # optional: local html snapshot to parse instead of fetching the live page
      index_html_file: "/path/to/downloads-index.html"
      # optional: allow no matches (default false)
      allow_no_matches: false
      # optional: subdir under output_dir for matched files
      dest_dir: docs

`page_file_links` parses one HTML page, resolves each `<a href=...>` against `url`,
filters by basename using `file_globs`, and tracks every matched file as a separate
resource. When versioning is enabled, each basename gets its own version root so
`keep_versions` is applied per file instead of one matched file pruning another.
Files that disappear from later page fetches are not deleted.

  # git plugin
  - name: git-job
    plugin: git
    url: https://example.com/repo.git
    cwd: repo # optional; absolute path, or relative to output_dir
    dest: repos/example.git
    shallow: true # optional; default false
    depth: 1 # optional; positive integer, enables shallow mode

  # file_copy plugin
  - name: copy-docs
    plugin: file_copy
    source_dir: ./repo/docs
    include:
      - "**/*.md"
    exclude:
      - "private/**"
    dest_dir: dropbox/docs
    dry_run: false
    sync_mode: present # or mirror
    mirror_delete: false # required for mirror deletes
    max_deletes: 100
    protect_destination: true
    overwrite_destination: false
    link_policy: reject # or follow
    transfer_mode: copy
    metadata_policy: preserve # or minimal
    use_rsync: true
    rsync_args: "--inplace --checksum"

  # file_move plugin
  - name: move-artifacts
    plugin: file_move
    source_dir: ./staging/artifacts
    include: "*.zip"
    dest_dir: dropbox/releases
    dry_run: false
    sync_mode: mirror
    mirror_delete: true
    max_deletes: 50
    protect_destination: true
    overwrite_destination: false
    link_policy: reject
    transfer_mode: hardlink # supported for file_move
    metadata_policy: preserve
    use_rsync: true
```

Detailed plugin docs:

- index: `docs/plugins/README.md`
- curl: `docs/plugins/curl.md`
- git: `docs/plugins/git.md`
- github_release: `docs/plugins/github_release.md`
- page_file_links: `docs/plugins/page_file_links.md`
- shell: `docs/plugins/shell.md`
- wget_crawler: `docs/plugins/wget_crawler.md`
- html_index_wget_tar: `docs/plugins/html_index_wget_tar.md`
- file_copy: `docs/plugins/file_copy.md`
- file_move: `docs/plugins/file_move.md`
