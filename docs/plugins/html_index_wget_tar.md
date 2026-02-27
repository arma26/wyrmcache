# html_index_wget_tar plugin

Parses an HTML directory index, selects newest matching directory, downloads with wget, and packs selected files into a tar artifact.

## Required fields

- `plugin: html_index_wget_tar`
- `url`: HTML index URL

## Optional fields

- `dest`: tar artifact path (relative). Default: `<job-name>.tar`.
- `dir_glob`: directory name pattern to match. Default: `*`.
- `artifact_globs`: string or list of globs for downloaded files to include.
- `index_html_file`: local HTML snapshot file path (bypasses network index fetch).
- `user_agent`: custom user agent.
- `resolve_ip`: optional IP override for URL host.
- `curl_args`: extra args for index fetch curl fallback.
- `wget_args`: extra args for wget download.
- `env`: subprocess environment.
- `cwd`: working directory for curl/wget subprocesses. Absolute path, or relative to job `output_dir`.

## Behavior

- Fetches index links from:
  - `index_html_file` if provided, else
  - HTTP request, with curl fallback for some 403 scenarios.
- Chooses newest matching directory by parsed modified date/version-like keys.
- Recursively downloads selected directory with wget into temp staging.
- Filters staged files by `artifact_globs` (if set), excluding wget index files.
- Writes tar archive artifact from selected files.

## OTel

- `plugin.timing.index_fetch.*`
- `plugin.timing.wget.*`
- `plugin.timing.tar.*`

## Edge cases

- No directory matches `dir_glob` -> error.
- No artifact files after download/filter -> error.
- Absolute `dest` is rejected.
- If `resolve_ip` is set, plugin rewrites target URL netloc and injects host header.

## Incompatible or conflicting options

- `artifact_globs`, `curl_args`, `wget_args` must be string or list forms expected by parser.
- `output: false` bypasses plugin transfer logic.

