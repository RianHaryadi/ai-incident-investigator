"""Smoke registry contract: strict validation of config/services.yaml."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import Settings
from app.smoke import (
    ServiceTier,
    ServiceType,
    SmokeRegistryError,
    load_registry,
    parse_registry,
    tier_failure_threshold,
    tier_interval_seconds,
)

# The container image ships the registry at /app/config/services.yaml (see
# the api.Dockerfile). The repository checkout is used when the test runs
# outside the image: config/services.yaml lives at the repository root, which
# is parents[3] of this file (apps/api/tests/test_smoke_registry.py).
# parents[2] is `apps/`, which has no config/ directory - that was the bug.
IMAGE_REGISTRY_PATH = Path("/app/config/services.yaml")

_PARENTS = Path(__file__).resolve().parents
CHECKOUT_REGISTRY_PATH = (
    _PARENTS[3] / "config" / "services.yaml" if len(_PARENTS) > 3 else None
)

REGISTRY_PATH = (
    IMAGE_REGISTRY_PATH if IMAGE_REGISTRY_PATH.is_file() else CHECKOUT_REGISTRY_PATH
)

MINIMAL = """
services:
  - name: demo-svc
    environment: prod
    type: api
    tier: standard
    owner: someone
    base_url: https://demo.example
    checks:
      - name: health
        path: /api/health
        expect_json:
          status: ok
"""


def test_shipped_registry_path_exists_and_is_the_repository_config() -> None:
    """The shipped registry must resolve to a file that exists.

    Outside the container image the registry is the repository-root
    ``config/services.yaml``; ``parents[2]`` (``apps/``) has no config
    directory, which made the shipped-registry tests fail in CI.
    """

    assert REGISTRY_PATH is not None
    assert REGISTRY_PATH.is_file()
    assert REGISTRY_PATH.name == "services.yaml"

    if REGISTRY_PATH is not IMAGE_REGISTRY_PATH:
        assert CHECKOUT_REGISTRY_PATH is not None
        # The repository root holds the Makefile; apps/ does not.
        assert (CHECKOUT_REGISTRY_PATH.parent.parent / "Makefile").is_file()
        assert CHECKOUT_REGISTRY_PATH.parent.name == "config"


def test_shipped_registry_loads() -> None:
    registry = load_registry(REGISTRY_PATH)
    names = {service.name for service in registry.services}
    assert {"hermes-office", "kicauai", "contentflow"} <= names

    kicauai = registry.find("kicauai", "prod")
    assert kicauai is not None
    assert kicauai.tier is ServiceTier.CRITICAL
    assert kicauai.checks[0].version_json_path == "version"


def test_shipped_registry_checks_assert_on_the_body() -> None:
    registry = load_registry(REGISTRY_PATH)
    for service in registry.services:
        for check in service.checks:
            assert check.expect_json is not None or check.expect_contains


def test_status_only_check_is_rejected() -> None:
    raw = """
services:
  - name: demo-svc
    environment: prod
    type: api
    tier: standard
    owner: someone
    base_url: https://demo.example
    checks:
      - name: health
        path: /api/health
"""
    with pytest.raises(SmokeRegistryError) as excinfo:
        parse_registry(raw)
    assert "expect_json or expect_contains" in str(excinfo.value)


def test_expect_contains_alone_is_enough() -> None:
    raw = MINIMAL.replace(
        "        expect_json:\n          status: ok\n",
        "        expect_contains: '\"status\":\"ok\"'\n",
    )
    registry = parse_registry(raw)
    assert registry.services[0].checks[0].expect_contains == '"status":"ok"'


def test_version_json_path_requires_expect_json() -> None:
    raw = MINIMAL.replace(
        "        expect_json:\n          status: ok\n",
        "        expect_contains: ok\n        version_json_path: version\n",
    )
    with pytest.raises(SmokeRegistryError) as excinfo:
        parse_registry(raw)
    assert "version_json_path requires expect_json" in str(excinfo.value)


def test_duplicate_service_is_rejected() -> None:
    raw = MINIMAL + MINIMAL.split("services:\n", 1)[1]
    with pytest.raises(SmokeRegistryError) as excinfo:
        parse_registry(raw)
    assert "duplicate service entries" in str(excinfo.value)


def test_duplicate_check_names_are_rejected() -> None:
    raw = """
services:
  - name: demo-svc
    environment: prod
    type: api
    tier: standard
    owner: someone
    base_url: https://demo.example
    checks:
      - name: health
        path: /api/health
        expect_json:
          status: ok
      - name: health
        path: /api/other
        expect_json:
          status: ok
"""
    with pytest.raises(SmokeRegistryError) as excinfo:
        parse_registry(raw)
    assert "duplicate check names" in str(excinfo.value)


def test_base_url_must_be_absolute_without_trailing_slash() -> None:
    raw = MINIMAL.replace("https://demo.example", "demo.example/")
    with pytest.raises(SmokeRegistryError):
        parse_registry(raw)


def test_missing_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(SmokeRegistryError):
        load_registry(tmp_path / "nope.yaml")


def test_unknown_field_is_rejected() -> None:
    raw = MINIMAL.replace("    owner: someone\n", "    owner: someone\n    nope: 1\n")
    with pytest.raises(SmokeRegistryError):
        parse_registry(raw)


def test_url_for_joins_base_and_path() -> None:
    registry = parse_registry(MINIMAL)
    service = registry.services[0]
    check = service.checks[0]
    assert service.url_for(check) == "https://demo.example/api/health"


def test_tier_thresholds_come_from_settings() -> None:
    settings = Settings(
        smoke_critical_interval_seconds=60,
        smoke_critical_failure_threshold=2,
        smoke_standard_interval_seconds=300,
        smoke_standard_failure_threshold=3,
    )
    assert tier_interval_seconds(ServiceTier.CRITICAL, settings) == 60
    assert tier_failure_threshold(ServiceTier.CRITICAL, settings) == 2
    assert tier_interval_seconds(ServiceTier.STANDARD, settings) == 300
    assert tier_failure_threshold(ServiceTier.STANDARD, settings) == 3


def test_service_type_values() -> None:
    assert {item.value for item in ServiceType} == {
        "landing",
        "saas",
        "internal",
        "api",
    }
