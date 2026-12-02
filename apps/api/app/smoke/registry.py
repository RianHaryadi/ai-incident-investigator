"""Smoke monitoring registry: validated view over ``config/services.yaml``.

The registry is the only place where the probed services are declared. The
loader is strict on purpose:

* a check MUST assert on the body (``expect_json`` or ``expect_contains``),
  not only on the status code - a misrouted request can answer 200 with an
  HTML SPA fallback, which is a false green;
* every URL is built from ``base_url`` + ``path``, so a check can never
  silently point somewhere else;
* tier comes from the registry, but the interval and the failure threshold
  come from :class:`app.core.config.Settings` (``smoke_*``), never from here.
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

DEFAULT_REGISTRY_PATH = Path("config/services.yaml")


class SmokeRegistryError(Exception):
    """Raised when the registry file is missing, malformed, or invalid."""


class ServiceType(str, Enum):
    LANDING = "landing"
    SAAS = "saas"
    INTERNAL = "internal"
    API = "api"


class ServiceTier(str, Enum):
    """Tiers drive the probe interval and the failure threshold."""

    CRITICAL = "critical"
    STANDARD = "standard"


class SmokeCheck(BaseModel):
    """One HTTP probe against a deployed service."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    path: str = Field(min_length=1, max_length=500)
    method: str = Field(default="GET", min_length=1, max_length=10)
    timeout_s: float = Field(default=5.0, gt=0, le=120)
    follow_redirects: bool = True
    expect_status: int = Field(default=200, ge=100, le=599)
    expect_json: dict[str, Any] | None = None
    expect_contains: str | None = None
    expect_not_contains: str | None = None
    version_json_path: str | None = None

    @model_validator(mode="after")
    def _check_content_assertion(self) -> "SmokeCheck":
        if self.expect_json is None and self.expect_contains is None:
            raise ValueError(
                f"check {self.name!r} must assert on the body: set "
                "expect_json or expect_contains (a status-code-only check "
                "cannot distinguish a healthy service from an HTML fallback)"
            )
        if self.expect_contains is not None and not self.expect_contains:
            raise ValueError(
                f"check {self.name!r}: expect_contains must not be empty"
            )
        if self.version_json_path and self.expect_json is None:
            raise ValueError(
                f"check {self.name!r}: version_json_path requires expect_json"
            )
        return self

    @property
    def method_upper(self) -> str:
        return self.method.upper()


class SmokeService(BaseModel):
    """One deployable service with its probes."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    environment: str = Field(min_length=1, max_length=50)
    type: ServiceType
    tier: ServiceTier
    owner: str = Field(min_length=1, max_length=200)
    team: str | None = None
    base_url: str = Field(min_length=1, max_length=500)
    checks: list[SmokeCheck] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_service(self) -> "SmokeService":
        if not self.base_url.startswith(("http://", "https://")):
            raise ValueError(
                f"service {self.name!r}: base_url must start with http:// or https://"
            )
        if self.base_url.rstrip("/") != self.base_url:
            raise ValueError(
                f"service {self.name!r}: base_url must not end with '/'"
            )
        names = [check.name for check in self.checks]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(
                f"service {self.name!r}: duplicate check names {duplicates}"
            )
        return self

    def url_for(self, check: SmokeCheck) -> str:
        """Absolute URL for one check: ``base_url`` + ``path``."""

        return f"{self.base_url.rstrip('/')}/{check.path.lstrip('/')}"


class SmokeRegistry(BaseModel):
    """The whole registry file."""

    model_config = ConfigDict(extra="forbid")

    services: list[SmokeService] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_unique_services(self) -> "SmokeRegistry":
        keys = [(service.name, service.environment) for service in self.services]
        duplicates = sorted({key for key in keys if keys.count(key) > 1})
        if duplicates:
            raise ValueError(
                f"duplicate service entries (name, environment): {duplicates}"
            )
        return self

    def find(self, name: str, environment: str) -> SmokeService | None:
        for service in self.services:
            if service.name == name and service.environment == environment:
                return service
        return None


def parse_registry(raw: str | bytes, *, source: str = "<string>") -> SmokeRegistry:
    """Validate a registry document. Raises :class:`SmokeRegistryError`."""

    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise SmokeRegistryError(f"invalid YAML in {source}: {exc}") from None

    if not isinstance(data, dict):
        raise SmokeRegistryError(f"{source} must contain a YAML mapping")

    try:
        return SmokeRegistry.model_validate(data)
    except ValidationError as exc:
        raise SmokeRegistryError(
            f"invalid registry in {source}: {_format_errors(exc)}"
        ) from None


def load_registry(path: Path | str | None = None) -> SmokeRegistry:
    """Load and validate the registry file.

    ``path`` defaults to :data:`DEFAULT_REGISTRY_PATH`. A missing file is an
    error: the runner must not silently probe nothing.
    """

    target = Path(path) if path is not None else DEFAULT_REGISTRY_PATH
    if not target.is_file():
        raise SmokeRegistryError(f"registry file not found: {target}")
    return parse_registry(target.read_text(encoding="utf-8"), source=str(target))


def _format_errors(exc: ValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ()))
        message = str(error.get("msg", "invalid value"))
        if message.startswith("Value error, "):
            message = message[len("Value error, ") :]
        parts.append(f"{location}: {message}" if location else message)
    return "; ".join(parts)


def tier_interval_seconds(tier: ServiceTier, settings: Any) -> int:
    """Probe interval for a tier. The numbers live in ``Settings``."""

    if tier is ServiceTier.CRITICAL:
        return int(settings.smoke_critical_interval_seconds)
    return int(settings.smoke_standard_interval_seconds)


def tier_failure_threshold(tier: ServiceTier, settings: Any) -> int:
    """Consecutive failures needed before an incident is raised."""

    if tier is ServiceTier.CRITICAL:
        return int(settings.smoke_critical_failure_threshold)
    return int(settings.smoke_standard_failure_threshold)

