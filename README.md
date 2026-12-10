# Wyrmcache

Wyrmcache pulls files from the internet and keeps versioned, local snapshots so you can keep working when upstream links change, disappear, or rate-limit.

Status: alpha. The core workflows are tested, but the project is still converging on its public package shape and operator docs.

## Why this is useful

- Keep offline copies of release assets and docs.
- Keep multiple versions so rollback is easy.
- Avoid repeated large downloads by importing existing files.
- Run jobs on a schedule and only keep new versions when outputs actually change.
- Mix external plugins with core side-effect jobs.

## External Plugins At A Glance

- `curl`: fetch files from direct URLs with change detection.
- `file_repo_latest`: pick the newest matching files from an HTML file index such as a Kiwix repository page.
- `github_release`: mirror release assets from GitHub repos.
- `git`: clone/pull repositories for offline source snapshots.
- `git_shallow_clone`: keep a shallow working tree updated for downstream file copy/move jobs.
- `page_file_links`: read one HTML page, match direct file links by basename glob, and retain per-file history without deleting missing links.
- `shell`: run commands and version their output as artifacts.
- `wget_crawler`: recursively mirror web content for offline browsing.
- `html_index_wget_tar`: pick newest matching index entry, download, and package selected outputs.

## Core Actions At A Glance

- `copy`: stateless copy of matched files from a local source tree into a destination tree.
- `move`: stateless move of matched files with atomic destination finalize and source cleanup.

## 2-minute quick start (source checkout)

1. Create and activate a virtual environment.

```bash
uv venv
source .venv/bin/activate
```

2. Install dependencies.

```bash
uv sync
```

3. Create `quickstart.yaml`.

```bash
cat > quickstart.yaml <<'YAML'
workspace_root: ./downloads
state_dir: ./.state
temp_dir: ./.state/tmp
workspaces:
  - name: quickstart
    jobs:
      - shell:
          name: now
          command: "date -u"
          version_command: "date -u +%s"
          dest: quickstart/now.txt
YAML
```

Shortcut:

```bash
mise run quickstart-config
```

4. Run it from source.

```bash
uv run python -m src --config quickstart.yaml
```

5. Confirm files were created.

```bash
ls -R downloads/quickstart
```

6. Validate the config or rerun just one workspace.

```bash
uv run python -m src.config_check quickstart.yaml
uv run python -m src --config quickstart.yaml --workspace quickstart
```

## Wheel quick start

Install from a local wheel build:

```bash
uv pip install dist/wyrmcache-*.whl
```

Or install the latest GitHub release wheel directly:

```bash
mise run install-wheel
```

Once installed, use the normal CLI entrypoint:

```bash
wyrmcache --man
wyrmcache --man-config
```

## Entrypoints

- Installed use: `wyrmcache config.yaml` (or `wyrmcache --config config.yaml`)
- Source checkout use: `uv run python -m src config.yaml`

The repository currently ships the importable package as `src`. That is not ideal from a Python convention standpoint, but it is the current public module path. Prefer the installed `wyrmcache` CLI unless you are working from a source checkout.

## Executable YAML configs

With `wyrmcache` installed on your `PATH`, a config can be its own executable:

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
    jobs:
      - shell:
          name: hello
          command: "printf 'hello\\n'"
          output: false
