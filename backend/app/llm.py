from __future__ import annotations

from openai import AsyncOpenAI

from app.config import ResolvedLLMConfig


def create_llm_client(config: ResolvedLLMConfig) -> AsyncOpenAI:
    """Create the OpenAI-compatible async client for the active profile."""
    return AsyncOpenAI(
        api_key=config.api_key,
        base_url=config.base_url,
        timeout=120.0,
    )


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
