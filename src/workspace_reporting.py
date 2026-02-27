import sys
from typing import Any, Dict, List, Tuple

from .job_types import job_name_for_config, job_type_for_config
from .workspace_helpers import _colorize


def _print_summary(total_changed: int, total_skipped: int, errors: int) -> None:
    summary_parts = [
        "Summary:",
        _colorize(f"downloaded={total_changed}", "green") if total_changed else "downloaded=0",
        _colorize(f"skipped={total_skipped}", "yellow") if total_skipped else "skipped=0",
        _colorize(f"errors={errors}", "red") if errors else "errors=0",
    ]
    print(" ".join(summary_parts))


def _print_job_table_header(jobs: List[Dict[str, Any]]) -> Tuple[int, int, int, int]:
    name_width = max(
        len("job"),
        max((len(job_name_for_config(job)) for job in jobs), default=3),
    ) + 1
    plugin_width = max(
        len("plugin"),
        max((len(job_type_for_config(job) or "") for job in jobs), default=6),
    ) + 1
    status_width = max(len("status"), len("error"), len("skipped")) + 1
    updated_width = max(len("updated"), len("False")) + 1
    header = (
        f"{'job'.ljust(name_width)} "
        f"{'plugin'.ljust(plugin_width)} "
        f"{'status'.ljust(status_width)} "
        f"{'updated'.ljust(updated_width)} "
        "message"
    )
    print(header)
    return name_width, plugin_width, status_width, updated_width


def _print_disabled_workspace_jobs(workspace: Dict[str, Any]) -> int:
    jobs = workspace.get("jobs", [])
    print(f"Jobs: {len(jobs)}", file=sys.stderr)
    name_width, plugin_width, status_width, updated_width = _print_job_table_header(jobs)
    skipped = 0
    for job in jobs:
        name = job_name_for_config(job)
        plugin_name = job_type_for_config(job) or ""
        message = _colorize("Job disabled", "yellow")
        print(
            f"{name.ljust(name_width)} "
            f"{plugin_name.ljust(plugin_width)} "
            f"{'skipped'.ljust(status_width)} "
            f"{'False'.ljust(updated_width)} "
            f"{message}"
        )
        skipped += 1
    return skipped
