from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.config import PROFILE_TOKEN_PRICES


@dataclass(frozen=True)
class TokenUsage:
    """Prompt and completion token counts for an LLM call or task."""

    prompt_tokens: int
    completion_tokens: int


def estimate_tokens(text: str) -> int:
    """Estimate token count as len(text) // 4 when response.usage is absent."""
    return len(text) // 4


def messages_to_text(messages: list[dict[str, str]]) -> str:
    """Concatenate message contents for fallback prompt token estimation."""
    return "\n".join(str(msg.get("content", "")) for msg in messages)


def _read_usage_int(usage: Any, field: str) -> int | None:
    raw = usage.get(field) if isinstance(usage, dict) else getattr(usage, field, None)
    return raw if isinstance(raw, int) and not isinstance(raw, bool) else None


def extract_token_usage(
    response: Any,
    messages: list[dict[str, str]],
    response_text: str,
) -> TokenUsage:
    """Use response.usage counts when present, otherwise fall back to len(text) // 4."""
    usage = getattr(response, "usage", None)
    prompt_tokens = _read_usage_int(usage, "prompt_tokens") if usage is not None else None
    completion_tokens = _read_usage_int(usage, "completion_tokens") if usage is not None else None

    if prompt_tokens is None:
        prompt_tokens = estimate_tokens(messages_to_text(messages))
    if completion_tokens is None:
        completion_tokens = estimate_tokens(response_text)

    return TokenUsage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)


def estimate_cost_usd(
    profile: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    """Compute estimated USD cost using the per-profile price table in config."""
    pricing = PROFILE_TOKEN_PRICES.get(profile)  # type: ignore[arg-type]
    if pricing is None:
        return 0.0
    total = (
        (prompt_tokens / 1000.0) * pricing.prompt_per_1k
        + (completion_tokens / 1000.0) * pricing.completion_per_1k
    )
    return round(total, 8)
