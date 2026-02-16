# Repository Guidelines

## Project Structure & Module Organization

- Repository root is minimal and currently contains only `readme` and `mise.toml`.
- Source code, tests, and assets are not yet defined. If you add them, prefer a conventional layout such as `src/`, `tests/`, and `assets/` to keep tooling and onboarding simple.
- `mise.toml` is used for tool version management; keep tool declarations centralized there.

## Build, Test, and Development Commands

- Install dependencies with `uv sync`.
- Run the app with `uv run python -m src --config config.yaml`.
- Run tests with `make test` (uses `uv run python -m unittest discover -s tests`).
- If you use mise locally, run `mise install` to sync tool versions with `mise.toml`.

## Coding Style & Naming Conventions

- No language-specific style rules are established.
- When introducing a language, add formatter and linter configuration at the repo root (for example, `.editorconfig`, `prettier`, or `ruff`) and document indentation (2 vs 4 spaces), line length, and naming patterns.
- Keep file and directory names lowercase with hyphens (e.g., `data-loader/`) unless the chosen ecosystem has stronger conventions.

## Coding Preferences Observed

- Prefer guard clauses with explicit errors over deep nesting.
- Favor standard library tooling and minimal dependencies.
- Keep helpers small and focused; prefer readable control flow over cleverness.
- Use atomic file operations and explicit temp/cleanup steps.
- Use `unittest` with direct assertions and descriptive test docstrings.

## Testing Guidelines

- No testing framework or coverage requirements are defined yet.
- If you introduce tests, keep them in `tests/` (or the language-standard location) and follow a clear naming pattern such as `*_test` or `*.spec.*`.
- Update this section with the exact test command and any fixtures setup steps.
- Tests should accomplish the goals specified in the scenarios to keep the program aligned with its intent.

## Commit & Pull Request Guidelines

- There is no Git history yet, so no established commit message convention.
- Use short, imperative commit subjects (e.g., "Add downloader CLI") and keep commits focused on a single change.
- For pull requests, include: a short description, testing notes (or "not run"), and links to any related issues.

## Configuration & Security Notes

- Keep secrets and credentials out of the repo; use environment variables or a `.env` file that is excluded from version control.
- If you add configuration files, document required keys and defaults here.
