import time
from typing import Any, Dict, List, Optional, Tuple, Sequence

import apprise


def normalize_named_notifications(value: Any) -> Dict[str, Dict[str, Any]]:
    if value is None:
        return {}
    if not isinstance(value, list):
        raise ValueError("notifications must be a list of mappings")
    normalized: Dict[str, Dict[str, Any]] = {}
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError("notifications entries must be mappings")
        name = item.get("name")
        if not name:
            raise ValueError("notifications entries require a name")
        if name in normalized:
            raise ValueError(f"notifications entry name must be unique: {name}")
        handler = item.get("handler")
        if not handler:
            raise ValueError(f"notifications entry {name} requires a handler")
        config: Dict[str, Any] = {
            "name": str(name),
            "handler": _normalize_handler(handler),
        }
        if "enabled" in item:
            config["enabled"] = bool(item["enabled"])
        if "urls" in item:
            urls = item["urls"]
            if urls is None:
                urls = []
            elif isinstance(urls, str):
                urls = [urls]
            elif not isinstance(urls, list):
                raise ValueError("notifications urls must be a list")
            config["urls"] = urls
        if "max_chars" in item:
            config["max_chars"] = int(item["max_chars"])
        if "max_lines" in item:
            config["max_lines"] = int(item["max_lines"])
        if "rate_limit_seconds" in item:
            config["rate_limit_seconds"] = float(item["rate_limit_seconds"])
        if "notify_on" in item:
            config["notify_on"] = _normalize_notify_on(item["notify_on"])
        if "file_path" in item:
            config["file_path"] = str(item["file_path"])
        normalized[str(name)] = config
    return normalized


def format_job_notification_lines(
    job_config: Dict[str, Any],
    result: Any,
    error: Optional[Exception],
    transition: Optional[str] = None,
) -> List[str]:
    if job_config.get("notification_scope") == "workspace":
        return _format_workspace_notification_lines(
            job_config,
            result,
            error,
        )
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
    if transition == "failed_to_passing":
        lines.append("transition: failed_to_passing")
    return lines


def _format_workspace_notification_lines(
    job_config: Dict[str, Any],
    result: Any,
    error: Optional[Exception],
) -> List[str]:
    workspace_name = job_config.get("name", "workspace")
    lines = [f"workspace: {workspace_name}"]
    if error is not None:
        lines.append("status: error")
        lines.append(f"error: {error}")
        return lines
    lines.append("status: skipped")
    if result is not None:
        lines.append(f"message: {result.message}")
    filesystem_path = job_config.get("filesystem_path")
    if filesystem_path:
        lines.append(f"filesystem: {filesystem_path}")
    free_bytes = job_config.get("free_bytes")
    if isinstance(free_bytes, int):
        lines.append(f"free: {_format_notification_bytes(free_bytes)}")
    required_bytes = job_config.get("required_bytes")
    if isinstance(required_bytes, int):
        lines.append(f"required: {_format_notification_bytes(required_bytes)}")
    min_free_bytes = job_config.get("min_free_bytes")
    if isinstance(min_free_bytes, int):
        lines.append(f"minimum: {_format_notification_bytes(min_free_bytes)}")
    return lines


def _format_notification_bytes(value: int) -> str:
    if value < 1024:
        return f"{value}B"
    units = ("KiB", "MiB", "GiB", "TiB")
    size = float(value)
    for unit in units:
        size /= 1024.0
        if size < 1024.0 or unit == units[-1]:
            return f"{size:.1f}{unit}"
    return f"{value}B"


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
    def send(self, urls: List[str], title: str, body: str) -> None:
        if not urls:
            return
        apobj = apprise.Apprise()
        for url in urls:
            apobj.add(url)
        apobj.notify(title=title, body=body)


class StdoutSender:
    def send(self, urls: List[str], title: str, body: str) -> None:
        print(title)
        print(body)


class FileSender:
    def __init__(self, path: str) -> None:
        self._path = path

    def send(self, urls: List[str], title: str, body: str) -> None:
        with open(self._path, "a", encoding="utf-8") as handle:
            handle.write(title + "\n")
            handle.write(body + "\n")
            handle.write("-----\n")


class MultiSender:
    def __init__(self, senders: Sequence[Any]) -> None:
        self._senders = list(senders)

    def send(self, urls: List[str], title: str, body: str) -> None:
        for sender in self._senders:
            sender.send(urls, title, body)


class NullSender:
    def send(self, urls: List[str], title: str, body: str) -> None:
        return


class NotificationQueue:
    def __init__(self) -> None:
        self._groups: Dict[Tuple[Any, ...], Dict[str, Any]] = {}

    def enqueue(
        self,
        job_config: Dict[str, Any],
        result: Any,
        error: Optional[Exception],
        transition: Optional[str] = None,
    ) -> None:
        notifications = job_config.get("notifications") or []
        if isinstance(notifications, dict):
            notifications = [notifications]
        for config in notifications:
            if not config.get("enabled", True):
                continue
            notify_on = config.get("notify_on", ["all"])
            if not _should_notify(notify_on, result, error, transition):
                continue
            urls = config.get("urls") or []
            if not urls:
                continue
            key = (
                config.get("handler"),
                tuple(urls),
                config.get("file_path"),
                config.get("max_chars", 1800),
                config.get("max_lines", 25),
                config.get("rate_limit_seconds", 0.0),
            )
            group = self._groups.setdefault(key, {"config": config, "entries": []})
            group["entries"].append(
                format_job_notification_lines(job_config, result, error, transition=transition)
            )

    def groups(self) -> List[Dict[str, Any]]:
        return list(self._groups.values())


class AppriseNotificationPlugin:
    def __init__(self, sender_factory: Any) -> None:
        self._sender_factory = sender_factory

    def send(self, queue: NotificationQueue) -> None:
        for group in queue.groups():
            config = group["config"]
            entries = group["entries"]
            sender = self._sender_factory(config)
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
            urls = list(config.get("urls") or [])
            rate_limit = float(config.get("rate_limit_seconds", 0.0))
            for index, chunk in enumerate(chunks):
                sender.send(urls=urls, title=title, body=chunk)
                if rate_limit > 0 and index < len(chunks) - 1:
                    time.sleep(rate_limit)


def _normalize_notify_on(value: Any) -> List[str]:
    if value is None:
        return ["all"]
    if not isinstance(value, list):
        raise ValueError("notifications notify_on must be a list")
    values = value
    normalized = []
    for item in values:
        entry = str(item).strip().lower()
        if entry in ("all", "success", "error", "recovered"):
            normalized.append(entry)
        else:
            raise ValueError(
                "notifications notify_on must be all, success, error, or recovered"
            )
    return normalized or ["all"]


def _should_notify(
    notify_on: List[str],
    result: Any,
    error: Optional[Exception],
    transition: Optional[str],
) -> bool:
    if "all" in notify_on:
        return True
    if "recovered" in notify_on and transition == "failed_to_passing":
        return True
    if error is not None:
        return "error" in notify_on
    return "success" in notify_on


def _normalize_handler(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("notifications handler must be a string")
    entry = value.strip().lower()
    if entry not in ("apprise", "stdout", "file"):
        raise ValueError("notifications handler must be apprise, stdout, or file")
    return entry


def build_notification_sender(config: Optional[Dict[str, Any]]) -> Any:
    if not config:
        return NullSender()
    handler = config.get("handler")
    if handler == "apprise":
        return AppriseSender()
    if handler == "stdout":
        return StdoutSender()
    if handler == "file":
        return FileSender(config.get("file_path", "notifications.log"))
    raise ValueError("notifications handler must be apprise, stdout, or file")
