#!/bin/sh
set -eu

TMP_ROOT="${TMPDIR:-/tmp}"
TMP_ROOT="${TMP_ROOT%/}"
ROOT_BASE="$(mktemp -d "${TMP_ROOT}/wyrmcache-cron-test.XXXXXX")"

cleanup() {
  rm -rf "$ROOT_BASE" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

make_stub_mise() {
  stub_dir="$1"
  cat > "$stub_dir/mise" <<'EOF'
#!/bin/sh
set -eu
if [ "$1" != "exec" ]; then
  echo "expected mise exec" >&2
  exit 1
fi
shift
printf '%s\n' "$*" > "$TEST_MISE_ARGS_FILE"
printf '%s\n' "$PWD" > "$TEST_MISE_PWD_FILE"
printf 'stub stdout\n'
printf 'stub stderr\n' >&2
EOF
  chmod +x "$stub_dir/mise"
}

assert_contains() {
  haystack="$1"
  needle="$2"
  if ! printf '%s' "$haystack" | grep -F -- "$needle" >/dev/null; then
    echo "expected [$needle] in [$haystack]" >&2
    exit 1
  fi
}

run_case_requires_config() {
  if zsh scripts/run-wyrmcache-cron.zsh >/dev/null 2>&1; then
    echo "expected missing --config to fail" >&2
    exit 1
  fi
}

run_case_missing_config_path() {
  root="$ROOT_BASE/missing-config"
  mkdir -p "$root"
  cat > "$root/mise.toml" <<'EOF'
[tools]
EOF
  if zsh scripts/run-wyrmcache-cron.zsh --config "$root/absent.yaml" >/dev/null 2>&1; then
    echo "expected missing config path to fail" >&2
    exit 1
  fi
}

run_case_requires_mise_toml() {
  root="$ROOT_BASE/no-mise"
  mkdir -p "$root/config"
  cat > "$root/config/config.yaml" <<'EOF'
workspaces: []
EOF
  if zsh scripts/run-wyrmcache-cron.zsh --config "$root/config/config.yaml" >/dev/null 2>&1; then
    echo "expected missing mise.toml to fail" >&2
    exit 1
  fi
}

run_case_default_omits_yes() {
  root="$ROOT_BASE/default"
  stub_dir="$root/stub-bin"
  mkdir -p "$root/config" "$stub_dir"
  cat > "$root/mise.toml" <<'EOF'
[tools]
EOF
  cat > "$root/config/config.yaml" <<'EOF'
workspaces: []
EOF
  make_stub_mise "$stub_dir"

  TEST_MISE_ARGS_FILE="$root/mise-args.txt"
  TEST_MISE_PWD_FILE="$root/mise-pwd.txt"
  export TEST_MISE_ARGS_FILE TEST_MISE_PWD_FILE

  PATH="$stub_dir:$PATH" zsh scripts/run-wyrmcache-cron.zsh --config "$root/config/config.yaml" >/dev/null 2>/dev/null

  args="$(cat "$TEST_MISE_ARGS_FILE")"
  pwd_seen="$(cat "$TEST_MISE_PWD_FILE")"
  assert_contains "$args" "-- wyrmcache --config $root/config/config.yaml"
  case "$args" in
    *"--yes"*)
      echo "default dry-run should omit --yes" >&2
      exit 1
      ;;
  esac
  if [ "$pwd_seen" != "$root" ]; then
    echo "expected mise to run from config repo root" >&2
    exit 1
  fi
}

run_case_run_includes_yes() {
  root="$ROOT_BASE/run"
  stub_dir="$root/stub-bin"
  mkdir -p "$root/config" "$stub_dir"
  cat > "$root/mise.toml" <<'EOF'
[tools]
EOF
  cat > "$root/config/config.yaml" <<'EOF'
workspaces: []
EOF
  make_stub_mise "$stub_dir"

  TEST_MISE_ARGS_FILE="$root/mise-args.txt"
  TEST_MISE_PWD_FILE="$root/mise-pwd.txt"
  export TEST_MISE_ARGS_FILE TEST_MISE_PWD_FILE

  PATH="$stub_dir:$PATH" zsh scripts/run-wyrmcache-cron.zsh --config "$root/config/config.yaml" --run >/dev/null 2>/dev/null

  args="$(cat "$TEST_MISE_ARGS_FILE")"
  assert_contains "$args" "--yes"
}

run_case_default_log_dir_receives_output() {
  root="$ROOT_BASE/default-logs"
  stub_dir="$root/stub-bin"
  mkdir -p "$root/config" "$stub_dir"
  cat > "$root/mise.toml" <<'EOF'
[tools]
EOF
  cat > "$root/config/config.yaml" <<'EOF'
workspaces: []
EOF
  make_stub_mise "$stub_dir"

  TEST_MISE_ARGS_FILE="$root/mise-args.txt"
  TEST_MISE_PWD_FILE="$root/mise-pwd.txt"
  export TEST_MISE_ARGS_FILE TEST_MISE_PWD_FILE

  PATH="$stub_dir:$PATH" zsh scripts/run-wyrmcache-cron.zsh --config "$root/config/config.yaml" >/dev/null 2>/dev/null

  stdout_log="$root/logs/wyrmcache-cron.stdout.log"
  stderr_log="$root/logs/wyrmcache-cron.stderr.log"
  if [ ! -f "$stdout_log" ] || [ ! -f "$stderr_log" ]; then
    echo "expected default log files to be created" >&2
    exit 1
  fi
  assert_contains "$(cat "$stdout_log")" "stub stdout"
  assert_contains "$(cat "$stderr_log")" "stub stderr"
}

run_case_log_dir_override() {
  root="$ROOT_BASE/custom-logs"
  stub_dir="$root/stub-bin"
  custom_log_dir="$root/custom-log-dir"
  mkdir -p "$root/config" "$stub_dir"
  cat > "$root/mise.toml" <<'EOF'
[tools]
EOF
  cat > "$root/config/config.yaml" <<'EOF'
workspaces: []
EOF
  make_stub_mise "$stub_dir"

  TEST_MISE_ARGS_FILE="$root/mise-args.txt"
  TEST_MISE_PWD_FILE="$root/mise-pwd.txt"
  export TEST_MISE_ARGS_FILE TEST_MISE_PWD_FILE

  PATH="$stub_dir:$PATH" zsh scripts/run-wyrmcache-cron.zsh --config "$root/config/config.yaml" --log-dir "$custom_log_dir" >/dev/null 2>/dev/null

  if [ ! -f "$custom_log_dir/wyrmcache-cron.stdout.log" ]; then
    echo "expected overridden stdout log file" >&2
    exit 1
  fi
  if [ ! -f "$custom_log_dir/wyrmcache-cron.stderr.log" ]; then
    echo "expected overridden stderr log file" >&2
    exit 1
  fi
}

run_case_requires_config
run_case_missing_config_path
run_case_requires_mise_toml
run_case_default_omits_yes
run_case_run_includes_yes
run_case_default_log_dir_receives_output
run_case_log_dir_override
echo "ok"
