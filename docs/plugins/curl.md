# curl plugin

Downloads a single URL with `curl` and avoids unnecessary re-downloads using
ETag / Last-Modified / Content-Length headers.

## Required fields

- `plugin: curl`
- `url`

## Optional fields

- `dest`: destination file path (relative). Default: URL basename.
- `cwd`: working directory for curl subprocesses. Absolute path, or relative to job `output_dir`.
- `dest_dir`: optional destination prefix (handled by core path resolution).
- `timeout`: number (seconds), frequency-style string (`minute`, `2.5 days`), `0`, or `null`.
  - `0`/`null` disables timeout.
- `timeout_seconds`: legacy alias for `timeout`.
- `user_agent`: default `wyrmcache`.
- `curl_args`: string or list; appended to curl commands.
- `log_timing`: boolean (default `false`); emits curl phase metrics.

## Behavior

- Performs a HEAD request first to compute remote version.
- Sends conditional headers when prior version exists:
  - `If-None-Match` for ETag-backed version
  - `If-Modified-Since` for last-modified-backed version
- Skips download on `304 Not Modified`.

## OTel

- `plugin.timing.head.*` from HEAD timing.
- `plugin.timing.get.*` from GET timing when `log_timing` output is parsed.

## Edge cases

- If server omits ETag and Last-Modified, version may be `None`; updates depend on content comparison/finalize behavior.
- Timeout parsing rejects booleans and unknown units.
- Legacy state values are treated as ETag for backward compatibility.

## Incompatible or conflicting options

- `log_timing` must be boolean.
- `timeout` must not be boolean.
- `output: false` bypasses plugin transfer logic (use command jobs instead).

