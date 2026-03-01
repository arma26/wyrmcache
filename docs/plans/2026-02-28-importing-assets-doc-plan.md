# Importing Assets Documentation Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a canonical guide for `--import-assets` and update existing docs to reference it while preserving local behavior details.

**Architecture:** Introduce one primary document under `docs/` and reduce duplication in `README.md`, `CONFIG.md`, and import-capable plugin docs by linking to the guide for the full workflow. Keep each existing document responsible for its own contextual details.

**Tech Stack:** Markdown documentation, Python CLI references

---

### Task 1: Inspect the current import documentation surface

**Files:**
- Read: `README.md`
- Read: `CONFIG.md`
- Read: `docs/plugins/file_repo_latest.md`
- Read: `docs/plugins/github_release.md`

**Step 1: Capture the current workflow text**

Identify the sections that describe:

- `--import-assets`
- `--yes`
- `--post-import-delete`
- supported job types
- matching behavior

**Step 2: Decide what stays local**

Keep:

- quick usage in `README.md`
- CLI semantics in `CONFIG.md`
- matcher details in plugin docs

### Task 2: Write the canonical guide

**Files:**
- Create: `docs/importing-assets.md`

**Step 1: Draft the guide**

Include:

- purpose
- dry-run versus execute
- optional deletion behavior
- job-aware matching
- supported job types
- failure modes
- examples

**Step 2: Review for duplication**

Ensure the guide carries the full workflow so the other docs can stay short.

### Task 3: Update cross-references in existing docs

**Files:**
- Modify: `README.md`
- Modify: `CONFIG.md`
- Modify: `docs/plugins/file_repo_latest.md`
- Modify: `docs/plugins/github_release.md`

**Step 1: Add links to the guide**

Add a concise “see also” reference from each file.

**Step 2: Trim repeated workflow text**

Leave only the document-specific details that belong in each file.

### Task 4: Verify the documentation set

**Files:**
- Verify: `docs/importing-assets.md`
- Verify: `README.md`
- Verify: `CONFIG.md`
- Verify: `docs/plugins/file_repo_latest.md`
- Verify: `docs/plugins/github_release.md`

**Step 1: Check examples and wording**

Confirm the commands match the CLI and that destructive behavior remains clearly
described.

**Step 2: Inspect VCS state**

Run: `jj status`
Expected: only the intended doc and related in-progress files appear.
