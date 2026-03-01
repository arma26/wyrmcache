#!/bin/zsh
set -euo pipefail

config_path=""
log_dir=""
run_mode="dry-run"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --config)
      if [ "$#" -lt 2 ]; then
        echo "missing value for --config" >&2
        exit 2
      fi
      config_path="$2"
      shift 2
      ;;
    --log-dir)
      if [ "$#" -lt 2 ]; then
        echo "missing value for --log-dir" >&2
        exit 2
      fi
      log_dir="$2"
      shift 2
      ;;
    --run)
      run_mode="run"
      shift
      ;;
    *)
      echo "unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

if [ -z "$config_path" ]; then
  echo "missing required --config" >&2
  exit 2
fi

if ! command -v mise >/dev/null 2>&1; then
  echo "mise not found on PATH" >&2
  exit 2
fi

config_path="$(python3 -c 'import os, sys; print(os.path.abspath(sys.argv[1]))' "$config_path")"

if [ ! -f "$config_path" ]; then
  echo "config file not found: $config_path" >&2
  exit 2
fi

repo_root="$(dirname "$config_path")"
while [ "$repo_root" != "/" ] && [ ! -f "$repo_root/mise.toml" ]; do
  repo_root="$(dirname "$repo_root")"
done

if [ ! -f "$repo_root/mise.toml" ]; then
  echo "could not find mise.toml above config path: $config_path" >&2
  exit 2
fi

if [ -z "$log_dir" ]; then
  log_dir="$repo_root/logs"
fi

mkdir -p "$log_dir"
stdout_log="$log_dir/wyrmcache-cron.stdout.log"
stderr_log="$log_dir/wyrmcache-cron.stderr.log"

cmd=(mise exec -- wyrmcache --config "$config_path")
if [ "$run_mode" = "run" ]; then
  cmd+=(--yes)
fi

cd "$repo_root"

timestamp="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
printf '[%s] repo=%s mode=%s command=%s\n' "$timestamp" "$repo_root" "$run_mode" "${(q+)cmd}" >> "$stdout_log"
printf '[%s] repo=%s mode=%s\n' "$timestamp" "$repo_root" "$run_mode" >> "$stderr_log"

"${cmd[@]}" >> "$stdout_log" 2>> "$stderr_log"
