#!/bin/sh
set -eu

ROOT_BASE="$(mktemp -d "./wyrmcache-purge-test.XXXXXX")"

cleanup() {
  rm -rf "$ROOT_BASE" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

run_case_basic() {
  root="$ROOT_BASE/basic"
  mkdir -p "$root/job/.to-be-deleted/old" "$root/job/.to-be-deleted/new"

  echo "old" > "$root/job/.to-be-deleted/old/old.txt"
  echo "new" > "$root/job/.to-be-deleted/new/new.txt"

  perl -e 'utime(time-40*24*60*60, time-40*24*60*60, @ARGV)' \
    "$root/job/.to-be-deleted/old/old.txt" \
    "$root/job/.to-be-deleted/old"

  dry_output="$(sh scripts/purge_to_be_deleted.sh "$root" 30)"
  case "$dry_output" in
    *"$root/job/.to-be-deleted/old/old.txt"*)
      ;;
    *)
      echo "expected old file in dry run output" >&2
      exit 1
      ;;
  esac

  if sh scripts/purge_to_be_deleted.sh "$root" 30 --confirm-delete; then
    echo "confirm-delete without no-dry-run should fail" >&2
    exit 1
  fi

  sh scripts/purge_to_be_deleted.sh "$root" 30 --confirm-delete --no-dry-run

  if [ -e "$root/job/.to-be-deleted/old/old.txt" ]; then
    echo "old file still exists after confirm-delete" >&2
    exit 1
  fi
  if [ ! -e "$root/job/.to-be-deleted/new/new.txt" ]; then
    echo "new file missing after confirm-delete" >&2
    exit 1
  fi
}

run_case_remove_dirs() {
  root="$ROOT_BASE/remove-dirs"
  mkdir -p "$root/jobA/.to-be-deleted/old/emptydir" "$root/jobA/.to-be-deleted/new/dir"
  mkdir -p "$root/jobB/.to-be-deleted/old"

  echo "old-a" > "$root/jobA/.to-be-deleted/old/old.txt"
  echo "new-a" > "$root/jobA/.to-be-deleted/new/new.txt"
  echo "old-b" > "$root/jobB/.to-be-deleted/old/old.txt"

  perl -e 'utime(time-40*24*60*60, time-40*24*60*60, @ARGV)' \
    "$root/jobA/.to-be-deleted/old/old.txt" \
    "$root/jobA/.to-be-deleted/old" \
    "$root/jobA/.to-be-deleted/old/emptydir" \
    "$root/jobB/.to-be-deleted/old/old.txt" \
    "$root/jobB/.to-be-deleted/old"

  dry_output="$(sh scripts/purge_to_be_deleted.sh "$root" 30 --remove-dirs)"
  case "$dry_output" in
    *"$root/jobA/.to-be-deleted/old/old.txt"*|*"$root/jobB/.to-be-deleted/old/old.txt"*)
      ;;
    *)
      echo "expected old files in dry run output" >&2
      exit 1
      ;;
  esac

  if sh scripts/purge_to_be_deleted.sh "$root" 30 --confirm-delete --remove-dirs; then
    echo "confirm-delete without no-dry-run should fail" >&2
    exit 1
  fi

  sh scripts/purge_to_be_deleted.sh "$root" 30 --confirm-delete --no-dry-run --remove-dirs

  if [ -e "$root/jobA/.to-be-deleted/old/old.txt" ]; then
    echo "old file A still exists after confirm-delete" >&2
    exit 1
  fi
  if [ -e "$root/jobB/.to-be-deleted/old/old.txt" ]; then
    echo "old file B still exists after confirm-delete" >&2
    exit 1
  fi
  if [ ! -e "$root/jobA/.to-be-deleted/new/new.txt" ]; then
    echo "new file missing after confirm-delete" >&2
    exit 1
  fi
  if [ -e "$root/jobA/.to-be-deleted/old/emptydir" ]; then
    echo "empty dir still exists after remove-dirs" >&2
    exit 1
  fi
}

run_case_basic
run_case_remove_dirs
echo "ok"
