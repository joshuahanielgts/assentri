from __future__ import annotations

import inspect
import logging
import re
from pathlib import Path
from typing import Any, Literal

from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.audit import append_event
from app.changes import ChangeStore, get_change_store
from app.config import ResolvedLLMConfig, get_settings
from app.cost import estimate_cost_usd
from app.diffs import DiffError, validate_unified_diff
from app.mcp_client import McpRepoTools
from app.planner import (
    Citation,
    create_plan_with_usage,
    synthesize_answer_with_usage,
)
from app.tools import RepoTools, ToolError

logger = logging.getLogger("assentri.agent")

INSUFFICIENT_EVIDENCE_ANSWER = (
    "Insufficient evidence: no claim could be verified against the files read."
)
DEFAULT_SCOPE_NOTE = "Scope limited to files read; the list may be incomplete."
_LINE_PREFIX_RE = re.compile(r"^(\d+): (.*)$")
_PATH_MENTION_RE = re.compile(
    r"(?<![A-Za-z0-9_./\\])"
    r"((?:[A-Za-z0-9_.-]+[/\\])+(?:[A-Za-z0-9_-]+(?:\.[A-Za-z0-9]{1,8})?)"
    r"|[A-Za-z0-9_-]+\.[A-Za-z][A-Za-z0-9]{1,7})"
    r"(?![A-Za-z0-9_/\\])"
)


class StepExecution(BaseModel):
    tool: Literal["list_dir", "read_file", "search"]
    args: dict[str, Any] = Field(default_factory=dict)
    status: Literal["ok", "error"]
    output: dict[str, Any] | None = None
    error: str | None = None


class AgentResult(BaseModel):
    answer: str
    scope_note: str = DEFAULT_SCOPE_NOTE
    cited_files: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    files_read: list[str] = Field(default_factory=list)
    files_observed: list[str] = Field(default_factory=list)
    files_touched: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    steps: list[StepExecution] = Field(default_factory=list)
    planner_retries: int = 0
    proposed_change_id: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0


def _normalize_cited_path(raw_path: str) -> str:
    cleaned = raw_path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def _collect_observed_lines(
    steps: list[StepExecution],
) -> tuple[dict[str, dict[int, str]], dict[str, dict[int, str]]]:
    """Collect raw line maps separately for read_file and search outputs."""
    read_lines: dict[str, dict[int, str]] = {}
    search_lines: dict[str, dict[int, str]] = {}
    for step in steps:
        if step.status != "ok" or not step.output:
            continue
        if step.tool == "read_file":
            path = step.output.get("path")
            content = step.output.get("content", "")
            if not isinstance(path, str) or not isinstance(content, str):
                continue
            file_lines = read_lines.setdefault(path, {})
            for line in content.splitlines():
                match = _LINE_PREFIX_RE.match(line)
                if match:
                    file_lines[int(match.group(1))] = match.group(2)
        elif step.tool == "search":
            for match in step.output.get("matches", []):
                path = match.get("path")
                lineno = match.get("line")
                text = match.get("text")
                if isinstance(path, str) and isinstance(lineno, int) and isinstance(text, str):
                    search_lines.setdefault(path, {})[lineno] = text
    return read_lines, search_lines


def _build_search_scope_notes(steps: list[StepExecution]) -> list[str]:
    notes: list[str] = []
    seen: set[str] = set()
    for step in steps:
        if step.tool != "search" or step.status != "ok":
            continue
        pattern = step.args.get("pattern")
        if not isinstance(pattern, str) or not pattern:
            continue
        glob = step.args.get("glob", "**/*")
        note = (
            f"Search used pattern '{pattern}' over {glob}; "
            "files without matches were not checked."
        )
        if note not in seen:
            seen.add(note)
            notes.append(note)
    return notes


def _warn_unsupported_answer_paths(
    answer_text: str,
    supported_paths: set[str],
    warnings: list[str],
) -> None:
    seen_unsupported: set[str] = set()
    for match in _PATH_MENTION_RE.finditer(answer_text):
        norm = _normalize_cited_path(match.group(1))
        if norm not in supported_paths and norm not in seen_unsupported:
            seen_unsupported.add(norm)
            warnings.append(f"Answer names unsupported path={norm}")


_PATH_RE = re.compile(r"[A-Za-z0-9_./-]+\.(?:py|md|toml|txt|json|ts|tsx|js|css|html)")


