import argparse
import os
import sys
from typing import Any, Dict, List
from urllib.parse import urlparse

from src.app import load_config_file
from src.config_check import validate_config
from src.app import main as app_main


def _resolve_dest_path(config: Dict[str, Any], job: Dict[str, Any]) -> str:
    downloads_dir = config.get("downloads_dir", "downloads")
    name = job.get("name", job.get("plugin", "job"))
    dest = job.get("dest")
    if not dest:
        path = urlparse(job["url"]).path
        dest = os.path.basename(path) or "download"
    if os.path.isabs(dest):
        return dest
    output_dir = _resolve_output_dir(job, downloads_dir, name)
    root = output_dir or os.path.join(downloads_dir, name)
    return _find_download(root, dest)


def _resolve_output_dir(job: Dict[str, Any], downloads_dir: str, name: str) -> str:
    output_dir = job.get("output_dir")
    if output_dir:
        return output_dir
    keep_versions = job.get("keep_versions")
    if keep_versions:
        return os.path.join(downloads_dir, name)
    job_dir = os.path.join(downloads_dir, name)
    if not os.path.isdir(job_dir):
        return job_dir
    version_dirs = [int(entry) for entry in os.listdir(job_dir) if entry.isdigit()]
    if not version_dirs:
        return job_dir
    latest = max(version_dirs)
    return os.path.join(job_dir, str(latest))


def _find_download(root: str, suffix: str) -> str:
    direct = os.path.join(root, suffix)
    if os.path.exists(direct):
        return direct
    target = os.path.basename(suffix)
    for dirpath, _, filenames in os.walk(root):
        if target not in filenames:
            continue
        candidate = os.path.join(dirpath, target)
        if candidate.endswith(suffix):
            return candidate
    return direct


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Download via curl config and verify file creation."
    )
    parser.add_argument("config", help="Path to config file")
    args = parser.parse_args(argv)

    config = load_config_file(args.config)
    workspace = next(
        (
            item
            for item in config.get("workspaces", [])
            if any(job.get("plugin") == "curl" for job in item.get("jobs", []))
        ),
        None,
    )
    if not workspace:
        print("No workspace with curl job found in config.", file=sys.stderr)
        return 1

    errors = validate_config(workspace)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    job = next((item for item in workspace.get("jobs", []) if item.get("plugin") == "curl"), None)
    if not job:
        print("No curl job found in config.", file=sys.stderr)
        return 1

    exit_code = app_main(["--config", args.config])

    workspace_dir = os.path.join(
        config.get("workspace_root", "downloads"),
        workspace.get("name", "workspace"),
    )
    downloads_dir = _latest_workspace_epoch_dir(workspace_dir)
    dest_path = _resolve_dest_path(
        {**workspace, "downloads_dir": downloads_dir}, job
    )
    if exit_code != 0:
        print(f"App returned non-zero exit: {exit_code}", file=sys.stderr)
        return exit_code
    if not os.path.exists(dest_path):
        print(f"Expected download missing: {dest_path}", file=sys.stderr)
        return 1

    _remove_manifest_files(os.path.dirname(dest_path))
    os.remove(dest_path)

    state_dir = os.path.join(
        config.get("state_dir", ".state"),
        workspace.get("name", "workspace"),
    )
    state_path = os.path.join(state_dir, "state.json")
    if os.path.exists(state_path):
        os.remove(state_path)
        _remove_empty_parents(state_dir, state_dir)

    _remove_empty_parents(os.path.dirname(dest_path), downloads_dir)

    return 0


def _remove_empty_parents(path: str, stop_at: str) -> None:
    stop_at = os.path.abspath(stop_at)
    current = os.path.abspath(path)
    while current.startswith(stop_at):
        try:
            os.rmdir(current)
        except OSError:
            break
        if current == stop_at:
            break
        current = os.path.dirname(current)


def _remove_manifest_files(path: str) -> None:
    try:
        entries = os.listdir(path)
    except OSError:
        return
    for entry in entries:
        if entry.startswith("manifest-") and entry.endswith(".json"):
            try:
                os.remove(os.path.join(path, entry))
            except OSError:
                continue


def _latest_workspace_epoch_dir(workspace_dir: str) -> str:
    if not os.path.isdir(workspace_dir):
        return workspace_dir
    epochs = [
        name for name in os.listdir(workspace_dir)
        if name.isdigit() and os.path.isdir(os.path.join(workspace_dir, name))
    ]
    if not epochs:
        return workspace_dir
    latest = str(max(int(name) for name in epochs))
    return os.path.join(workspace_dir, latest)


if __name__ == "__main__":
    raise SystemExit(main())
