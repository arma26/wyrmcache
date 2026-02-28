# File Repo Latest Plugin Design

## Goal
Add a plugin that consumes an HTML "index of" file repository and downloads only the newest file per glob (latest by last-modified), skipping unchanged files. Use this to keep the latest Kiwix dataset per site without re-downloading everything.

## Scope
- New plugin named `file_repo_latest`.
- Input is an HTML index page at `url` or a local `index_html_file` for testing.
- Multiple `file_globs` allowed; each glob selects the newest file by last-modified.
- Flatten downloads into `dest_dir` (no subdirectories).
- Skip entries without a parseable last-modified.
- Deduplicate selected files across globs by final filename.
- Change detection per file; only changed files are downloaded.
- Respect existing `keep_versions` behavior per file.

## Non-Goals
- Recursive crawling.
- Grouping by filename patterns beyond "newest per glob".
- Tar packaging.

## Interface
Job fields:
- `type`/`plugin`: `file_repo_latest`
- `url` (required): index URL
- `file_globs` (required): string or list of strings
- `dest_dir` (optional): relative output subdir
- `index_html_file` (optional): local HTML snapshot
- `allow_no_matches` (optional, default false): allow no matches across all globs
- `user_agent`, `env`, `stdout_log_path`, `stderr_log_path`, `resolve_ip`, `curl_args`: same as `html_index_wget_tar`

## Selection & Versioning
- Parse links from the HTML index into `(href, context)`.
- For each glob:
  - Filter links to files (not directories).
  - Extract `last_modified` from context; skip if missing.
  - Select newest by `last_modified`.
- Deduplicate selected files across globs by `basename`.
- For each selected file:
  - `resource.key`: `${job_name}:${url}:${basename}`.
  - `remote_version`: hash of `${basename}|${last_modified}`.
- If `allow_no_matches` is false and zero files are selected, raise an error.

## Data Flow
1. Fetch HTML index (or use `index_html_file`).
2. Parse links and last-modified values.
3. Select newest file per glob, dedupe.
4. Emit `RemoteResource` entries.
5. Fetch downloads directly (urllib or curl fallback) and write temp file.
6. Core handles versioning and manifest writing.

## Errors
- Missing `url` or `file_globs` => error.
- No matches across all globs and `allow_no_matches` is false => error.
- Download failures => plugin error.

## Testing
- Parse and selection per glob using the provided Kiwix HTML snapshot.
- Skip entries without last-modified.
- Deduplication across globs.
- No matches behavior with `allow_no_matches` true/false.
