# github_release plugin

Downloads release assets from GitHub repository releases.

## Required fields

- `plugin: github_release`
- repository selection via one of:
  - `repo: owner/name`
  - `owner: owner` + `repo: name`

## Optional fields

- `dest_dir`: destination prefix for assets. Default: `.`
- `asset_regex`: regex string or list of regex strings; applied to asset name and relative path.
- `prerelease`: boolean. Default: `false`.
- `draft`: boolean. Default: `false`.

## Endpoint behavior

- If `prerelease=false` and `draft=false`:
  - uses `GET /repos/{repo}/releases/latest`
- Otherwise:
  - uses `GET /repos/{repo}/releases`
  - filters releases where `prerelease` and `draft` exactly match requested booleans

## Auth and rate limits

- Uses `GITHUB_TOKEN` when present (`Authorization: Bearer ...`) for both release
  lookup and asset downloads.
- When a token is present and GitHub provides an asset API URL, downloads prefer
  that authenticated endpoint with `Accept: application/octet-stream`. This is
  the path that works for private release assets.
- Uses ETag (`If-None-Match`) to reduce unnecessary API payloads.

## OTel

- `plugin.timing.api.*`
- `plugin.timing.download.*`

## Local import support

`--import-assets ... --yes` can seed `github_release` jobs from a local directory or
a single local file path. For the complete import workflow, see
[docs/importing-assets.md](../importing-assets.md).

- Local filenames are matched with the same `asset_regex` rules used for remote assets.
- Imported files keep the same resource key shape as normal runs: `owner/repo:asset-name`
- Imported files land in the same job-relative output path as a normal release download.
- Unsupported jobs in the same workspace are ignored; only `github_release` and
  `file_repo_latest` currently classify local files.
- If multiple local files match the configured asset regex, import planning fails as ambiguous.
- Successful imports still write manifests and update normal plugin version state.

## Edge cases

- `asset_regex` compile errors fail job setup.
- No matching releases/assets results in no resources (not an error by itself).
- 404 from API is surfaced with repo-specific guidance.

## Incompatible or conflicting options

- `prerelease` and `draft` must be booleans.
- `asset_regex` list entries must be strings.
- `output: false` bypasses plugin transfer logic.
