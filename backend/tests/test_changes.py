from __future__ import annotations

from pathlib import Path

import pytest

from app.changes import ChangeNotFoundError, ChangeStore


def test_change_store_create_list_get(tmp_path: Path) -> None:
    store = ChangeStore(tmp_path / "changes.db")

    first = store.create("repo1", "src/app.py", "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n-a\n+b\n", "abc123")
    second = store.create("repo1", "README.md", "--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n-x\n+y\n", "def456")

    assert first.status == "pending"
    assert len(first.id) == 32
    assert store.get(first.id) == first
    assert store.get("missing") is None

    all_items = store.list()
    assert [c.id for c in all_items] == [first.id, second.id]
    assert len(store.list(status="pending")) == 2
    assert store.list(status="approved") == []


def test_change_store_transitions_and_rejects_second_transition(tmp_path: Path) -> None:
    store = ChangeStore(tmp_path / "changes.db")
    c1 = store.create("repo1", "a.py", "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-1\n+2\n", "sha1")
    c2 = store.create("repo1", "b.py", "--- a/b.py\n+++ b/b.py\n@@ -1 +1 @@\n-1\n+2\n", "sha2")

    approved = store.set_status(c1.id, "approved")
    assert approved.status == "approved"
    assert len(store.list(status="approved")) == 1
    assert len(store.list(status="pending")) == 1

    rejected = store.set_status(c2.id, "rejected")
    assert rejected.status == "rejected"

    with pytest.raises(ValueError, match="not pending"):
        store.set_status(c1.id, "rejected")

    with pytest.raises(ValueError, match="not pending"):
        store.set_status(c2.id, "approved")

    with pytest.raises(ChangeNotFoundError):
        store.set_status("unknown-id", "approved")


def test_change_store_rollback_transition_only_when_allowed(tmp_path: Path) -> None:
    store = ChangeStore(tmp_path / "changes.db")
    c1 = store.create("repo1", "a.py", "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-1\n+2\n", "sha1")

    approved = store.set_status(c1.id, "approved")
    assert approved.status == "approved"

    with pytest.raises(ValueError, match="not pending"):
        store.set_status(c1.id, "rejected")

    rolled_back = store.set_status(c1.id, "rejected", allow_rollback=True)
    assert rolled_back.status == "rejected"

    with pytest.raises(ValueError, match="not pending"):
        store.set_status(c1.id, "approved", allow_rollback=True)


def test_duplicate_pending_proposal_returns_same_record(tmp_path: Path) -> None:
    store = ChangeStore(tmp_path / "changes.db")
    diff_text = "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-1\n+2\n"

    # Create the same proposal twice; the duplicate must return the existing id.
    first = store.create("repo1", "a.py", diff_text, "sha1")
    second = store.create("repo1", "a.py", diff_text, "sha1")

    assert second.id == first.id
    assert len(store.list(status="pending")) == 1
