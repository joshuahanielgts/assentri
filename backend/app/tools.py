from __future__ import annotations

import hashlib
import os
import re
from fnmatch import fnmatch
from pathlib import Path, PureWindowsPath
from typing import Any

SKIP_DIRS: frozenset[str] = frozenset(
    {".git", "node_modules", ".venv", "__pycache__", "dist"}
)
LIST_DIR_MAX_ENTRIES = 200
READ_FILE_MAX_LINES = 300
READ_FILE_MAX_BYTES = 64 * 1024
BINARY_SNIFF_BYTES = 8 * 1024
SEARCH_DEFAULT_MAX_RESULTS = 50
SEARCH_HARD_MAX_RESULTS = 200
SEARCH_MAX_LINE_CHARS = 500


class ToolError(ValueError):
    """Raised when a repository tool call fails validation or safety checks."""


class ToolArgumentError(ToolError):
    """Raised when a tool is invoked with invalid or degenerate arguments."""


class PathSecurityError(ToolError):
    """Raised when a path attempts traversal or escapes the repository root."""


def _normalize_rel_input(rel_path: str) -> str:
    if not isinstance(rel_path, str):
        raise ToolError("Path must be a string.")
    if "\x00" in rel_path:
        raise PathSecurityError("Path contains NUL byte.")
    cleaned = rel_path.strip()
    if not cleaned:
        raise PathSecurityError("Path must not be empty.")
    return cleaned


def _matches_glob(rel_posix: str, glob: str) -> bool:
    """Match a POSIX relative path against a glob pattern, supporting '**/'."""
    if not glob or glob == "**/*" or glob == "*":
        return True
    if fnmatch(rel_posix, glob):
        return True
    if glob.startswith("**/"):
        return fnmatch(rel_posix, glob[3:])
    return False


def _is_binary_bytes(sample: bytes) -> bool:
    return b"\x00" in sample


