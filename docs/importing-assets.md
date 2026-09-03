# Importing Assets

Use `--import-assets` to seed a workspace from files you already have on disk,
instead of downloading them from the network.

This is useful when:

- you already downloaded the files outside `wyrmcache`
- you are migrating an existing cache into a workspace
- you want the workspace state, manifests, and promotion flow to reflect local
  files you trust

## What Importing Assets Does

`--import-assets WORKSPACE SOURCE_DIR` scans a directory of local files, or
treats a single file path as one candidate, and asks import-capable jobs in the
target workspace to classify those files as if they came from their normal
remote source.

Successful imports reuse the normal finalize path. That means they:

- land at the same workspace-relative paths as normal runs
- write the same manifests
- update the same plugin state and version keys
- participate in the same workspace promotion checks

The import path is job-aware, not source-tree-aware. `wyrmcache` decides where a
matched file belongs based on the target job, not on the original source
directory layout.

## Dry-Run Preview

`--import-assets` is dry-run by default.

Example:

```bash
uv run python -m src --config config.yaml --import-assets stackexchange-zims ~/Downloads
```

The preview:

- groups matches by job
- shows which local file would seed which workspace-relative target
- does not write state, manifests, or workspace epochs

Review that output before approving the import.

## Executing The Import

Add `--yes` to turn the preview into a real import:

```bash
uv run python -m src --config config.yaml --import-assets stackexchange-zims ~/Downloads --yes
```

Without `--yes`, no state-changing work is performed.

## Optional Source Deletion

If you want to remove matched source files after a successful import, add
`--post-import-delete` together with `--yes`:

```bash
uv run python -m src --config config.yaml --import-assets stackexchange-zims ~/Downloads --yes --post-import-delete
```

This cleanup is intentionally conservative:

- it only applies after an approved import
- it only removes successfully imported source files
- it only runs after the import has been promoted successfully

## How Matching Works

Import planning is driven by the jobs in the selected workspace.

- `file_repo_latest` matches local filenames against `file_globs`
- `github_release` matches local filenames against `asset_regex`
- other job types are currently ignored for import planning

The same local file can be considered by multiple import-capable jobs. If a job
cannot classify any files, it is simply absent from the preview.

`SOURCE_DIR` may be:

- a directory to scan for candidate files
- a single file path

## Supported Job Types

Current local import support covers:

- `file_repo_latest`
- `github_release`

See the plugin-specific docs for matcher details:

- [file_repo_latest](plugins/file_repo_latest.md)
- [github_release](plugins/github_release.md)

## Failure Modes And Limits

Importing assets is strict about ambiguous or unsupported cases.

- If the workspace does not exist, the command fails.
- If `SOURCE_DIR` does not exist, the command fails.
- If the workspace has no import-capable jobs, the command fails.
- If multiple local files map to one import target for a job, planning fails as
  ambiguous.
- Unsupported job types are ignored; they do not participate in import
  planning.

Current limits:

- only `file_repo_latest` and `github_release` can classify local files
- filename matching is selector-based
- source subdirectories are not preserved unless the selected job would
  normally produce them
- the importer does not prompt for tie-breaking

## Examples

Preview a directory import:

```bash
uv run python -m src --config config.yaml --import-assets stackexchange-zims ~/Downloads
```

Approve the directory import:

```bash
uv run python -m src --config config.yaml --import-assets stackexchange-zims ~/Downloads --yes
```

Approve the import and delete matched source files after a successful promotion:

```bash
uv run python -m src --config config.yaml --import-assets stackexchange-zims ~/Downloads --yes --post-import-delete
```

Import a single file:

```bash
uv run python -m src --config config.yaml --import-assets stackexchange-zims ~/Downloads/app.zip --yes
```

## Related Docs

- [Config Reference](../CONFIG.md)
- [README](../README.md)
- [file_repo_latest plugin](plugins/file_repo_latest.md)
- [github_release plugin](plugins/github_release.md)
