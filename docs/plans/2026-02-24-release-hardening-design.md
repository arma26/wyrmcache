# Release Hardening Sweep Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Make fresh-checkout verification and release steps reproducible while tightening unsafe defaults.

**Architecture:** Add deterministic test/bootstrap behavior for required workspace config directories, enforce safer purge defaults in scripts, and reconcile docs/build targets so local and CI release checks use one command path.

**Tech Stack:** Python stdlib + unittest, Make, shell scripts, uv packaging tooling

---

### Task 1: Fresh-checkout config directory bootstrap

**Files:**
- Modify: `test/test_app.py`
- Modify: `test/test_base.py`
- Modify: `src/app.py`
- Create: `config.example/00-workspace.yaml`

Steps:
1. Add a failing test proving app can run config checks in a fresh checkout without a local config directory.
2. Run targeted tests to confirm failure.
3. Implement minimal fallback behavior to use an example config directory for test/config-check flows.
4. Re-run targeted and broader tests.

### Task 2: Safer external-state CLI defaults

**Files:**
- Modify: `scripts/purge_to_be_deleted.sh`
- Modify: `scripts/test-purge-to-be-deleted.sh`
- Modify: `README.md`

Steps:
1. Add/extend tests asserting dry-run is default and deletion requires explicit confirmation.
2. Run purge script tests to confirm RED.
3. Implement guard-clause validation and explicit confirmation requirements.
4. Re-run script tests to GREEN.

### Task 3: Packaging and release consistency

**Files:**
- Modify: `pyproject.toml`
- Modify: `Makefile`
- Modify: `RELEASE.md`
- Modify: `.github/workflows/test-all.yml`

Steps:
1. Add failing checks/commands for release verification path.
2. Add a unified `make release-check` target for build + twine check.
3. Ensure required release tools are installed by project dependencies/dev tooling.
4. Align release docs and CI invocation.

### Task 4: Final verification and commit prep

**Files:**
- Modify as needed from prior tasks

Steps:
1. Run `make test-all`.
2. Run `make release-check`.
3. Run `jj status` to verify diff.
4. Produce release-readiness findings and commit message proposal.
