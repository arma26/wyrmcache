# Design: Workspace Free Space Guard

## Goal

Add a workspace-level free space admission check so a workspace is skipped before jobs start when disk space is insufficient. The check must be non-fatal to the overall run, send a notification, and document the limitations of estimating required space from remote metadata.

## Why

Large downloads can fail late with `ENOSPC` after writing into the temp workspace. That wastes time, can leave partial artifacts, and creates noisy failures. The desired behavior is stricter and simpler: if a workspace is unlikely to fit, skip the workspace and continue to the next one.

## Current State

- Workspaces run jobs out of a staging area under `temp_dir/<workspace>`.
- Downloads materialize into a temp file under a job temp root and then move into the staged workspace.
- A completed workspace is later promoted into `workspace_root/<workspace>/...`.
- There is no current free-space preflight for workspaces or resources.
- Some plugins expose remote metadata that can provide size estimates, but the runtime does not model that as a common capability today.

## Requirements

- Perform a preflight for each workspace before any job in that workspace starts.
- Skip the whole workspace if the estimated writes cannot fit.
- Continue processing later workspaces after a skip.
- Add a global config option to skip a workspace if any relevant filesystem has less than `X` free space.
- Send a single workspace-level notification when a workspace is skipped for free-space reasons.
- Document the limitations of estimating required space and destination availability.

## Non-Goals

- Reserving space at the operating-system level.
- Guaranteeing success after preflight.
- Adding per-workspace free-space thresholds in the first pass.
- Adding per-resource partial execution once a workspace fails preflight.

## Proposed Configuration

Add one optional global config key:

- `workspace_min_free_space`

Accepted formats:

- integer bytes
- human-readable binary sizes such as `10GiB`, `500MiB`, `2TiB`

Behavior:

- If omitted, no minimum free-space floor is enforced.
- If provided, every relevant filesystem for a workspace must have at least that much free space available or the workspace is skipped.

## Relevant Filesystems

The guard should not inspect every path in the config. It should inspect the filesystems that can receive bytes for the workspace:

- temp download filesystem under `temp_dir/<workspace>/.tmp/...`
- staged workspace filesystem under `temp_dir/<workspace>/...`
- final promoted workspace filesystem under `workspace_root/<workspace>/...`

Multiple paths may resolve to the same filesystem. The implementation should aggregate by filesystem identity rather than by raw path string to avoid double-counting available space checks.

## Size Estimation Model

The preflight needs an estimated byte count for the workspace. That estimate is best-effort and comes from plugin-specific metadata gathered during listing or lightweight probes.

Examples:

- `github_release`: use release asset metadata size when available from the GitHub API
- `curl`: use HTTP headers such as `Content-Length` when available
- `file_repo_latest`: use HTTP headers when available, or curl header inspection where that plugin already uses curl
- `page_file_links`: same class of HTTP metadata as direct file downloads
- plugins that produce local or synthetic artifacts may estimate based on existing local inputs when meaningful
- plugins with no credible estimate remain unknown-size

The runtime should compute:

- total estimated bytes per workspace
- estimated bytes per relevant filesystem
- whether any part of the workspace has unknown-size resources

## Admission Policy

Before running a workspace:

1. Discover the workspace jobs and candidate resources as usual.
2. Collect size estimates for resources where possible.
3. Map expected writes to the relevant filesystems.
4. Compare the estimates and configured threshold against current free space.

Skip the entire workspace when any of these conditions is true:

- available free bytes on a relevant filesystem are less than the workspace's estimated required bytes for that filesystem
- available free bytes on a relevant filesystem are less than `workspace_min_free_space`
- the workspace contains unknown-size resources and the strict estimation policy is enabled

For the first pass, use strict handling for unknown-size resources. A workspace that cannot be estimated reliably should be skipped rather than allowed through under false confidence.

## Execution Model

Add a workspace preflight step before `_execute_workspace_jobs`.

High-level flow:

1. Resolve workspace paths and determine filesystem identities.
2. Build job configs for the workspace using the existing staging layout.
3. Ask the runtime/plugins for resource listings and size hints without performing downloads.
4. Aggregate estimates by filesystem.
5. Decide whether to admit or skip the workspace.
6. If skipped:
   - print a workspace-level error
   - enqueue one notification
   - count the workspace as skipped
   - continue to the next workspace
