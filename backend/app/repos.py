from __future__ import annotations

import json
import os
import tempfile
import uuid
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from app.config import BACKEND_DIR

DEFAULT_REPOS_FILE = BACKEND_DIR / "data" / "repos.json"


class RepoError(ValueError):
    """Base error for repository registry operations."""


class InvalidRepoPathError(RepoError):
    """Raised when a repository path does not exist or is not a directory."""


class DuplicateRepoError(RepoError):
    """Raised when registering a repository whose resolved path is already registered."""


class RepoNotFoundError(RepoError):
    """Raised when a repo_id is not present in the registry."""


class RepoEntry(BaseModel):
    id: str
    path: str


class RepoRegistry:
    """Persistent registry of local repositories stored in a JSON file."""

    def __init__(self, storage_path: Path = DEFAULT_REPOS_FILE) -> None:
        self.storage_path = storage_path

    def _load(self) -> list[RepoEntry]:
        if not self.storage_path.exists():
            return []
        raw = json.loads(self.storage_path.read_text(encoding="utf-8"))
        return [RepoEntry.model_validate(item) for item in raw]

    def _save(self, entries: list[RepoEntry]) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            [entry.model_dump() for entry in entries],
            indent=2,
        )
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.storage_path.parent),
            prefix=".repos_",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_name, self.storage_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def list_repos(self) -> list[RepoEntry]:
        """Return all registered repositories."""
        return self._load()

    def get(self, repo_id: str) -> RepoEntry:
        """Fetch a registered repository by id or raise RepoNotFoundError."""
        for entry in self._load():
            if entry.id == repo_id:
                return entry
        raise RepoNotFoundError(f"Unknown repository id: {repo_id}")

    def register(self, path: str) -> RepoEntry:
        """Validate, resolve, and persist a local directory as a registered repository."""
        if not path or not path.strip():
            raise InvalidRepoPathError("Repository path must not be empty.")

        candidate = Path(path.strip()).expanduser()
        if not candidate.exists():
            raise InvalidRepoPathError(f"Repository path does not exist: {path}")
        if not candidate.is_dir():
            raise InvalidRepoPathError(f"Repository path is not a directory: {path}")

        resolved = str(candidate.resolve(strict=True))
        normalized = os.path.normcase(resolved)

        entries = self._load()
        for existing in entries:
            if os.path.normcase(existing.path) == normalized:
                raise DuplicateRepoError(f"Repository already registered: {resolved}")

        entry = RepoEntry(id=uuid.uuid4().hex[:12], path=resolved)
        entries.append(entry)
        self._save(entries)
        return entry


@lru_cache(maxsize=1)
def get_repo_registry() -> RepoRegistry:
    """Return the default repository registry."""
    return RepoRegistry()
