# move core action

Moves matched files from a local source directory into the destination tree.

`move` uses copy-to-temp + atomic finalize for destination, then removes source
only after destination finalize succeeds.

## Use cases

- Move completed build artifacts into a synced folder.
- Drain a staging directory safely without partial destination writes.

## Required fields

- `move:`
  - Nested job config mapping.
- `source_dir`: source directory to read files from.
  - Absolute path is used directly.
  - Relative path is resolved from the job `output_dir`.
- `cwd`: accepted for config consistency but not used by file move operations.

## Optional fields

Same as `copy` (including `rsync_args`, mirror options, and metadata/link policy):

- `include`, `exclude`
- `dest_dir`
- `create_dest_dir`
- `file_mode`
- `dir_mode`
- `dry_run`
- `protect_destination`
- `overwrite_destination` / `overwrite`
- `allow_symlinks`
- `use_rsync`

## Safety model

1. Preflight validate source and destination permissions/paths.
2. Copy source file into temp path.
3. Atomically finalize destination.
4. Remove source via atomic rename+unlink cleanup.

If step 3 fails, source file is not removed.

## OTel

Adds timing attributes under each download span:

- `plugin.timing.preflight.*`
- `plugin.timing.transfer.*`
- `plugin.timing.cleanup.*`

## Edge cases

- `dry_run: true` performs validation only. Source files are not removed.
- If source file disappears between listing and finalize cleanup, cleanup is skipped.
- Symlink handling follows `allow_symlinks`.
- `transfer_mode: hardlink` is supported for `move`.

## Incompatible or conflicting options

- `overwrite_destination: true` with `protect_destination: true` is invalid.
- `sync_mode: mirror` with planned deletes requires `mirror_delete: true`.
- `max_deletes` aborts run if planned deletes exceed threshold.
- `output: false` is not useful with `move` (action phase is bypassed).
- `dry_run: true` means nothing is moved, only validated/planned.
