from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.changes import ChangeStore, get_change_store
from app.config import Settings, get_settings
from app.main import app
from app.repos import RepoRegistry, get_repo_registry


def test_post_tasks_unknown_repo_returns_404(tmp_path: Path) -> None:
    registry = RepoRegistry(tmp_path / "repos.json")
    change_store = ChangeStore(tmp_path / "changes.db")
    settings = Settings(_env_file=None, llm_profile="local")
    app.dependency_overrides[get_repo_registry] = lambda: registry
    app.dependency_overrides[get_change_store] = lambda: change_store
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        client = TestClient(app)
        response = client.post(
            "/api/tasks",
            json={"repo_id": "nonexistent", "question": "What files exist?"},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_repos_and_tasks_endpoints_roundtrip(tmp_path: Path, monkeypatch) -> None:
    repo_dir = tmp_path / "demo_repo"
    repo_dir.mkdir()
    (repo_dir / "main.py").write_text("print('ok')\n", encoding="utf-8")

    registry = RepoRegistry(tmp_path / "repos.json")
    change_store = ChangeStore(tmp_path / "changes.db")
    settings = Settings(_env_file=None, llm_profile="local")
    app.dependency_overrides[get_repo_registry] = lambda: registry
    app.dependency_overrides[get_change_store] = lambda: change_store
    app.dependency_overrides[get_settings] = lambda: settings

    replies = [
        json.dumps({"steps": [{"tool": "read_file", "args": {"rel_path": "main.py"}}]}),
        json.dumps(
            {
                "answer": "Contains main.py.",
                "citations": [
                    {
                        "path": "main.py",
                        "claim": "Prints ok",
                        "evidence_line": 1,
                        "evidence_text": "print('ok')",
                    }
                ],
            }
        ),
    ]

    async def fake_create(**_kwargs):
        content = replies.pop(0)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)),
        close=AsyncMock(),
    )
    monkeypatch.setattr("app.main.create_llm_client", lambda _cfg: fake_client)

    try:
        client = TestClient(app)

        reg_res = client.post("/api/repos", json={"path": str(repo_dir)})
        assert reg_res.status_code == 200
        repo_id = reg_res.json()["id"]

        list_res = client.get("/api/repos")
        assert list_res.status_code == 200
        assert len(list_res.json()) == 1

        task_res = client.post(
            "/api/tasks",
            json={"repo_id": repo_id, "question": "What modules exist?"},
        )
        assert task_res.status_code == 200
        body = task_res.json()
        assert body["cited_files"] == ["main.py"]
        assert body["files_read"] == ["main.py"]
        assert body["files_observed"] == []
        assert body["files_touched"] == ["main.py"]
        assert body["scope_note"] == "Scope limited to files read; the list may be incomplete."
        assert body["planner_retries"] == 0
        fake_client.close.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()
