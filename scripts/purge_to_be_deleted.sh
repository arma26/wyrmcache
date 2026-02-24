#!/bin/sh
set -eu

ROOT_DIR="."
AGE_DAYS="30"
DRY_RUN="true"
CONFIRM_DELETE="false"
REMOVE_DIRS="false"

usage() {
  echo "Usage: $0 [root_dir] [age_days] [--dry-run|--no-dry-run] [--confirm-delete] [--remove-dirs]" 1>&2
}

for arg in "$@"; do
  case "$arg" in
    --dry-run)
      DRY_RUN="true"
      ;;
    --no-dry-run)
      DRY_RUN="false"
      ;;
    --confirm-delete)
      CONFIRM_DELETE="true"
      ;;
    --remove-dirs)
      REMOVE_DIRS="true"
      ;;
    -*)
      usage
      exit 2
      ;;
    *)
      if [ "$ROOT_DIR" = "." ]; then
        ROOT_DIR="$arg"
      elif [ "$AGE_DAYS" = "30" ]; then
        AGE_DAYS="$arg"
      else
        usage
        exit 2
      fi
      ;;
  esac
done

if [ "$CONFIRM_DELETE" = "true" ] && [ "$DRY_RUN" = "true" ]; then
  echo "--confirm-delete requires --no-dry-run" 1>&2
  exit 2
fi

if [ "$CONFIRM_DELETE" = "false" ] && [ "$DRY_RUN" = "false" ]; then
  echo "--no-dry-run requires --confirm-delete" 1>&2
  exit 2
fi

find "$ROOT_DIR" -type d -name ".to-be-deleted" -print0 | while IFS= read -r -d '' dir; do
  if [ "$CONFIRM_DELETE" = "true" ] && [ "$DRY_RUN" = "false" ]; then
    find "$dir" -type f -mtime "+$AGE_DAYS" -print0 | xargs -0 chmod u+w
    find "$dir" -type f -mtime "+$AGE_DAYS" -print0 | xargs -0 rm -f
    find "$dir" -type d -print0 | xargs -0 chmod u+w
    find "$dir" -type d -empty -mtime "+$AGE_DAYS" -print0 | xargs -0 rmdir 2>/dev/null || true
    if [ "$REMOVE_DIRS" = "true" ]; then
      find "$dir" -type d -mtime "+$AGE_DAYS" -print0 | xargs -0 rm -rf
    fi
  else
    find "$dir" -type f -mtime "+$AGE_DAYS" -print
    if [ "$REMOVE_DIRS" = "true" ]; then
      find "$dir" -type d -mtime "+$AGE_DAYS" -print
    fi
  fi
done
