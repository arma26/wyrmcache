# Remote Version Awareness Design

## Goal

Give every plugin configurable, source-aware remote-version resolution while
avoiding needless transfers, method thrashing, and silent changes in upstream
metadata behavior.

## Configuration

Each versioned plugin accepts a job-local `remote_version` mapping:

```yaml
remote_version:
  method: auto
  transition_confirmations: 3
```

`method` names a resolver advertised by that plugin. A non-`auto` value always
overrides the stored preferred method. `auto` uses the stored preferred method
when available, collects all available observations, and selects a fallback
only when necessary. Unsupported explicit methods fail validation; they never
silently degrade to another method.

Every plugin documents its resolver catalog, including implementation,
required source signals, whether it can avoid a transfer, and the fallback
relationship. Initially supported catalog entries include HTTP ETag,
Last-Modified plus Content-Length, source-specific immutable IDs, command
output, and `local_sha256`; Git plugins expose ref SHA/ls-remote entries.

## State ownership and shape

Resolver data is integration state and belongs under the existing plugin state
for each resource key. `versions` remains compatible with legacy string values.
The new resolver ledger has one entry per resource:

```json
{
  "preferred_method": "http_etag",
  "observations": {
    "http_etag": {"version": "sha256:..."},
    "http_last_modified_length": {"version": "sha256:..."}
  },
  "candidate_method": "http_last_modified_length",
  "candidate_successes": 1,
  "incident": {"id": "...", "status": "open"}
}
```

Observation values are namespaced by method and derived from canonical,
field-named input. A complete observation fingerprint records every normalized
source signal. Historical values are retained by method so a returning ETag or
other source identifier can short-circuit without creating an artifact merely
because a fallback was used in between.

## Runtime behavior

The runtime separates three identities:

1. A method-specific source version for cheap pre-transfer comparison.
2. An observation fingerprint for drift diagnosis and auditability.
3. A SHA-256 content hash, computed after transfer only, for cross-method byte
   comparison.

When the preferred auto method is unavailable, the runtime records a single
degradation incident and tries a compatible recorded fallback. The fallback
can skip when its own historic value matches. Its availability increments a
candidate counter but does not replace the preferred method. A replacement is
committed only after `transition_confirmations` consecutive successful
observations. If the preferred method returns first, the candidate is cleared
and no method or artifact transition occurs.

`local_sha256` always transfers to a temporary artifact and compares its
content hash to the finalized local artifact. It never claims to be a
pre-transfer remote validator.

Metadata conflicts (for example, an unchanged ETag with a changed length) are
treated as source-consistency incidents and require local content verification.

## Notifications and recovery

Degradation, confirmed transition, recovery, and metadata-conflict events are
persisted as notification intents with stable incident IDs. The notification
queue may deliver at least once; receivers can deduplicate using that ID.
State changes and their notification intent are written together before a
delivery attempt, so a crash cannot silently lose a transition alert.

An explicit configuration override is recorded in logs/manifests but does not
raise an automatic-degradation notification.

## Analysis CLI

`wyrmcache --analyze SOURCE` is read-only. It determines the source protocol,
collects available remote signals, explains the selected auto resolver and any
downgrades, and renders a valid copy/pasteable job configuration. It never
writes state, fetches artifacts, promotes files, or sends notifications.

For direct HTTP(S) sources it probes with HEAD and uses a minimal safe range
probe only when HEAD is unsupported. It emits a direct `curl` job. It may
identify HTML-index plugins as candidates, but does not invent globs or
retention semantics. Git URLs use `ls-remote` discovery and render a `git`
job.

## TLA+ scope

The bounded model covers one resource, primary and fallback method
availability, a per-method observation ledger, confirmation thresholds 1-3,
crash points around persistence, and at-least-once notification delivery. It
omits concrete protocols, byte values, concurrency between resources, and
external notification implementation details.

The model checks that a preferred method cannot change before enough consecutive
fallback observations, a recovered preferred method cancels an unconfirmed
candidate, every committed transition has a durable notification intent, and a
historical method/version pair cannot cause a new artifact state when observed
again.

## Model result

TLC 2.19 checked the bounded model with `transition_confirmations = 3`, two
methods, two non-empty version values, and one incident episode. It explored
5,524 distinct states to depth 16 without finding an invariant violation. The
model intentionally does not establish behavior across concurrent resources,
unbounded incident histories, concrete HTTP semantics, or notification-provider
delivery guarantees.
