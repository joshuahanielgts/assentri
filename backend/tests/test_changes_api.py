from __future__ import annotations

import hashlib
import logging
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.changes import ChangeStore, get_change_store
from app.main import app
from app.repos import RepoRegistry, get_repo_registry


def _sha256_bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_changes_api_404_409_and_does_not_modify_repo(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fixture_src = Path(__file__).resolve().parent / "fixtures" / "sample_repo"
    temp_repo = tmp_path / "sample_repo_copy"
    shutil.copytree(fixture_src, temp_repo)

    target_file = temp_repo / "src" / "app.py"
    utils_file = temp_repo / "src" / "utils.py"
    original_hash = _sha256_bytes(target_file)
    utils_hash = _sha256_bytes(utils_file)

    store = ChangeStore(tmp_path / "changes.db")
    diff_text = (
        "--- a/src/app.py\n"
        "+++ b/src/app.py\n"
        "@@ -4,3 +4,3 @@\n"
        " def run_summary(name: str, values: list[int]) -> str:\n"
        "-    total = add_numbers(values)\n"
        "+    total = add_numbers(values) + 0\n"
    )
    utils_diff = (
        "--- a/src/utils.py\n"
        "+++ b/src/utils.py\n"
        "@@ -4,3 +4,3 @@\n"
        " def add_numbers(values: list[int]) -> int:\n"
        '     """Return the integer sum of values."""\n'
        "-    return sum(values)\n"
        "+    return sum(values) + 0\n"
    )
    c_approve = store.create("repo-1", "src/app.py", diff_text, original_hash)
    c_reject = store.create("repo-1", "src/utils.py", utils_diff, utils_hash)

    registry = RepoRegistry(tmp_path / "repos.json")
    app.dependency_overrides[get_change_store] = lambda: store
    app.dependency_overrides[get_repo_registry] = lambda: registry
    try:
        client = TestClient(app)

        list_res = client.get("/api/changes", params={"status": "pending"})
        assert list_res.status_code == 200
        assert len(list_res.json()) == 2

        assert client.post("/api/changes/does-not-exist/approve").status_code == 404
        assert client.post("/api/changes/does-not-exist/reject").status_code == 404

        with caplog.at_level(logging.INFO, logger="assentri"):
            app_res = client.post(f"/api/changes/{c_approve.id}/approve")
            assert app_res.status_code == 200
            assert app_res.json()["change"]["status"] == "approved"
            assert app_res.json()["applied"] is False

            # Second transition returns 409
            assert client.post(f"/api/changes/{c_approve.id}/approve").status_code == 409
            assert client.post(f"/api/changes/{c_approve.id}/reject").status_code == 409

            rej_res = client.post(f"/api/changes/{c_reject.id}/reject")
            assert rej_res.status_code == 200
            assert rej_res.json()["status"] == "rejected"
            assert client.post(f"/api/changes/{c_reject.id}/reject").status_code == 409

        # Neither approve nor reject modifies the target repository on disk.
        assert _sha256_bytes(target_file) == original_hash
        assert _sha256_bytes(utils_file) == utils_hash

        assert any(
            f"Change approved id={c_approve.id}" in r.message for r in caplog.records
        )
        assert any(
            f"Change rejected id={c_reject.id}" in r.message for r in caplog.records
        )
    finally:
        app.dependency_overrides.clear()


def test_rejected_change_excluded_from_pending_and_second_reject_returns_409(
    tmp_path: Path,
) -> None:
    store = ChangeStore(tmp_path / "changes.db")
    diff_text = (
        "--- a/src/app.py\n"
        "+++ b/src/app.py\n"
        "@@ -4,3 +4,3 @@\n"
        " def run_summary(name: str, values: list[int]) -> str:\n"
        "-    total = add_numbers(values)\n"
        "+    total = add_numbers(values) + 0\n"
    )
    record = store.create("repo-1", "src/app.py", diff_text, "a" * 64)

    app.dependency_overrides[get_change_store] = lambda: store
    try:
        client = TestClient(app)

        first_reject = client.post(f"/api/changes/{record.id}/reject")
        assert first_reject.status_code == 200
        assert first_reject.json()["status"] == "rejected"

        assert all(item.id != record.id for item in store.list(status="pending"))
        pending_res = client.get("/api/changes", params={"status": "pending"})
        assert pending_res.status_code == 200
        assert all(item["id"] != record.id for item in pending_res.json())

        second_reject = client.post(f"/api/changes/{record.id}/reject")
        assert second_reject.status_code == 409
    finally:
        app.dependency_overrides.clear()
