from __future__ import annotations

import hashlib
import os
import tempfile
import uuid
from pathlib import Path

from pydantic import BaseModel

from app.diffs import DiffError, parse_hunks, validate_hunks_against_base, validate_unified_diff
from app.tools import RepoTools


class StaleBaseError(RuntimeError):
    """Raised when the target file's SHA-256 differs from the recorded base SHA-256."""


class ApplyResult(BaseModel):
    file: str
    backup_path: Path
    old_sha256: str
    new_sha256: str


def _apply_hunks(diff: str, base_text: str) -> str:
    hunks = parse_hunks(diff)
    eol = "\r\n" if "\r\n" in base_text else "\n"
    had_trailing_nl = base_text.endswith(("\n", "\r"))
    base_lines = [ln.rstrip("\r\n") for ln in base_text.splitlines()]

    out_lines: list[str] = []
    cursor = 0

    for hunk in hunks:
        start_idx = hunk.old_start if hunk.old_count == 0 else hunk.old_start - 1
        if start_idx < cursor or start_idx > len(base_lines):
            raise DiffError(f"Hunk out of order or out of bounds at line {hunk.old_start}.")

        out_lines.extend(base_lines[cursor:start_idx])
        for ln in hunk.lines:
            prefix = ln[0]
            body = ln[1:].rstrip("\r\n")
            if prefix in (" ", "+"):
                out_lines.append(body)
        cursor = start_idx + hunk.old_count

    out_lines.extend(base_lines[cursor:])
    result = eol.join(out_lines)
    if had_trailing_nl and out_lines:
        result += eol
    return result


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent),
        prefix=".assentri_",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def apply_change(
    repo_root: Path,
    rel_path: str,
    diff: str,
    expected_sha256: str,
    *,
    change_id: str | None = None,
) -> ApplyResult:
    """Safely apply a unified diff with SHA-256 stale check, backup, and atomic replace."""
    tools = RepoTools(repo_root)
    target, norm_rel = tools.resolve_existing_file(rel_path)

    original_bytes = target.read_bytes()
    actual_sha256 = hashlib.sha256(original_bytes).hexdigest()
    if actual_sha256 != expected_sha256:
        raise StaleBaseError(
            f"Stale base for '{norm_rel}': expected SHA-256 {expected_sha256}, got {actual_sha256}."
        )

    try:
        base_text = original_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DiffError(f"Target file '{norm_rel}' is not valid UTF-8: {exc}") from exc

    validate_unified_diff(diff, norm_rel)
    validate_hunks_against_base(diff, base_text)
    new_text = _apply_hunks(diff, base_text)
    new_bytes = new_text.encode("utf-8")

    backup_id = change_id or uuid.uuid4().hex[:12]
    backup_path = tools.root / ".assentri" / "backup" / backup_id / Path(*norm_rel.split("/"))
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path.write_bytes(original_bytes)

    try:
        _atomic_write_bytes(target, new_bytes)
    except Exception:
        # Restore exact original bytes on any failure after backup creation.
        target.write_bytes(original_bytes)
        raise

    new_sha256 = hashlib.sha256(new_bytes).hexdigest()
    return ApplyResult(
        file=norm_rel,
        backup_path=backup_path,
        old_sha256=actual_sha256,
        new_sha256=new_sha256,
    )


def restore_backup(repo_root: Path, rel_path: str, backup_path: Path) -> None:
    """Restore target file bytes from backup atomically."""
    tools = RepoTools(repo_root)
    target, _ = tools.resolve_existing_file(rel_path)
    backup_bytes = backup_path.read_bytes()
    _atomic_write_bytes(target, backup_bytes)
