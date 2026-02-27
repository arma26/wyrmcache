import os
from typing import Any, Dict, Optional

from ..core import Plugin, RemoteResource, ResourceListing, resolve_job_cwd
from .common import is_abs_path, record_timing, run_logged_subprocess


class GitShallowClonePlugin(Plugin):
    name = "git_shallow_clone"

    def list_resources(
        self, job: Dict[str, Any], local_state: Dict[str, Any]
    ) -> ResourceListing:
        url = job.get("url")
        if not url:
            raise ValueError("git_shallow_clone plugin requires 'url'")

        dest = job.get("dest")
        if not dest:
            raise ValueError("git_shallow_clone plugin requires 'dest'")
        if is_abs_path(dest):
            raise ValueError("git_shallow_clone plugin dest must be a relative path")

        output_dir = job.get("output_dir")
        if not output_dir or not isinstance(output_dir, str):
            raise ValueError("git_shallow_clone plugin requires job output_dir")

        depth = _normalize_depth(job.get("depth", 1))
        ref = _normalize_ref(job.get("ref", "HEAD"))
        clean = _normalize_bool(job.get("clean", True), "clean")
        job_env = job.get("env")
        job_cwd = resolve_job_cwd(job)
        job_name = job.get("name", job.get("plugin", "job"))
        resource_key = f"{job_name}:{url}:{dest}:{ref}"
        versions = local_state.get("versions", {})
        local_version = versions.get(resource_key)

        remote_sha, remote_state, ls_remote_timing = _run_ls_remote(
            url=url,
            ref=ref,
            env=job_env,
            stdout_log_path=job.get("stdout_log_path"),
            stderr_log_path=job.get("stderr_log_path"),
            cwd=job_cwd,
        )
        repo_dir = os.path.abspath(os.path.join(output_dir, dest))

        return ResourceListing(
            resources=[
                RemoteResource(
                    key=resource_key,
                    relative_path=os.path.join(dest, ".clone-status"),
                    remote_version=remote_sha,
                    local_version=local_version,
                    meta={
                        "url": url,
                        "dest": dest,
                        "ref": ref,
                        "depth": depth,
                        "clean": clean,
                        "repo_dir": repo_dir,
                        "remote_state": remote_state,
                        "env": job_env,
                        "cwd": job_cwd,
                        "otel_timings": (
                            {"ls_remote": ls_remote_timing} if ls_remote_timing else {}
                        ),
                        "stdout_log_path": job.get("stdout_log_path"),
                        "stderr_log_path": job.get("stderr_log_path"),
                    },
                )
            ]
        )

    def fetch(self, resource: RemoteResource, temp_path: str) -> None:
        repo_dir = resource.meta["repo_dir"]
        url = resource.meta["url"]
        ref = resource.meta["ref"]
        depth = resource.meta["depth"]
        clean = resource.meta["clean"]
        env = resource.meta.get("env")
        cwd = resource.meta.get("cwd")
        stdout_log_path = resource.meta.get("stdout_log_path")
        stderr_log_path = resource.meta.get("stderr_log_path")

        os.makedirs(os.path.dirname(repo_dir), exist_ok=True)
        git_dir = os.path.join(repo_dir, ".git")
        if not os.path.isdir(git_dir):
            clone_cmd = _build_clone_cmd(url=url, repo_dir=repo_dir, ref=ref, depth=depth)
            result, timing = run_logged_subprocess(
                clone_cmd,
                shell=False,
                text=True,
                env=env,
                cwd=cwd,
                stdout_log_path=stdout_log_path,
                stderr_log_path=stderr_log_path,
                phase="clone",
                timeout_label="git shallow clone",
            )
            record_timing(resource.meta, "clone", timing)
            if result.returncode != 0:
                raise RuntimeError((result.stderr or "").strip() or "git clone failed")
        else:
            _run_update(
                repo_dir=repo_dir,
                ref=ref,
                depth=depth,
                clean=clean,
                env=env,
                cwd=cwd,
                stdout_log_path=stdout_log_path,
                stderr_log_path=stderr_log_path,
                meta=resource.meta,
            )

        with open(temp_path, "wb") as handle:
            handle.write(resource.meta.get("remote_state", b""))

    def format_error(self, exc: Exception) -> str:
        return f"git_shallow_clone plugin error: {exc}"


