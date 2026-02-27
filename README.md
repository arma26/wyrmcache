# Wyrmcache

Wyrmcache pulls files from the internet and keeps versioned, local snapshots so you can keep working when upstream links change, disappear, or rate-limit.

## Why this is useful

- Keep offline copies of release assets and docs.
- Keep multiple versions so rollback is easy.
- Avoid repeated large downloads by importing existing files.
- Run jobs on a schedule and only keep new versions when outputs actually change.
- Mix sources with plugins: `curl`, `github_release`, `git`, `shell`, `wget_crawler`, `html_index_wget_tar`.

## Plugins at a glance

- `curl`: fetch files from direct URLs with change detection.
- `file_copy`: copy matched files from a local source tree into workspace outputs.
- `file_move`: move matched files from a local source tree (copy + atomic source cleanup).
- `github_release`: mirror release assets from GitHub repos.
- `git`: clone/pull repositories for offline source snapshots.
- `shell`: run commands and version their output as artifacts.
- `wget_crawler`: recursively mirror web content for offline browsing.
- `html_index_wget_tar`: pick newest matching index entry, download, and package selected outputs.

## 2-minute quick start (wheel)

1. Create and activate a virtual environment.

```bash
uv venv
source .venv/bin/activate
```

2. Install from a wheel.

```bash
uv pip install dist/wyrmcache-*.whl
```

Or install the latest release wheel directly:

```bash
mise run install-wheel
```

3. Create `quickstart.yaml`.

```bash
cat > quickstart.yaml <<'YAML'
workspace_root: ./downloads
state_dir: ./.state
temp_dir: ./.state/tmp
workspaces:
  - name: quickstart
    job_defaults:
      plugin: shell
    jobs:
      - name: now
        command: "date -u"
        version_command: "date -u +%s"
        dest: quickstart/now.txt
YAML
```

Shortcut:

```bash
mise run quickstart-config
```

4. Run it.

```bash
python -m src --config quickstart.yaml
```

5. Confirm files were created.

```bash
ls -R downloads/quickstart
```

6. Verify local manpages installed from wheel.

```bash
wyrmcache --man
wyrmcache --man-config
```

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

## Common next commands

```bash
# Run with debug logs printed for failed jobs
python -m src --config quickstart.yaml --debug-job-logs on-error

# Validate config
python -m src.config_check quickstart.yaml

# Seed a workspace from local files (useful for large files / API limits)
python -m src --config quickstart.yaml --import-assets quickstart ./seed-assets
```

## Practical workflow: git docs to Dropbox

Use a `git` job to mirror docs upstream, then `file_copy` with include/exclude globs
to copy only documentation files into your Dropbox-backed workspace path.
`file_copy` and `file_move` are safety-first: they preflight source/destination access,
protect existing destination files by default, and use `rsync` when available with
`cp`/Python fallback.

Key file plugin options:
- `dry_run: true` validates and reports without writing.
- `protect_destination: true` (default) refuses overwriting existing files.
- `overwrite_destination: true` allows atomic replacement of destination files.
- `sync_mode: mirror` enables destination reconciliation; pair with `mirror_delete: true`.
- `max_deletes` guards mirror delete volume.
- `link_policy: reject|follow` controls source symlink handling.
- `transfer_mode: copy|hardlink` controls transfer semantics (`hardlink` on `file_move` only).
- `metadata_policy: preserve|minimal` controls metadata copy behavior.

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
UV_CACHE_DIR=./.uv-cache uv run opentelemetry-instrument python -m src --config quickstart.yaml
```

Full setup and env vars: [docs/OTEL.md](docs/OTEL.md)

## Where to go deeper

- Full config reference: [CONFIG.md](CONFIG.md)
- Config scope rules and exceptions: [docs/SCOPES.md](docs/SCOPES.md)
- Plugin docs index: [docs/plugins/README.md](docs/plugins/README.md)
- Additional runnable examples: `test/configs/`
- Release + CI workflows: `.github/workflows/`

## Manpage sources

- Canonical manpage sources are Markdown files in `docs/man/*.md`.
- Release generation writes `docs/man/wyrmcache.1` and `docs/man/wyrmcache-config.5` from those Markdown files.
