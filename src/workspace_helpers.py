import errno
import glob
import hashlib
import os
import re
import shutil
import sys
import time
from typing import Any, Dict, List


def _next_epoch_dir(parent: str) -> str:
    epoch = int(time.time())
    while True:
        candidate = os.path.join(parent, str(epoch))
        if not os.path.exists(candidate):
            return str(epoch)
        epoch += 1


def _latest_epoch_dir(parent: str) -> str | None:
    if not os.path.isdir(parent):
        return None
    epochs = [name for name in os.listdir(parent) if name.isdigit()]
    if not epochs:
        return None
    latest = max(int(name) for name in epochs)
    candidate = os.path.join(parent, str(latest))
    if os.path.isdir(candidate):
        return candidate
    return None


def _artifacts_changed(
    staged_root: str,
    latest_root: str | None,
    artifacts: List[str],
) -> bool:
    if not artifacts:
        return True
    staged_hashes = _hash_artifacts(staged_root, artifacts)
    if not staged_hashes:
        raise RuntimeError("No artifacts matched configured workspace globs")
    if latest_root is None:
        return True
    latest_hashes = _hash_artifacts(latest_root, artifacts)
    return staged_hashes != latest_hashes


def _hash_artifacts(root: str, artifacts: List[str]) -> Dict[str, str]:
    files: Dict[str, str] = {}
    for pattern in artifacts:
        matches = glob.glob(os.path.join(root, pattern), recursive=True)
        for path in matches:
            if not os.path.isfile(path):
                continue
            relpath = os.path.relpath(path, root)
            files[relpath] = _md5sum(path)
    return dict(sorted(files.items()))


def _md5sum(path: str) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 64), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _promote_workspace(staged_root: str, target_root: str) -> None:
    os.makedirs(os.path.dirname(target_root), exist_ok=True)
    try:
        os.replace(staged_root, target_root)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.move(staged_root, target_root)


def _find_workspace(workspaces: List[Dict[str, Any]], name: str) -> Dict[str, Any] | None:
    for workspace in workspaces:
        if workspace.get("name") == name:
            return workspace
    return None


def _iter_relative_files(root: str) -> List[str]:
    files: List[str] = []
    for dirpath, _, filenames in os.walk(root):
        for filename in filenames:
            absolute_path = os.path.join(dirpath, filename)
            if not os.path.isfile(absolute_path):
                continue
            relpath = os.path.relpath(absolute_path, root)
            files.append(relpath)
    return sorted(files)


def _collect_job_asset_patterns(workspace: Dict[str, Any]) -> List[re.Pattern[str]]:
    patterns: List[re.Pattern[str]] = []
    for job in workspace.get("jobs", []):
        raw = job.get("asset_regex")
        if raw is None:
            continue
        values: List[str]
        if isinstance(raw, str):
            values = [raw]
        elif isinstance(raw, list) and all(isinstance(item, str) for item in raw):
            values = raw
        else:
            raise ValueError(
                "Job asset_regex must be a string or list of strings when provided"
            )
        for value in values:
            patterns.append(re.compile(value))
    return patterns


def _matches_import_filters(
    relpath: str,
    artifact_matches: set[str],
    asset_patterns: List[re.Pattern[str]],
) -> bool:
    relpath_posix = relpath.replace(os.sep, "/")
    name = os.path.basename(relpath_posix)
    if artifact_matches and relpath_posix not in artifact_matches:
        return False
    if asset_patterns:
        if not any(pattern.search(name) or pattern.search(relpath_posix) for pattern in asset_patterns):
            return False
    return True


def _collect_artifact_matches(root: str, artifacts: List[str]) -> set[str]:
    if not artifacts:
        return set()
    matches: set[str] = set()
    for pattern in artifacts:
        for path in glob.glob(os.path.join(root, pattern), recursive=True):
            if not os.path.isfile(path):
                continue
            relpath = os.path.relpath(path, root).replace(os.sep, "/")
            matches.add(relpath)
    return matches


def _archive_failed_workspace(staged_root: str, workspace_root: str) -> str:
    failed_root = os.path.join(workspace_root, "failed")
    os.makedirs(failed_root, exist_ok=True)
    failed_epoch = _next_epoch_dir(failed_root)
    failed_target = os.path.join(failed_root, failed_epoch)
    _promote_workspace(staged_root, failed_target)
    return failed_target


def _workspace_keep_failed_builds(workspace: Dict[str, Any], config: Dict[str, Any]) -> bool:
    if "keep_failed_builds" in workspace:
        return bool(workspace.get("keep_failed_builds"))
    return bool(config.get("keep_failed_builds", False))


def _release_lock(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        return


def _read_lockfile(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def _colorize(text: str, color: str) -> str:
    colors = {
        "red": "\x1b[31m",
        "green": "\x1b[32m",
        "yellow": "\x1b[33m",
    }
    reset = "\x1b[0m"
    prefix = colors.get(color)
    if not prefix:
        return text
    return f"{prefix}{text}{reset}"


def _status_transition(previous: Any, current: str) -> str | None:
    if previous == "error" and current == "ok":
        return "failed_to_passing"
    return None


def _print_job_logs(
    mode: str,
    status: str,
    stdout_log_path: Any,
    stderr_log_path: Any,
) -> None:
    if mode == "off":
        return
    if mode == "on-error" and status != "error":
        return
    paths = [
        ("stdout", stdout_log_path),
        ("stderr", stderr_log_path),
    ]
    for label, path in paths:
        if not path:
            continue
        print(f"--- job {label} log: {path}", file=sys.stderr)
        if not os.path.exists(path):
            print("(missing)", file=sys.stderr)
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                content = handle.read().rstrip()
        except OSError as exc:
            print(f"(failed to read: {exc})", file=sys.stderr)
            continue
        if content:
            print(content, file=sys.stderr)
        else:
            print("(empty)", file=sys.stderr)
