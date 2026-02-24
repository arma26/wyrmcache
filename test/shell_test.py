import argparse
import os
import sys
import tempfile
from typing import Any, Dict, List

from src.app import load_config, main as app_main
from src.config_check import validate_config


def _find_download(root: str, suffix: str) -> str:
    direct = os.path.join(root, suffix)
    if os.path.exists(direct):
        return direct
    target = os.path.basename(suffix)
    for dirpath, _, filenames in os.walk(root):
        if target in filenames:
            return os.path.join(dirpath, target)
    return direct


def _write_temp_global_config(workspace_root: str) -> str:
    handle = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
    with handle:
        handle.write(f"workspace_root: {workspace_root}\n")
        handle.write(f"temp_root: {os.path.join(workspace_root, '.tmp')}\n")
    return handle.name


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run shell config and verify output creation."
    )
    parser.add_argument("config", help="Path to config YAML")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    errors = validate_config(config)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    job = next((item for item in config.get("jobs", []) if item.get("plugin") == "shell"), None)
    if not job:
        print("No shell job found in config.", file=sys.stderr)
        return 1

    downloads_dir = "download-test"
    global_config_path = _write_temp_global_config(downloads_dir)
    try:
        exit_code = app_main(
            [
                "--config",
                args.config,
                "--downloads-dir",
                downloads_dir,
                "--global-config",
                global_config_path,
            ]
        )
    finally:
        if os.path.exists(global_config_path):
            os.remove(global_config_path)

    if exit_code != 0:
        print(f"App returned non-zero exit: {exit_code}", file=sys.stderr)
        return exit_code

    dest = job.get("dest")
    if not dest:
        print("Shell job missing dest.", file=sys.stderr)
        return 1

    dest_path = _find_download(os.path.join(downloads_dir, job.get("name", "shell")), dest)
    if not os.path.exists(dest_path):
        print(f"Expected output missing: {dest_path}", file=sys.stderr)
        return 1

    _remove_manifest_files(os.path.dirname(dest_path))
    os.remove(dest_path)
    _remove_empty_parents(os.path.dirname(dest_path), downloads_dir)

    state_dir = config.get("state_dir", ".state")
    state_path = os.path.join(state_dir, "state.json")
    if os.path.exists(state_path):
        os.remove(state_path)
        _remove_empty_parents(state_dir, state_dir)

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


if __name__ == "__main__":
    raise SystemExit(main())
