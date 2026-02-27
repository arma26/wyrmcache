# Release Guide

This document defines the minimum steps to cut a public release safely.

## Preconditions

- Working tree is clean in `jj status`.
- CI (`.github/workflows/test-all.yml`) is green on `main`.
- `CHANGELOG.md` includes release notes for the target version.
- Version in `pyproject.toml` matches the intended release tag.

## Release Steps

1. Run local verification:
   ```bash
   make test-all
   make release-check-clean
   ```
2. Build distribution artifacts for publish (this recreates `dist/` after cleanup):
   ```bash
   uv run --with pypandoc-binary python scripts/generate_manpages.py
   uv run --with build python -m build --sdist --wheel
   ```
3. Validate package metadata and artifacts:
   ```bash
   uv run --with twine python -m twine check dist/*
   python scripts/check_wheel_manpages.py
   ```
4. Create and push a version tag:
   ```bash
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```
5. Publish artifacts:
   ```bash
   uv run --with twine python -m twine upload dist/*
   ```
6. Create a GitHub release for `vX.Y.Z` and paste release notes from `CHANGELOG.md`.

## Post-Release

- Bump `pyproject.toml` to next development version.
- Add a new `## [Unreleased]` section at the top of `CHANGELOG.md`.
- Remove release artifacts from the working tree:
  ```bash
  make release-clean
  ```
