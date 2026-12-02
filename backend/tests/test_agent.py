from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agent import (
    DEFAULT_SCOPE_NOTE,
    INSUFFICIENT_EVIDENCE_ANSWER,
    run_readonly_task,
)
from app.config import ResolvedLLMConfig


class FakeCompletions:
    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)

    async def create(self, **kwargs):
        content = self._replies.pop(0)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


def _make_fake_client(replies: list[str]) -> SimpleNamespace:
    return SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions(replies))
    )


def _local_config() -> ResolvedLLMConfig:
    return ResolvedLLMConfig(
        profile="local",
        base_url="http://localhost:11434/v1",
        model="qwen2.5-coder:3b",
        api_key="ollama",
    )


@pytest.mark.anyio
async def test_agent_removes_unverified_citations_and_records_warning(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "real.py").write_text("def hello():\n    return 'hi'\n", encoding="utf-8")
    (repo / "unread.py").write_text("secret = True\n", encoding="utf-8")

    plan_json = json.dumps(
        {"steps": [{"tool": "read_file", "args": {"rel_path": "real.py"}}]}
    )
    answer_json = json.dumps(
        {
            "answer": "Found hello in real.py.",
            "citations": [
                {
                    "path": "real.py",
                    "claim": "Defines hello",
                    "evidence_line": 1,
                    "evidence_text": "def hello",
                },
                {
                    "path": "unread.py",
                    "claim": "Has secret",
                    "evidence_line": 1,
                    "evidence_text": "secret",
                },
                {
                    "path": "ghost.py",
                    "claim": "Phantom",
                    "evidence_line": 1,
                    "evidence_text": "ghost",
                },
            ],
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    result = await run_readonly_task(repo, "What does this repo do?", client, _local_config())

    assert result.cited_files == ["real.py"]
    assert len(result.citations) == 1
    assert result.files_touched == ["real.py"]
    assert len(result.warnings) == 2
    assert any("unread.py" in w for w in result.warnings)
    assert any("ghost.py" in w for w in result.warnings)
    assert len(result.steps) == 1
    assert result.steps[0].status == "ok"
    assert result.planner_retries == 0


@pytest.mark.anyio
async def test_agent_accepts_valid_single_line_citation_and_logs_decisions(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text(
        "# Sample\n\nLine 3\nLine 4\n## Modules\n- `src/app.py`: Entry point\n",
        encoding="utf-8",
    )

    plan_json = json.dumps(
        {"steps": [{"tool": "read_file", "args": {"rel_path": "README.md"}}]}
    )
    answer_json = json.dumps(
        {
            "answer": "README.md documents the entry point.",
            "citations": [
                {
                    "path": "README.md",
                    "claim": "Lists src/app.py module",
                    "evidence_line": 6,
                    "evidence_text": "src/app.py",
                },
                {
                    "path": "README.md",
                    "claim": "Includes line number prefix",
                    "evidence_line": 6,
                    "evidence_text": "6: - `src/app.py`",
                },
            ],
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    with caplog.at_level(logging.INFO, logger="assentri"):
        result = await run_readonly_task(repo, "What modules exist?", client, _local_config())

    assert result.cited_files == ["README.md"]
    assert len(result.citations) == 1
    assert result.citations[0].evidence_text == "src/app.py"
    assert result.citations[0].evidence_line == 6
    assert len(result.warnings) == 1
    assert any("Citation accepted path=README.md line=6" in r.message for r in caplog.records)
    assert any("Citation dropped path=README.md reason=" in r.message for r in caplog.records)


@pytest.mark.anyio
async def test_agent_rejects_multiline_evidence_text(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("line one\nline two\n", encoding="utf-8")

    plan_json = json.dumps(
        {"steps": [{"tool": "read_file", "args": {"rel_path": "README.md"}}]}
    )
    answer_json = json.dumps(
        {
            "answer": "Model prose should be suppressed.",
            "citations": [
                {
                    "path": "README.md",
                    "claim": "Multi-line quote",
                    "evidence_line": 1,
                    "evidence_text": "line one\nline two",
                }
            ],
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    result = await run_readonly_task(repo, "Read README", client, _local_config())

    assert result.cited_files == []
    assert result.citations == []
    assert result.answer == INSUFFICIENT_EVIDENCE_ANSWER
    assert any("multiple lines" in w for w in result.warnings)


@pytest.mark.anyio
async def test_agent_rejects_cross_file_match_when_evidence_line_none(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "alpha.py").write_text("def alpha_fn():\n    return 1\n", encoding="utf-8")
    (repo / "beta.py").write_text("def beta_fn():\n    return 2\n", encoding="utf-8")

    plan_json = json.dumps(
        {
            "steps": [
                {"tool": "search", "args": {"pattern": "def ", "glob": "*.py"}},
            ]
        }
    )
    # Claims beta_fn comes from alpha.py with evidence_line=None.
    answer_json = json.dumps(
        {
            "answer": "beta_fn is in alpha.py.",
            "citations": [
                {
                    "path": "alpha.py",
                    "claim": "Defines beta_fn",
                    "evidence_line": None,
                    "evidence_text": "beta_fn",
                }
            ],
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    result = await run_readonly_task(repo, "Where is beta_fn?", client, _local_config())

    assert result.cited_files == []
    assert result.citations == []
    assert result.answer == INSUFFICIENT_EVIDENCE_ANSWER
    assert any("alpha.py" in w and "beta_fn" in w for w in result.warnings)


@pytest.mark.anyio
async def test_agent_cited_files_derived_from_surviving_citations_only(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    (repo / "b.py").write_text("def beta():\n    return 2\n", encoding="utf-8")

    plan_json = json.dumps(
        {
            "steps": [
                {"tool": "read_file", "args": {"rel_path": "a.py"}},
                {"tool": "read_file", "args": {"rel_path": "b.py"}},
            ]
        }
    )
    answer_json = json.dumps(
        {
            "answer": "Only alpha is relevant.",
            "citations": [
                {
                    "path": "a.py",
                    "claim": "Defines alpha",
                    "evidence_line": 1,
                    "evidence_text": "def alpha",
                }
            ],
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    result = await run_readonly_task(repo, "Where is alpha?", client, _local_config())

    assert result.files_touched == ["a.py", "b.py"]
    assert result.cited_files == ["a.py"]
    assert "b.py" not in result.cited_files


@pytest.mark.anyio
async def test_agent_all_citations_dropped_returns_insufficient_evidence(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "real.py").write_text("x = 1\n", encoding="utf-8")

    plan_json = json.dumps(
        {"steps": [{"tool": "read_file", "args": {"rel_path": "real.py"}}]}
    )
    answer_json = json.dumps(
        {
            "answer": "Hallucinated prose that must not be returned.",
            "citations": [
                {
                    "path": "invented.py",
                    "claim": "Made up",
                    "evidence_line": 1,
                    "evidence_text": "x = 1",
                }
            ],
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    result = await run_readonly_task(repo, "Explain", client, _local_config())

    assert result.cited_files == []
    assert result.citations == []
    assert result.answer == "Insufficient evidence: no claim could be verified against the files read."
    assert any("invented.py" in w for w in result.warnings)


@pytest.mark.anyio
async def test_agent_stops_on_first_tool_error_and_records_planner_retries(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "real.py").write_text("x = 1\n", encoding="utf-8")

    bad_plan = "not json"
    good_plan = json.dumps(
        {
            "steps": [
                {"tool": "search", "args": {"pattern": "^"}},
                {"tool": "read_file", "args": {"rel_path": "real.py"}},
            ]
        }
    )
    answer_json = json.dumps({"answer": "Search failed.", "citations": []})
    client = _make_fake_client([bad_plan, good_plan, answer_json])

    with caplog.at_level(logging.INFO, logger="assentri"):
        result = await run_readonly_task(repo, "Search", client, _local_config())

    assert result.planner_retries == 1
    assert len(result.steps) == 1
    assert result.steps[0].status == "error"
    assert result.cited_files == []
    assert result.answer == INSUFFICIENT_EVIDENCE_ANSWER
    assert "real.py" not in result.files_touched
    assert any("attempt 1/2: validation error" in rec.message for rec in caplog.records)
    assert any("Tool step 1/2 error" in rec.message for rec in caplog.records)


@pytest.mark.anyio
async def test_agent_files_observed_requires_search_match_and_subset_invariant(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "found.py").write_text("def target_fn():\n    return 42\n", encoding="utf-8")
    (repo / "listed_only.py").write_text("SECRET_CONST = 99\n", encoding="utf-8")

    plan_json = json.dumps(
        {
            "steps": [
                {"tool": "list_dir", "args": {"rel_path": "."}},
                {"tool": "search", "args": {"pattern": "target_fn", "glob": "*.py"}},
            ]
        }
    )
    answer_json = json.dumps(
        {
            "answer": "Found target_fn in found.py.",
            "citations": [
                {
                    "path": "found.py",
                    "claim": "Defines target_fn",
                    "evidence_line": 1,
                    "evidence_text": "target_fn",
                },
                {
                    "path": "found.py",
                    "claim": "Unmatched line from unread file",
                    "evidence_line": 2,
                    "evidence_text": "return 42",
                },
                {
                    "path": "listed_only.py",
                    "claim": "Listed only without search match",
                    "evidence_line": 1,
                    "evidence_text": "SECRET_CONST",
                },
            ],
            "scope_note": "Observed via list_dir and search only.",
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    result = await run_readonly_task(repo, "Where is target_fn?", client, _local_config())

    assert result.files_read == []
    assert set(result.files_observed) == {"found.py", "listed_only.py"}
    assert result.cited_files == ["found.py"]
    assert set(result.cited_files) <= (set(result.files_read) | set(result.files_observed))
    assert result.scope_note.startswith("Observed via list_dir and search only.")
    assert "Search used pattern 'target_fn' over *.py" in result.scope_note
    assert len(result.warnings) == 2


@pytest.mark.anyio
async def test_agent_scope_note_defaults_when_empty(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("def main():\n    pass\n", encoding="utf-8")

    plan_json = json.dumps(
        {"steps": [{"tool": "read_file", "args": {"rel_path": "app.py"}}]}
    )
    answer_json = json.dumps(
        {
            "answer": "Defines main.",
            "citations": [
                {
                    "path": "app.py",
                    "claim": "Defines main",
                    "evidence_line": 1,
                    "evidence_text": "def main",
                }
            ],
            "scope_note": "   ",
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    result = await run_readonly_task(repo, "What does app.py define?", client, _local_config())

    assert result.scope_note == DEFAULT_SCOPE_NOTE
    assert result.scope_note == "Scope limited to files read; the list may be incomplete."
    assert set(result.cited_files) <= (set(result.files_read) | set(result.files_observed))


@pytest.mark.anyio
async def test_agent_warns_when_answer_names_unsupported_path(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "README.md").write_text("- src/app.py\n", encoding="utf-8")
    (repo / "src" / "utils.py").write_text("def helper():\n    pass\n", encoding="utf-8")

    plan_json = json.dumps(
        {"steps": [{"tool": "read_file", "args": {"rel_path": "README.md"}}]}
    )
    answer_json = json.dumps(
        {
            "answer": "README.md documents src/app.py, and src/utils.py contains helpers.",
            "citations": [
                {
                    "path": "README.md",
                    "claim": "README.md lists src/app.py",
                    "evidence_line": 1,
                    "evidence_text": "src/app.py",
                }
            ],
            "scope_note": "Only README.md was read.",
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    result = await run_readonly_task(repo, "What modules exist?", client, _local_config())

    assert result.cited_files == []
    assert result.answer == "Insufficient evidence: the answer named files without citation support and was withheld."
    assert "Answer names unsupported path=src/utils.py" in result.warnings


@pytest.mark.anyio
async def test_agent_scope_note_includes_search_pattern_and_glob(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")

    plan_json = json.dumps(
        {
            "steps": [
                {"tool": "search", "args": {"pattern": "def ", "glob": "**/*.py"}}
            ]
        }
    )
    answer_json = json.dumps(
        {
            "answer": "src/app.py defines run.",
            "citations": [
                {
                    "path": "src/app.py",
                    "claim": "src/app.py defines run",
                    "evidence_line": 1,
                    "evidence_text": "def run",
                }
            ],
            "scope_note": "Checked search matches.",
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    result = await run_readonly_task(repo, "What functions exist?", client, _local_config())

    assert "Checked search matches." in result.scope_note
    assert "def " in result.scope_note
    assert "**/*.py" in result.scope_note
    assert (
        "Search used pattern 'def ' over **/*.py; files without matches were not checked."
        in result.scope_note
    )


def test_unsupported_answer_is_withheld():
    from app.agent import _find_unsupported_answer_paths
    from app.planner import Citation
    cites = [Citation(path="README.md", claim="x", evidence_line=6, evidence_text="src/app.py")]
    assert _find_unsupported_answer_paths("Modules: src/app.py and src/utils.py", cites) == ["src/app.py", "src/utils.py"]
    assert _find_unsupported_answer_paths("Modules: src/utils.py", cites) == ["src/utils.py"]
    assert _find_unsupported_answer_paths("Documented in README.md", cites) == []


@pytest.mark.anyio
async def test_agent_proposed_change_creates_pending_record_with_base_sha256(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import hashlib
    from app.changes import ChangeStore

    repo = tmp_path / "repo"
    repo.mkdir()
    app_file = repo / "app.py"
    app_file.write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    expected_sha = hashlib.sha256(app_file.read_bytes()).hexdigest()

    diff_text = (
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,2 +1,2 @@\n"
        " def greet():\n"
        "-    return 'hi'\n"
        "+    return 'hello'\n"
    )
    plan_json = json.dumps(
        {"steps": [{"tool": "read_file", "args": {"rel_path": "app.py"}}]}
    )
    answer_json = json.dumps(
        {
            "answer": "app.py defines greet.",
            "citations": [
                {
                    "path": "app.py",
                    "claim": "app.py defines greet",
                    "evidence_line": 1,
                    "evidence_text": "def greet",
                }
            ],
            "scope_note": "Read app.py.",
            "proposed_change": {
                "file": "app.py",
                "diff": diff_text,
            },
        }
    )
    client = _make_fake_client([plan_json, answer_json])
    store = ChangeStore(tmp_path / "changes.db")

    with caplog.at_level(logging.INFO, logger="assentri"):
        result = await run_readonly_task(
            repo,
            "Change hi to hello",
            client,
            _local_config(),
            repo_id="repo-123",
            change_store=store,
        )

    assert result.proposed_change_id is not None
    record = store.get(result.proposed_change_id)
    assert record is not None
    assert record.status == "pending"
    assert record.repo_id == "repo-123"
    assert record.file == "app.py"
    assert record.base_sha256 == expected_sha
    assert record.diff == diff_text
    assert any(
        f"Change created id={record.id} file=app.py" in r.message for r in caplog.records
    )


@pytest.mark.anyio
async def test_agent_invalid_proposed_change_warns_and_is_not_stored(
    tmp_path: Path,
) -> None:
    from app.changes import ChangeStore

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")

    plan_json = json.dumps(
        {"steps": [{"tool": "read_file", "args": {"rel_path": "app.py"}}]}
    )
    answer_json = json.dumps(
        {
            "answer": "app.py sets x.",
            "citations": [
                {
                    "path": "app.py",
                    "claim": "app.py sets x",
                    "evidence_line": 1,
                    "evidence_text": "x = 1",
                }
            ],
            "proposed_change": {
                "file": "app.py",
                "diff": "--- a/wrong.py\n+++ b/wrong.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n",
            },
        }
    )
    client = _make_fake_client([plan_json, answer_json])
    store = ChangeStore(tmp_path / "changes.db")

    result = await run_readonly_task(
        repo,
        "Update x",
        client,
        _local_config(),
        repo_id="repo-123",
        change_store=store,
    )

    assert result.proposed_change_id is None
    assert store.list() == []
    assert any("Proposed change rejected" in w for w in result.warnings)


@pytest.mark.anyio
async def test_claimed_change_without_proposal_is_withheld(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "utils.py").write_text(
        '"""Utility helpers."""\n\n\ndef add_numbers(values: list[int]) -> int:\n'
        '    """Return the integer sum of values."""\n    return sum(values)\n',
        encoding="utf-8",
    )

    plan_json = json.dumps(
        {"steps": [{"tool": "read_file", "args": {"rel_path": "src/utils.py"}}]}
    )
    answer_json = json.dumps(
        {
            "answer": "A docstring has been added to add_numbers.",
            "citations": [
                {
                    "path": "src/utils.py",
                    "claim": "add_numbers has a docstring",
                    "evidence_line": 5,
                    "evidence_text": "Return the integer sum of values.",
                }
            ],
            "scope_note": "Read src/utils.py.",
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    result = await run_readonly_task(
        repo, "Add a docstring to add_numbers", client, _local_config()
    )

    assert result.answer == "No change was proposed: the model did not return a valid diff."
    assert result.cited_files == []
    assert any("Answer claimed a change without a stored proposal." in w for w in result.warnings)


@pytest.mark.anyio
async def test_claimed_change_with_pending_proposal_uses_pending_notice(
    tmp_path: Path,
) -> None:
    import hashlib
    from app.changes import ChangeStore

    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    utils = repo / "src" / "utils.py"
    utils.write_text(
        '"""Utility helpers."""\n\n\ndef add_numbers(values: list[int]) -> int:\n'
        '    """Return the integer sum of values."""\n    return sum(values)\n',
        encoding="utf-8",
    )
    diff_text = (
        "--- a/src/utils.py\n"
        "+++ b/src/utils.py\n"
        "@@ -4,3 +4,3 @@\n"
        " def add_numbers(values: list[int]) -> int:\n"
        '     """Return the integer sum of values."""\n'
        "-    return sum(values)\n"
        "+    return int(sum(values))\n"
    )
    plan_json = json.dumps(
        {"steps": [{"tool": "read_file", "args": {"rel_path": "src/utils.py"}}]}
    )
    answer_json = json.dumps(
        {
            "answer": "add_numbers has been updated to cast the sum.",
            "citations": [
                {
                    "path": "src/utils.py",
                    "claim": "src/utils.py defines add_numbers",
                    "evidence_line": 4,
                    "evidence_text": "def add_numbers",
                }
            ],
            "scope_note": "Read src/utils.py.",
            "proposed_change": {
                "file": "src/utils.py",
                "diff": diff_text,
            },
        }
    )
    client = _make_fake_client([plan_json, answer_json])
    store = ChangeStore(tmp_path / "changes.db")

    result = await run_readonly_task(
        repo,
        "Cast return value to int",
        client,
        _local_config(),
        repo_id="repo-1",
        change_store=store,
    )

    assert result.proposed_change_id is not None
    assert store.get(result.proposed_change_id).base_sha256 == hashlib.sha256(utils.read_bytes()).hexdigest()
    assert result.answer == "A change is proposed but not applied; review and approve it to apply."
    assert result.cited_files == ["src/utils.py"]
    assert any("pending approval" in w for w in result.warnings)


@pytest.mark.anyio
async def test_agent_cites_source_file_directly_and_does_not_withhold(
    tmp_path: Path,
) -> None:
    import shutil

    fixture_src = Path(__file__).resolve().parent / "fixtures" / "sample_repo"
    repo = tmp_path / "repo"
    shutil.copytree(fixture_src, repo)

    plan_json = json.dumps(
        {"steps": [{"tool": "read_file", "args": {"rel_path": "src/app.py"}}]}
    )
    answer_json = json.dumps(
        {
            "answer": "src/app.py defines run_summary.",
            "citations": [
                {
                    "path": "src/app.py",
                    "claim": "src/app.py defines run_summary",
                    "evidence_line": 6,
                    "evidence_text": "def run_summary",
                }
            ],
            "scope_note": "Read src/app.py.",
        }
    )
    client = _make_fake_client([plan_json, answer_json])

    result = await run_readonly_task(
        repo, "What does src/app.py define?", client, _local_config()
    )

    assert result.answer == "src/app.py defines run_summary."
    assert result.cited_files == ["src/app.py"]
    assert not result.answer.startswith("Insufficient evidence:")
