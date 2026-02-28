# page_file_links plugin

Reads one HTML page, matches direct file links by basename glob, and downloads each
matched file as its own retained resource.

Use this when one page acts as a lightweight file index but you want every matched
artifact, not just the newest one per glob and not a recursive crawl.

## Good fits

- PDF or ZIP listing pages with direct `<a href=...>` links
- docs portals that publish a small set of downloadable files from one landing page
- additive archives where files may appear or disappear over time and older downloads
  should remain on disk

## Required fields

- `plugin: page_file_links` or keyed job form `page_file_links:`
- `url`
- `file_globs`

## Optional fields

- `dest_dir`: relative output subdirectory for matched files
- `index_html_file`: local HTML snapshot to parse instead of fetching the live page
- `allow_no_matches`: default `false`; if `true`, a no-match page returns no resources
  instead of failing
- `stdout_log_path`, `stderr_log_path`: runtime-provided job log destinations

## Selection behavior

- Parses `<a href=...>` links from exactly one HTML page.
- Resolves relative links against `url`.
- Matches on basename only using `file_globs`.
- Tracks every matched file as its own resource.
- Rejects ambiguous basename collisions when two distinct URLs share the same basename.
- If `allow_no_matches` is `false`, a no-match page fails the job.

## Retention behavior

`page_file_links` is additive. It does not treat the page as a mirror.

- A later page fetch does not delete previously downloaded files just because the page
  no longer links them.
- When versioning is enabled, each basename gets its own version root so
  `keep_versions` applies per file.
- Unchanged files are skipped by the normal finalize/content-hash path.
- Changed content at the same resolved URL produces a new retained version for that file.

## Example: retain selected PDFs from one page

```yaml
workspaces:
  - name: arxiv-pdfs
    jobs:
      - page_file_links:
          name: selected-pdfs
          url: "https://example.com/papers/index.html"
          file_globs:
            - "paper-*.pdf"
            - "appendix-*.pdf"
          dest_dir: pdfs
          keep_versions: 2
```

## Example: parse a local HTML snapshot

```yaml
workspaces:
  - name: docs-archive
    jobs:
      - page_file_links:
          name: docs-page
          url: "https://example.com/downloads/index.html"
          index_html_file: "/path/to/downloads-index.html"
          file_globs:
            - "*.pdf"
            - "*.zip"
          dest_dir: docs
          allow_no_matches: true
```

## When to use this instead of related plugins

- Use `page_file_links` when one page contains direct file links and you want every
  matched file tracked separately.
- Use `file_repo_latest` when the upstream is an HTML directory listing and you only
  want the newest match per glob.
- Use `wget_crawler` when you need a recursive mirror rather than direct-file selection.

## Edge cases

- `dest_dir` must be relative.
- `file_globs` must normalize to at least one pattern.
- Matching is by basename only; source subdirectories are not preserved.
- Two distinct absolute URLs with the same basename are treated as ambiguous and fail.
- The plugin has no delete phase for links removed from the page.
