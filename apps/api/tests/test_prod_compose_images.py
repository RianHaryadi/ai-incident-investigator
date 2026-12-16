"""Production Compose contract: the prod stack consumes prebuilt images only.

The production stack is deployed on the VPS from images published to GHCR.
It must never build anything on the host: every application service pins an
image reference, and the same API image is reused by the one-shot migration,
the API, the smoke runner and the scheduler.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

API_SERVICES = ("migrate", "api", "smoke", "scheduler")
APP_SERVICES = API_SERVICES + ("web",)


def _locate_compose_file() -> Path | None:
    """Find ``infra/docker-compose.prod.yml`` by walking up from this file."""

    for parent in Path(__file__).resolve().parents:
        candidate = parent / "infra" / "docker-compose.prod.yml"
        if candidate.is_file():
            return candidate
    return None


COMPOSE_PATH = _locate_compose_file()
if COMPOSE_PATH is None:
    pytest.skip(
        "production Compose contract requires a repository checkout",
        allow_module_level=True,
    )

REPO_ROOT = COMPOSE_PATH.parent.parent
COMPOSE_TEXT = COMPOSE_PATH.read_text(encoding="utf-8")
# Comment-only lines are documentation (they mention `${VAR:?message}` as an
# example), so they must not be read as a real variable reference.
COMPOSE_BODY = "\n".join(
    line for line in COMPOSE_TEXT.splitlines() if not line.lstrip().startswith("#")
)
COMPOSE = yaml.safe_load(COMPOSE_TEXT)

# Placeholder values only - never a real credential or a real image tag.
PLACEHOLDERS = {
    "API_IMAGE": "ghcr.io/rianharyadi/ai-incident-investigator-api:placeholder",
    "WEB_IMAGE": "ghcr.io/rianharyadi/ai-incident-investigator-web:placeholder",
    "POSTGRES_DB": "placeholder_db",
    "POSTGRES_USER": "placeholder_user",
    "POSTGRES_PASSWORD": "placeholder_password",
    "DATABASE_URL": "postgresql+psycopg://placeholder_user:placeholder_password@db:5432/placeholder_db",
    "INGEST_API_KEY": "placeholder-ingest-key",
    "OPERATOR_API_KEY": "placeholder-operator-key",
    "LLM_PROVIDER": "openai_compatible",
    "LLM_MODEL": "placeholder-model",
    "LLM_API_KEY": "placeholder-llm-key",
    "ALERT_TELEGRAM_BOT_TOKEN": "placeholder-telegram-token",
    "ALERT_TELEGRAM_CHAT_ID": "placeholder-chat-id",
    "DASHBOARD_BASIC_AUTH_USER": "placeholder-user",
    "DASHBOARD_BASIC_AUTH_PASSWORD": "placeholder-password",
    "DASHBOARD_PUBLIC_URL": "https://investigator.example.com",
}

REQUIRED_PATTERN = re.compile(r"\$\{([A-Z0-9_]+):\?[^}]*\}")


def _rendered_compose() -> dict:
    """Resolve every Compose variable with placeholder values and parse it."""

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        assert name in PLACEHOLDERS, f"undeclared required variable {name}"
        return PLACEHOLDERS[name]

    text = REQUIRED_PATTERN.sub(replace, COMPOSE_BODY)
    text = re.sub(r"\$\{[A-Z0-9_]+:-[^}]*\}", "", text)
    text = re.sub(r"\$\{[A-Z0-9_]+\}", "", text)
    return yaml.safe_load(text)


def test_api_family_services_run_the_same_prebuilt_api_image() -> None:
    services = COMPOSE["services"]

    for name in API_SERVICES:
        service = services[name]
        assert service["image"] == "${API_IMAGE:?API_IMAGE is required}", name
        assert service["pull_policy"] == "always", name
        assert "build" not in service, name


def test_web_service_runs_the_prebuilt_web_image() -> None:
    web = COMPOSE["services"]["web"]

    assert web["image"] == "${WEB_IMAGE:?WEB_IMAGE is required}"
    assert web["pull_policy"] == "always"
    assert "build" not in web


def test_no_service_builds_an_image_on_the_production_host() -> None:
    for name, service in COMPOSE["services"].items():
        assert "build" not in service, name


def test_database_service_still_uses_the_postgres_image() -> None:
    db = COMPOSE["services"]["db"]

    assert db["image"] == "postgres:16"
    assert "build" not in db


def test_compose_renders_with_placeholder_images() -> None:
    rendered = _rendered_compose()
    services = rendered["services"]

    for name in API_SERVICES:
        assert services[name]["image"] == PLACEHOLDERS["API_IMAGE"], name
        assert services[name]["pull_policy"] == "always", name
    assert services["web"]["image"] == PLACEHOLDERS["WEB_IMAGE"]
    assert services["db"]["image"] == "postgres:16"


def test_required_variables_are_declared_without_defaults() -> None:
    names = set(REQUIRED_PATTERN.findall(COMPOSE_BODY))

    assert {"API_IMAGE", "WEB_IMAGE"} <= names
    assert "API_IMAGE" in names and "WEB_IMAGE" in names


@pytest.mark.skipif(
    shutil.which("docker") is None, reason="docker is required to render Compose"
)
def test_docker_compose_renders_the_production_stack() -> None:
    env = dict(os.environ)
    env.update(PLACEHOLDERS)

    result = subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            "infra/docker-compose.prod.yml",
            "config",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    rendered = yaml.safe_load(result.stdout)
    assert rendered["services"]["api"]["image"] == PLACEHOLDERS["API_IMAGE"]
    assert rendered["services"]["web"]["image"] == PLACEHOLDERS["WEB_IMAGE"]
