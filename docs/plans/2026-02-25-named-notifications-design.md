# Named Notification Handlers Design

## Goal
Allow multiple instances of the same notification plugin with different settings (e.g., pushover work vs personal). Jobs can select specific named notification handlers.

## Non-Goals
- No per-workspace notification overrides.
- No new notification backends.

## Requirements
- Global `notifications` becomes a list of named configs.
- Each notification config requires `name` and `handler`.
- Jobs can set `notification_handlers: [name, ...]` to override which global notifications apply.
- If a job omits `notification_handlers`, all global notification configs apply.
- Invalid or unknown handler names error.

## Data Model
Global config:

```yaml
notifications:
  - name: work_pushover
    handler: apprise
    urls:
      - pover://user@token
  - name: personal_pushover
    handler: apprise
    urls:
      - pover://user@token
```

Job config:

```yaml
notification_handlers:
  - work_pushover
  - personal_pushover
```

## Loading and Validation
- Parse `notifications` as a list of mappings.
- Each entry must include `name` and `handler`.
- `name` must be unique within the list.
- Normalize settings (enabled, notify_on, max_chars, max_lines, rate_limit_seconds, file_path).
- `notification_handlers` must be a list of strings.
- If `notification_handlers` references an unknown `name`, raise a validation error.

## Runtime Flow
- Convert global `notifications` list into a dict keyed by name for validation.
- For each job, select notification configs:
  - If `notification_handlers` is set, use only those names.
  - Otherwise, use all global notification configs.
- Attach selected notification configs to `job_config` for queueing.
- Notification queue groups by notification config identity to send consolidated messages.

## Testing
- Job override selects only specified handler names.
- Unknown handler name errors.
- Duplicate global names error.
- Documentation examples updated.

## Open Reminders
- Add `artifacts` glob for versioning.
