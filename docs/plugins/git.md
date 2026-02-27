# git plugin

Mirrors a Git repository by default and supports optional shallow clones.

If you need an actual shallow working tree for downstream file operations, use
`git_shallow_clone` instead.

## Required fields

- `plugin: git`
- `url`
- `dest` (relative path)

## Optional fields

- `env`: environment variables for git subprocesses.
- `cwd`: working directory for git subprocesses. Absolute path, or relative to job `output_dir`.
- `shallow` (bool, default `false`): enable shallow mode.
- `depth` (positive int): shallow depth. If set, shallow mode is enabled automatically.

## Behavior

- Computes remote version from `git ls-remote`.
- On first run:
  - default mode: creates a mirror clone at destination (`git clone --mirror`).
  - shallow mode: creates a bare shallow clone (`git clone --bare --depth <N> --no-single-branch`).
- On later runs:
  - default mode: runs `git -C <repo> remote update --prune`.
  - shallow mode: runs `git -C <repo> fetch --prune --tags --force --depth <N> origin`.
- Writes `.mirror-status` marker content used by core version tracking.

## OTel

- `plugin.timing.ls_remote.*`
- `plugin.timing.clone.*` or `plugin.timing.update.*`

## Edge cases

- Destination is required and must be relative.
- If destination repo dir exists but is invalid/corrupt (missing HEAD), plugin removes and reclones.
- Authentication and network errors bubble from git stderr.
- `depth` must be a positive integer when provided.

## Incompatible or conflicting options

- Absolute `dest` is rejected.
- `output: false` bypasses plugin transfer logic.
