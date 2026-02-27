# copy core action

Copies matched files from a local source directory into the destination tree.
Unlike external plugins, `copy` is a built-in stateless side-effect job.

## Use cases

- Copy docs from a checked-out repo into a Dropbox-synced folder.
- Copy only selected artifact types using include/exclude globs.
- Run safe preflight validation before any writes.

## Required fields

- `copy:`
  - Nested job config mapping.
- `source_dir`: source directory to read files from.
  - Absolute path is used directly.
  - Relative path is resolved from the job `output_dir` (useful for chained jobs).
- `cwd`: accepted for config consistency but not used by file copy operations.

## Optional fields

- `include`: string or list of glob patterns. Default: `["**/*"]`.
- `exclude`: string or list of glob patterns. Default: `[]`.
- `dest_dir`: destination prefix. Default: `"."`.
  - Relative value: resolved under `output_dir`.
  - Absolute value: writes directly to that absolute path.
- `create_dest_dir`: boolean. Default: `false`.
  - If true, creates the declared destination root when it is missing.
  - For absolute `dest_dir`, only that exact destination root may be created; its parent must already exist.
- `file_mode`: optional octal string or integer mode for destination files, for example `"0644"`.
  - Applied to files this job creates or overwrites.
- `dir_mode`: optional octal string or integer mode for destination directories, for example `"0755"`.
  - Applied when this job creates the destination root.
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
- `hardlink` is rejected for `copy` (supported on `move` only).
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
- destination root creation is opt-in and limited to the declared root only
- file and directory mode values are validated before any writes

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
  - For absolute `dest_dir`, mirror deletes are scoped to that absolute destination tree.

## Incompatible or conflicting options

- `overwrite_destination: true` with `protect_destination: true` is invalid.
- `sync_mode: mirror` with planned deletes requires `mirror_delete: true`.
- `max_deletes` aborts run if planned deletes exceed threshold.
- `transfer_mode: hardlink` is not allowed for `copy`.
- `output: false` is not useful with `copy`.
- `output: false` is for command-only jobs and bypasses action processing.
- `dry_run: true` means no files are copied even when matches exist.
