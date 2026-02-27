# shell plugin

Runs shell commands and stores stdout as versioned artifacts.

## Required fields

- `plugin: shell`
- `command`
- `dest` (relative path)

## Optional fields

- `version_command`: command used to compute remote version hash.
  - If omitted, remote version may be `None` and content comparison drives update behavior.
- `env`: environment variables for subprocess.
- `cwd`: working directory for shell subprocesses. Absolute path, or relative to job `output_dir`.

## Behavior

- Executes `version_command` (if set), hashes stdout as remote version.
- Executes `command`, writes stdout bytes to output artifact.
- Stderr and stdout are appended to job logs.

## OTel

- `plugin.timing.version_command.*` when version command is used.
- `plugin.timing.command.*`

## Edge cases

- `version_command` non-zero exit fails the job.
- `command` non-zero exit fails the job.
- Absolute `dest` is rejected.

## Incompatible or conflicting options

- `dest` must be relative.
- `output: false` can be used for pure command execution, but then plugin list/fetch path is bypassed by core command-only mode.

