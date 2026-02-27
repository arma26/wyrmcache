import argparse
import sys
from typing import Any, Dict, List

from .app import load_config_file
from .job_types import job_name_for_config, job_type_for_config
from .plugins.html_index_wget_tar_plugin import HtmlIndexWgetTarPlugin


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
        if job_type_for_config(job) is None:
            errors.append(f"Job {index} is missing required key: type.")

    return errors


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a Wyrmcache config file")
    parser.add_argument("config", help="Path to config file")
    parser.add_argument(
        "--html-index-file",
        help="Local HTML file used to test html_index_wget_tar selection without network",
    )
    parser.add_argument(
        "--expect-selected-dir",
        help="Expected selected directory name for html_index_wget_tar selection checks",
    )
    parser.add_argument(
        "--selection-workspace",
        help="Optional workspace name filter for selection checks",
    )
    parser.add_argument(
        "--selection-job",
        help="Optional job name filter for selection checks",
    )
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
    errors.extend(_validate_html_index_selection(config, args))

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    return 0


def _validate_html_index_selection(config: Dict[str, Any], args: argparse.Namespace) -> List[str]:
    html_index_file = args.html_index_file
    if not html_index_file:
        return []
    plugin = HtmlIndexWgetTarPlugin()
    errors: List[str] = []
    matches = 0
    for workspace in config.get("workspaces", []):
        workspace_name = workspace.get("name", "workspace")
        if args.selection_workspace and workspace_name != args.selection_workspace:
            continue
        for job in workspace.get("jobs", []):
            if job_type_for_config(job) != plugin.name:
                continue
            job_name = job_name_for_config(job)
            if args.selection_job and job_name != args.selection_job:
                continue
            matches += 1
            job_copy = dict(job)
            job_copy["index_html_file"] = html_index_file
            try:
                listing = plugin.list_resources(job_copy, {"versions": {}})
            except Exception as exc:
                errors.append(f"{workspace_name}:{job_name}: {exc}")
                continue
            if not listing.resources:
                errors.append(f"{workspace_name}:{job_name}: no selected resource")
                continue
            selected_dir = listing.resources[0].meta.get("selected_dir")
            selected_url = listing.resources[0].meta.get("selected_url")
            print(
                f"{workspace_name}:{job_name}: selected_dir={selected_dir} selected_url={selected_url}",
                file=sys.stdout,
            )
            if args.expect_selected_dir and selected_dir != args.expect_selected_dir:
                errors.append(
                    f"{workspace_name}:{job_name}: expected selected dir '{args.expect_selected_dir}', got '{selected_dir}'"
                )
    if matches == 0:
        errors.append("No matching html_index_wget_tar jobs found for selection check")
    return errors


if __name__ == "__main__":
    raise SystemExit(main())
