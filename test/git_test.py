import argparse
import os
import sys
from typing import Any, Dict, List

from src.app import load_config_file
from src.config_check import validate_config
from src.app import main as app_main


def _resolve_dest_path(config: Dict[str, Any], job: Dict[str, Any]) -> str:
    downloads_dir = config.get("downloads_dir", "downloads")
    name = job.get("name", job.get("plugin", "job"))
    dest = job.get("dest")
    if not dest:
        dest = "repo.git"
    if os.path.isabs(dest):
        return dest
    output_dir = job.get("output_dir")
    root = output_dir or os.path.join(downloads_dir, name)
    return os.path.join(root, dest)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mirror a git repo and verify output."\
    )
    parser.add_argument("config", help="Path to config file")
    args = parser.parse_args(argv)

    config = load_config_file(args.config)
    workspace = next(
        (
            item
            for item in config.get("workspaces", [])
            if any(job.get("plugin") == "git" for job in item.get("jobs", []))
        ),
        None,
    )
    if not workspace:
        print("No workspace with git job found in config.", file=sys.stderr)
        return 1

    errors = validate_config(workspace)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    job = next((item for item in workspace.get("jobs", []) if item.get("plugin") == "git"), None)
    if not job:
        print("No git job found in config.", file=sys.stderr)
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
        print(f"Expected repo missing: {dest_path}", file=sys.stderr)
        return 1

    _remove_git_dir(dest_path)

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


def _remove_git_dir(path: str) -> None:
    if not os.path.isdir(path):
        return
    for dirpath, dirnames, filenames in os.walk(path, topdown=False):
        for filename in filenames:
            try:
                os.remove(os.path.join(dirpath, filename))
            except OSError:
                continue
        for dirname in dirnames:
            try:
                os.rmdir(os.path.join(dirpath, dirname))
            except OSError:
                continue
    try:
        os.rmdir(path)
    except OSError:
        return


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
