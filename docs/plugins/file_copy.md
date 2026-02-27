# file_copy plugin

Copies matched files from a local source directory into the job output directory.

## Use cases

- Copy docs from a checked-out repo into a Dropbox-synced folder.
- Copy only selected artifact types using include/exclude globs.
- Run safe preflight validation before any writes.

## Required fields

- `plugin: file_copy`
- `source_dir`: source directory to read files from.
  - Absolute path is used directly.
  - Relative path is resolved from the job `output_dir` (useful for chained jobs).
- `cwd`: accepted for config consistency but not used by file copy operations.

## Optional fields

- `include`: string or list of glob patterns. Default: `["**/*"]`.
- `exclude`: string or list of glob patterns. Default: `[]`.
- `dest_dir`: destination prefix under `output_dir`. Default: `"."`.
- `dry_run`: boolean. Default: `false`.
  - Validates and plans only. No files are written.
- `protect_destination`: boolean. Default: `true` (or `false` if overwrite is enabled).
  - If true, fails when destination file already exists.
- `overwrite_destination`: boolean. Default: `false`.
- `overwrite`: alias for `overwrite_destination`.
- `sync_mode`: `present` (default) or `mirror`.
- `mirror_delete`: boolean. Default: `false`.
  - Required for mirror runs that need destination deletes.
- `max_deletes`: optional non-negative integer guard for mirror deletes.
- `link_policy`: `reject` (default) or `follow`.
  - `allow_symlinks: true` remains supported and maps to `link_policy: follow`.
- `transfer_mode`: `copy` (default) or `hardlink`.
  - `hardlink` is rejected for `file_copy` (supported on `file_move` only).
- `metadata_policy`: `preserve` (default) or `minimal`.
- `use_rsync`: boolean. Default: `true`.
  - Uses `rsync` when available.
  - Falls back to `cp`, then Python copy.
- `rsync_args`: string or list of extra rsync arguments when rsync is used.

## Safety model

Preflight checks run before transfer:

- source dir exists, is a directory, and is readable/executable
- each selected source exists, is a regular file, and is readable
- destination parent path is writable/executable
- destination overwrite policy is enforced

Writes use staged temp files and atomic finalize in core.

## OTel

Adds timing attributes under each download span:

- `plugin.timing.preflight.*`
- `plugin.timing.transfer.*`

## Edge cases

- If include globs match no files:
  - no resources are processed (job reports no resources).
- Symlinks are ignored unless link policy follows symlinks.
- Relative `source_dir` is resolved from the job `output_dir`, not from process cwd.
- `sync_mode: mirror` only deletes files that are both under `dest_dir` and match include/exclude scope.

## Incompatible or conflicting options

- `overwrite_destination: true` with `protect_destination: true` is invalid.
- `sync_mode: mirror` with planned deletes requires `mirror_delete: true`.
- `max_deletes` aborts run if planned deletes exceed threshold.
- `transfer_mode: hardlink` is not allowed for `file_copy`.
- `output: false` is not useful with `file_copy`.
  - `output: false` is for command-only jobs and bypasses plugin resource processing.
- `dry_run: true` means no files are copied even when matches exist.
