from __future__ import annotations

import json
import logging
from typing import Any, Literal, TypeVar

from openai import AsyncOpenAI
from pydantic import BaseModel, Field, ValidationError, field_validator

from app.config import ResolvedLLMConfig
from app.cost import TokenUsage
from app.llm import LLMCallError, chat_completion_with_usage

logger = logging.getLogger("assentri.planner")

ModelT = TypeVar("ModelT", bound=BaseModel)


class PlannerError(RuntimeError):
    """Raised when structured LLM planning or answer synthesis fails."""


class ToolCall(BaseModel):
    tool: Literal["list_dir", "read_file", "search"]
    args: dict[str, Any] = Field(default_factory=dict)


class Plan(BaseModel):
    steps: list[ToolCall] = Field(max_length=6)


class Citation(BaseModel):
    path: str
    claim: str
    evidence_line: int | None = None
    evidence_text: str

    @field_validator("evidence_text")
    @classmethod
    def _validate_evidence_text(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("evidence_text must be a non-empty string")
        return value


class ProposedChange(BaseModel):
    file: str = Field(min_length=1)
    diff: str = Field(min_length=1)


class Answer(BaseModel):
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    scope_note: str = ""
    proposed_change: ProposedChange | None = None


PLANNER_SYSTEM_PROMPT = """You are a read-only code inspection planner.
Given a user question about a local repository, decide which read-only tool calls to run (1 to 6 steps).
For questions about project structure, modules, or implementation, do not stop at a single root listing: combine `list_dir`, `search`, and/or `read_file` on `README.md` or key source files so the answer has concrete line-level evidence.
When the question asks about what a file or module contains or does, include a read_file step for each relevant source file, not only README.md.

Available tools and their exact argument schemas:
1. list_dir: {"rel_path": "."}
   - Lists sorted files and subdirectories inside rel_path (default ".").
2. read_file: {"rel_path": "path/to/file.py", "start_line": 1, "end_line": 200}
   - Reads numbered lines from a text file.
3. search: {"pattern": "regex", "glob": "**/*", "max_results": 50}
   - Searches text files matching glob for regex pattern.
   - IMPORTANT: `pattern` MUST be at least 3 characters long, specific to the question, and MUST NOT match the empty string (never use "^", ".*", or empty patterns).

Respond with ONLY a single JSON object matching this exact schema (no markdown, no explanation):
{
  "steps": [
    {"tool": "list_dir", "args": {"rel_path": "."}},
    {"tool": "search", "args": {"pattern": "def ", "glob": "**/*.py", "max_results": 50}},
    {"tool": "read_file", "args": {"rel_path": "README.md", "start_line": 1, "end_line": 100}}
  ]
}"""


ANSWER_SYSTEM_PROMPT = """You are a read-only code analysis assistant.
Answer the user's question using ONLY the tool outputs provided.
Every claim must name its source (for example: "README.md documents X" or "src/app.py defines X").
Each path the answer names must have its own citation in the citations list, citing that exact path. Do not cite README.md for claims about another file's contents unless README.md's text states that claim.
For any claim about a file, the citation path MUST be that file. Quote evidence_text from that file's own read_file or search output. A README.md line may support a claim only if the claim is what README.md says.
A claim must not state a fact about the project unless a citation directly supports that fact.
Claims the evidence supports only through another document must be phrased as what that document says (for example: "README.md lists src/app.py as the entry point").
List only the items the cited evidence shows. If the evidence may be incomplete, say so in scope_note.
For each claim in your answer, provide a citation object in "citations" with:
- "path": exact relative file path from the tool outputs
- "claim": the specific statement supported by that file
- "evidence_line": the exact integer line number from `read_file` or `search` output (or null only if no line number exists)
- "evidence_text": a single-line non-empty substring copied verbatim from that one tool output line (no line-number prefix like "6: ", no newlines). Shorter is better; a word or identifier is acceptable.

Never invent file paths, line numbers, or evidence_text.

Respond with ONLY a single JSON object matching this exact schema (no markdown, no explanation):
{
  "answer": "Clear answer grounded in the tool outputs.",
  "citations": [
    {
      "path": "relative/path/to/file.py",
      "claim": "Defines example_fn",
      "evidence_line": 4,
      "evidence_text": "def example_fn"
    }
  ],
  "scope_note": "Scope limited to files read; other files were not inspected.",
  "proposed_change": null
}
If the user asks for a code edit, you may optionally include "proposed_change": {"file": "relative/path/to/file.py", "diff": "unified diff with --- a/..., +++ b/..., and @@ hunk"}. Otherwise set "proposed_change": null.

If the question asks you to propose, add, change, or fix code, you MUST return a field proposed_change as an object with exactly two keys: "file" (a relative path such as "src/utils.py") and "diff" (a unified diff string). The diff MUST start with the line "--- a/<file>" then "+++ b/<file>" then one or more hunks beginning with "@@". Use \\n between lines. If you cannot produce a valid diff, set proposed_change to null and say so in answer. Never claim a change was made or added; you only propose changes."""


async def generate_validated_json_with_usage(
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
    messages: list[dict[str, str]],
    model_cls: type[ModelT],
    *,
    max_tokens: int = 1024,
) -> tuple[ModelT, int, TokenUsage]:
    """Call the LLM and validate JSON against model_cls, returning model, retry count, and total usage."""
    conversation = list(messages)
    last_raw = ""
    last_error: ValidationError | None = None
    prompt_tokens = 0
    completion_tokens = 0

    for attempt in range(2):
        try:
            raw, call_usage = await chat_completion_with_usage(
                client,
                config,
                conversation,
                json_mode=True,
                max_tokens=max_tokens,
                temperature=0.0,
            )
            prompt_tokens += call_usage.prompt_tokens
            completion_tokens += call_usage.completion_tokens
        except LLMCallError as exc:
            logger.info(
                "%s attempt %d/2 failed on LLM call: %s",
                model_cls.__name__,
                attempt + 1,
                exc,
            )
            raise PlannerError(str(exc)) from exc

        last_raw = raw
        try:
            parsed = model_cls.model_validate_json(raw)
            logger.info(
                "%s attempt %d/2: parse succeeded",
                model_cls.__name__,
                attempt + 1,
            )
            return (
                parsed,
                attempt,
                TokenUsage(
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                ),
            )
        except ValidationError as exc:
            last_error = exc
            logger.info(
                "%s attempt %d/2: validation error: %s",
                model_cls.__name__,
                attempt + 1,
                exc,
            )
            if attempt == 0:
                conversation.append({"role": "assistant", "content": raw})
                conversation.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your previous response did not match the required JSON schema.\n"
                            f"Validation error:\n{exc}\n"
                            f"Reply with ONLY valid JSON matching the schema."
                        ),
                    }
                )

    raise PlannerError(
        f"{model_cls.__name__} validation failed after retry: {last_error}\n"
        f"Raw output:\n{last_raw}"
    )


