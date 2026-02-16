import time
from typing import Any, Dict, List, Optional, Tuple

import apprise


def normalize_notifications(value: Any) -> Optional[Dict[str, Any]]:
    if value is None:
        return None
    if value is False:
        return {
            "enabled": False,
            "urls": [],
            "max_chars": 1800,
            "max_lines": 25,
            "rate_limit_seconds": 0.0,
        }
    if not isinstance(value, dict):
        raise ValueError("notifications must be a mapping when provided")
    normalized: Dict[str, Any] = {}
    if "enabled" in value:
        normalized["enabled"] = bool(value["enabled"])
    if "urls" in value:
        urls = value["urls"]
        if urls is None:
            urls = []
        elif isinstance(urls, str):
            urls = [urls]
        elif not isinstance(urls, list):
            raise ValueError("notifications urls must be a list")
        normalized["urls"] = urls
    if "max_chars" in value:
        normalized["max_chars"] = int(value["max_chars"])
    if "max_lines" in value:
        normalized["max_lines"] = int(value["max_lines"])
    if "rate_limit_seconds" in value:
        normalized["rate_limit_seconds"] = float(value["rate_limit_seconds"])
    return normalized


def merge_notifications(
    global_config: Optional[Dict[str, Any]], job_config: Any
) -> Optional[Dict[str, Any]]:
    if job_config is None:
        return global_config
    if job_config is False:
        return {
            "enabled": False,
            "urls": [],
            "max_chars": 1800,
            "max_lines": 25,
            "rate_limit_seconds": 0.0,
        }
    if not isinstance(job_config, dict):
        raise ValueError("job notifications must be a mapping when provided")
    merged = dict(global_config or {})
    if "enabled" in job_config:
        merged["enabled"] = bool(job_config["enabled"])
    if "urls" in job_config:
        urls = job_config["urls"]
        if urls is None:
            urls = []
        elif isinstance(urls, str):
            urls = [urls]
        elif not isinstance(urls, list):
            raise ValueError("notifications urls must be a list")
        merged["urls"] = urls
    if "max_chars" in job_config:
        merged["max_chars"] = int(job_config["max_chars"])
    if "max_lines" in job_config:
        merged["max_lines"] = int(job_config["max_lines"])
    if "rate_limit_seconds" in job_config:
        merged["rate_limit_seconds"] = float(job_config["rate_limit_seconds"])
    merged.setdefault("enabled", True)
    merged.setdefault("urls", [])
    merged.setdefault("max_chars", 1800)
    merged.setdefault("max_lines", 25)
    merged.setdefault("rate_limit_seconds", 0.0)
    return merged


def format_job_notification_lines(
    job_config: Dict[str, Any],
    result: Any,
    error: Optional[Exception],
) -> List[str]:
    job_name = job_config.get("name", job_config.get("plugin", "job"))
    lines = [f"job: {job_name}"]
    if error is not None:
        lines.append("status: error")
        lines.append(f"error: {error}")
        return lines
    if result is None:
        lines.append("status: unknown")
        return lines
    lines.append("status: ok")
    lines.append(f"updated: {result.updated}")
    lines.append(f"changed: {result.changed}")
    lines.append(f"skipped: {result.skipped}")
    lines.append(f"message: {result.message}")
    return lines


def chunk_notification_lines(
    lines: List[str],
    max_lines: int,
    max_chars: int,
) -> List[str]:
    if not lines:
        return []
    if max_lines <= 0:
        max_lines = len(lines)
    if max_chars <= 0:
        max_chars = 100000
    chunks: List[str] = []
    current: List[str] = []
    current_len = 0
    for line in lines:
        line_len = len(line)
        extra = line_len + (1 if current else 0)
        if current and (len(current) + 1 > max_lines or current_len + extra > max_chars):
            chunks.append("\n".join(current))
            current = [line]
            current_len = line_len
            continue
        if current:
            current.append(line)
            current_len += extra
        else:
            current = [line]
            current_len = line_len
    if current:
        chunks.append("\n".join(current))
    return chunks


def build_notification_chunks(
    entries: List[List[str]],
    max_lines: int,
    max_chars: int,
) -> List[str]:
    if not entries:
        return []
    lines: List[str] = []
    for index, entry in enumerate(entries):
        if index:
            lines.append("-----")
        lines.extend(entry)
    return chunk_notification_lines(lines, max_lines=max_lines, max_chars=max_chars)


class AppriseSender:
    def send(
        self,
        urls: List[str],
        title: str,
        chunks: List[str],
        rate_limit_seconds: float,
    ) -> None:
        if not urls or not chunks:
            return
        apobj = apprise.Apprise()
        for url in urls:
            apobj.add(url)
        for index, chunk in enumerate(chunks):
            apobj.notify(title=title, body=chunk)
            if rate_limit_seconds > 0 and index < len(chunks) - 1:
                time.sleep(rate_limit_seconds)


class NotificationQueue:
    def __init__(self) -> None:
        self._groups: Dict[Tuple[Any, ...], Dict[str, Any]] = {}

    def enqueue(
        self,
        job_config: Dict[str, Any],
        result: Any,
        error: Optional[Exception],
    ) -> None:
        notifications = job_config.get("notifications") or {}
        if not notifications.get("enabled", True):
            return
        urls = notifications.get("urls") or []
        if not urls:
            return
        key = (
            tuple(urls),
            notifications.get("max_chars", 1800),
            notifications.get("max_lines", 25),
            notifications.get("rate_limit_seconds", 0.0),
        )
        group = self._groups.setdefault(key, {"config": notifications, "entries": []})
        group["entries"].append(format_job_notification_lines(job_config, result, error))

    def groups(self) -> List[Dict[str, Any]]:
        return list(self._groups.values())


class AppriseNotificationPlugin:
    def __init__(self, sender: Any) -> None:
        self._sender = sender

    def send(self, queue: NotificationQueue) -> None:
        for group in queue.groups():
            config = group["config"]
            entries = group["entries"]
            chunks = build_notification_chunks(
                entries,
                max_lines=int(config.get("max_lines", 25)),
                max_chars=int(config.get("max_chars", 1800)),
            )
            if not chunks:
                continue
            title = (
                f"Wyrmcache: {len(entries)} job(s)"
                if len(entries) > 1
                else "Wyrmcache: job"
            )
            self._sender.send(
                urls=list(config.get("urls") or []),
                title=title,
                chunks=chunks,
                rate_limit_seconds=float(config.get("rate_limit_seconds", 0.0)),
            )
