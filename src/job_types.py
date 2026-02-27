from __future__ import annotations

from typing import Any, Dict


CORE_ACTION_TYPES = {"copy", "move"}
LEGACY_CORE_ACTION_TYPES = {"file_copy", "file_move"}


def job_type_for_config(job: Dict[str, Any]) -> str | None:
    value = job.get("type", job.get("plugin"))
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def is_core_action_type(job_type: str | None) -> bool:
    return job_type in CORE_ACTION_TYPES


def job_name_for_config(job: Dict[str, Any]) -> str:
    return str(job.get("name", job_type_for_config(job) or "job"))
