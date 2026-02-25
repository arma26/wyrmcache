import argparse
import sys
from typing import Any, Dict, List

from .app import load_config_file


def validate_config(config: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    job_defaults = config.get("job_defaults", {})
    if job_defaults is None:
        job_defaults = {}
    if not isinstance(job_defaults, dict):
        errors.append("Config field 'job_defaults' must be a mapping when provided.")

    jobs = config.get("jobs", [])
    if not isinstance(jobs, list):
        errors.append("Config field 'jobs' must be a list when provided.")
        return errors

    for index, job in enumerate(jobs):
        if not isinstance(job, dict):
            errors.append(f"Job {index} must be a mapping.")
            continue
        if "plugin" not in job:
            errors.append(f"Job {index} is missing required key: plugin.")

    return errors


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a Wyrmcache config file")
    parser.add_argument("config", help="Path to config file")
    args = parser.parse_args(argv)

    try:
        config = load_config_file(args.config)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1

    errors: List[str] = []
    for workspace in config.get("workspaces", []):
        name = workspace.get("name", "workspace")
        for error in validate_config(workspace):
            errors.append(f"{name}: {error}")

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
