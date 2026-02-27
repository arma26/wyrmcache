#!/usr/bin/env python3
"""Stamp [project].version in pyproject.toml from an explicit version or VCS tag."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

VERSION_LINE = re.compile(r'^(version\s*=\s*)"[^"]*"\s*$', re.MULTILINE)
TAG_VERSION = re.compile(r"^v(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.\-]+)?)$")


def _resolve_version(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    ref_name = os.environ.get("GITHUB_REF_NAME", "").strip()
    match = TAG_VERSION.match(ref_name)
    if match:
        return match.group(1)
    try:
        tag = (
            subprocess.check_output(
                ["git", "tag", "--points-at", "HEAD"],
                text=True,
                stderr=subprocess.DEVNULL,
            )
            .strip()
            .splitlines()
        )
    except Exception:
        return None
    for candidate in tag:
        match = TAG_VERSION.match(candidate.strip())
        if match:
            return match.group(1)
    return None


def _stamp_pyproject(pyproject_path: Path, version: str) -> bool:
    source = pyproject_path.read_text(encoding="utf-8")
    marker = "[project]"
    start = source.find(marker)
    if start < 0:
        raise RuntimeError("pyproject.toml missing [project] section")
    end = source.find("\n[", start + len(marker))
    if end < 0:
        end = len(source)
    project_block = source[start:end]
    replacement_block, count = VERSION_LINE.subn(rf'\1"{version}"', project_block, count=1)
    if count != 1:
        raise RuntimeError("pyproject.toml [project] section missing version field")
    updated = source[:start] + replacement_block + source[end:]
    if updated != source:
        pyproject_path.write_text(updated, encoding="utf-8")
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--version",
        help="Explicit version to stamp (for example: 0.2.8).",
    )
    parser.add_argument(
        "--pyproject",
        default="pyproject.toml",
        help="Path to pyproject.toml (default: pyproject.toml).",
    )
    args = parser.parse_args()

    version = _resolve_version(args.version)
    if not version:
        print(
            "No version resolved from --version, GITHUB_REF_NAME, or tags at HEAD; leaving pyproject unchanged.",
            file=sys.stderr,
        )
        return 0

    pyproject_path = Path(args.pyproject)
    changed = _stamp_pyproject(pyproject_path, version)
    action = "Stamped" if changed else "Version already set to"
    print(f"{action} {version} in {pyproject_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