def _run_ls_remote(
    *,
    url: str,
    ref: str,
    env: Optional[Dict[str, Any]],
    stdout_log_path: Optional[str],
    stderr_log_path: Optional[str],
    cwd: Optional[str],
) -> tuple[str, bytes, Dict[str, float | int]]:
    result, timing = run_logged_subprocess(
        ["git", "ls-remote", url, ref],
        shell=False,
        text=False,
        env=env,
        cwd=cwd,
        stdout_log_path=stdout_log_path,
        stderr_log_path=stderr_log_path,
        phase="ls_remote",
        timeout_label="git ls-remote",
    )
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(stderr or "git ls-remote failed")
    body = result.stdout or b""
    remote_sha = _parse_first_sha(body)
    if not remote_sha:
        raise RuntimeError(f"git ls-remote returned no SHA for ref '{ref}'")
    return remote_sha, body, timing


def _run_update(
    *,
    repo_dir: str,
    ref: str,
    depth: int,
    clean: bool,
    env: Optional[Dict[str, Any]],
    cwd: Optional[str],
    stdout_log_path: Optional[str],
    stderr_log_path: Optional[str],
    meta: Dict[str, Any],
) -> None:
    cmds = _build_update_cmds(repo_dir=repo_dir, ref=ref, depth=depth, clean=clean)
    phase_names = ["fetch", "reset"]
    if clean:
        phase_names.append("clean")
    for phase, cmd in zip(phase_names, cmds):
        result, timing = run_logged_subprocess(
            cmd,
            shell=False,
            text=True,
            env=env,
            cwd=cwd,
            stdout_log_path=stdout_log_path,
            stderr_log_path=stderr_log_path,
            phase=phase,
            timeout_label=f"git {phase}",
        )
        record_timing(meta, phase, timing)
        if result.returncode != 0:
            raise RuntimeError((result.stderr or "").strip() or f"git {phase} failed")


def _parse_first_sha(body: bytes) -> Optional[str]:
    text = body.decode("utf-8", errors="replace").strip()
    if not text:
        return None
    first_line = text.splitlines()[0]
    parts = first_line.split()
    if not parts:
        return None
    return parts[0]


def _build_clone_cmd(*, url: str, repo_dir: str, ref: str, depth: int) -> list[str]:
    cmd = ["git", "clone", "--depth", str(depth)]
    if ref != "HEAD":
        cmd.extend(["--branch", ref, "--single-branch"])
    cmd.extend([url, repo_dir])
    return cmd


def _build_update_cmds(*, repo_dir: str, ref: str, depth: int, clean: bool) -> list[list[str]]:
    if ref == "HEAD":
        fetch_cmd = ["git", "-C", repo_dir, "fetch", "--depth", str(depth), "origin"]
    else:
        fetch_cmd = ["git", "-C", repo_dir, "fetch", "--depth", str(depth), "origin", ref]
    reset_cmd = ["git", "-C", repo_dir, "reset", "--hard", "FETCH_HEAD"]
    cmds = [fetch_cmd, reset_cmd]
    if clean:
        cmds.append(["git", "-C", repo_dir, "clean", "-fdx"])
    return cmds


def _normalize_depth(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("git_shallow_clone plugin depth must be a positive integer")
    try:
        depth = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("git_shallow_clone plugin depth must be a positive integer") from exc
    if depth <= 0:
        raise ValueError("git_shallow_clone plugin depth must be a positive integer")
    return depth


def _normalize_ref(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("git_shallow_clone plugin ref must be a non-empty string")
    return value.strip()


def _normalize_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"git_shallow_clone plugin {field_name} must be a boolean")
    return value
