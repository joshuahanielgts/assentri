from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app


def _override_settings(settings: Settings) -> None:
    app.dependency_overrides[get_settings] = lambda: settings


def _clear_overrides() -> None:
    app.dependency_overrides.clear()


def test_health_local_profile_ok() -> None:
    settings = Settings(_env_file=None, llm_profile="local")
    _override_settings(settings)
    try:
        client = TestClient(app)
        response = client.get("/api/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["profile"] == "local"
        assert body["model"] == "qwen2.5-coder:3b"
        assert body["base_url"] == "http://localhost:11434/v1"
    finally:
        _clear_overrides()


def test_health_anthropic_without_key_returns_clear_error() -> None:
    settings = Settings(_env_file=None, llm_profile="anthropic", anthropic_api_key="")
    _override_settings(settings)
    try:
        client = TestClient(app)
        response = client.get("/api/health")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "error"
        assert body["profile"] == "anthropic"
        assert "ANTHROPIC_API_KEY" in body["error"]
    finally:
        _clear_overrides()


def test_health_cloud_profiles_with_keys_ok() -> None:
    cases = [
        ("anthropic", {"anthropic_api_key": "test-key"}, "claude-sonnet-4-20250514"),
        ("openai", {"openai_api_key": "test-key"}, "gpt-4o-mini"),
        ("gemini", {"gemini_api_key": "test-key"}, "gemini-2.5-flash"),
    ]
    for profile, kwargs, expected_model in cases:
        settings = Settings(_env_file=None, llm_profile=profile, **kwargs)
        _override_settings(settings)
        try:
            client = TestClient(app)
            response = client.get("/api/health")
            assert response.status_code == 200
            body = response.json()
            assert body["status"] == "ok"
            assert body["profile"] == profile
            assert body["model"] == expected_model
        finally:
            _clear_overrides()


def test_health_invalid_profile_returns_clear_error() -> None:
    settings = Settings(_env_file=None, llm_profile="unknown-provider")
    _override_settings(settings)
    try:
        client = TestClient(app)
        response = client.get("/api/health")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "error"
        assert "Unsupported LLM_PROFILE" in body["error"]
    finally:
        _clear_overrides()


def test_llm_ping_returns_ok_reply(monkeypatch) -> None:
    settings = Settings(_env_file=None, llm_profile="local")
    _override_settings(settings)

    fake_response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))]
    )
    fake_client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=AsyncMock(return_value=fake_response)
            )
        ),
        close=AsyncMock(),
    )
    monkeypatch.setattr("app.main.create_llm_client", lambda _cfg: fake_client)

    try:
        client = TestClient(app)
        response = client.get("/api/llm/ping")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["profile"] == "local"
        assert "ok" in body["reply"].lower()
        fake_client.close.assert_awaited_once()
    finally:
        _clear_overrides()


def test_llm_ping_missing_key_fails_loudly() -> None:
    settings = Settings(_env_file=None, llm_profile="anthropic", anthropic_api_key="")
    _override_settings(settings)
    try:
        client = TestClient(app)
        response = client.get("/api/llm/ping")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "error"
        assert "ANTHROPIC_API_KEY" in body["error"]
    finally:
        _clear_overrides()
