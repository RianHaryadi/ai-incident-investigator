"""Application settings loaded from environment variables.

No secrets are hardcoded here. The defaults are development-only placeholders
and are expected to be overridden through the environment (see .env.example).

When ``APP_ENV=production`` the settings refuse to build an unsafe
configuration: :class:`ProductionConfigError` is raised instead. The error
names the environment variables to fix and never contains their values.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from app.schemas.enums import Severity

# Development-only database URL. It must never reach a production deployment.
DEFAULT_DEVELOPMENT_DATABASE_URL = (
    "postgresql+psycopg://incident:devpassword@localhost:5432/incident_db"
)

# Real providers the code actually supports (see app.providers.llm.get_provider).
# ``mock`` is intentionally absent: it is deterministic and offline, so it can
# never be a production setting.
SUPPORTED_PRODUCTION_LLM_PROVIDERS = frozenset({"openai_compatible", "openai"})

# Providers that cannot call the model without a credential.
LLM_PROVIDERS_REQUIRING_API_KEY = frozenset({"openai_compatible", "openai"})

# Host names that point back at the machine running the API. They are never a
# legitimate production database target.
LOCAL_DATABASE_HOSTNAMES = frozenset(
    {"localhost", "host.docker.internal", "0.0.0.0", "::", "::0"}
)


def _is_unsafe_database_host(database_url: str) -> bool:
    """Return True when the URL points at a loopback or wildcard address.

    The host is parsed, never substring-matched, so a legitimate host name
    that merely contains "localhost" is accepted.
    """

    try:
        url = make_url(database_url)
    except Exception:
        # An unparsable URL is not something to start production with.
        return True

    host = (url.host or "").strip()
    if not host:
        # Unix-socket or host-less DSN: no explicit database host.
        return True

    normalised = host.lower().strip("[]")
    if normalised in LOCAL_DATABASE_HOSTNAMES:
        return True

    try:
        address = ipaddress.ip_address(normalised)
    except ValueError:
        # A real DNS name; only the exact names above are refused.
        return False

    return address.is_loopback or address.is_unspecified



class ProductionConfigError(Exception):
    """Raised when ``APP_ENV=production`` and the configuration is not safe.

    The message names the environment variables that must be fixed. It never
    contains a credential value.
    """

    def __init__(self, env_names: Sequence[str]) -> None:
        self.env_names = tuple(env_names)
        super().__init__(
            "Production configuration is incomplete or unsafe. Set or fix these "
            "environment variables: " + ", ".join(self.env_names)
        )


def _production_config_problems(settings: Settings) -> list[str]:
    """Return the environment variable names that are missing or unsafe.

    Only names are returned; values never leave this function.
    """

    problems: list[str] = []

    database_url = (settings.database_url or "").strip()
    if (
        not database_url
        or database_url == DEFAULT_DEVELOPMENT_DATABASE_URL
        or _is_unsafe_database_host(database_url)
    ):
        problems.append("DATABASE_URL")

    if not (settings.ingest_api_key or "").strip():
        problems.append("INGEST_API_KEY")

    if not (settings.operator_api_key or "").strip():
        problems.append("OPERATOR_API_KEY")

    provider = (settings.llm_provider or "").strip().lower()
    if provider not in SUPPORTED_PRODUCTION_LLM_PROVIDERS:
        problems.append("LLM_PROVIDER")

    model = (settings.llm_model or "").strip()
    if not model or model.lower() in {"mock", "mock-model"}:
        problems.append("LLM_MODEL")

    if provider in LLM_PROVIDERS_REQUIRING_API_KEY and not (
        settings.llm_api_key or ""
    ).strip():
        problems.append("LLM_API_KEY")

    webhook = (settings.alert_webhook_url or "").strip()
    token = (settings.alert_telegram_bot_token or "").strip()
    chat_id = (settings.alert_telegram_chat_id or "").strip()
    # A half-configured Telegram channel is a misconfiguration, not a choice.
    if token and not chat_id:
        problems.append("ALERT_TELEGRAM_CHAT_ID")
    if chat_id and not token:
        problems.append("ALERT_TELEGRAM_BOT_TOKEN")
    if not webhook and not (token and chat_id):
        problems.append("ALERT_WEBHOOK_URL")
        if not token and not chat_id:
            problems.append("ALERT_TELEGRAM_BOT_TOKEN")
            problems.append("ALERT_TELEGRAM_CHAT_ID")

    ticket_provider = (settings.ticket_provider or "").strip().lower()
    if ticket_provider not in {"none", "webhook"}:
        problems.append("TICKET_PROVIDER")
    if ticket_provider == "webhook" and not (
        settings.ticket_webhook_url or ""
    ).strip():
        problems.append("TICKET_WEBHOOK_URL")
    ticket_auth_header = (settings.ticket_webhook_auth_header or "").strip()
    ticket_auth_value = (settings.ticket_webhook_auth_value or "").strip()
    if bool(ticket_auth_header) != bool(ticket_auth_value):
        problems.extend(
            ["TICKET_WEBHOOK_AUTH_HEADER", "TICKET_WEBHOOK_AUTH_VALUE"]
        )

    return problems


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "ai-incident-investigator-api"
    app_env: str = "local"
    dashboard_basic_auth_user: str | None = None
    dashboard_basic_auth_password: str | None = None
    dashboard_public_url: str | None = None
    dashboard_cookie_secure: bool | None = None
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"

    # Development-only default. Real deployments must inject DATABASE_URL.
    database_url: str = DEFAULT_DEVELOPMENT_DATABASE_URL
    database_echo: bool = False

    # Where the Alembic migration scripts live. Relative paths are resolved
    # against the working directory, which is the same convention Alembic's own
    # ``script_location = migrations`` uses. Production sets an absolute path
    # because the installed package does not sit next to the scripts.
    alembic_script_location: str = "migrations"

    telemetry_batch_max: int = Field(default=500, ge=1)
    telemetry_max_batch_bytes: int = Field(default=1_048_576, ge=1)
    telemetry_message_max_bytes: int = Field(default=8_192, ge=1)
    telemetry_attributes_max_bytes: int = Field(default=16_384, ge=1)

    # --- Ingest authentication ------------------------------------------------
    # Local keeps the original open behaviour when unset. In every other
    # APP_ENV an unset key fails closed (see app.api.v1.deps.enforce_ingest_auth).
    ingest_api_key: str | None = None

    # --- Operator authentication for mutation endpoints ---------------------
    # Local compatibility: unset means the legacy open behaviour. Other APP_ENV
    # values fail closed. Header X-Operator-Key; actor comes from
    # OPERATOR_ACTOR, never from the request body.
    operator_api_key: str | None = None
    operator_actor: str = "operator"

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

    detection_latency_p95_threshold_ms: float = Field(default=1000.0, gt=0)
    detection_latency_min_samples: int = Field(default=20, ge=1)
    detection_latency_severity: Severity = Severity.WARNING

    detection_deploy_regression_window_seconds: int = Field(default=1800, ge=0)
    detection_deploy_regression_error_rate_threshold: float = Field(
        default=0.05, ge=0.0, le=1.0
    )
    detection_deploy_regression_severity: Severity = Severity.ERROR

    # --- Smoke check detection (SMOKE-4) --------------------------------
    # The severity of a smoke failure depends on the service tier, which comes
    # from the smoke registry (not from this file), so both tiers get their own
    # setting here. The tier itself selects interval and failure threshold.
    detection_smoke_critical_severity: Severity = Severity.ERROR
    detection_smoke_standard_severity: Severity = Severity.WARNING

    # Auto-resolve: consecutive not_triggered runs before an active incident
    # is resolved automatically (0 disables).
    detection_auto_resolve_clears: int = Field(default=3, ge=0)

    # --- Alerting (C): Telegram + generic webhook, best-effort ---------------
    alert_telegram_bot_token: str | None = None
    alert_telegram_chat_id: str | None = None
    alert_webhook_url: str | None = None
    alert_timeout_seconds: float = Field(default=5.0, gt=0)

    # --- Incident ticket lifecycle (SMOKE-5) -----------------------------
    ticket_provider: str = "none"
    ticket_webhook_url: str | None = None
    ticket_webhook_auth_header: str | None = None
    ticket_webhook_auth_value: str | None = None
    ticket_timeout_seconds: float = Field(default=5.0, gt=0)
    ticket_incident_base_url: str | None = None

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

    # Queue an investigation automatically for every newly created incident.
    # Off by default: an LLM call per incident costs money.
    investigation_auto_trigger: bool = False

    # --- Smoke monitoring (post-deploy probes) ----------------------------
    # The registry (config/services.yaml) declares which services are probed;
    # these settings decide how often and when a failure becomes an incident.
    # Tier decides which pair applies: critical uses the critical_* values,
    # standard uses the standard_* ones.
    smoke_registry_path: str = "config/services.yaml"
    smoke_critical_interval_seconds: int = Field(default=60, gt=0)
    smoke_critical_failure_threshold: int = Field(default=2, ge=1)
    smoke_standard_interval_seconds: int = Field(default=300, gt=0)
    smoke_standard_failure_threshold: int = Field(default=3, ge=1)
    # Retries inside one probe before the check counts as failed.
    smoke_retries: int = Field(default=2, ge=0, le=10)
    smoke_retry_delay_seconds: float = Field(default=1.0, ge=0, le=30)
    # A heartbeat older than this is treated as "the runner stopped".
    smoke_heartbeat_stale_seconds: int = Field(default=900, gt=0)
    smoke_heartbeat_deadman_interval_seconds: int = Field(default=30, ge=1)

    @model_validator(mode="after")
    def _enforce_production_safety(self) -> "Settings":
        """Fail fast when the deployment claims to be production.

        ``APP_ENV=production`` must never start with a development database,
        a missing credential, or a mock provider. The error names the
        environment variables to fix; it never contains their values.
        """

        if self.app_env.strip().lower() != "production":
            return self
        problems = _production_config_problems(self)
        if problems:
            raise ProductionConfigError(problems)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
