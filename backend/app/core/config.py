import re
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.srs_contracts import BACKUP_RETENTION_DAYS, LOG_AUDIT_RETENTION_DAYS


def validate_provider_url(value: str) -> str:
    url = urlsplit(value)
    if (not url.hostname or url.username is not None or url.password is not None
            or "\\" in value or any(ch.isspace() for ch in value)
            or url.query or url.fragment or url.port == 0):
        raise ValueError("Invalid LLM provider URL")
    # Docker service names are single labels. Exclude alternative numeric IP spellings.
    local_host = url.hostname in {"localhost", "127.0.0.1", "::1"} or (
        re.fullmatch(r"[a-z0-9](?:[a-z0-9_-]{0,61}[a-z0-9])?", url.hostname)
        and not re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]+)", url.hostname)
    )
    if url.scheme != "https" and not (url.scheme == "http" and local_host):
        raise ValueError("LLM provider URL requires HTTPS outside local tests")
    return value


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://tql_dev:change-me-local-only@localhost:5432/test_quality_lab"
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: str = "http://localhost:5173"
    artifact_dir: str = "/app/artifacts"
    backup_storage_dir: str | None = None
    log_audit_retention_days: int = Field(default=LOG_AUDIT_RETENTION_DAYS, ge=1, le=LOG_AUDIT_RETENTION_DAYS)
    backup_retention_days: int = Field(default=BACKUP_RETENTION_DAYS, ge=1, le=BACKUP_RETENTION_DAYS)
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_security: Literal["none", "starttls", "ssl"] = "none"
    smtp_sender: str = "Test Quality Lab <no-reply@localhost>"
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    public_app_url: str = "http://localhost:5173"
    credential_encryption_keys: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    llm_timeout_seconds: float = 30.0
    generation_min_interval_seconds: float = Field(default=0.0, ge=0.0, le=300.0)
    # Sandbox execution (FR-EXE, NFR-SEC-002). Disabled until the sandbox security review passes:
    # running needs BOTH the flag and a recorded review ID, and a dedicated launcher service.
    sandbox_execution_enabled: bool = False
    sandbox_security_review_id: str | None = None
    sandbox_image: str = "tql-sandbox:unreviewed"
    sandbox_workdir: str = "/app/sandbox-work"
    sandbox_launcher_url: str | None = None
    sandbox_launcher_secret: str | None = Field(default=None, repr=False, exclude=True)

    @field_validator("groq_base_url", "gemini_base_url", "openrouter_base_url")
    @classmethod
    def _validate_provider_url(cls, value: str) -> str:
        return validate_provider_url(value)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
