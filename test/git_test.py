import argparse
import os
import shutil
import sys
import tempfile
from typing import Any, Dict, List

from src.app import load_config, main as app_main
from src.config_check import validate_config


def _remove_tree(path: str) -> None:
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        return


def _write_temp_config(config: Dict[str, Any], state_dir: str) -> str:
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("PyYAML is required. Install with: pip install pyyaml") from exc
    temp_config = dict(config)
    temp_config["state_dir"] = state_dir
    handle = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
    with handle:
        yaml.safe_dump(temp_config, handle)
    return handle.name


def _write_temp_global_config(workspace_root: str) -> str:
    handle = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
    with handle:
        handle.write(f"workspace_root: {workspace_root}\n")
        handle.write(f"temp_root: {os.path.join(workspace_root, '.tmp')}\n")
    return handle.name


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run git config and verify mirror creation."
    )
    parser.add_argument("config", help="Path to config YAML")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    errors = validate_config(config)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    job = next((item for item in config.get("jobs", []) if item.get("plugin") == "git"), None)
    if not job:
        print("No git job found in config.", file=sys.stderr)
        return 1

    dest = job.get("dest")
    if not dest:
        print("Git job missing dest.", file=sys.stderr)
        return 1
    base_downloads_dir = "download-test"
    os.makedirs(base_downloads_dir, exist_ok=True)
    downloads_dir = tempfile.mkdtemp(prefix="git-test-", dir=base_downloads_dir)
    temp_state_dir = os.path.join(downloads_dir, ".state")
    temp_config_path = _write_temp_config(config, temp_state_dir)
    global_config_path = _write_temp_global_config(downloads_dir)
    dest_path = os.path.join(downloads_dir, job.get("name", "git"), dest)
    marker_path = os.path.join(dest_path, ".mirror-status")

    try:
        exit_code = app_main(
            [
                "--config",
                temp_config_path,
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
    if not os.path.exists(marker_path):
        print(f"Expected mirror marker missing: {marker_path}", file=sys.stderr)
        return 1

    _remove_tree(downloads_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
