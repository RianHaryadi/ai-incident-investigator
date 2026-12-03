"""Production configuration contract (WP0A).

When ``APP_ENV=production`` the Settings object must fail fast: an unsafe or
incomplete configuration is an error, not a warning. The error message may
name the offending environment variables, but must never contain their
values.
"""

from __future__ import annotations

import pytest

from app.core.config import (
    ProductionConfigError,
    Settings,
    get_settings,
)

PRODUCTION_ENV_NAMES = (
    "APP_ENV",
    "DATABASE_URL",
    "INGEST_API_KEY",
    "OPERATOR_API_KEY",
    "LLM_PROVIDER",
    "LLM_MODEL",
    "LLM_API_KEY",
    "ALERT_WEBHOOK_URL",
    "ALERT_TELEGRAM_BOT_TOKEN",
    "ALERT_TELEGRAM_CHAT_ID",
    "TICKET_PROVIDER",
    "TICKET_WEBHOOK_URL",
    "TICKET_WEBHOOK_AUTH_HEADER",
    "TICKET_WEBHOOK_AUTH_VALUE",
    "TICKET_TIMEOUT_SECONDS",
    "TICKET_INCIDENT_BASE_URL",
)

# Placeholder values only - never a real credential.
VALID_PRODUCTION = {
    "app_env": "production",
    "database_url": "postgresql+psycopg://app:placeholder@db.internal:5432/app_db",
    "ingest_api_key": "ingest-placeholder-value",
    "operator_api_key": "operator-placeholder-value",
    "llm_provider": "openai_compatible",
    "llm_model": "gpt-4o-mini",
    "llm_api_key": "llm-placeholder-value",
    "alert_webhook_url": "https://hooks.example.invalid/incident",
}


def build_settings(monkeypatch, **overrides) -> Settings:
    """Build Settings from explicit values, ignoring the ambient environment."""

    for name in PRODUCTION_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    values = dict(VALID_PRODUCTION)
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_production_with_complete_configuration_is_accepted(monkeypatch) -> None:
    settings = build_settings(monkeypatch)

    assert settings.app_env == "production"
    assert settings.ingest_api_key == "ingest-placeholder-value"


