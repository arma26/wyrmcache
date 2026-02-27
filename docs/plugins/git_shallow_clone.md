# git_shallow_clone plugin

Tracks a Git remote and keeps a shallow working tree updated locally.

Use this when you want actual files (for example docs) to exist on disk after each run.

## Required fields

- `plugin: git_shallow_clone`
- `url`
- `dest` (relative path)

## Optional fields

- `depth` (positive int, default `1`)
- `ref` (string, default `HEAD`): branch/tag/ref to track.
- `clean` (bool, default `true`): run `git clean -fdx` after reset.
- `env`: environment variables for git subprocesses.
- `cwd`: working directory for git subprocesses. Absolute path, or relative to job `output_dir`.

## Behavior

- Computes remote version with `git ls-remote <url> <ref>`.
- First run:
  - clones a shallow working tree to destination (`git clone --depth <N> ...`).
- Later runs:
  - fetches shallow updates and hard-resets to fetched head.
  - optional clean step removes local untracked files.
- Writes `.clone-status` marker used by core version tracking.

## OTel

- `plugin.timing.ls_remote.*`
- `plugin.timing.clone.*` on first run
- `plugin.timing.fetch.*`
- `plugin.timing.reset.*`
- `plugin.timing.clean.*` when enabled

## Edge cases

- Destination is required and must be relative.
- `depth` must be a positive integer.
- If `git ls-remote` returns no SHA for the requested ref, the job fails.

## Incompatible or conflicting options

- Absolute `dest` is rejected.
- `output: false` bypasses plugin transfer logic.
