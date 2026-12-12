# Changelog

All notable changes to this project will be documented in this file.

The format is based on Keep a Changelog and this project follows Semantic Versioning.

## [Unreleased]

## [0.4.9] - 2026-12-11

### Changed
- Document the macOS/ExFAT hidden-asset issue, the non-dot temporary filename requirement, and the regression test's scope.

## [0.4.8] - 2026-12-10

### Fixed
- Use non-dot temporary download filenames so ExFAT copy fallback does not carry a hidden flag onto finalized assets.

## [0.4.7] - 2026-12-10

### Added
- Executable YAML configs using a `#!/usr/bin/env wyrmcache` shebang and a positional config path.
- Top-level YAML equivalents for CLI execution and display options, with explicit CLI values taking precedence.
- Negative boolean CLI flags to override enabled YAML options.

### Changed
- Reconciled OpenTelemetry docs with bundled runtime dependencies.
- Reworked README quickstart order so source-checkout usage is the smallest visible first-success path while keeping wheel usage documented.
- Added contributor and data continuity documentation.

### Fixed
- Ignored generated TLC state output and common macOS Finder residue in the repo worktree.

## [0.4.5] - 2026-03-02

### Added
- MIT license (`LICENSE`).
- Expanded package metadata in `pyproject.toml`.
- GitHub Actions workflow to run `make test-all` on push and pull request.
- Release documentation in `RELEASE.md`.
- Workspace-level free-space admission guard that skips a workspace before jobs start when estimated writes will not fit.
- Global `workspace_min_free_space` config option to skip workspaces when relevant filesystems fall below a minimum free-space floor.
- Workspace skip notifications for free-space admission failures.
- Remote size hints for `github_release` assets from GitHub API metadata.
- Remote size hints for `curl` downloads from `Content-Length` headers when available.
- Documentation covering workspace free-space guard behavior and its estimation limits.

### Fixed
- Free-space preflight now tolerates mocked plugins used in tests.

## [0.4.4] - 2026-03-01

### Added
- `--version` flag to print the installed `wyrmcache` version and exit.
- CLI help now includes the current package version in the top-level description.

## [0.4.3] - 2026-02-28

### Added
- `--workspace WORKSPACE` flag to limit a run to a single named workspace; exits with an error if the name is not found in the config.
- `docs/importing-assets.md`: guide covering the `--import-assets` workflow, supported job types, dry-run vs. execute modes, and cleanup behavior.
- `scripts/run-wyrmcache-cron.zsh`: cron wrapper that locates `mise.toml` upward from the config path, runs `mise exec -- wyrmcache`, logs to `<config-repo>/logs`, and defaults to dry-run unless `--run` is passed.

## [0.4.2] - 2026-03-01

### Fixed
- Authenticate `github_release` asset downloads with `GITHUB_TOKEN` when GitHub provides an asset API URL, so private release assets download reliably.
- Install the OpenTelemetry SDK configurator during plain `wyrmcache` runs so wheel-installed CLI executions emit traces without requiring `opentelemetry-instrument`.

## [0.3.2] - 2026-02-28

### Fixed
- Fail fast before any workspace processing when configured `copy` or `move` destinations are unavailable.
- Treat unsupported hard links on filesystems such as exFAT as a copy fallback during non-overwrite finalize.

## [0.3.1] - 2026-02-28

### Added
- `file_repo_latest` plugin for selecting and downloading the newest matching files from HTML index listings such as Kiwix repository pages.
- Config reference and plugin registration for `file_repo_latest`.
- Scenario coverage for latest-per-glob selection, no-match handling, missing timestamp skips, and snapshot-backed index parsing.

## [0.3.0] - 2026-02-27

### Changed
- Adopt keyed job syntax for all job declarations.
- Move `copy` and `move` into stateless core actions instead of plugins.
- Add `git_shallow_clone` for tracked shallow working-tree syncs.
- Strengthen file action safety checks for absolute destinations, root creation, and permission handling.
- Expand runtime structure, subprocess abstraction, and documentation for the new job model.

## [0.1.0] - 2026-02-24

### Added
- Initial public release of Wyrmcache.
