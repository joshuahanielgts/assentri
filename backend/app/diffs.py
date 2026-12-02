from __future__ import annotations

import re

DIFF_MAX_BYTES = 200 * 1024
_HUNK_HEADER_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+\d+(?:,\d+)?\s+@@")


class DiffError(ValueError):
    """Raised when a proposed unified diff fails structural or size validation."""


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
