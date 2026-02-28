#!/usr/bin/env python3
"""Generate deterministic GitHub release title and notes from semver tags."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

TAG_VERSION = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:[-+][0-9A-Za-z.\-]+)?$")


def parse_semver_key(tag: str) -> tuple[int, int, int] | None:
    match = TAG_VERSION.match(tag.strip())
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def previous_semver_tag(current_tag: str, tags: list[str]) -> str | None:
    current_key = parse_semver_key(current_tag)
    if current_key is None:
        raise ValueError(f"Unsupported release tag: {current_tag}")
    ordered = sorted(
        (tag for tag in tags if parse_semver_key(tag) is not None),
        key=lambda item: parse_semver_key(item),
    )
    previous = None
    for tag in ordered:
        if tag == current_tag:
            return previous
        previous = tag
    raise ValueError(f"Current tag not found in semver tags: {current_tag}")


def build_release_title(current_tag: str) -> str:
    return f"wyrmcache {current_tag}"


def build_release_notes(
    current_tag: str,
    tags: list[str],
    commits: list[tuple[str, str]],
) -> str:
    previous_tag = previous_semver_tag(current_tag, tags)
    return build_release_notes_from_previous(current_tag, previous_tag, commits)


def build_release_notes_from_previous(
    current_tag: str,
    previous_tag: str | None,
    commits: list[tuple[str, str]],
) -> str:
    lines = [f"# {build_release_title(current_tag)}", ""]
    if previous_tag:
        lines.append(f"Changes since {previous_tag}.")
    else:
        lines.append("Initial release.")
    lines.append("")
    if commits:
        for short_sha, subject in commits:
            lines.append(f"- {short_sha} {subject}")
    else:
        lines.append("- No commits found in the selected release range.")
    lines.append("")
    return "\n".join(lines)


def _git_output(args: list[str]) -> str:
    return subprocess.check_output(args, text=True).strip()


def resolve_current_tag(explicit: str | None) -> str:
    if explicit:
        return explicit
    ref_name = os.environ.get("GITHUB_REF_NAME", "").strip()
    if ref_name:
        return ref_name
    raise ValueError("No release tag provided via --tag or GITHUB_REF_NAME")


def load_semver_tags() -> list[str]:
    output = _git_output(["git", "tag", "--list", "v*"])
    return [line.strip() for line in output.splitlines() if line.strip()]


def load_release_commits(current_tag: str, previous_tag: str | None) -> list[tuple[str, str]]:
    revision_range = current_tag if previous_tag is None else f"{previous_tag}..{current_tag}"
    output = _git_output(["git", "log", "--reverse", "--format=%h%x09%s", revision_range])
    commits: list[tuple[str, str]] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        short_sha, subject = line.split("\t", 1)
        commits.append((short_sha, subject))
    return commits


def _parse_git_log(log_text: str) -> list[tuple[str, str]]:
    commits: list[tuple[str, str]] = []
    for raw_line in log_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        short_sha, subject = line.split("\t", 1)
        commits.append((short_sha, subject))
    return commits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Release tag, for example v0.4.0.")
    parser.add_argument(
        "--title-path",
        default="dist/release-title.txt",
        help="Path to write the GitHub release title.",
    )
    parser.add_argument(
        "--body-path",
        default="dist/release-notes.md",
        help="Path to write the GitHub release notes body.",
    )
    parser.add_argument(
        "--previous-tag",
        help="Optional previous semver tag override, used for testing or manual release repair.",
    )
    parser.add_argument(
        "--git-log",
        help="Optional tab-separated git log override, one '<sha>\\t<subject>' per line.",
    )
    args = parser.parse_args(argv)

    try:
        current_tag = resolve_current_tag(args.tag)
        tags = load_semver_tags()
        previous_tag = args.previous_tag if args.previous_tag is not None else previous_semver_tag(current_tag, tags)
        commits = _parse_git_log(args.git_log) if args.git_log is not None else load_release_commits(current_tag, previous_tag)
        title = build_release_title(current_tag)
        body = build_release_notes_from_previous(current_tag, previous_tag, commits)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    title_path = Path(args.title_path)
    body_path = Path(args.body_path)
    title_path.parent.mkdir(parents=True, exist_ok=True)
    body_path.parent.mkdir(parents=True, exist_ok=True)
    title_path.write_text(f"{title}\n", encoding="utf-8")
    body_path.write_text(body, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
