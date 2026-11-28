"""Backend-only configuration for local execution."""
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT.parent / ".env", ROOT / ".env"),
                                      env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True)

    database_url: SecretStr = SecretStr("")
    groq_api_key: SecretStr = SecretStr("")
    serpapi_api_key: SecretStr = SecretStr("")
    fred_api_key: SecretStr = SecretStr("")
    groq_model: str = "openai/gpt-oss-120b"
    groq_fallback_model: str = "openai/gpt-oss-20b"
    evaluation_retries: int = Field(default=2, ge=0, le=2)
    max_concurrent_runs: int = Field(default=2, ge=1, le=8)
    provider_timeout_seconds: float = Field(default=60, ge=5, le=120)


settings = Settings()
