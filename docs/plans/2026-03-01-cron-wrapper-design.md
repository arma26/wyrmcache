# Cron Wrapper Design

## Goal
Add a single script that a user can invoke from `cron` when their configuration
repo contains both a `mise.toml` and a Wyrmcache config file. The script should
run `wyrmcache` through `mise`, load that repo's managed environment, default to
dry-run behavior, and write deterministic logs suitable for unattended runs.

## Scope
- One reusable wrapper script stored in this repo under `scripts/`.
- The script is generic across config repos, not hardcoded to this source repo.
- The script determines its config-repo root from the config path it is given.
- The script requires that config repo to contain a `mise.toml`.
- The script runs `mise exec -- wyrmcache --config <path>`.
- The script writes stdout/stderr logs to a configurable log directory.
- The script defaults to dry-run and requires an explicit flag before stateful
  runs.

## Non-Goals
- Searching upward indefinitely for config or `mise.toml`.
- Managing cron installation for the user.
- Rotating or pruning old log files.
- Validating exporter backends or Honeycomb delivery.
- Wrapping arbitrary commands beyond `wyrmcache`.

## Interface
Proposed CLI:

```text
scripts/run-wyrmcache-cron.zsh --config /path/to/config.yaml [--log-dir /path] [--run]
```

Behavior:
- `--config` is required and may be absolute or relative.
- `--log-dir` is optional; default is `<config_repo>/logs`.
- Dry-run is the default. The script only appends `--yes` when `--run` is
  provided.
- The script exits non-zero with a clear error if:
  - the config file does not exist
  - the config repo cannot be derived
  - `mise.toml` is missing in that repo
  - `mise` cannot be found

## Repo Detection
- Resolve the config path to an absolute path.
- Treat the parent directory of the config file as the starting point.
- Walk upward until finding the nearest `mise.toml`.
- Use that directory as the execution root.

Rationale:
- This keeps the wrapper generic across config repos while remaining
  deterministic.
- It matches the user's stated model: "if someone created a repo where their
  config lives and a mise file is in that dir, sounds good."

## Logging
- Ensure the log directory exists before execution.
- Use one stdout log and one stderr log:
  - `wyrmcache-cron.stdout.log`
  - `wyrmcache-cron.stderr.log`
- Prefix each run with a UTC timestamp and the resolved command.

## Dry-Run Model
- Default mode is non-destructive.
- The wrapper does not invent extra preview behavior; it simply avoids adding
  `--yes` unless `--run` is supplied.
- This aligns with the repo rule that CLI commands mutating external state must
  support dry-run and default to it.

## Error Handling
- Use guard clauses and explicit messages.
- `set -euo pipefail`.
- Fail before invoking `mise` when inputs are invalid.
- Preserve the underlying `wyrmcache` exit code.

## Testing
- Unit-style shell invocation tests that verify:
  - missing `--config` fails
  - missing config file fails
  - missing `mise.toml` fails
  - default execution omits `--yes`
  - `--run` includes `--yes`
  - `--log-dir` is respected

## Documentation
- Add usage docs to `README.md`.
- Mention the cron wrapper in `docs/OTEL.md` because it is the recommended path
  for traced scheduled runs using `mise`-managed environment variables.