7. If admitted:
   - run jobs normally

The runtime may still perform a cheap re-check immediately before workspace promotion, but admission happens only once at workspace scope in this design.

## Data Model Changes

Introduce a small planning structure for preflight, for example:

- `WorkspaceSpaceEstimate`
  - `filesystem_key`
  - `display_path`
  - `required_bytes`
  - `free_bytes`
  - `min_free_bytes`
  - `contributors`
- `ResourceSpaceHint`
  - `resource_key`
  - `relative_path`
  - `expected_bytes`
  - `source`
  - `known_size`
- `WorkspaceAdmissionResult`
  - `admitted`
  - `reason`
  - `limiting_filesystems`
  - `has_unknown_sizes`

The exact type names can change, but the runtime needs an explicit result object instead of ad hoc tuples so reporting and notifications stay readable.

## Plugin Capability Shape

Add an optional plugin hook for space estimation. The runtime should not force every plugin to implement it immediately, but it needs a standard interface.

Candidate interface:

- plugin returns `ResourceListing` as today
- each `RemoteResource.meta` may optionally include `expected_bytes`
- plugins may populate that field during `list_resources` using metadata-only requests

This keeps the first pass minimally invasive:

- no new top-level plugin method is required
- existing listing paths remain the place to gather remote metadata
- the runtime only needs to consume `resource.meta["expected_bytes"]` when present

Plugins that cannot provide a value simply omit it.

## Error Handling

Workspace skip is not a fatal run error.

Required behavior:

- print one concise workspace-level error to stderr
- include workspace name, limiting path, free bytes, required bytes, and minimum threshold when relevant
- record the workspace as skipped rather than crashed
- continue with remaining workspaces

Unknown-size failure should produce an explicit reason such as:

- `workspace skipped: free-space estimate incomplete for 2 resource(s)`

## Notifications

When a workspace is skipped for free-space reasons, send one notification through the existing notification queue.

Notification content should include:

- workspace name
- skip reason
- limiting filesystem path
- available bytes
- estimated required bytes when known
- configured `workspace_min_free_space` when applicable

No per-resource notifications should be sent for this feature.

## Documentation Updates

Update:

- `CONFIG.md` for `workspace_min_free_space`
- `README.md` for behavior overview
- relevant manpage sources if config/reference docs are generated from markdown sources

Add a limitations note covering:

- checks are best-effort and metadata-driven
- remote size metadata may be missing or inaccurate
- free space is a snapshot and can change after preflight
- multiple configured paths may share the same filesystem
- a workspace may still fail later if a source misreports size or another process consumes disk space

## Testing Strategy

Prefer scenario-based tests around workspace behavior.

Core scenarios:

- workspace admitted when estimated bytes fit and minimum threshold is satisfied
- workspace skipped when estimated bytes exceed free space on temp filesystem
- workspace skipped when estimated bytes exceed free space on final workspace filesystem
- workspace skipped when free space is below `workspace_min_free_space` even if estimates fit
- workspace skipped when any resource has unknown size under strict mode
- notification is enqueued exactly once for a skipped workspace
- later workspaces still run after one workspace is skipped
- paths on the same filesystem are deduplicated correctly during aggregation
- human-readable config values parse correctly

Plugin-focused tests:

- `github_release` exposes asset size in `RemoteResource.meta`
- `curl` exposes `expected_bytes` when `Content-Length` exists
- plugins without size data omit the field cleanly

## Risks

- Remote metadata lookups may increase listing cost for some plugins.
- Strict unknown-size handling may skip more workspaces than some users expect.
- Filesystem identity logic can be platform-sensitive; use standard library primitives and keep the implementation small.

## Recommendation

Implement the workspace admission check with:

- strict unknown-size handling
- one global `workspace_min_free_space`
- one workspace-level notification on skip
- documentation that makes the limitations explicit

This is the smallest design that satisfies the operational requirement without pretending the estimate is stronger than it is.
