# Repository Guidelines

## Project Structure & Module Organization

- Repository root contains runtime code in `src/`, test code in `test/`, scripts in `scripts/`, and release/planning docs in `docs/`.
- Plugin implementations live under `src/plugins/`.
- Integration-style config fixtures live under `test/configs/`.
- `mise.toml` is used for tool version management; keep tool declarations centralized there.

## Build, Test, and Development Commands

- Install dependencies with `uv sync`.
- Run the app with `uv run python -m src --config config.yaml`.
- Run default tests with `make test`.
- Run full release gate checks with `make test-all` and `make release-check-clean`.
- If you use mise locally, run `mise install` to sync tool versions with `mise.toml`.

## Coding Style & Naming Conventions

- No language-specific style rules are established.
- When introducing a language, add formatter and linter configuration at the repo root (for example, `.editorconfig`, `prettier`, or `ruff`) and document indentation (2 vs 4 spaces), line length, and naming patterns.
- Keep file and directory names lowercase with hyphens (e.g., `data-loader/`) unless the chosen ecosystem has stronger conventions.

## Coding Preferences Observed

- Prefer guard clauses with explicit errors over deep nesting.
- Favor standard library tooling and minimal dependencies.
- Keep helpers small and focused; prefer readable control flow over cleverness.
- Treat runtime behavior as data flow first: jobs and resources move through queue-like transforms, with state updates represented as data.
- Keep orchestration mostly functional where practical: prefer pure helpers for normalization, interpolation, path resolution, and validation.
- Use atomic file operations and explicit temp/cleanup steps (`download_to_temp`, `atomic_replace`, release cleanup targets).
- Keep CLI error handling explicit: validate early, write failures to `stderr`, and return explicit non-zero exit codes.
- Default state-changing scripts to dry-run and require explicit destructive flags (for example `--no-dry-run --confirm-delete`).
- Keep plugin behavior composable via a small interface (`Plugin`, `PluginRegistry`, `ResourceListing`, `RemoteResource`).
- Prefer YAML config with strict top-level validation and env interpolation (`${VAR}` and `${VAR:-default}`).
- Preserve and extend scenario-based tests as the main contract for queue behavior and regression safety.
- Use `unittest` with direct assertions and descriptive test docstrings.

## Testing Guidelines

- No testing framework or coverage requirements are defined yet.
- Keep tests in `test/` and prefer `test_*.py` modules for unit and scenario tests.
- Keep config-driven integration checks in `test/*_test.py` wrappers and `test/configs/*.yaml`.
- Update this section with the exact test command and any fixtures setup steps.
- Tests should accomplish the goals specified in the scenarios to keep the program aligned with its intent.

## Commit & Pull Request Guidelines

- There is no Git history yet, so no established commit message convention.
- Use short, imperative commit subjects (e.g., "Add downloader CLI") and keep commits focused on a single change.
- For pull requests, include: a short description, testing notes (or "not run"), and links to any related issues.
- For release-readiness changes, include results of `make test-all` and `make release-check-clean`.

## Configuration & Security Notes

- Keep secrets and credentials out of the repo; use environment variables or a `.env` file that is excluded from version control.
- If you add configuration files, document required keys and defaults here.
