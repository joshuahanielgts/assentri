from __future__ import annotations

from types import SimpleNamespace

from app.cost import estimate_cost_usd, estimate_tokens, extract_token_usage


def test_estimate_tokens_uses_len_div_4() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcdefgh") == 2
    assert estimate_tokens("1234567") == 1


def test_extract_token_usage_falls_back_when_usage_absent() -> None:
    response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))])
    messages = [{"role": "user", "content": "0123456789abcdef"}]  # 16 chars -> 4 tokens
    usage = extract_token_usage(response, messages, "01234567")  # 8 chars -> 2 tokens

    assert usage.prompt_tokens == 4
    assert usage.completion_tokens == 2


def test_extract_token_usage_prefers_response_usage() -> None:
    response = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=120, completion_tokens=30))
    usage = extract_token_usage(response, [{"role": "user", "content": "hi"}], "yo")

    assert usage.prompt_tokens == 120
    assert usage.completion_tokens == 30


def test_local_profile_cost_is_zero() -> None:
    assert estimate_cost_usd("local", 5000, 1500) == 0.0
    assert estimate_cost_usd("openai", 1000, 1000) > 0.0
