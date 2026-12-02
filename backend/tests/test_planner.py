from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from pydantic import ValidationError

from app.config import ResolvedLLMConfig
from app.planner import Answer, PlannerError, create_plan


class FakeCompletions:
    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        content = self._replies.pop(0)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


def _make_fake_client(replies: list[str]) -> tuple[SimpleNamespace, FakeCompletions]:
    completions = FakeCompletions(replies)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return client, completions


def _local_config() -> ResolvedLLMConfig:
    return ResolvedLLMConfig(
        profile="local",
        base_url="http://localhost:11434/v1",
        model="qwen2.5-coder:3b",
        api_key="ollama",
    )


def _anthropic_config() -> ResolvedLLMConfig:
    return ResolvedLLMConfig(
        profile="anthropic",
        base_url="https://api.anthropic.com/v1/",
        model="claude-sonnet-4-20250514",
        api_key="test-key",
    )


@pytest.mark.anyio
async def test_planner_valid_json_parses() -> None:
    payload = json.dumps(
        {"steps": [{"tool": "list_dir", "args": {"rel_path": "."}}]}
    )
    client, completions = _make_fake_client([payload])

    plan = await create_plan("What files exist?", "sample", client, _local_config())
    assert len(plan.steps) == 1
    assert plan.steps[0].tool == "list_dir"
    assert len(completions.calls) == 1
    assert completions.calls[0]["response_format"] == {"type": "json_object"}


@pytest.mark.anyio
async def test_planner_anthropic_skips_response_format() -> None:
    payload = json.dumps(
        {"steps": [{"tool": "list_dir", "args": {"rel_path": "."}}]}
    )
    client, completions = _make_fake_client([payload])

    await create_plan("What files exist?", "sample", client, _anthropic_config())
    assert "response_format" not in completions.calls[0]


@pytest.mark.anyio
async def test_planner_invalid_json_triggers_single_retry() -> None:
    bad = "not valid json"
    good = json.dumps(
        {"steps": [{"tool": "search", "args": {"pattern": "def "}}]}
    )
    client, completions = _make_fake_client([bad, good])

    plan = await create_plan("Find functions", "sample", client, _local_config())
    assert len(plan.steps) == 1
    assert plan.steps[0].tool == "search"
    assert len(completions.calls) == 2
    # Second call should contain the validation error feedback
    second_messages = completions.calls[1]["messages"]
    assert any("Validation error" in msg["content"] for msg in second_messages)


@pytest.mark.anyio
async def test_planner_second_failure_raises_planner_error() -> None:
    client, completions = _make_fake_client(["{bad", "{still bad"])

    with pytest.raises(PlannerError, match="Raw output"):
        await create_plan("Find functions", "sample", client, _local_config())

    assert len(completions.calls) == 2


def test_answer_rejects_empty_evidence_text() -> None:
    payload = json.dumps(
        {
            "answer": "Example",
            "citations": [
                {
                    "path": "app.py",
                    "claim": "Has main",
                    "evidence_line": 1,
                    "evidence_text": "   ",
                }
            ],
        }
    )
    with pytest.raises(ValidationError, match="evidence_text"):
        Answer.model_validate_json(payload)
