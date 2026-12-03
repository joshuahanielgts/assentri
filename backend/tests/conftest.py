from __future__ import annotations

from pathlib import Path

import pytest

from app import audit, changes


@pytest.fixture(autouse=True)
def isolate_audit_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(audit, "DEFAULT_AUDIT_FILE", tmp_path / "audit.jsonl")
    yield


@pytest.fixture(autouse=True)
def isolate_changes_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(changes, "DEFAULT_CHANGES_DB", tmp_path / "changes.db")
    changes.get_change_store.cache_clear()
    yield
    changes.get_change_store.cache_clear()
