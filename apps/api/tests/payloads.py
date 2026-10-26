"""Reusable request payloads for ingestion tests."""

from __future__ import annotations

from typing import Any


def log_event(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "service_name": "checkout-api",
        "environment": "test",
        "occurred_at": "2026-10-23T01:32:00Z",
        "severity": "error",
        "message": "Database connection timeout",
        "trace_id": "trace-001",
        "attributes": {"route": "/api/checkout", "error_type": "ConnectionTimeout"},
    }
    payload.update(overrides)
    return payload


def metric_point(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "service_name": "checkout-api",
        "environment": "test",
        "metric_name": "http_request_duration_ms",
        "value": 1834.5,
        "unit": "ms",
        "recorded_at": "2026-10-23T01:32:00Z",
        "labels": {"route": "/api/checkout"},
    }
    payload.update(overrides)
    return payload


def deployment(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "service_name": "checkout-api",
        "environment": "test",
        "version": "1.4.2",
        "deployed_at": "2026-10-23T01:20:00Z",
        "metadata": {"commit": "abc123", "actor": "ci"},
    }
    payload.update(overrides)
    return payload
