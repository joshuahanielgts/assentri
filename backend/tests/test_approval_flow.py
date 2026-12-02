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


def test_approve_passing_test_applies_and_stays_approved(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fixture_src = Path(__file__).resolve().parent / "fixtures" / "sample_repo"
    temp_repo = tmp_path / "passing_repo"
    shutil.copytree(fixture_src, temp_repo)
    (temp_repo / "tests").mkdir()
    (temp_repo / "tests" / "test_utils.py").write_text(
        "from src.utils import add_numbers\n\n\ndef test_add():\n    assert add_numbers([1, 2]) == 3\n",
        encoding="utf-8",
    )

    target = temp_repo / "src" / "utils.py"
    base_sha = _sha256_bytes(target)
    diff = (
        "--- a/src/utils.py\n"
        "+++ b/src/utils.py\n"
        "@@ -9,3 +9,3 @@\n"
        " def format_title(title: str) -> str:\n"
        '     """Normalize whitespace and convert title to title case."""\n'
        '-    return " ".join(title.split()).title()\n'
        '+    return " ".join(title.strip().split()).title()\n'
    )

    registry = RepoRegistry(tmp_path / "repos.json")
    repo = registry.register(str(temp_repo))
    store = ChangeStore(tmp_path / "changes.db")
    change = store.create(repo.id, "src/utils.py", diff, base_sha)

    app.dependency_overrides[get_repo_registry] = lambda: registry
    app.dependency_overrides[get_change_store] = lambda: store
    try:
        client = TestClient(app)
        with caplog.at_level(logging.INFO, logger="assentri"):
            res = client.post(f"/api/changes/{change.id}/approve")

        assert res.status_code == 200
        body = res.json()
        assert body["applied"] is True
        assert body["rolled_back"] is False
        assert body["error"] is None
        assert body["change"]["status"] == "approved"
        assert body["verification"]["returncode"] == 0
        assert "title.strip().split()" in target.read_text(encoding="utf-8")
        assert any(f"Change applied id={change.id} file=src/utils.py" in r.message for r in caplog.records)
        assert any(f"Verification id={change.id} returncode=0" in r.message for r in caplog.records)
    finally:
        app.dependency_overrides.clear()


def test_approve_failing_test_rolls_back_and_restores_bytes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fixture_src = Path(__file__).resolve().parent / "fixtures" / "sample_repo"
    temp_repo = tmp_path / "failing_repo"
    shutil.copytree(fixture_src, temp_repo)
    (temp_repo / "tests").mkdir()
    (temp_repo / "tests" / "test_utils.py").write_text(
        "from src.utils import add_numbers\n\n\ndef test_add():\n    assert add_numbers([1, 2]) == 3\n",
        encoding="utf-8",
    )

    target = temp_repo / "src" / "utils.py"
    original_bytes = target.read_bytes()
    base_sha = _sha256_bytes(target)
    # Break add_numbers so pytest fails after apply
    diff = (
        "--- a/src/utils.py\n"
        "+++ b/src/utils.py\n"
        "@@ -4,3 +4,3 @@\n"
        " def add_numbers(values: list[int]) -> int:\n"
        '     """Return the integer sum of values."""\n'
        "-    return sum(values)\n"
        "+    return sum(values) + 100\n"
    )

    registry = RepoRegistry(tmp_path / "repos.json")
    repo = registry.register(str(temp_repo))
    store = ChangeStore(tmp_path / "changes.db")
    change = store.create(repo.id, "src/utils.py", diff, base_sha)

    app.dependency_overrides[get_repo_registry] = lambda: registry
    app.dependency_overrides[get_change_store] = lambda: store
    try:
        client = TestClient(app)
        with caplog.at_level(logging.INFO, logger="assentri"):
            res = client.post(f"/api/changes/{change.id}/approve")

        assert res.status_code == 200
        body = res.json()
        assert body["applied"] is True
        assert body["rolled_back"] is True
        assert body["change"]["status"] == "rejected"
        assert body["verification"]["returncode"] != 0
        assert "rolled back" in body["error"].lower()
        assert target.read_bytes() == original_bytes
        assert _sha256_bytes(target) == base_sha
        assert any(f"Change rolled back id={change.id}" in r.message for r in caplog.records)
    finally:
        app.dependency_overrides.clear()


def test_approve_stale_base_leaves_approved_applied_false_and_bytes_identical(
    tmp_path: Path,
) -> None:
    fixture_src = Path(__file__).resolve().parent / "fixtures" / "sample_repo"
    temp_repo = tmp_path / "stale_repo"
    shutil.copytree(fixture_src, temp_repo)

    target = temp_repo / "src" / "utils.py"
    original_bytes = target.read_bytes()
    diff = (
        "--- a/src/utils.py\n"
        "+++ b/src/utils.py\n"
        "@@ -4,3 +4,3 @@\n"
        " def add_numbers(values: list[int]) -> int:\n"
        '     """Return the integer sum of values."""\n'
        "-    return sum(values)\n"
        "+    return sum(values) + 1\n"
    )

    registry = RepoRegistry(tmp_path / "repos.json")
    repo = registry.register(str(temp_repo))
    store = ChangeStore(tmp_path / "changes.db")
    change = store.create(repo.id, "src/utils.py", diff, "deadbeef" * 8)

    app.dependency_overrides[get_repo_registry] = lambda: registry
    app.dependency_overrides[get_change_store] = lambda: store
    try:
        client = TestClient(app)
        res = client.post(f"/api/changes/{change.id}/approve")
        assert res.status_code == 200
        body = res.json()
        assert body["change"]["status"] == "approved"
        assert body["applied"] is False
        assert body["rolled_back"] is False
        assert body["verification"] is None
        assert "Stale base" in body["error"]
        assert target.read_bytes() == original_bytes
    finally:
        app.dependency_overrides.clear()
