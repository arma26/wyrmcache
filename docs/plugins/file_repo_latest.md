# file_repo_latest plugin

Selects the newest matching file per glob from an HTML file index and downloads only the
selected files.

Use this when the upstream exposes a plain directory listing and you want the latest
artifact per site or pattern without mirroring the whole repository.

## Good fits

- Kiwix repository pages such as `https://download.kiwix.org/zim/stack_exchange/`
- release buckets or archive pages rendered as HTML index listings
- sources where filenames are date-stamped and the listing includes a last-modified timestamp

## Required fields

- `plugin: file_repo_latest` or keyed job form `file_repo_latest:`
- `url`
- `file_globs`

## Optional fields

- `dest_dir`: relative output subdirectory for downloaded files
- `index_html_file`: local HTML snapshot to parse instead of fetching the live index
- `allow_no_matches`: default `false`; if `true`, no-match runs return no resources instead of failing
- `user_agent`: custom user agent for index fetches and direct downloads
- `resolve_ip`: force curl-based fetch/download using a resolved IP for the index host
- `curl_args`: extra curl arguments for index fetches and curl-backed downloads
- `env`: environment variables for curl subprocess execution
- `cwd`: working directory for curl subprocess execution
- `stdout_log_path`, `stderr_log_path`: runtime-provided job log destinations

## Selection behavior

- Parses `<a href=...>` links from the index HTML.
- Extracts last-modified timestamps from the surrounding listing text.
- Filters candidate files by each entry in `file_globs`.
- Selects the newest match per glob by parsed timestamp.
- Dedupes overlapping globs by filename.
- Uses version state to skip unchanged files on later runs.

## Local import support

`--import-assets ... --yes` can seed `file_repo_latest` jobs from a local directory or
a single local file path. For the complete import workflow, see
[docs/importing-assets.md](../importing-assets.md).

- Local filenames are matched against `file_globs`.
- Imported files keep the same resource key shape as normal runs:
  `JOB_NAME:URL:FILENAME`
- Unsupported jobs in the same workspace are ignored; only `file_repo_latest` and
  `github_release` currently classify local files.
- Imported file content is hashed for the remote version so unchanged seeds skip cleanly later.
- If one `file_glob` matches multiple local files, import planning fails as ambiguous.
- Successful imports still write manifests and update normal plugin version state.

If an entry has no parseable last-modified timestamp, it is ignored.

## Download behavior

- Default path: `urllib.request` for index fetch and file download.
- If the index fetch returns HTTP 403, it falls back to curl for the index request.
- If `resolve_ip` is set, curl is used for both index fetch and file download so the request can be pinned to a specific IP.

## Example: latest Kiwix ZIMs for selected Stack Exchange sites

```yaml
workspaces:
  - name: stackexchange-zims
    jobs:
      - file_repo_latest:
          name: stackexchange-files
          url: "https://download.kiwix.org/zim/stack_exchange/"
          file_globs:
            - "ai.stackexchange.com_en_all_*.zim"
            - "ham.stackexchange.com_en_all_*.zim"
            - "unix.stackexchange.com_en_all_*.zim"
          dest_dir: zims
```

## Example: offline snapshot-backed selection

```yaml
workspaces:
  - name: stackexchange-zims
    jobs:
      - file_repo_latest:
          name: stackexchange-files
          url: "https://download.kiwix.org/zim/stack_exchange/"
          file_globs:
            - "ai.stackexchange.com_en_all_*.zim"
          index_html_file: "/path/to/Index of _zim_stack_exchange.html"
          dest_dir: zims
```

## When to use this instead of html_index_wget_tar

- Use `file_repo_latest` when you want direct files from a file index and each file should remain separate.
- Use `html_index_wget_tar` when you need to select a directory from an index, crawl/download multiple artifacts from inside it, and package the result into one tarball.

## Edge cases

- `dest_dir` must be relative.
- `file_globs` must normalize to at least one pattern.
- If nothing matches and `allow_no_matches` is `false`, the job fails.
- If nothing matches and `allow_no_matches` is `true`, the job reports no resources.
- Overlapping globs that resolve to the same newest filename only download once.
- Relative links are resolved against `url`.
