from __future__ import annotations

from pathlib import Path

DEFAULT_SANDBOX_IMAGE = "python:3.12-slim"


def build_docker_pytest_argv(
    repo_root: Path,
    temp_copy: Path | None = None,
    *,
    image: str = DEFAULT_SANDBOX_IMAGE,
) -> list[str]:
    """Build a shell-free docker run argv for isolated pytest verification."""
    resolved_repo = repo_root.resolve()
    argv = [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--read-only",
        "-v",
        f"{resolved_repo}:/repo:ro",
    ]
    if temp_copy is not None:
        argv.extend(["-v", f"{temp_copy.resolve()}:/work:rw", "-w", "/work"])
    else:
        argv.extend(["--tmpfs", "/tmp:rw,nosuid", "-w", "/repo"])
    argv.extend([image, "python", "-m", "pytest", "-q"])
    return argv
