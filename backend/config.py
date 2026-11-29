"""Backend-only configuration for local execution."""
from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT.parent / ".env", ROOT / ".env"),
                                      env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True)

    database_url: SecretStr = SecretStr("")
    openrouter_api_key: SecretStr = SecretStr("")
    groq_api_key: SecretStr = SecretStr("")
    groq_free_plan: bool = False
    google_ai_api_key: SecretStr = Field(default=SecretStr(""), validation_alias=AliasChoices(
        "GOOGLE_AI_API_KEY", "GOOGLE_AI_API_KRY", "GEMINI_API_KEY",
    ))
    google_ai_free_plan: bool = False
    serpapi_api_key: SecretStr = SecretStr("")
    fred_api_key: SecretStr = SecretStr("")
    evaluation_retries: int = Field(default=2, ge=0, le=2)
    max_concurrent_runs: int = Field(default=2, ge=1, le=8)
    provider_timeout_seconds: float = Field(default=60, ge=5, le=120)


settings = Settings()
