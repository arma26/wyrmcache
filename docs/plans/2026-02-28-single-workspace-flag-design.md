# Design: `--workspace` CLI Flag

**Date:** 2026-02-28

## Summary

Add a `--workspace NAME` flag to the wyrmcache CLI that limits execution to a single named workspace.

## Motivation

The config file contains many workspaces. Users often want to run or re-run just one (e.g. `briar`, `mumble`) without waiting for all others to execute. There is currently no way to do this without editing the config.

## Design

### CLI argument

Add one optional argument to the `argparse` parser in `src/app.py`:

```
--workspace WORKSPACE    Run only the named workspace
```

### Validation

Before entering the workspace loop, if `--workspace` is provided:
- Scan `config["workspaces"]` for a workspace whose `name` matches the supplied value.
- If no match is found, print a red error message and return exit code 2:
  ```
  Unknown workspace: 'foo'. Available: briar, mumble, firefox, ...
  ```

### Loop behaviour

In the existing `for workspace in config["workspaces"]` loop, skip any workspace whose `name` does not match when `--workspace` is set. The existing enabled/disabled logic still applies to the matched workspace (a disabled workspace still prints its disabled message).

### Interactions with other flags

- `--import-assets` — no conflict; that path is handled in a separate branch before the loop.
- `--validate-downloads` — no conflict; that path exits before config workspaces are iterated.
- `--lock` / `--unlock` — no conflict; those paths exit before the loop.

## Files changed

- `src/app.py` — add `--workspace` argument, add pre-loop validation, add per-iteration filter.
