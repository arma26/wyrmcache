# Page File Links Plugin Design

## Goal
Add a plugin that reads a single HTML page, extracts direct file links, filters them by file glob, and downloads/version-tracks each matched file independently. This should support additive archival behavior: new or changed files are downloaded, while files that disappear from the page remain in local history.

## Scope
- New plugin named `page_file_links`.
- Input is exactly one HTML page at `url`.
- Multiple `file_globs` allowed.
- Match against the link basename, not the full URL.
- Follow only direct links found on the page; no recursive crawling.
- Download and version each matched file independently.
- Respect existing `keep_versions` behavior per file.
- Never delete local files because they disappear from the source page.

## Non-Goals
- Recursive crawling.
- Pagination or "next page" traversal.
- Source-health notifications for page disappearance or removed links.
- Mirroring non-file assets from the page.
- Reusing `wget_crawler` semantics or crawl-log versioning.

## Interface
Job fields:
- `type`/`plugin`: `page_file_links`
- `url` (required): HTML page URL to inspect
- `file_globs` (required): string or list of strings matched against link basenames
- `dest_dir` (optional): relative output subdirectory; defaults to the job name via normal output-dir rules
- `allow_no_matches` (optional, default false): allow the page to produce zero matching links
- `index_html_file` (optional): local HTML snapshot for tests and offline verification
- `user_agent`, `env`, `stdout_log_path`, `stderr_log_path`, `resolve_ip`, `curl_args`: same fetch helpers already used by HTML-backed plugins

## Matching & Identity
- Parse all anchor links from the page.
- Resolve relative hrefs against the page URL.
- Keep only links whose basename matches one of `file_globs`.
- Treat each matched basename as an independent tracked file.
- Deduplicate multiple links resolving to the same basename by canonical absolute URL, then error if more than one distinct URL still maps to the same basename.

Per-file identity:
- `resource.key`: `${job_name}:${absolute_url}`
- `relative_path`: `${dest_dir}/${basename}` when `dest_dir` is set, otherwise `${basename}`

## Versioning
- Per-file versioning, not page-level versioning.
- Prefer metadata-derived remote versions when the page exposes stable file metadata.
- Initial implementation should keep this simple:
  - use a metadata hash when parseable metadata is available from the page context
  - otherwise download the file and use its content hash as the effective version during finalize
- A file with the same basename but changed content should produce a new retained version under normal `keep_versions`.
- A file removed from the page should not affect existing local versions.

## Data Flow
1. Fetch the HTML page or load `index_html_file`.
2. Parse anchor links from the page.
3. Resolve and normalize candidate file URLs.
4. Filter candidates by `file_globs` against basename.
5. Deduplicate matches by basename and reject ambiguous collisions.
6. Emit one `RemoteResource` per matched file.
7. Fetch only resources whose version differs from stored state.
8. Let core finalize each file, write manifests, and prune old per-file versions according to `keep_versions`.

## Errors
- Missing `url` or `file_globs` => error.
- Zero matches and `allow_no_matches` is false => error.
- Multiple distinct URLs mapping to the same basename => error.
- Page fetch or file download failures => plugin error.
- Absolute `dest_dir`/dest paths remain invalid under normal core rules.

## Why A New Plugin
- `wget_crawler` versions the crawl run, not each file.
- `file_repo_latest` selects the newest file per glob, which is the wrong retention model here.
- This plugin is page-scoped and additive: it keeps all matched files and versions each independently.

## Testing
- Parse direct links from a single HTML page.
- Match by basename with one or multiple globs.
- Resolve relative hrefs correctly.
- Reject ambiguous basename collisions.
- Allow or reject zero matches based on `allow_no_matches`.
- Verify unchanged files skip cleanly on later runs.
- Verify changed content for the same basename creates a new retained version when `keep_versions` is enabled.
