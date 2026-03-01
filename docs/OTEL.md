# OpenTelemetry Guide

This guide covers enabling and running Wyrmcache with OpenTelemetry (OTel).

## 1) Install optional dependencies

OTel libraries are optional and excluded from default installs.

```bash
uv sync --extra otel
```

Default install remains minimal:

```bash
uv sync
```

## 2) Enable OTel in config

Set top-level `otel` in your config file:

```yaml
otel:
  enabled: true
  service_name: wyrmcache
  instrument_logging: true
```

Fields:

- `enabled` (default `false`): toggles OTel setup.
- `service_name` (optional): used as `OTEL_SERVICE_NAME` if not already set in env.
- `instrument_logging` (default `true`): enables Python logging auto-instrumentation when available.

## 3) Set exporter environment variables

Example `.env.local` (Honeycomb US):

```bash
export OTEL_SERVICE_NAME="your-service-name"
export OTEL_TRACES_EXPORTER="otlp"
export OTEL_LOGS_EXPORTER="otlp"
export OTEL_EXPORTER_OTLP_PROTOCOL="http/protobuf"
export OTEL_EXPORTER_OTLP_ENDPOINT="https://api.honeycomb.io:443" # US instance
export OTEL_EXPORTER_OTLP_HEADERS="x-honeycomb-team=<your-api-key>"
export OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED=true
```

Load it before running:

```bash
source .env.local
```

## 4) Run with Wyrmcache's built-in OTel setup

Plain `wyrmcache` and `python -m src` runs can emit Wyrmcache spans directly when
`otel.enabled: true` is set and the OTel dependencies are installed:

```bash
./.venv/bin/wyrmcache --config config.yaml
```

or

```bash
python -m src --config config.yaml
```

## 5) Run with the OTel launcher when you need broader auto-instrumentation

Use `opentelemetry-instrument` if you also want launcher-style instrumentation for
supported third-party libraries in the same process:

```bash
UV_CACHE_DIR=./.uv-cache uv run opentelemetry-instrument python -m src --config config.yaml
```

Example with debug logs:

```bash
UV_CACHE_DIR=./.uv-cache uv run opentelemetry-instrument python -m src --config ../config/00-workspace.yaml --debug-job-logs on-error 2>&1
```

## 6) Run from cron with a config repo managed by mise

If your config lives in its own repo and that repo contains `mise.toml`, use the
wrapper script in this repo:

```bash
zsh scripts/run-wyrmcache-cron.zsh --config /path/to/config.yaml
```

Behavior:
- walks upward from `--config` until it finds `mise.toml`
- runs `mise exec -- wyrmcache --config ...` from that repo root
- defaults to dry-run and only adds `--yes` when you pass `--run`
- writes logs to `<config-repo>/logs` unless you pass `--log-dir`

Example cron entry:

```cron
0 * * * * cd /Users/austin/homespace/wyrmcache/wyrmcache && /bin/zsh scripts/run-wyrmcache-cron.zsh --config /Volumes/Sharge/wyrmcache/config/00-workspace.yaml --run
```

## 7) What spans are emitted

When enabled, Wyrmcache emits internal spans for:

- `wyrmcache.run`
- `wyrmcache.workspace`
- `wyrmcache.job`

Common attributes include workspace/job names, update counts, and exit codes.

## Troubleshooting

- If OTel is enabled but core OTel deps are missing, Wyrmcache warns and continues without instrumentation.
- If logging instrumentation deps are missing, Wyrmcache warns and continues with tracing enabled.
- If you installed a wheel before changing local source, reinstall the wheel before
  expecting the installed `wyrmcache` entrypoint to pick up the new OTel behavior.
- If the cron wrapper cannot find `mise.toml`, move the config under the intended
  config repo or pass a config path inside that repo tree.
- If `uv run` hits cache permission issues, set `UV_CACHE_DIR=./.uv-cache`.
