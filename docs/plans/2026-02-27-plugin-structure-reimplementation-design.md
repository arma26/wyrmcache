# Plugin Structure Reimplementation Design

## Goal

Reimplement the recent plugin-heavy changes with a cleaner, more consistent internal structure by extracting shared cross-plugin patterns first, then applying plugin-specific refinements in small, test-driven slices.

## Scope

In scope:
- Internal structure cleanup across plugin execution paths.
- Shared helpers for repeated behavior (job setup, subprocess command/timing/logging, consistent failure surfaces).
- Incremental plugin-by-plugin refactors without dropping current features.
- Test and docs alignment per plugin slice.

Out of scope:
- New external features unrelated to plugin consistency.
- Large config-model redesign beyond what is required for structural consistency.
- Rewriting stable CI-only fixes that are already narrowly correct.

## Current Pain Points

- Repeated job execution and logging patterns across multiple plugins.
- Inconsistent error text and timing/telemetry attributes.
- Mixed concerns in workspace/job orchestration code paths.
- Large, multi-concern commits make regressions harder to isolate.

## Desired Architecture

1. Shared plugin execution primitives
- Centralize repeated subprocess and timing instrumentation behavior.
- Standardize log append, command logging, and timeout/error shape.

2. Clear orchestration boundaries
- Workspace orchestration should decide sequencing/gating/retries.
- Plugins should focus on resource listing/fetch and plugin-local validation.

3. Explicit contracts
- One consistent job setup path (cwd/env/temp/logs).
- One consistent way to mark updated/skipped/changed for result accounting.

4. Incremental migration
- Migrate plugins one at a time with direct unit coverage.
- Keep behavior parity unless a safety fix is explicitly documented.

## Cross-Cutting Rules

- TDD for each refactor slice.
- Small commits per plugin or shared helper.
- Verification evidence before completion claims.
- Preserve wheel-first docs/install assumptions.

## Plugin Refactor Order

1. file_copy / file_move (largest safety surface)
2. curl
3. git
4. github_release
5. wget_crawler and html_index_wget_tar
6. shell

Rationale: start with highest operational risk and highest code duplication impact.

## Risks And Mitigations

- Risk: hidden behavior drift during extraction.
  - Mitigation: lock behavior with targeted tests before moving code.

- Risk: over-abstraction.
  - Mitigation: only extract repeated patterns used by at least 2 plugins.

- Risk: test runtime growth.
  - Mitigation: run narrow plugin slices first, then aggregate suite.

## Success Criteria

- Shared helper layer reduces duplicated subprocess/timing logic across plugins.
- Plugin files become smaller and more focused on plugin-specific semantics.
- Existing scenarios remain green.
- New tests cover shared helper contract and plugin migration edges.
- Docs clearly reflect any intentional behavior normalization.