def _find_unsupported_answer_paths(answer_text: str, citations) -> list[str]:
    cited = {c.path for c in citations}
    found = []
    for m in _PATH_RE.findall(answer_text):
        if m not in cited and m not in found:
            found.append(m)
    return found


def _drop_citation(
    warnings: list[str],
    citation: Citation,
    reason: str,
) -> None:
    warnings.append(
        f"Removed citation for '{citation.path}' (line {citation.evidence_line}): {reason}."
    )
    logger.info(
        "Citation dropped path=%s reason=%s",
        citation.path,
        reason,
    )


async def run_readonly_task(
    repo_path: str | Path,
    question: str,
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
    *,
    repo_id: str | None = None,
    change_store: ChangeStore | None = None,
) -> AgentResult:
    """Execute the 4-step read-only agent loop against a registered repository."""
    if get_settings().tools_backend == "mcp":
        async with McpRepoTools(repo_path) as tools:
            return await _execute_task_with_tools(
                tools,
                question=question,
                client=client,
                config=config,
                repo_id=repo_id,
                change_store=change_store,
            )

    return await _execute_task_with_tools(
        RepoTools(repo_path),
        question=question,
        client=client,
        config=config,
        repo_id=repo_id,
        change_store=change_store,
    )


async def _execute_task_with_tools(
    tools: RepoTools | McpRepoTools,
    *,
    question: str,
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
    repo_id: str | None,
    change_store: ChangeStore | None,
) -> AgentResult:

    # Step 1: Plan tool calls.
    plan, planner_retries, plan_usage = await create_plan_with_usage(
        question=question,
        repo_name=tools.root.name,
        client=client,
        config=config,
    )

    # Step 2: Execute planned tool calls in order, stopping on first error.
    dispatch = {
        "list_dir": tools.list_dir,
        "read_file": tools.read_file,
        "search": tools.search,
    }
    executed_steps: list[StepExecution] = []
    warnings: list[str] = []

    total_steps = len(plan.steps)
    for idx, step in enumerate(plan.steps, start=1):
        fn = dispatch[step.tool]
        try:
            output = fn(**step.args)
            if inspect.isawaitable(output):
                output = await output
        except (ToolError, TypeError, ValueError) as exc:
            error_msg = f"{step.tool} failed: {exc}"
            logger.info(
                "Tool step %d/%d error: tool=%s args=%s error=%s",
                idx,
                total_steps,
                step.tool,
                step.args,
                error_msg,
            )
            append_event(
                "tool_call",
                {
                    "tool": step.tool,
                    "args": step.args,
                    "status": "error",
                    "error": error_msg,
                },
            )
            executed_steps.append(
                StepExecution(
                    tool=step.tool,
                    args=step.args,
                    status="error",
                    error=error_msg,
                )
            )
            warnings.append(f"Stopped tool execution on error: {error_msg}")
            break

        logger.info(
            "Tool step %d/%d ok: tool=%s args=%s",
            idx,
            total_steps,
            step.tool,
            step.args,
        )
        append_event(
            "tool_call",
            {"tool": step.tool, "args": step.args, "status": "ok"},
        )
        executed_steps.append(
            StepExecution(
                tool=step.tool,
                args=step.args,
                status="ok",
                output=output,
            )
        )

    files_read_sorted = sorted(tools.files_read)
    files_observed_sorted = sorted(tools.files_observed)
    files_touched_sorted = sorted(tools.files_touched)
    tool_results_payload = [step.model_dump() for step in executed_steps]

    # Step 3: Synthesize answer from tool results with schema validation.
    raw_answer, _, answer_usage = await synthesize_answer_with_usage(
        question=question,
        tool_results=tool_results_payload,
        files_touched=files_touched_sorted,
        client=client,
        config=config,
    )
    total_prompt_tokens = plan_usage.prompt_tokens + answer_usage.prompt_tokens
    total_completion_tokens = (
        plan_usage.completion_tokens + answer_usage.completion_tokens
    )
    estimated_cost = estimate_cost_usd(
        config.profile, total_prompt_tokens, total_completion_tokens
    )

    # Step 4: Enforce per-citation path, single-line, read vs. observed, and verbatim evidence_text.
    read_lines, search_lines = _collect_observed_lines(executed_steps)
    surviving_citations: list[Citation] = []
    valid_cited: list[str] = []
    seen_cited: set[str] = set()

    for citation in raw_answer.citations:
        norm_path = _normalize_cited_path(citation.path)
        in_read = norm_path in tools.files_read
        in_observed = norm_path in tools.files_observed

        if not in_read and not in_observed:
            _drop_citation(warnings, citation, "path not in files_read or files_observed")
            continue

        if "\n" in citation.evidence_text or "\r" in citation.evidence_text:
            _drop_citation(
                warnings,
                citation,
                "evidence_text spans multiple lines",
            )
            continue

        if in_read:
            allowed_lines = read_lines.get(norm_path, {})
            source_label = "read_file output"
        else:
            allowed_lines = search_lines.get(norm_path, {})
            source_label = "search match output"

        if citation.evidence_line is not None:
            if citation.evidence_line not in allowed_lines:
                _drop_citation(
                    warnings,
                    citation,
                    f"line {citation.evidence_line} not present in {source_label} for '{norm_path}'",
                )
                continue
            line_text = allowed_lines[citation.evidence_line]
            if citation.evidence_text not in line_text:
                _drop_citation(
                    warnings,
                    citation,
                    f"evidence_text {citation.evidence_text!r} not found in line {citation.evidence_line}",
                )
                continue
        else:
            if not any(citation.evidence_text in lt for lt in allowed_lines.values()):
                _drop_citation(
                    warnings,
                    citation,
                    f"evidence_text {citation.evidence_text!r} not found in {source_label} for '{norm_path}'",
                )
                continue

        logger.info(
            "Citation accepted path=%s line=%s",
            norm_path,
            citation.evidence_line,
        )
        surviving_citations.append(citation.model_copy(update={"path": norm_path}))
        if norm_path not in seen_cited:
            seen_cited.add(norm_path)
            valid_cited.append(norm_path)

    base_scope = raw_answer.scope_note.strip() or DEFAULT_SCOPE_NOTE
    search_notes = _build_search_scope_notes(executed_steps)
    scope_note = f"{base_scope} {' '.join(search_notes)}" if search_notes else base_scope

    if not surviving_citations:
        answer_text = INSUFFICIENT_EVIDENCE_ANSWER
        cited_files = []
        warnings.append("No citations survived verification.")
    else:
        unsupported = _find_unsupported_answer_paths(raw_answer.answer.strip(), surviving_citations)
        if unsupported:
            for p in unsupported:
                warnings.append(f"Answer names unsupported path={p}")
            answer_text = "Insufficient evidence: the answer named files without citation support and was withheld."
            cited_files = []
        else:
            answer_text = raw_answer.answer.strip()
            cited_files = valid_cited

    proposed_change_id: str | None = None
    if raw_answer.proposed_change is not None:
        proposal = raw_answer.proposed_change
        try:
            norm_file = _normalize_cited_path(proposal.file)
            base_sha256 = tools.sha256_of(norm_file)
            if inspect.isawaitable(base_sha256):
                base_sha256 = await base_sha256
            validate_unified_diff(proposal.diff, norm_file)
            store = change_store if change_store is not None else get_change_store()
            record = store.create(
                repo_id=repo_id or "default",
                file=norm_file,
                diff=proposal.diff,
                base_sha256=base_sha256,
            )
            proposed_change_id = record.id
            logger.info("Change created id=%s file=%s", record.id, record.file)
        except (ToolError, DiffError, ValueError) as exc:
            warnings.append(f"Proposed change rejected: {exc}")

    ACTION_WORDS = ("added", "adds", "updated", "changed", "fixed", "applied", "has been", "were made", "was made")
    claims_action = any(w in raw_answer.answer.lower() for w in ACTION_WORDS)
    if claims_action:
        if proposed_change_id is None:
            warnings.append("Answer claimed a change without a stored proposal.")
            answer_text = "No change was proposed: the model did not return a valid diff."
            cited_files = []
        else:
            warnings.append("Answer claimed a change was applied while proposal is pending approval.")
            answer_text = "A change is proposed but not applied; review and approve it to apply."

    return AgentResult(
        answer=answer_text,
        scope_note=scope_note,
        cited_files=cited_files,
        citations=surviving_citations,
        files_read=files_read_sorted,
        files_observed=files_observed_sorted,
        files_touched=files_touched_sorted,
        warnings=warnings,
        steps=executed_steps,
        planner_retries=planner_retries,
        proposed_change_id=proposed_change_id,
        prompt_tokens=total_prompt_tokens,
        completion_tokens=total_completion_tokens,
        estimated_cost_usd=estimated_cost,
    )