class RepoTools:
    """Read-only repository inspection tools scoped strictly to a single root directory.

    Tracks two distinct sets of touched relative paths (combined via `files_touched`):
    - `files_read`: files whose contents were actually returned by `read_file`.
    - `files_observed`: files that appeared in `search` match results or `list_dir` entries.
    """

    def __init__(self, root: str | Path) -> None:
        root_path = Path(root)
        if not root_path.exists() or not root_path.is_dir():
            raise ToolError(f"Repository root does not exist or is not a directory: {root}")
        self.root: Path = root_path.resolve(strict=True)
        self.files_read: set[str] = set()
        self.files_observed: set[str] = set()

    @property
    def files_touched(self) -> set[str]:
        """Union of `files_read` and `files_observed`."""
        return self.files_read | self.files_observed

    def _resolve_safe_path(self, rel_path: str, *, must_exist: bool = True) -> Path:
        cleaned = _normalize_rel_input(rel_path)

        win_path = PureWindowsPath(cleaned)
        if win_path.is_absolute() or win_path.drive or cleaned.startswith(("/", "\\")):
            raise PathSecurityError(f"Absolute paths are not allowed: {rel_path}")

        if ".." in win_path.parts:
            raise PathSecurityError(f"Path traversal ('..') is not allowed: {rel_path}")

        candidate = self.root / Path(*win_path.parts)
        try:
            resolved = candidate.resolve(strict=must_exist)
        except FileNotFoundError as exc:
            raise ToolError(f"Path does not exist: {rel_path}") from exc
        except OSError as exc:
            raise ToolError(f"Invalid path '{rel_path}': {exc}") from exc

        if not resolved.is_relative_to(self.root):
            raise PathSecurityError(
                f"Path escapes repository root (symlink or traversal): {rel_path}"
            )
        return resolved

    def _to_rel_posix(self, resolved_path: Path) -> str:
        rel = resolved_path.relative_to(self.root)
        return "." if str(rel) == "." else rel.as_posix()

    def list_dir(self, rel_path: str = ".") -> dict[str, Any]:
        """List sorted directory entries (file/dir), capped at 200 entries."""
        target = self._resolve_safe_path(rel_path, must_exist=True)
        if not target.is_dir():
            raise ToolError(f"Not a directory: {rel_path}")

        raw_entries = sorted(target.iterdir(), key=lambda p: (p.name.lower(), p.name))
        entries: list[dict[str, str]] = []
        truncated = False

        for child in raw_entries:
            if len(entries) >= LIST_DIR_MAX_ENTRIES:
                truncated = True
                break
            try:
                resolved_child = child.resolve(strict=True)
            except OSError:
                continue
            if not resolved_child.is_relative_to(self.root):
                # Do not expose or traverse symlinks pointing outside the repo root.
                continue

            entry_type = "dir" if resolved_child.is_dir() else "file"
            entries.append({"name": child.name, "type": entry_type})
            if entry_type == "file":
                self.files_observed.add(self._to_rel_posix(resolved_child))

        return {
            "path": self._to_rel_posix(target),
            "entries": entries,
            "truncated": truncated,
        }

    def read_file(
        self,
        rel_path: str,
        start_line: int = 1,
        end_line: int = 200,
    ) -> dict[str, Any]:
        """Read numbered lines from a text file, capped at 300 lines and 64 KB."""
        if start_line < 1:
            raise ToolError("start_line must be >= 1.")
        if end_line < start_line:
            raise ToolError("end_line must be >= start_line.")

        target = self._resolve_safe_path(rel_path, must_exist=True)
        if not target.is_file():
            raise ToolError(f"Not a regular file: {rel_path}")

        with target.open("rb") as fh:
            head = fh.read(BINARY_SNIFF_BYTES)
        if _is_binary_bytes(head):
            raise ToolError(f"Binary file rejected: {self._to_rel_posix(target)}")

        requested_end = min(end_line, start_line + READ_FILE_MAX_LINES - 1)
        line_capped = end_line > requested_end

        selected_lines: list[str] = []
        byte_total = 0
        byte_capped = False
        total_lines = 0

        with target.open("r", encoding="utf-8", errors="replace") as fh:
            for lineno, raw_line in enumerate(fh, start=1):
                total_lines = lineno
                if lineno < start_line:
                    continue
                if lineno > requested_end:
                    continue

                formatted = f"{lineno}: {raw_line.rstrip(chr(10)).rstrip(chr(13))}"
                encoded_len = len(formatted.encode("utf-8")) + 1
                if selected_lines and (byte_total + encoded_len > READ_FILE_MAX_BYTES):
                    byte_capped = True
                    break
                if not selected_lines and encoded_len > READ_FILE_MAX_BYTES:
                    # Single line exceeds 64 KB: truncate safely to byte cap.
                    trimmed = formatted.encode("utf-8")[:READ_FILE_MAX_BYTES].decode(
                        "utf-8", errors="ignore"
                    )
                    selected_lines.append(trimmed)
                    byte_total = READ_FILE_MAX_BYTES
                    byte_capped = True
                    break

                selected_lines.append(formatted)
                byte_total += encoded_len

        norm_path = self._to_rel_posix(target)
        self.files_read.add(norm_path)

        actual_end = start_line + len(selected_lines) - 1 if selected_lines else start_line - 1
        truncated = line_capped or byte_capped or (total_lines > requested_end)

        return {
            "path": norm_path,
            "start_line": start_line,
            "end_line": actual_end,
            "total_lines": total_lines,
            "truncated": truncated,
            "content": "\n".join(selected_lines),
        }

    def resolve_existing_file(self, rel_path: str) -> tuple[Path, str]:
        """Validate rel_path against repo root and return (resolved_path, norm_rel_posix)."""
        target = self._resolve_safe_path(rel_path, must_exist=True)
        if not target.is_file():
            raise ToolError(f"Not a regular file: {rel_path}")
        return target, self._to_rel_posix(target)

    def sha256_of(self, rel_path: str) -> str:
        """Compute the SHA-256 hex digest of a file inside the repository root."""
        target = self._resolve_safe_path(rel_path, must_exist=True)
        if not target.is_file():
            raise ToolError(f"Not a regular file: {rel_path}")
        digest = hashlib.sha256()
        with target.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def search(
        self,
        pattern: str,
        glob: str = "**/*",
        max_results: int = SEARCH_DEFAULT_MAX_RESULTS,
    ) -> dict[str, Any]:
        """Regex search across text files in the repository, skipping build/vendor dirs."""
        if not isinstance(pattern, str) or len(pattern) < 3:
            raise ToolArgumentError(
                "Search pattern must be a string of at least 3 characters."
            )
        if max_results < 1:
            raise ToolArgumentError("max_results must be >= 1.")

        effective_cap = min(max_results, SEARCH_HARD_MAX_RESULTS)
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            raise ToolArgumentError(f"Invalid regex pattern '{pattern}': {exc}") from exc

        if regex.search("") is not None:
            raise ToolArgumentError(
                f"Degenerate search pattern rejected (matches empty string): '{pattern}'"
            )

        matches: list[dict[str, Any]] = []
        truncated = False

        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            current_dir = Path(dirpath)
            # Prune skipped directories and symlinked directories escaping root.
            kept_dirs: list[str] = []
            for dname in sorted(dirnames):
                if dname in SKIP_DIRS:
                    continue
                candidate_dir = current_dir / dname
                if candidate_dir.is_symlink():
                    try:
                        resolved_dir = candidate_dir.resolve(strict=True)
                    except OSError:
                        continue
                    if not resolved_dir.is_relative_to(self.root):
                        continue
                kept_dirs.append(dname)
            dirnames[:] = kept_dirs

            for fname in sorted(filenames):
                if len(matches) >= effective_cap:
                    truncated = True
                    break

                file_path = current_dir / fname
                try:
                    resolved_file = file_path.resolve(strict=True)
                except OSError:
                    continue
                if not resolved_file.is_relative_to(self.root) or not resolved_file.is_file():
                    continue

                rel_posix = self._to_rel_posix(resolved_file)
                if not _matches_glob(rel_posix, glob):
                    continue

                try:
                    with resolved_file.open("rb") as fh:
                        head = fh.read(BINARY_SNIFF_BYTES)
                except OSError:
                    continue
                if _is_binary_bytes(head):
                    continue

                try:
                    with resolved_file.open("r", encoding="utf-8", errors="replace") as fh:
                        for lineno, line in enumerate(fh, start=1):
                            if regex.search(line):
                                text = line.rstrip("\r\n")
                                if len(text) > SEARCH_MAX_LINE_CHARS:
                                    text = text[:SEARCH_MAX_LINE_CHARS] + "..."
                                matches.append(
                                    {"path": rel_posix, "line": lineno, "text": text}
                                )
                                self.files_observed.add(rel_posix)
                                if len(matches) >= effective_cap:
                                    truncated = True
                                    break
                except OSError:
                    continue

            if truncated:
                break

        return {
            "pattern": pattern,
            "glob": glob,
            "matches": matches,
            "truncated": truncated,
        }
