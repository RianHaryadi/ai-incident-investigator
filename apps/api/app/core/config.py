"""Application settings loaded from environment variables.

No secrets are hardcoded here. The defaults are development-only placeholders
and are expected to be overridden through the environment (see .env.example).
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.schemas.enums import Severity


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "ai-incident-investigator-api"
    app_env: str = "local"
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"

    # Development-only default. Real deployments must inject DATABASE_URL.
    database_url: str = "postgresql+psycopg://incident:devpassword@localhost:5432/incident_db"
    database_echo: bool = False

    telemetry_batch_max: int = Field(default=500, ge=1)
    telemetry_max_batch_bytes: int = Field(default=1_048_576, ge=1)
    telemetry_message_max_bytes: int = Field(default=8_192, ge=1)
    telemetry_attributes_max_bytes: int = Field(default=16_384, ge=1)

    # --- Deterministic detection (T3) -------------------------------------
    # Every threshold/sample size lives here so rules never hardcode numbers.
    detection_window_seconds: int = Field(default=300, gt=0)
    detection_max_window_seconds: int = Field(default=86_400, gt=0)

    detection_error_rate_threshold: float = Field(default=0.10, ge=0.0, le=1.0)
    detection_error_rate_min_requests: int = Field(default=20, ge=1)
    detection_error_rate_severity: Severity = Severity.CRITICAL

    detection_db_pool_ratio_threshold: float = Field(default=0.90, ge=0.0, le=1.0)
    detection_db_pool_min_samples: int = Field(default=5, ge=1)
    detection_db_timeout_log_min: int = Field(default=5, ge=1)
    detection_connection_timeout_error_type: str = "ConnectionTimeout"
    detection_db_pool_severity: Severity = Severity.CRITICAL

    detection_deployment_window_seconds: int = Field(default=600, ge=0)

    detection_evidence_metric_limit: int = Field(default=30, ge=1)
    detection_evidence_log_limit: int = Field(default=30, ge=1)
    detection_evidence_deployment_limit: int = Field(default=5, ge=1)

    # --- AI investigation (T5) -------------------------------------------
    llm_provider: str = "mock"
    llm_model: str = "mock-model"
    llm_timeout_seconds: float = Field(default=30.0, gt=0)
    llm_api_key: str | None = None
    llm_base_url: str = "https://api.openai.com/v1"
    # Deterministic mock behaviour; never used by the real provider.
    llm_mock_mode: str = "valid"
    # Prompt budget is enforced by the backend, not trusted from the provider.
    llm_prompt_max_chars: int = Field(default=20_000, ge=1_000)
    llm_evidence_summary_max_chars: int = Field(default=500, ge=50)
    llm_max_hypotheses: int = Field(default=3, ge=1, le=3)


@lru_cache
def get_settings() -> Settings:
    return Settings()