async def generate_validated_json_with_retries(
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
    messages: list[dict[str, str]],
    model_cls: type[ModelT],
    *,
    max_tokens: int = 1024,
) -> tuple[ModelT, int]:
    """Call the LLM and validate JSON against model_cls, retrying at most once."""
    parsed, retries, _ = await generate_validated_json_with_usage(
        client,
        config,
        messages,
        model_cls,
        max_tokens=max_tokens,
    )
    return parsed, retries


async def generate_validated_json(
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
    messages: list[dict[str, str]],
    model_cls: type[ModelT],
    *,
    max_tokens: int = 1024,
) -> ModelT:
    """Call the LLM and validate JSON against model_cls, returning the parsed model."""
    parsed, _ = await generate_validated_json_with_retries(
        client,
        config,
        messages,
        model_cls,
        max_tokens=max_tokens,
    )
    return parsed


def _build_plan_messages(question: str, repo_name: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": PLANNER_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Repository: {repo_name}\n"
                f"Question: {question}\n"
                "Return the JSON plan."
            ),
        },
    ]


def _build_answer_messages(
    question: str,
    tool_results: list[dict[str, Any]],
    files_touched: list[str],
) -> list[dict[str, str]]:
    context_payload = json.dumps(
        {
            "question": question,
            "files_touched": files_touched,
            "tool_results": tool_results,
        },
        indent=2,
    )
    return [
        {"role": "system", "content": ANSWER_SYSTEM_PROMPT},
        {"role": "user", "content": context_payload},
    ]


async def create_plan_with_usage(
    question: str,
    repo_name: str,
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
) -> tuple[Plan, int, TokenUsage]:
    """Ask the LLM to produce a validated tool execution Plan and return retries and usage."""
    return await generate_validated_json_with_usage(
        client,
        config,
        _build_plan_messages(question, repo_name),
        Plan,
        max_tokens=768,
    )


async def create_plan_with_retries(
    question: str,
    repo_name: str,
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
) -> tuple[Plan, int]:
    """Ask the LLM to produce a validated tool execution Plan and return retry count."""
    plan, retries, _ = await create_plan_with_usage(
        question, repo_name, client, config
    )
    return plan, retries


async def create_plan(
    question: str,
    repo_name: str,
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
) -> Plan:
    """Ask the LLM to produce a validated tool execution Plan."""
    plan, _ = await create_plan_with_retries(question, repo_name, client, config)
    return plan


async def synthesize_answer_with_usage(
    question: str,
    tool_results: list[dict[str, Any]],
    files_touched: list[str],
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
) -> tuple[Answer, int, TokenUsage]:
    """Ask the LLM to answer strictly grounded in tool outputs and return retries and usage."""
    return await generate_validated_json_with_usage(
        client,
        config,
        _build_answer_messages(question, tool_results, files_touched),
        Answer,
        max_tokens=1024,
    )


async def synthesize_answer_with_retries(
    question: str,
    tool_results: list[dict[str, Any]],
    files_touched: list[str],
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
) -> tuple[Answer, int]:
    """Ask the LLM to answer strictly grounded in tool outputs and return retry count."""
    answer, retries, _ = await synthesize_answer_with_usage(
        question, tool_results, files_touched, client, config
    )
    return answer, retries


async def synthesize_answer(
    question: str,
    tool_results: list[dict[str, Any]],
    files_touched: list[str],
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
) -> Answer:
    """Ask the LLM to answer the question strictly grounded in tool outputs."""
    answer, _ = await synthesize_answer_with_retries(
        question, tool_results, files_touched, client, config
    )
    return answer
