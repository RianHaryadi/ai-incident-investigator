"""Relay contract tests: route normalization and at-least-once delivery.

The relay is the piece that must not lose telemetry: an app writes JSONL, the
relay batches it to the ingest API. These tests cover the two ways it can go
wrong - unbounded label cardinality (raw IDs in route labels) and dropped
lines when a POST fails.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import log_forwarder as relay  # noqa: E402


def test_normalize_route_collapses_identifiers() -> None:
    assert relay.normalize_route("/api/users/9f3b2c1d-4e5a-6b7c-8d9e-0a1b2c3d4e5f") == (
        "/api/users/:id"
    )
    assert relay.normalize_route("/api/orders/123456") == "/api/orders/:id"
    assert relay.normalize_route("/api/dashboard") == "/api/dashboard"
    assert relay.normalize_route("/api/dashboard?tab=sales") == "/api/dashboard"


def test_status_class_buckets() -> None:
    assert relay.status_class(200) == "2xx"
    assert relay.status_class(404) == "4xx"
    assert relay.status_class(503) == "5xx"


def test_nginx_line_becomes_two_metrics() -> None:
    request_metric, latency_metric = relay.nginx_to_metrics(
        {
            "ts": "2026-11-30T04:00:00Z",
            "status": 500,
            "method": "get",
            "uri": "/api/users/123456",
            "duration": 0.25,
        }
    )
    assert request_metric is not None and latency_metric is not None
    assert request_metric["metric_name"] == "http_requests_total"
    assert request_metric["value"] == 1
    assert request_metric["labels"] == {
        "route": "/api/users/:id",
        "method": "GET",
        "status_class": "5xx",
    }
    assert latency_metric["metric_name"] == "http_request_duration_ms"
    assert latency_metric["value"] == 250.0


def test_failed_post_keeps_lines_for_the_next_tick(tmp_path, monkeypatch) -> None:
    """A refused POST must not consume the lines: they are retried."""

    source = tmp_path / "events.jsonl"
    source.write_text(
        json.dumps({"type": "log", "message": "boom", "severity": "error"}) + "\n",
        encoding="utf-8",
    )

    tailer = relay.Tailer("event", str(source))
    sent: list[list[dict]] = []
    accept = {"now": False}

    def fake_post(path: str, items: list[dict]) -> bool:
        sent.append(items)
        return accept["now"]

    monkeypatch.setattr(relay, "post_batch", fake_post)

    relay.flush([tailer])
    assert len(sent) == 1 and sent[0], "the batch should have been attempted"
    assert tailer.offset == 0, "a failed delivery must not advance the offset"

    # Second tick: the same line is delivered again and this time accepted.
    accept["now"] = True
    relay.flush([tailer])
    assert len(sent) == 2, "the line should be retried"
    assert sent[1] == sent[0], "the retried batch must carry the same line"
    assert tailer.offset > 0, "a successful delivery advances the offset"


def test_successful_post_advances_the_offset(tmp_path, monkeypatch) -> None:
    source = tmp_path / "events.jsonl"
    source.write_text(
        json.dumps({"type": "metric", "metric_name": "m", "value": 1, "unit": "count"})
        + "\n",
        encoding="utf-8",
    )

    tailer = relay.Tailer("event", str(source))
    monkeypatch.setattr(relay, "post_batch", lambda path, items: True)
    relay.flush([tailer])

    assert tailer.offset == source.stat().st_size
    relay.flush([tailer])  # second flush is a no-op
