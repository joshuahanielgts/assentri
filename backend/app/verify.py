from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel

VERIFY_OUTPUT_MAX_BYTES = 20 * 1024


def build_allowed_commands() -> dict[str, list[str]]:
    """Build the allowlisted verification commands at call time."""
    return {
        "pytest": [sys.executable, "-m", "pytest", "-q"],
    }


class VerifyResult(BaseModel):
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool


def _truncate_output(raw: str | bytes | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw[:VERIFY_OUTPUT_MAX_BYTES].decode("utf-8", errors="replace")
    encoded = raw.encode("utf-8", errors="replace")
    if len(encoded) <= VERIFY_OUTPUT_MAX_BYTES:
        return raw
    return encoded[:VERIFY_OUTPUT_MAX_BYTES].decode("utf-8", errors="ignore")


def run_verification(
    repo_root: Path,
    command_key: str,
    timeout_s: int = 120,
) -> VerifyResult:
    """Execute an allowlisted verification command inside repo_root without a shell."""
    allowed = build_allowed_commands()
    if command_key not in allowed:
        raise ValueError(f"Unknown verification command key: {command_key}")
    argv = allowed[command_key]
    try:
        completed = subprocess.run(
            argv,
            shell=False,
            cwd=repo_root,
            timeout=timeout_s,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        return VerifyResult(
            returncode=-1,
            stdout=_truncate_output(exc.stdout),
            stderr=_truncate_output(exc.stderr),
            timed_out=True,
        )

    return VerifyResult(
        returncode=completed.returncode,
        stdout=_truncate_output(completed.stdout),
        stderr=_truncate_output(completed.stderr),
        timed_out=False,
    )
