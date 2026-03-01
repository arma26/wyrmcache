# Importing Assets Guide Design

## Goal

Create a single primary document for seeding workspaces from local files with
`--import-assets`, while keeping shorter, context-specific notes in the existing
reference docs.

## Problem

The current import documentation is split across `README.md`, `CONFIG.md`, and
plugin docs. That is enough to discover the feature, but it is not a good
primary source. Users have to assemble the workflow from multiple places, and
those places mix general import behavior with document-local details.

## Decision

Add `docs/importing-assets.md` as the canonical guide for the feature.

Other docs will:

- keep a short description of the feature in their own context
- retain document-specific details and caveats
- link to `docs/importing-assets.md` for the full workflow and behavior

## Scope

The new guide should cover:

- what `--import-assets` does
- when to use it instead of a normal run
- dry-run behavior
- approval with `--yes`
- optional cleanup with `--post-import-delete`
- single-file versus directory sources
- job-aware matching behavior
- supported job types
- ambiguity and unsupported-job behavior
- state, manifest, and promotion side effects
- concrete examples

The existing docs should keep:

- CLI flag semantics in `CONFIG.md`
- quickstart-oriented usage in `README.md`
- matcher-specific import behavior in plugin docs

## Structure

New guide:

- `What Importing Assets Does`
- `When To Use It`
- `Dry-Run Preview`
- `Executing The Import`
- `Optional Source Deletion`
- `How Job-Aware Matching Works`
- `Supported Job Types`
- `Failure Modes And Limits`
- `Examples`

Cross-reference updates:

- `README.md` links to the guide from the quickstart command section and the
  import feature summary
- `CONFIG.md` links to the guide from the CLI flag and local import sections
- `docs/plugins/file_repo_latest.md` links to the guide while keeping
  `file_globs`-specific import notes
- `docs/plugins/github_release.md` links to the guide while keeping
  `asset_regex`-specific import notes

## Writing Constraints

- Avoid repeating the full workflow in multiple files
- Keep commands aligned with the actual CLI
- Make dry-run and destructive behavior explicit
- Use the new guide as the only place with the end-to-end explanation

## Validation

- Check that links resolve
- Check that examples use the actual `python -m src ... --import-assets ...`
  interface
- Check that existing docs still describe their own idiosyncrasies rather than
  becoming empty link stubs
