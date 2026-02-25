# Offline Config Examples Design

## Goal
Make configuration examples in documentation fully copy-pasteable and runnable without network access by using offline plugins and non-network notification handlers.

## Non-Goals
- No changes to runtime behavior.
- No changes to plugin implementations.

## Requirements
- Examples must not require network connectivity.
- Examples must be complete single-file configs (global + workspaces + jobs).
- Notifications should use `stdout` or `file` handlers only.
- Examples should demonstrate named notification handlers and `notification_handlers` selection.

## Scope
- Update `README.md` example config section.
- Update `CONFIG.md` example config section.
- Update `CONFIG.md` notifications example to use offline handlers.

## Example Content
Each example uses:
- `workspace_root: ./downloads`
- `state_dir: ./.state`
- `temp_dir: ./.state/tmp`

Example A (minimal):
- One workspace, one shell job writing to `shell/epoch.txt`.
- Notifications: `stdout` handler.

Example B (expanded):
- Two shell jobs, include `pre_command`, `post_command`, and `version_compare_command`.
- Notifications: `file` handler with `file_path`.
- Job selects a specific handler via `notification_handlers`.

## Validation
- Ensure examples are syntactically valid YAML.
- Ensure commands and paths are local and offline.

