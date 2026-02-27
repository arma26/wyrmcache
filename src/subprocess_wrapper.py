import os
import subprocess
from typing import Any, Dict, Mapping, Optional


def merge_subprocess_env(env: Optional[Mapping[str, Any]]) -> Dict[str, str]:
    merged: Dict[str, str] = {key: str(value) for key, value in os.environ.items()}
    if not env:
        return merged
    for key, value in env.items():
        merged[str(key)] = str(value)
    return merged


def run_subprocess(
    command: Any,
    *,
    shell: bool = False,
    capture_output: bool = True,
    text: bool = False,
    check: bool = False,
    env: Optional[Mapping[str, Any]] = None,
    cwd: Optional[str] = None,
    timeout: Optional[float] = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        shell=shell,
        capture_output=capture_output,
        text=text,
        check=check,
        env=merge_subprocess_env(env),
        cwd=cwd,
        timeout=timeout,
    )
