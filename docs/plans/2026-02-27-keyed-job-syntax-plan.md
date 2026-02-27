# Keyed Job Syntax Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace flat `type:` / `plugin:` job declarations with keyed job declarations such as `- copy: { ... }` across all triggers and jobs.

**Architecture:** Parse external config jobs as one-key mappings where the key is the job kind and the value is the nested job config. Normalize immediately into the existing internal flat representation with `type` set, so runtime dispatch stays simple. Reject old `type:` and `plugin:` config syntax explicitly to keep the public interface clean.

**Tech Stack:** Python standard library, existing config loader/runtime/tests.

---

### Task 1: Add red tests for keyed syntax and old syntax rejection
### Task 2: Normalize keyed job entries in config loader
### Task 3: Update config validation/helpers to use keyed syntax only
### Task 4: Update checked-in configs and docs
### Task 5: Run full verification
