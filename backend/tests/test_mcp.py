from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agent import run_readonly_task
from app.config import ResolvedLLMConfig, get_settings
from app.mcp_client import McpRepoTools
from app.tools import RepoTools, ToolError


@pytest.fixture
def mcp_tools_backend(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ASSENTRI_TOOLS_BACKEND", "mcp")
    get_settings.cache_clear()
    yield
    monkeypatch.delenv("ASSENTRI_TOOLS_BACKEND", raising=False)
    get_settings.cache_clear()


@pytest.mark.anyio
async def test_mcp_repo_tools_matches_direct_repo_tools(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fixture_src = Path(__file__).resolve().parent / "fixtures" / "sample_repo"
    temp_repo = tmp_path / "sample_repo_copy"
    shutil.copytree(fixture_src, temp_repo)

    direct = RepoTools(temp_repo)
    direct_list = direct.list_dir(".")
    direct_read = direct.read_file("README.md", 1, 100)
    direct_search = direct.search("add_numbers", "**/*.py", 20)
    direct_sha = direct.sha256_of("README.md")

    with caplog.at_level(logging.INFO, logger="assentri.mcp"):
        async with McpRepoTools(temp_repo) as mcp_tools:
            mcp_list = await mcp_tools.list_dir(".")
            mcp_read = await mcp_tools.read_file("README.md", 1, 100)
            mcp_search = await mcp_tools.search("add_numbers", "**/*.py", 20)
            mcp_sha = await mcp_tools.sha256_of("README.md")

            assert mcp_list == direct_list
            assert mcp_read == direct_read
            assert mcp_search == direct_search
            assert mcp_sha == direct_sha
            assert mcp_tools.files_read == direct.files_read
            assert mcp_tools.files_observed == direct.files_observed
            assert mcp_tools.files_touched == direct.files_touched

    assert any("MCP tool call name=list_dir ok" in r.message for r in caplog.records)
    assert any("MCP tool call name=read_file ok" in r.message for r in caplog.records)


@pytest.mark.anyio
async def test_mcp_repo_tools_rejects_path_traversal(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fixture_src = Path(__file__).resolve().parent / "fixtures" / "sample_repo"
    temp_repo = tmp_path / "sample_repo_copy"
    shutil.copytree(fixture_src, temp_repo)

    with caplog.at_level(logging.INFO, logger="assentri.mcp"):
        async with McpRepoTools(temp_repo) as mcp_tools:
            with pytest.raises(ToolError):
                await mcp_tools.read_file("../x")

    assert any("MCP tool call name=read_file error=" in r.message for r in caplog.records)


@pytest.mark.anyio
async def test_agent_uses_mcp_backend_when_env_configured(
    tmp_path: Path, mcp_tools_backend
) -> None:
    assert get_settings().tools_backend == "mcp"

    fixture_src = Path(__file__).resolve().parent / "fixtures" / "sample_repo"
    temp_repo = tmp_path / "sample_repo_copy"
    shutil.copytree(fixture_src, temp_repo)

    replies = [
        json.dumps(
            {
                "steps": [
                    {"tool": "list_dir", "args": {"rel_path": "."}},
                    {"tool": "read_file", "args": {"rel_path": "README.md", "start_line": 1, "end_line": 100}},
                ]
            }
        ),
        json.dumps(
            {
                "answer": "README.md documents the Sample Task Calculator.",
                "citations": [
                    {
                        "path": "README.md",
                        "claim": "README.md lists src/app.py",
                        "evidence_line": 6,
                        "evidence_text": "src/app.py",
                    }
                ],
                "scope_note": "Read README.md via MCP.",
            }
        ),
    ]

    async def fake_create(**_kwargs):
        content = replies.pop(0)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
    )
    config = ResolvedLLMConfig(
        profile="local",
        base_url="http://localhost:11434/v1",
        model="qwen2.5-coder:3b",
        api_key="ollama",
    )

    result = await run_readonly_task(temp_repo, "What does README say?", fake_client, config)
    assert result.cited_files == ["README.md"]
    assert result.files_read == ["README.md"]
    assert "pyproject.toml" in result.files_observed
