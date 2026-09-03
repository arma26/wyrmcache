# Data Continuity Guide

This project manages persisted local snapshots. Recovery should not depend on maintainer memory.

## What data exists

- `workspace_root/`: promoted snapshot epochs and finalized artifacts
- `state_dir/`: per-workspace state, including `state.json` and lockfiles
- manifests: `manifest-*.json` files written next to finalized artifacts
- `temp_dir/`: staging data used before promotion

## Ownership and source of truth

- Promoted artifacts under `workspace_root/` are the source of truth for retained snapshot content.
- `manifest-*.json` files are integrity metadata for those promoted artifacts.
- `state_dir/<workspace>/state.json` is operational state used for change detection, history, and workflow continuity.
- lockfiles under `state_dir/` are coordination state, not durable business data.
- `temp_dir/` is temporary staging state and should be treated as disposable after interrupted or failed runs unless you are actively debugging.

## What should be backed up

Back up:

- `workspace_root/`
- `state_dir/`

Do not rely on backing up `temp_dir/`. It is expected to be recreated.

## Restore flow

1. Restore `workspace_root/` and `state_dir/` together when possible.
2. Remove stale staging data under `temp_dir/` before the next run if the restored copy may contain partial work from an interrupted run.
3. Validate restored artifacts:

```bash
uv run python -m src --validate-downloads ./downloads
```

4. Inspect lockfiles before restarting automation:
   - manual lockfiles can be removed with `--unlock`
   - non-manual lockfiles should be investigated before override
5. Run a normal workspace update after validation to confirm state and remote checks still converge.

## Integrity checks

`--validate-downloads` is the primary read-only integrity audit. It scans manifests recursively, prefers validating the adjacent asset when present, and returns non-zero on missing, mismatched, or malformed entries.

Use it:

- after restoring from backup
- after manual file moves or storage migration
- after detecting possible local corruption
- before deleting older backup copies

## Handling bad or partial state

- Missing or mismatched manifests indicate the stored artifact no longer matches recorded metadata.
- If only `temp_dir/` is corrupted, clear the staging directory and rerun.
- If `workspace_root/` and manifests are intact but `state.json` is lost, the next run may re-observe remote state and rebuild continuity incrementally, but history-sensitive behavior may differ until a fresh run completes.
- If both `workspace_root/` and `state_dir/` are damaged, restore from backup before resuming automated runs.

## Operator cautions

- `--ignore-lockfile` bypasses coordination safety and should be used only when you understand why the lock exists.
- `--post-import-delete` removes imported source files only after a successful promoted import. Review dry-run output before enabling it.
- Free-space admission checks are best-effort. They reduce risk but are not a reservation system.

## Related docs

- [README.md](../README.md)
- [CONFIG.md](../CONFIG.md)
- [docs/importing-assets.md](importing-assets.md)
- [docs/SCOPES.md](SCOPES.md)
