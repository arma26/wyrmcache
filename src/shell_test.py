import argparse
import os
import sys
from typing import Any, Dict, List

from .app import load_config, main as app_main
from .config_check import validate_config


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
    exit_code = app_main(["--config", args.config, "--downloads-dir", downloads_dir])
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


if __name__ == "__main__":
    raise SystemExit(main())
