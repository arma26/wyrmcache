# Open Source Polish Remediation Todo

Derived from `docs/reasoning/open-source-polish-remediation.json`.

## Active sequence

- [x] Reconcile OpenTelemetry docs and metadata around bundled runtime support.
- [x] Ignore generated TLC state and common local OS residue without deleting local files.
- [x] Rewrite the README opening so a fresh clone user reaches first success quickly and the project status is explicit.
- [x] Document the current `src` module entrypoint and recommend `wyrmcache` as the normal installed CLI.
- [x] Add a contributor guide with setup, tests, workflow expectations, and failure-inspection entrypoints.
- [x] Add a data continuity guide covering ownership, backup, restore, and validation of downloads, manifests, state, and lockfiles.
- [x] Regenerate derived manpages after markdown changes.
- [x] Run verification and compare the resulting repo state back to the bounded remediation scope.

## Deferred follow-up

- [ ] Evaluate whether the public package should be renamed away from `src` in a separate compatibility-planned task.
- [ ] Investigate the yanked `grpcio==1.78.1` warning surfaced during verification and decide whether to constrain or override the transitive dependency.
