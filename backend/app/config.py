from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = BACKEND_DIR / ".env"

LLMProfileName = Literal["local", "anthropic", "openai", "gemini"]
VALID_PROFILES: tuple[str, ...] = ("local", "anthropic", "openai", "gemini")


class ConfigurationError(ValueError):
    """Raised when the active LLM profile configuration is invalid or missing a key."""


@dataclass(frozen=True)
class TokenPricing:
    """Estimated USD cost per 1,000 tokens (non-local rates are TODO placeholders)."""

    prompt_per_1k: float
    completion_per_1k: float


# TODO: Replace placeholder non-local pricing estimates with exact per-model provider rates.
PROFILE_TOKEN_PRICES: dict[LLMProfileName, TokenPricing] = {
    "local": TokenPricing(prompt_per_1k=0.0, completion_per_1k=0.0),
    "anthropic": TokenPricing(prompt_per_1k=0.003, completion_per_1k=0.015),  # TODO: estimated placeholder
    "openai": TokenPricing(prompt_per_1k=0.00015, completion_per_1k=0.0006),  # TODO: estimated placeholder
    "gemini": TokenPricing(prompt_per_1k=0.00015, completion_per_1k=0.0006),  # TODO: estimated placeholder
}


@dataclass(frozen=True)
class ResolvedLLMConfig:
    """Resolved connection parameters for the single OpenAI-compatible client."""

    profile: LLMProfileName
    base_url: str
    model: str
    api_key: str


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=DEFAULT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_profile: str = "local"
    tools_backend: str = Field(
        default="inprocess",
        validation_alias=AliasChoices("ASSENTRI_TOOLS_BACKEND", "TOOLS_BACKEND", "tools_backend"),
    )
    sandbox: str = Field(
        default="off",
        validation_alias=AliasChoices("ASSENTRI_SANDBOX", "SANDBOX", "sandbox"),
    )

    @field_validator("tools_backend")
    @classmethod
    def _validate_tools_backend(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in ("inprocess", "mcp"):
            raise ValueError(
                f"Unsupported tools_backend '{value}'. Expected 'inprocess' or 'mcp'."
            )
        return cleaned

    @field_validator("sandbox")
    @classmethod
    def _validate_sandbox(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in ("off", "docker"):
            raise ValueError(
                f"Unsupported sandbox '{value}'. Expected 'off' or 'docker'."
            )
        return cleaned

    local_base_url: str = "http://localhost:11434/v1"
    local_model: str = "qwen2.5-coder:3b"

    anthropic_base_url: str = "https://api.anthropic.com/v1/"
    anthropic_model: str = "claude-sonnet-4-20250514"
    anthropic_api_key: str = ""

    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    openai_api_key: str = ""

    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = "gemini-2.5-flash"
    gemini_api_key: str = ""

    def resolve_llm_config(self) -> ResolvedLLMConfig:
        """Validate LLM_PROFILE and return the active provider configuration."""
        profile = self.llm_profile.strip().lower()
        if profile not in VALID_PROFILES:
            raise ConfigurationError(
                f"Unsupported LLM_PROFILE '{self.llm_profile}'. "
                f"Expected one of: {', '.join(VALID_PROFILES)}."
            )

        if profile == "local":
            base_url = self.local_base_url.strip()
            model = self.local_model.strip()
            if not base_url or not model:
                raise ConfigurationError(
                    "LOCAL_BASE_URL and LOCAL_MODEL must be non-empty for LLM_PROFILE='local'."
                )
            return ResolvedLLMConfig(
                profile="local",
                base_url=base_url,
                model=model,
                api_key="ollama",
            )

        profile_map: dict[str, tuple[str, str, str, str]] = {
            "anthropic": (
                self.anthropic_base_url.strip(),
                self.anthropic_model.strip(),
                self.anthropic_api_key.strip(),
                "ANTHROPIC_API_KEY",
            ),
            "openai": (
                self.openai_base_url.strip(),
                self.openai_model.strip(),
                self.openai_api_key.strip(),
                "OPENAI_API_KEY",
            ),
            "gemini": (
                self.gemini_base_url.strip(),
                self.gemini_model.strip(),
                self.gemini_api_key.strip(),
                "GEMINI_API_KEY",
            ),
        }

        base_url, model, api_key, env_var = profile_map[profile]
        if not api_key:
            raise ConfigurationError(
                f"Missing API key for LLM_PROFILE='{profile}'. "
                f"Set {env_var} in backend/.env."
            )

        return ResolvedLLMConfig(
            profile=profile,  # type: ignore[arg-type]
            base_url=base_url,
            model=model,
            api_key=api_key,
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings loaded from backend/.env and environment."""
    return Settings()
