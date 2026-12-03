from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from app.config import BACKEND_DIR

DEFAULT_CHANGES_DB = BACKEND_DIR / "data" / "changes.db"

ChangeStatus = Literal["pending", "approved", "rejected"]
VALID_STATUSES: tuple[str, ...] = ("pending", "approved", "rejected")


class ChangeNotFoundError(LookupError):
    """Raised when a change record id does not exist in the store."""


class PendingChange(BaseModel):
    id: str
    repo_id: str
    file: str
    diff: str
    base_sha256: str
    status: ChangeStatus
    created_at: str
    updated_at: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_change(row: sqlite3.Row) -> PendingChange:
    return PendingChange(
        id=row["id"],
        repo_id=row["repo_id"],
        file=row["file"],
        diff=row["diff"],
        base_sha256=row["base_sha256"],
        status=row["status"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class ChangeStore:
    """SQLite-backed persistence for proposed unified diffs and approval state."""

    def __init__(self, db_path: Path = DEFAULT_CHANGES_DB) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS pending_changes (
                        id TEXT PRIMARY KEY,
                        repo_id TEXT NOT NULL,
                        file TEXT NOT NULL,
                        diff TEXT NOT NULL,
                        base_sha256 TEXT NOT NULL,
                        status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected')),
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )

    def create(
        self,
        repo_id: str,
        file: str,
        diff: str,
        base_sha256: str,
    ) -> PendingChange:
        """Create and persist a new pending change record, reusing an identical pending proposal."""
        change_id = uuid.uuid4().hex
        now = _utc_now_iso()
        with closing(self._connect()) as conn:
            with conn:
                existing_row = conn.execute(
                    """
                    SELECT id FROM pending_changes
                    WHERE repo_id=? AND file=? AND diff=? AND base_sha256=? AND status='pending'
                    LIMIT 1
                    """,
                    (repo_id, file, diff, base_sha256),
                ).fetchone()
                if existing_row is not None:
                    existing_record = self.get(existing_row["id"])
                    assert existing_record is not None
                    return existing_record
                conn.execute(
                    """
                    INSERT INTO pending_changes (
                        id, repo_id, file, diff, base_sha256, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)
                    """,
                    (change_id, repo_id, file, diff, base_sha256, now, now),
                )
        record = self.get(change_id)
        assert record is not None
        return record

    def list(self, status: ChangeStatus | None = None) -> list[PendingChange]:
        """Return change records, optionally filtered by status."""
        if status is not None and status not in VALID_STATUSES:
            raise ValueError(f"Invalid change status filter: {status}")

        with closing(self._connect()) as conn:
            if status is None:
                rows = conn.execute(
                    "SELECT * FROM pending_changes ORDER BY created_at ASC, rowid ASC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM pending_changes WHERE status = ? ORDER BY created_at ASC, rowid ASC",
                    (status,),
                ).fetchall()
        return [_row_to_change(row) for row in rows]

    def get(self, change_id: str) -> PendingChange | None:
        """Fetch a single change record by id or return None."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM pending_changes WHERE id = ?",
                (change_id,),
            ).fetchone()
        return _row_to_change(row) if row is not None else None

    def set_status(
        self,
        change_id: str,
        status: Literal["approved", "rejected"],
        *,
        allow_rollback: bool = False,
    ) -> PendingChange:
        """Transition a pending change to 'approved' or 'rejected' (or approved -> rejected on rollback)."""
        if status not in ("approved", "rejected"):
            raise ValueError(f"Target status must be 'approved' or 'rejected', got: {status}")

        now = _utc_now_iso()
        allowed_from = ("pending", "approved") if (allow_rollback and status == "rejected") else ("pending",)
        placeholders = ", ".join("?" for _ in allowed_from)

        with closing(self._connect()) as conn:
            with conn:
                cursor = conn.execute(
                    f"""
                    UPDATE pending_changes
                    SET status = ?, updated_at = ?
                    WHERE id = ? AND status IN ({placeholders})
                    """,
                    (status, now, change_id, *allowed_from),
                )
                updated_rows = cursor.rowcount

        if updated_rows == 0:
            existing = self.get(change_id)
            if existing is None:
                raise ChangeNotFoundError(f"Unknown change id: {change_id}")
            raise ValueError(
                f"Change '{change_id}' is not pending (current status: '{existing.status}')."
            )

        updated = self.get(change_id)
        assert updated is not None
        return updated


@lru_cache(maxsize=1)
def get_change_store() -> ChangeStore:
    """Return the default SQLite ChangeStore."""
    return ChangeStore()
