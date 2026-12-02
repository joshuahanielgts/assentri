from __future__ import annotations

import re

from pydantic import BaseModel

DIFF_MAX_BYTES = 200 * 1024
_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class DiffError(ValueError):
    """Raised when a proposed unified diff fails structural or size validation."""


class Hunk(BaseModel):
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[str]


def _normalize_diff_path(raw: str) -> str:
    path = raw.split("\t", 1)[0].strip().replace("\\", "/")
    if path.startswith("a/") or path.startswith("b/"):
        path = path[2:]
    while path.startswith("./"):
        path = path[2:]
    return path


def validate_unified_diff(diff: str, expected_file: str) -> None:
    """Validate unified diff headers, hunk presence, target path, and max byte size."""
    if not isinstance(diff, str) or not diff.strip():
        raise DiffError("Diff must be a non-empty string.")

    size_bytes = len(diff.encode("utf-8"))
    if size_bytes > DIFF_MAX_BYTES:
        raise DiffError(
            f"Diff exceeds maximum size of {DIFF_MAX_BYTES} bytes (got {size_bytes} bytes)."
        )

    expected_norm = expected_file.strip().replace("\\", "/")
    while expected_norm.startswith("./"):
        expected_norm = expected_norm[2:]
    if not expected_norm:
        raise DiffError("expected_file must be non-empty.")

    lines = diff.splitlines()
    old_headers = [line[4:] for line in lines if line.startswith("--- ")]
    new_headers = [line[4:] for line in lines if line.startswith("+++ ")]
    has_hunk = any(_HUNK_HEADER_RE.match(line) for line in lines)

    if not old_headers or not new_headers:
        raise DiffError("Unified diff must contain both '--- ' and '+++ ' file headers.")
    if not has_hunk:
        raise DiffError("Unified diff must contain at least one '@@' hunk header.")

    old_path = _normalize_diff_path(old_headers[0])
    new_path = _normalize_diff_path(new_headers[0])
    if old_path != expected_norm or new_path != expected_norm:
        raise DiffError(
            f"Diff header paths ({old_path!r}, {new_path!r}) do not match expected file {expected_norm!r}."
        )


def parse_hunks(diff: str) -> list[Hunk]:
    """Parse unified diff hunks and validate hunk header syntax and line prefixes."""
    if not isinstance(diff, str) or not diff.strip():
        raise DiffError("Diff must be a non-empty string.")

    hunks: list[Hunk] = []
    current: Hunk | None = None

    for line in diff.splitlines():
        if line.startswith("@@"):
            match = _HUNK_HEADER_RE.match(line)
            if not match:
                raise DiffError(f"Invalid hunk header: {line!r}")
            old_start = int(match.group(1))
            old_count = int(match.group(2)) if match.group(2) is not None else 1
            new_start = int(match.group(3))
            new_count = int(match.group(4)) if match.group(4) is not None else 1
            current = Hunk(
                old_start=old_start,
                old_count=old_count,
                new_start=new_start,
                new_count=new_count,
                lines=[],
            )
            hunks.append(current)
            continue

        if current is None:
            if line.startswith(("--- ", "+++ ")):
                continue
            raise DiffError(f"Unexpected line before first hunk: {line!r}")

        if line.startswith((" ", "-", "+")):
            current.lines.append(line)
        elif line == "\\ No newline at end of file":
            continue
        else:
            raise DiffError(f"Invalid hunk line prefix: {line!r}")

    if not hunks:
        raise DiffError("Unified diff contains no hunks.")
    return hunks


def validate_hunks_against_base(diff: str, base_text: str) -> None:
    """Validate that every hunk's counts, context, and removed lines match base_text."""
    hunks = parse_hunks(diff)
    base_lines = [ln.rstrip("\r\n") for ln in base_text.splitlines()]

    for hunk in hunks:
        old_seen = sum(1 for ln in hunk.lines if ln[0] in (" ", "-"))
        new_seen = sum(1 for ln in hunk.lines if ln[0] in (" ", "+"))
        if old_seen != hunk.old_count or new_seen != hunk.new_count:
            raise DiffError("hunk line count mismatch")

        offset = 0
        for ln in hunk.lines:
            if ln[0] in (" ", "-"):
                line_idx = hunk.old_start - 1 + offset
                line_num = hunk.old_start + offset
                if line_idx < 0 or line_idx >= len(base_lines):
                    raise DiffError(f"context mismatch at line {line_num}")
                expected_line = ln[1:].rstrip("\r\n")
                if base_lines[line_idx] != expected_line:
                    raise DiffError(f"context mismatch at line {line_num}")
                offset += 1
