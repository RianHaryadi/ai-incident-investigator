"""Minimal forwarder: app Python -> Incident Investigator ingest API.

ponytail: no batching/retry/backoff yet; add local queue when volume grows.
Usage:
    from investigator_client import InvestigatorClient
    client = InvestigatorClient.from_env()  # INVESTIGATOR_API_URL etc.
    client.log_error(service, env, message, severity="error", **attrs)
    client.metric(service, env, "db_pool_used", value, unit="connections")
    client.deployment(service, env, version)

Ingest auth (optional, default off): when the API runs with INGEST_API_KEY
configured, the client sends it as the X-Ingest-Key header. The value is read
from INGEST_API_KEY or INVESTIGATOR_INGEST_KEY, or passed as ``ingest_key=``.
"""

from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime, timezone


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _post(
    base_url: str,
    path: str,
    payload: dict,
    timeout: float,
    ingest_key: str | None = None,
) -> dict:
    headers = {"Content-Type": "application/json"}
    if ingest_key:
        headers["X-Ingest-Key"] = ingest_key
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + path,
        data=body,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8") or "{}"
    return json.loads(raw)


class InvestigatorClient:
    """Stdlib-only forwarder. Never raises: returns {} on failure."""

    def __init__(
        self,
        base_url: str,
        timeout: float = 5.0,
        enabled: bool = True,
        ingest_key: str | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.enabled = enabled
        self.ingest_key = ingest_key or None

    @classmethod
    def from_env(cls) -> "InvestigatorClient":
        return cls(
            base_url=os.getenv("INVESTIGATOR_API_URL", "http://localhost:8000"),
            timeout=float(os.getenv("INVESTIGATOR_TIMEOUT", "5")),
            enabled=os.getenv("INVESTIGATOR_ENABLED", "1") == "1",
            ingest_key=(
                os.getenv("INGEST_API_KEY") or os.getenv("INVESTIGATOR_INGEST_KEY")
            )
            or None,
        )

    def _send(self, path: str, payload: dict) -> dict:
        if not self.enabled:
            return {}
        try:
            return _post(
                self.base_url, path, payload, self.timeout, self.ingest_key
            )
        except Exception:
            return {}

    def log_error(
        self,
        service: str,
        environment: str,
        message: str,
        *,
        severity: str = "error",
        occurred_at: str | None = None,
        trace_id: str | None = None,
        **attributes,
    ) -> dict:
        return self._send(
            "/api/v1/telemetry/logs",
            {
                "events": [
                    {
                        "service_name": service,
                        "environment": environment,
                        "occurred_at": occurred_at or _utcnow(),
                        "severity": severity,
                        "message": message[:8000],
                        "trace_id": trace_id,
                        "attributes": attributes or {},
                    }
                ]
            },
        )

    def metric(
        self,
        service: str,
        environment: str,
        metric_name: str,
        value: float,
        unit: str,
        *,
        recorded_at: str | None = None,
        labels: dict | None = None,
    ) -> dict:
        return self._send(
            "/api/v1/telemetry/metrics",
            {
                "points": [
                    {
                        "service_name": service,
                        "environment": environment,
                        "metric_name": metric_name,
                        "value": value,
                        "unit": unit,
                        "recorded_at": recorded_at or _utcnow(),
                        "labels": labels or {},
                    }
                ]
            },
        )

    def deployment(
        self,
        service: str,
        environment: str,
        version: str,
        *,
        deployed_at: str | None = None,
        metadata: dict | None = None,
    ) -> dict:
        return self._send(
            "/api/v1/deployments",
            {
                "service_name": service,
                "environment": environment,
                "version": version,
                "deployed_at": deployed_at or _utcnow(),
                "metadata": metadata or {},
            },
        )

    def detect(self, *, window_seconds: int = 300) -> dict:
        if not self.enabled:
            return {}
        try:
            return _post(
                self.base_url,
                "/api/v1/detection/run",
                {"window_seconds": window_seconds},
                self.timeout,
            )
        except Exception:
            return {}
