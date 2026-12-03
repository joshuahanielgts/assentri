from __future__ import annotations

from typing import Any

from openai import AsyncOpenAI

from app.config import ResolvedLLMConfig
from app.cost import TokenUsage, extract_token_usage

JSON_MODE_PROFILES: frozenset[str] = frozenset({"local", "openai", "gemini"})


class LLMCallError(RuntimeError):
    """Raised when an LLM chat completion request fails or returns empty content."""


def supports_json_mode(profile: str) -> bool:
    """Return whether the active profile supports response_format={'type': 'json_object'}."""
    return profile in JSON_MODE_PROFILES


def create_llm_client(config: ResolvedLLMConfig) -> AsyncOpenAI:
    """Create the OpenAI-compatible async client for the active profile."""
    return AsyncOpenAI(
        api_key=config.api_key,
        base_url=config.base_url,
        timeout=120.0,
    )


async def chat_completion_with_usage(
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
    messages: list[dict[str, str]],
    *,
    json_mode: bool = False,
    max_tokens: int = 1024,
    temperature: float = 0.0,
) -> tuple[str, TokenUsage]:
    """Run a chat completion and return trimmed content plus token usage."""
    kwargs: dict[str, Any] = {
        "model": config.model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if json_mode and supports_json_mode(config.profile):
        kwargs["response_format"] = {"type": "json_object"}

    try:
        response = await client.chat.completions.create(**kwargs)
    except Exception as exc:
        raise LLMCallError(
            f"LLM call failed for profile='{config.profile}' model='{config.model}': {exc}"
        ) from exc

    content = response.choices[0].message.content if response.choices else None
    if not content or not content.strip():
        raise LLMCallError(
            f"Empty response from model '{config.model}' using profile '{config.profile}'."
        )
    cleaned = content.strip()
    usage = extract_token_usage(response, messages, cleaned)
    return cleaned, usage


async def chat_completion(
    client: AsyncOpenAI,
    config: ResolvedLLMConfig,
    messages: list[dict[str, str]],
    *,
    json_mode: bool = False,
    max_tokens: int = 1024,
    temperature: float = 0.0,
) -> str:
    """Run a chat completion through the single OpenAI-compatible client."""
    content, _ = await chat_completion_with_usage(
        client,
        config,
        messages,
        json_mode=json_mode,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    return content


async def ping_llm(client: AsyncOpenAI, config: ResolvedLLMConfig) -> str:
    """Send a minimal completion request and return the model reply."""
    response = await client.chat.completions.create(
        model=config.model,
        messages=[
            {
                "role": "system",
                "content": "You are a health check responder. Reply with only the word ok.",
            },
            {
                "role": "user",
                "content": "Reply with ok.",
            },
        ],
        max_tokens=16,
        temperature=0.0,
    )
    content = response.choices[0].message.content if response.choices else None
    if not content or not content.strip():
        raise RuntimeError(
            f"Empty response from model '{config.model}' using profile '{config.profile}'."
        )
    return content.strip()
