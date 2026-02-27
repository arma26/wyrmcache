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

- Uses `GITHUB_TOKEN` when present (`Authorization: Bearer ...`).
- Uses ETag (`If-None-Match`) to reduce unnecessary API payloads.

## OTel

- `plugin.timing.api.*`
- `plugin.timing.download.*`

## Edge cases

- `asset_regex` compile errors fail job setup.
- No matching releases/assets results in no resources (not an error by itself).
- 404 from API is surfaced with repo-specific guidance.

## Incompatible or conflicting options

- `prerelease` and `draft` must be booleans.
- `asset_regex` list entries must be strings.
- `output: false` bypasses plugin transfer logic.

