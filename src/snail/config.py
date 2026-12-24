"""Application settings loaded from ``SNAIL_*`` environment variables."""

from pathlib import Path

from pydantic import Field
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