def test_production_requires_an_explicit_database_url(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(monkeypatch, database_url="")

    assert "DATABASE_URL" in str(excinfo.value)


def test_production_rejects_the_development_database_url(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(
            monkeypatch,
            database_url=(
                "postgresql+psycopg://incident:devpassword@localhost:5432/incident_db"
            ),
        )

    assert "DATABASE_URL" in str(excinfo.value)


def test_production_rejects_a_localhost_database_url(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(
            monkeypatch,
            database_url="postgresql+psycopg://app:placeholder@127.0.0.1:5432/app_db",
        )

    assert "DATABASE_URL" in str(excinfo.value)


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "127.0.0.1",
        "127.0.0.2",
        "0.0.0.0",
        "::1",
        "host.docker.internal",
    ],
)
def test_production_rejects_a_loopback_or_wildcard_database_host(
    monkeypatch, host: str
) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(
            monkeypatch,
            database_url=f"postgresql+psycopg://app:placeholder@{host}:5432/app_db",
        )

    assert "DATABASE_URL" in str(excinfo.value)


@pytest.mark.parametrize(
    "host",
    ["db.internal.example.com", "10.0.0.5", "postgres.svc.cluster.local"],
)
def test_production_accepts_a_routable_database_host(monkeypatch, host: str) -> None:
    settings = build_settings(
        monkeypatch,
        database_url=f"postgresql+psycopg://app:placeholder@{host}:5432/app_db",
    )

    assert settings.database_url.endswith("@" + host + ":5432/app_db")


def test_production_does_not_reject_a_host_that_merely_contains_localhost(
    monkeypatch,
) -> None:
    """The guard matches the parsed host, never a substring of the URL."""

    settings = build_settings(
        monkeypatch,
        database_url=(
            "postgresql+psycopg://app:placeholder@mydb.localhost.example:5432/app_db"
        ),
    )

    assert "mydb.localhost.example" in settings.database_url


def test_production_rejects_a_database_url_without_a_host(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(
            monkeypatch,
            database_url="postgresql+psycopg:///app_db",
        )

    assert "DATABASE_URL" in str(excinfo.value)


def test_production_requires_an_ingest_api_key(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(monkeypatch, ingest_api_key="")

    assert "INGEST_API_KEY" in str(excinfo.value)


def test_production_requires_an_operator_api_key(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(monkeypatch, operator_api_key="")

    assert "OPERATOR_API_KEY" in str(excinfo.value)


def test_production_rejects_the_mock_llm_provider(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(monkeypatch, llm_provider="mock")

    assert "LLM_PROVIDER" in str(excinfo.value)


def test_production_rejects_an_unsupported_llm_provider(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(monkeypatch, llm_provider="anthropic")

    assert "LLM_PROVIDER" in str(excinfo.value)


@pytest.mark.parametrize("model", ["", "  ", "mock-model"])
def test_production_requires_a_real_llm_model(monkeypatch, model: str) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(monkeypatch, llm_model=model)

    assert "LLM_MODEL" in str(excinfo.value)


def test_production_requires_an_llm_api_key_for_the_real_provider(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(monkeypatch, llm_api_key="")

    assert "LLM_API_KEY" in str(excinfo.value)


def test_production_requires_at_least_one_alert_channel(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(
            monkeypatch,
            alert_webhook_url="",
            alert_telegram_bot_token="",
            alert_telegram_chat_id="",
        )

    assert "ALERT_WEBHOOK_URL" in str(excinfo.value)


def test_production_rejects_half_configured_telegram_without_chat_id(
    monkeypatch,
) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(
            monkeypatch,
            alert_webhook_url="",
            alert_telegram_bot_token="telegram-placeholder-token",
            alert_telegram_chat_id="",
        )

    assert "ALERT_TELEGRAM_CHAT_ID" in str(excinfo.value)


def test_production_rejects_half_configured_telegram_without_token(
    monkeypatch,
) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(
            monkeypatch,
            alert_webhook_url="",
            alert_telegram_bot_token="",
            alert_telegram_chat_id="telegram-placeholder-chat",
        )

    assert "ALERT_TELEGRAM_BOT_TOKEN" in str(excinfo.value)


def test_production_accepts_a_complete_telegram_channel_without_webhook(
    monkeypatch,
) -> None:
    settings = build_settings(
        monkeypatch,
        alert_webhook_url="",
        alert_telegram_bot_token="telegram-placeholder-token",
        alert_telegram_chat_id="telegram-placeholder-chat",
    )

    assert settings.alert_telegram_chat_id == "telegram-placeholder-chat"


def test_production_accepts_ticket_provider_none(monkeypatch) -> None:
    settings = build_settings(monkeypatch, ticket_provider="none")

    assert settings.ticket_provider == "none"


def test_production_requires_ticket_webhook_url(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(
            monkeypatch,
            ticket_provider="webhook",
            ticket_webhook_url="",
        )

    assert "TICKET_WEBHOOK_URL" in str(excinfo.value)


def test_production_rejects_unsupported_ticket_provider(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(monkeypatch, ticket_provider="jira")

    assert "TICKET_PROVIDER" in str(excinfo.value)


def test_production_rejects_half_configured_ticket_auth_without_value(
    monkeypatch,
) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(
            monkeypatch,
            ticket_provider="webhook",
            ticket_webhook_url="https://tickets.invalid/hook",
            ticket_webhook_auth_header="X-Ticket-Key",
            ticket_webhook_auth_value="",
        )

    message = str(excinfo.value)
    assert "TICKET_WEBHOOK_AUTH_HEADER" in message
    assert "TICKET_WEBHOOK_AUTH_VALUE" in message
    assert "X-Ticket-Key" not in message


def test_production_error_names_env_vars_but_never_their_values(monkeypatch) -> None:
    with pytest.raises(ProductionConfigError) as excinfo:
        build_settings(monkeypatch, operator_api_key="")

    message = str(excinfo.value)
    assert "OPERATOR_API_KEY" in message
    for secret in (
        "ingest-placeholder-value",
        "operator-placeholder-value",
        "llm-placeholder-value",
        "app:placeholder@",
        "telegram-placeholder-token",
    ):
        assert secret not in message


def test_local_defaults_stay_compatible(monkeypatch) -> None:
    for name in PRODUCTION_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None, app_env="local")

    assert settings.app_env == "local"
    assert settings.llm_provider == "mock"


def test_get_settings_fails_fast_in_an_incomplete_production_environment(
    monkeypatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    for name in PRODUCTION_ENV_NAMES:
        if name != "APP_ENV":
            monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    try:
        with pytest.raises(ProductionConfigError):
            get_settings()
    finally:
        get_settings.cache_clear()