```

Save it as `quickstart.yaml`, then run:

```bash
chmod +x quickstart.yaml
./quickstart.yaml
./quickstart.yaml --debug-job-logs always
```

CLI options are also top-level YAML keys, using underscores instead of hyphens.
Explicit CLI values override YAML, which overrides built-in defaults. Boolean
flags accept `--no-…` to override a YAML `true`, for example
`./quickstart.yaml --no-ignore-lockfile`. Config selection itself stays on the
command line: use either the positional path or `--config`, not both.
Relative runtime paths still resolve from the current working directory; the
shebang does not change directories. See [CONFIG.md](CONFIG.md#cli-options-in-yaml)
for every key and the state-changing option warnings.

## Manpages (if you have never used `man`)

1. Open a page:

```bash
man wyrmcache
man 5 wyrmcache-config
man 7 wyrmcache-plugins
```

2. Navigate:
- Press `Space` for next page.
- Press `b` for previous page.
- Press `/` then a word to search.
- Press `n` for next search match.
- Press `q` to quit.

3. Find pages by keyword:

```bash
man -k wyrmcache
```

## What you get after first run

- A promoted epoch directory under `downloads/quickstart/<epoch>/`.
- A versioned artifact at `quickstart/now.txt` inside that epoch.
- Workspace state in `.state/quickstart/state.json`.

## Workspace free-space guard

Set `workspace_min_free_space` at the top level to require a minimum amount of free space on every filesystem that a workspace can write to. Values accept integer bytes or binary sizes such as `500MiB`, `10GiB`, or `2TiB`.

Before a workspace runs, wyrmcache does a best-effort admission check against the workspace temp and final output filesystems. If the estimated writes do not fit, if any relevant filesystem is below `workspace_min_free_space`, or if size estimation is incomplete under the guarded path, the workspace is skipped, one workspace-level notification is emitted, and later workspaces continue.

Limitations:

- estimates depend on remote metadata such as GitHub asset size or HTTP `Content-Length`
- checks are per filesystem, not per path, and multiple configured paths may share one filesystem
- free space is a snapshot taken before execution and can change before promotion
- a workspace can still fail later if upstream size metadata is missing, wrong, or another process consumes disk space

## Common next commands

```bash
# Run only a single named workspace
uv run python -m src --config quickstart.yaml --workspace quickstart

# Run with debug logs printed for failed jobs
uv run python -m src --config quickstart.yaml --debug-job-logs on-error

# Validate config
uv run python -m src.config_check quickstart.yaml

# Preview a local import into import-capable jobs
uv run python -m src --config quickstart.yaml --import-assets quickstart ./seed-assets

# Execute the import after reviewing matches
uv run python -m src --config quickstart.yaml --import-assets quickstart ./seed-assets --yes

# Execute the import and delete matched source files afterward
uv run python -m src --config quickstart.yaml --import-assets quickstart ./seed-assets --yes --post-import-delete

# Validate an existing download tree against stored manifests
uv run python -m src --validate-downloads ./downloads

```

`--import-assets` is dry-run by default and supports directory or single-file
sources. The full workflow, supported job types, failure modes, and cleanup
behavior are documented in [docs/importing-assets.md](docs/importing-assets.md).

`--validate-downloads` is read-only. It scans for `manifest-*.json`, verifies
`content_md5`, prints a summary, and returns:

- if the asset is adjacent to the manifest, validate that sibling file first
- otherwise, if `relative_path` is present, resolve it from the manifest's location
  inside the validated tree
- otherwise, fall back to `final_path` for older manifests
- print one line per manifest result by default, followed by the summary
- validate manifests concurrently while keeping printed output sorted by manifest path

- `0` when all manifests validate
- `1` when any manifest is missing, mismatched, or malformed
- `2` when the requested download directory does not exist

Snapshot/state ownership, backup expectations, restore flow, and post-restore validation are documented in [docs/data-continuity.md](docs/data-continuity.md).

## Release automation

GitHub releases are published from `v*` tags by `.github/workflows/release-wheel.yml`.
The workflow now sets the release title explicitly as `wyrmcache vX.Y.Z` and writes
release notes from the commits between the previous semver tag and the current tag,
instead of relying on GitHub's autogenerated release-note heuristics.

## Practical workflow: git docs to Dropbox

Use a `git_shallow_clone` job to maintain an updated working tree, then `copy` with include/exclude globs
to copy only documentation files into your Dropbox-backed workspace path.
`copy` and `move` are safety-first: they preflight source/destination access,
protect existing destination files by default, and use `rsync` when available with
`cp`/Python fallback.

Example config (triggered by upstream repo changes, shallow checkout, copy docs to Dropbox):

```yaml
workspace_root: "${HOME}/Dropbox/wyrmcache"
state_dir: "${HOME}/.state/wyrmcache"
temp_dir: "${HOME}/.state/wyrmcache/tmp"

workspaces:
  - name: repo-docs-sync
    trigger:
      - git:
          name: upstream-check
          url: "https://github.com/OWNER/REPO.git"
          dest: "trigger/repo.git"
          shallow: true
          depth: 1
    jobs:
      - git_shallow_clone:
          name: checkout-docs
          url: "https://github.com/OWNER/REPO.git"
          ref: "main"
          depth: 1
          dest: "repo-worktree"
      - copy:
          name: copy-docs-to-dropbox
          source_dir: "repo-worktree"
          include:
            - "docs/**"
            - "README.md"
          exclude:
            - "**/.git/**"
          dest_dir: "${HOME}/Dropbox/wyrmcache"
          overwrite_destination: true
          protect_destination: false
