import subprocess
import time
from typing import Any, Dict, Optional, Tuple

from ..core import _append_log, _log_subprocess_command
from ..subprocess_wrapper import run_subprocess


def run_logged_subprocess(
    command: Any,
    *,
    shell: bool = False,
    text: bool = False,
    env: Optional[Dict[str, Any]] = None,
    cwd: Optional[str] = None,
    timeout: Optional[float] = None,
    stdout_log_path: Optional[str] = None,
    stderr_log_path: Optional[str] = None,
    phase: str = "command",
    timeout_label: str = "command",
) -> Tuple[subprocess.CompletedProcess, Dict[str, float | int]]:
    _log_subprocess_command(stdout_log_path, command, shell=shell)
    started = time.perf_counter()
    try:
        result = run_subprocess(
            command,
            shell=shell,
            capture_output=True,
            text=text,
            check=False,
            env=env,
            cwd=cwd,
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, TimeoutError) as exc:
        if timeout is None:
            raise RuntimeError(f"{timeout_label} timed out") from exc
        raise RuntimeError(f"{timeout_label} timed out after {timeout} seconds") from exc
    elapsed = time.perf_counter() - started
    _append_log(stdout_log_path, result.stdout)
    _append_log(stderr_log_path, result.stderr)
    return result, {
        "phase": phase,
        "duration_s": elapsed,
        "return_code": result.returncode,
    }


def record_timing(
    meta: Dict[str, Any],
    phase: str,
    timing: Optional[Dict[str, float | int]],
) -> None:
    if not timing:
        return
    timings = meta.setdefault("otel_timings", {})
    payload = dict(timing)
    payload.pop("phase", None)
    timings[phase] = payload


def is_abs_path(path: str) -> bool:
    return path.startswith("/") or path.startswith("\\")
