from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import audit
from app.agent import run_readonly_task
from app.config import ResolvedLLMConfig


def _fake_client(responses: list[str]) -> SimpleNamespace:
    side_effect = [
        SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=text))]
        )
        for text in responses
    ]
    return SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=AsyncMock(side_effect=side_effect))
        )
    )


def test_append_event_writes_two_valid_json_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audit_file = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "DEFAULT_AUDIT_FILE", audit_file)

    audit.append_event("tool_call", {"tool": "list_dir", "args": {"rel_path": "."}, "status": "ok"})
    audit.append_event("approval_decision", {"change_id": "abc123", "decision": "reject", "status": "rejected"})

    lines = audit_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2

    first = json.loads(lines[0])
    second = json.loads(lines[1])
    assert first["event"] == "tool_call"
    assert first["data"] == {"tool": "list_dir", "args": {"rel_path": "."}, "status": "ok"}
    assert "T" in first["ts"]

    assert second["event"] == "approval_decision"
    assert second["data"]["change_id"] == "abc123"


def test_append_event_logs_warning_and_never_raises_on_write_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Point DEFAULT_AUDIT_FILE at an existing directory so opening it for append fails.
    bad_target = tmp_path / "is_a_directory"
    bad_target.mkdir()
    monkeypatch.setattr(audit, "DEFAULT_AUDIT_FILE", bad_target)

    with caplog.at_level(logging.WARNING, logger="assentri.audit"):
        audit.append_event("tool_call", {"tool": "read_file", "status": "ok"})

    assert any("Audit log write failed" in record.message for record in caplog.records)


@pytest.mark.anyio
async def test_failing_tool_call_produces_error_audit_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audit_file = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "DEFAULT_AUDIT_FILE", audit_file)

    fixture_src = Path(__file__).resolve().parent / "fixtures" / "sample_repo"
    repo = tmp_path / "repo"
    shutil.copytree(fixture_src, repo)

    plan_json = json.dumps(
        {
            "steps": [
                {
                    "tool": "read_file",
                    "args": {"rel_path": "main.py", "start_line": 1, "end_line": 100},
                }
            ]
        }
    )
    answer_json = json.dumps(
        {
            "answer": "Could not read main.py.",
            "citations": [],
            "scope_note": "No files read.",
        }
    )
    config = ResolvedLLMConfig(
        profile="local",
        base_url="http://localhost:11434/v1",
        model="qwen2.5-coder:3b",
        api_key="ollama",
    )

    result = await run_readonly_task(
        repo, "Inspect main.py", _fake_client([plan_json, answer_json]), config
    )

    assert result.steps[0].status == "error"
    events = [json.loads(line) for line in audit_file.read_text(encoding="utf-8").splitlines()]
    tool_events = [e for e in events if e["event"] == "tool_call"]
    assert len(tool_events) == 1
    assert tool_events[0]["data"]["tool"] == "read_file"
    assert tool_events[0]["data"]["status"] == "error"
    assert "Path does not exist: main.py" in tool_events[0]["data"]["error"]