```

Run:

```bash
uv run python -m src --config your-config.yaml
```

Key file plugin options:
- `dry_run: true` validates and reports without writing.
- `protect_destination: true` (default) refuses overwriting existing files.
- `overwrite_destination: true` allows atomic replacement of destination files.
- `sync_mode: mirror` enables destination reconciliation; pair with `mirror_delete: true`.
- `max_deletes` guards mirror delete volume.
- `link_policy: reject|follow` controls source symlink handling.
- `transfer_mode: copy|hardlink` controls transfer semantics (`hardlink` on `move` only).
- `metadata_policy: preserve|minimal` controls metadata copy behavior.

## Practical workflow: keep latest Kiwix ZIMs per site

Use `file_repo_latest` when the upstream is a plain HTML directory listing and you want the newest file
per glob rather than a full mirror or a packaged archive step.

Example config:

```yaml
workspace_root: ./downloads
state_dir: ./.state
temp_dir: ./.state/tmp

workspaces:
  - name: stackexchange-zims
    jobs:
      - file_repo_latest:
          name: stackexchange-files
          url: "https://download.kiwix.org/zim/stack_exchange/"
          file_globs:
            - "ai.stackexchange.com_en_all_*.zim"
            - "ham.stackexchange.com_en_all_*.zim"
            - "unix.stackexchange.com_en_all_*.zim"
          dest_dir: zims
```

Selection behavior:
- newest match wins per glob, based on the last-modified timestamp parsed from the index listing
- unchanged files are skipped using version state
- if you need a local frozen index for repeatable runs, set `index_html_file`

See `docs/plugins/file_repo_latest.md` for full behavior and edge cases.

## Practical workflow: retain PDFs from one listing page

Use `page_file_links` when one HTML page contains direct links to downloadable files and
you want additive, per-file retention instead of a full site crawl or a "latest per glob"
selection.

Example config:

```yaml
workspace_root: ./downloads
state_dir: ./.state
temp_dir: ./.state/tmp

workspaces:
  - name: arxiv-pdfs
    jobs:
      - page_file_links:
          name: selected-pdfs
          url: "https://example.com/papers/index.html"
          file_globs:
            - "paper-*.pdf"
            - "appendix-*.pdf"
          dest_dir: pdfs
          keep_versions: 2
```

Behavior:
- matches links by basename only after resolving relative URLs against the page URL
- downloads every matched file, not just one "latest" file per glob
- keeps per-file version history independently when versioning is enabled
- does not delete prior files just because a later page load no longer links them

See `docs/plugins/page_file_links.md` for the exact matching and retention semantics.

## Developer quick start (clone + test)

1. Clone and enter the repo.

```bash
git clone <repo-url>
cd wyrmcache
```

2. Install dependencies.

```bash
UV_CACHE_DIR=./.uv-cache uv sync
```

3. Run tests.

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest discover -s test
```

4. Run the app.

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m src --config quickstart.yaml
```

## OpenTelemetry (ready after wheel install)

```bash
uv run python -m src --config quickstart.yaml
```

Use `opentelemetry-instrument` as an extra wrapper when you want broader
third-party auto-instrumentation:

```bash
UV_CACHE_DIR=./.uv-cache uv run opentelemetry-instrument python -m src --config quickstart.yaml
```

Full setup and env vars: [docs/OTEL.md](docs/OTEL.md)

For cron jobs backed by a config repo that carries its own `mise.toml`, use:

```bash
zsh scripts/run-wyrmcache-cron.zsh --config /path/to/config.yaml --run
```

## Where to go deeper

- Full config reference: [CONFIG.md](CONFIG.md)
- Config scope rules and exceptions: [docs/SCOPES.md](docs/SCOPES.md)
- Plugin docs index: [docs/plugins/README.md](docs/plugins/README.md)
- Additional runnable examples: `test/configs/`
- Release + CI workflows: `.github/workflows/`

## Manpage sources

- Canonical manpage sources are Markdown files in `docs/man/*.md`.
- Release generation writes `docs/man/wyrmcache.1` and `docs/man/wyrmcache-config.5` from those Markdown files.
