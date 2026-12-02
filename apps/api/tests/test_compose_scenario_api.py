"""Dedicated local bad-deploy API Compose contract."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml


def _root() -> Path | None:
    start = Path(__file__).resolve().parent
    return next((item for item in (start, *start.parents) if (item / "Makefile").is_file()), None)


ROOT = _root()
if ROOT is None:
    pytest.skip("Compose contract requires repository checkout", allow_module_level=True)


def test_scenario_api_is_local_isolated_and_ready() -> None:
    compose = yaml.safe_load((ROOT / "infra/docker-compose.yml").read_text())
    service = compose["services"]["scenario-api"]
    environment = service["environment"]

    assert service["profiles"] == ["scenario"]
    assert "ports" not in service
    assert service["depends_on"] == {
        "db": {"condition": "service_healthy"},
        "alert-collector": {"condition": "service_healthy"},
    }
    assert environment["SMOKE_REGISTRY_PATH"] == "/app/scenarios/bad_deploy.yaml"
    assert environment["TICKET_PROVIDER"] == "webhook"
    assert environment["TICKET_WEBHOOK_URL"] == "http://alert-collector:8099/tickets"
    assert environment["LLM_PROVIDER"] == "mock"
    assert environment["LLM_MODEL"] == "mock-model"
    assert environment["LLM_MOCK_MODE"] == "valid"
    assert environment["INVESTIGATION_AUTO_TRIGGER"] == "false"
    assert environment["ALERT_TELEGRAM_BOT_TOKEN"] == ""
    assert environment["ALERT_TELEGRAM_CHAT_ID"] == ""
    assert environment["ALERT_WEBHOOK_URL"] == ""
    assert "/health/ready" in str(service["healthcheck"]["test"])


def test_scenario_profile_compose_config_is_valid() -> None:
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            ".env.example",
            "-f",
            "infra/docker-compose.yml",
            "--profile",
            "scenario",
            "config",
            "-q",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
