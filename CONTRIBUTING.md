# Contributing

## Scope

Wyrmcache is a Python CLI for keeping versioned local snapshots of remote content. Contributions should preserve the project bias toward explicit state, atomic file operations, and safe defaults for destructive behavior.

## Setup

```bash
uv venv
source .venv/bin/activate
uv sync
```

If `uv` cache permissions are awkward in your environment, keep the cache local:

```bash
UV_CACHE_DIR=./.uv-cache uv sync
```

## Run the project

Installed CLI:

```bash
wyrmcache --config config.yaml
```

Source checkout:

```bash
uv run python -m src --config config.yaml
```

The repository currently exposes its importable package as `src`. Prefer the installed `wyrmcache` command for ordinary use and `uv run python -m src` when working directly from the checkout.

## Test path

Smallest default verification:

```bash
make test
```

Full release-oriented verification:

```bash
make test-all
make release-check-clean
```

If you invoke `uv` directly, prefer:

```bash
UV_CACHE_DIR=./.uv-cache uv run python -m unittest discover -s test -t .
```

## Repo layout

- `src/`: runtime code
- `src/plugins/`: plugin implementations
- `test/`: unit and scenario tests
- `test/configs/`: config-driven integration fixtures
- `scripts/`: helper and release scripts
- `docs/`: user, design, and release documentation

## Safe workflow expectations

- Treat state-changing cleanup with care. Prefer ignore rules or file moves over deletion.
- Keep CLI state-changing behavior dry-run-first unless the surrounding subsystem already defines a different doctrine.
- Use relative paths in docs and code. Do not commit absolute machine-local paths.
- Update docs when user-facing behavior, packaging, or recovery expectations change.

## Where to inspect failures first

- CLI argument and top-level flow: `src/app.py`
- workspace execution and lockfiles: `src/workspace_runtime.py`
- state, manifests, finalize, and validation: `src/core.py`
- plugin-specific behavior: `src/plugins/`
- config normalization and validation: `src/config_loader.py`, `src/config_check.py`

For persisted data ownership, backup, restore, and validation flows, see [docs/data-continuity.md](docs/data-continuity.md).
