"""Application settings loaded from ``SNAIL_*`` environment variables."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration.

    All fields can be overridden with ``SNAIL_<FIELD_NAME>`` environment variables
    or a local ``.env`` file. Extra environment variables are ignored so the same
    process environment can hold provider credentials for future adapters.
    """

    model_config = SettingsConfigDict(
        env_prefix="SNAIL_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    data_dir: Path = Field(default=Path(".snail"))
    environment: str = "local"
    log_level: str = "INFO"
    reviewer: str | None = Field(default=None, max_length=256)
    max_upload_mb: int = Field(default=200, ge=1, le=10240)

    vlm_url: str | None = None
    """Base address of an OpenAI-compatible server, such as Ollama. Off when empty."""
    vlm_model: str | None = None
    vlm_api_key: SecretStr | None = None
    vlm_allow_remote: bool = False
    """Accept a server on another computer: pictures of pages are sent to it."""
    vlm_timeout_seconds: float = Field(default=120, gt=0, le=3600)
    vlm_max_pages: int = Field(default=20, ge=1, le=10000)

    @model_validator(mode="after")
    def _vlm_is_complete(self) -> Settings:
        if bool(self.vlm_url) != bool(self.vlm_model):
            raise ValueError("SNAIL_VLM_URL and SNAIL_VLM_MODEL go together")
        return self
