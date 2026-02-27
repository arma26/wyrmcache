from __future__ import annotations

import os
from typing import Any, Dict

from .core import (
    PluginResult,
    _cleanup_temp_root,
    _set_plugin_timing_attributes,
    download_to_temp,
    ensure_dir,
    finalize_download,
    get_tracer,
    mark_span_error,
    resolve_job_cwd,
    resolve_job_config,
    resolve_resource_path,
    start_span,
)
from .job_types import job_name_for_config, job_type_for_config
from .plugins.file_ops_plugin import FileCopyPlugin, FileMovePlugin


CORE_ACTIONS = {
    "copy": FileCopyPlugin,
    "move": FileMovePlugin,
}


def run_core_action_job(job: Dict[str, Any], state: Any, downloads_dir: str) -> PluginResult:
    job_config = resolve_job_config(job, downloads_dir)
    job_type = job_type_for_config(job_config)
    action_cls = CORE_ACTIONS.get(job_type)
    if action_cls is None:
        raise ValueError(f"Unknown core action type: {job_type}")
    action = action_cls()
    job_name = job_name_for_config(job_config)
    ensure_dir(job_config["output_dir"])
    local_state = {"versions": {}}
    listing = action.list_resources(job_config, local_state)
    pending_state = dict(listing.state_updates)
    if not listing.resources:
        return PluginResult(updated=False, message=listing.message or "no files")

    updated = 0
    skipped = 0
    tracer = get_tracer()
    for resource in listing.resources:
        with start_span(
            tracer,
            "wyrmcache.download",
            {
                "plugin.name": job_type,
                "resource.key": resource.key,
                "resource.relative_path": resource.relative_path,
            },
        ) as download_span:
            try:
                abs_dest_path = resolve_resource_path(job_config, resource.relative_path)
                ensure_dir(os.path.dirname(abs_dest_path))
                temp_path = download_to_temp(abs_dest_path, job_config.get("temp_root"), job_name)
                action.fetch(resource, temp_path)
                _set_plugin_timing_attributes(download_span, resource.meta.get("otel_timings"))
                updated_flag, final_path = finalize_download(
                    temp_path,
                    abs_dest_path,
                    None,
                    None,
                    None,
                    overwrite_existing=job_config.get("overwrite_destination", False),
                )
                if updated_flag:
                    updated += 1
                    if final_path and resource.meta.get("file_mode") is not None:
                        os.chmod(final_path, int(resource.meta["file_mode"]))
                else:
                    skipped += 1
                action.after_finalize(resource, updated_flag, final_path)
                _set_plugin_timing_attributes(download_span, resource.meta.get("otel_timings"))
                if download_span is not None:
                    download_span.set_attribute("download.updated", updated_flag)
                    download_span.set_attribute("download.skipped", not updated_flag)
                    if final_path:
                        download_span.set_attribute("download.final_path", final_path)
            except Exception as exc:
                if download_span is not None:
                    mark_span_error(download_span, exc)
                raise RuntimeError(action.format_error(exc)) from exc

    action.after_job(job_config, pending_state)
    _cleanup_temp_root(job_config.get("temp_root"), job_name)
    if updated:
        if skipped:
            return PluginResult(
                updated=True,
                message=f"applied {updated} file action(s), skipped {skipped}",
                changed=updated,
                skipped=skipped,
            )
        return PluginResult(
            updated=True,
            message=f"applied {updated} file action(s)",
            changed=updated,
        )
    return PluginResult(updated=False, message=listing.message or "no file changes", skipped=skipped)
