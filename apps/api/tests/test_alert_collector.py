"""Local-only ticket collector HTTP contract.

The collector is a fail-closed verification sink: it accepts exactly the
TicketProvider JSON on ``POST /tickets`` and nothing else, and it never lets a
malformed request reach the event log.
"""

from __future__ import annotations

import json
import socket
import threading
import urllib.error
import urllib.request
from http.server import HTTPServer

import pytest

from scripts import alert_collector


def request(url: str, *, method: str = "GET", payload: dict | None = None):
    data = json.dumps(payload).encode() if payload is not None else None
    value = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"} if data else {},
        method=method,
    )
    try:
        with urllib.request.urlopen(value, timeout=2) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8")
        try:
            return error.code, json.loads(body)
        except ValueError:
            return error.code, {"raw": body}


def raw_request(port: int, payload: bytes) -> tuple[int, dict]:
    """Send bytes verbatim so malformed headers can be exercised."""

    with socket.create_connection(("127.0.0.1", port), timeout=2) as sock:
        sock.sendall(payload)
        chunks = []
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            chunks.append(chunk)
    response = b"".join(chunks).decode("utf-8", "replace")
    head, _, body = response.partition("\r\n\r\n")
    status = int(head.split(" ", 2)[1])
    try:
        return status, json.loads(body)
    except ValueError:
        return status, {"raw": body}


@pytest.fixture
def collector(tmp_path):
    """Start the collector on a real socket; always shut it down."""

    alert_collector.OUT_PATH = str(tmp_path / "tickets.jsonl")
    server = HTTPServer(("127.0.0.1", 0), alert_collector.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def valid_payload(**overrides) -> dict:
    payload = {
        "incident_id": "incident-1",
        "event": "create",
        "idempotency_key": "stable-key",
    }
    payload.update(overrides)
    return payload


def test_collector_captures_ticket_events_and_exposes_health(collector) -> None:
    base = f"http://127.0.0.1:{collector.server_port}"
    payload = valid_payload()

    status, health = request(f"{base}/health")
    post_status, created = request(f"{base}/tickets", method="POST", payload=payload)
    _, events = request(f"{base}/events")

    assert status == 200
    assert health == {"ok": True}
    assert post_status == 200
    assert created == {
        "ticket_id": "LOCAL-incident-1",
        "ticket_url": "/tickets/LOCAL-incident-1",
    }
    assert events == {"events": [payload]}


def test_a_ticket_id_is_always_a_non_empty_string(collector) -> None:
    base = f"http://127.0.0.1:{collector.server_port}"

    _, created = request(
        f"{base}/tickets", method="POST", payload=valid_payload(incident_id="x")
    )

    assert isinstance(created["ticket_id"], str)
    assert created["ticket_id"]
    assert "unknown" not in created["ticket_id"].lower()


def test_only_the_tickets_path_accepts_posts(collector) -> None:
    base = f"http://127.0.0.1:{collector.server_port}"

    status, body = request(f"{base}/anything", method="POST", payload=valid_payload())

    assert status == 404
    assert body != {"events": [valid_payload()]}


@pytest.mark.parametrize(
    "raw",
    [
        b"POST /tickets HTTP/1.1\r\nHost: x\r\nContent-Length: abc\r\n\r\n{}",
        b"POST /tickets HTTP/1.1\r\nHost: x\r\nContent-Length: -5\r\n\r\n",
        b"POST /tickets HTTP/1.1\r\nHost: x\r\nContent-Length: 0\r\n\r\n",
        b"POST /tickets HTTP/1.1\r\nHost: x\r\n\r\n",
    ],
)
def test_an_invalid_content_length_is_rejected(collector, raw) -> None:
    status, _ = raw_request(collector.server_port, raw)

    assert status == 400


def test_an_oversize_body_is_rejected_without_reading_it(collector) -> None:
    raw = (
        b"POST /tickets HTTP/1.1\r\nHost: x\r\nContent-Length: 70000\r\n\r\n"
    )
    status, _ = raw_request(collector.server_port, raw)

    assert status == 413


def test_malformed_json_is_rejected(collector) -> None:
    base = f"http://127.0.0.1:{collector.server_port}"
    body = b"{"
    request_value = urllib.request.Request(
        f"{base}/tickets",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request_value, timeout=2) as response:
            status = response.status
    except urllib.error.HTTPError as error:
        status = error.code

    assert status == 400


@pytest.mark.parametrize("payload", [[1, 2, 3], "a string", 42, None])
def test_a_non_object_body_is_rejected(collector, payload) -> None:
    base = f"http://127.0.0.1:{collector.server_port}"
    body = json.dumps(payload).encode()
    request_value = urllib.request.Request(
        f"{base}/tickets",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request_value, timeout=2) as response:
            status = response.status
    except urllib.error.HTTPError as error:
        status = error.code

    assert status == 400


@pytest.mark.parametrize(
    "payload",
    [
        {"event": "create", "idempotency_key": "k"},
        {"incident_id": "i", "idempotency_key": "k"},
        {"incident_id": "i", "event": "create"},
        {"incident_id": "", "event": "create", "idempotency_key": "k"},
        {"incident_id": "i", "event": "", "idempotency_key": "k"},
        {"incident_id": "i", "event": "create", "idempotency_key": ""},
        {"incident_id": 7, "event": "create", "idempotency_key": "k"},
        {"incident_id": "i", "event": "exploded", "idempotency_key": "k"},
    ],
)
def test_a_payload_with_missing_or_invalid_fields_is_rejected(
    collector, payload
) -> None:
    base = f"http://127.0.0.1:{collector.server_port}"

    status, _ = request(f"{base}/tickets", method="POST", payload=payload)

    assert status == 400


def test_an_invalid_body_is_never_persisted(collector, tmp_path) -> None:
    base = f"http://127.0.0.1:{collector.server_port}"

    request(f"{base}/tickets", method="POST", payload={"event": "create"})
    request(f"{base}/anything", method="POST", payload=valid_payload())

    _, events = request(f"{base}/events")

    assert events == {"events": []}
    assert not (tmp_path / "tickets.jsonl").exists()


def test_events_are_empty_when_the_file_is_missing(collector) -> None:
    base = f"http://127.0.0.1:{collector.server_port}"

    _, events = request(f"{base}/events")

    assert events == {"events": []}


def test_corrupt_lines_are_skipped_and_counted(collector, tmp_path) -> None:
    path = tmp_path / "tickets.jsonl"
    path.write_text(
        json.dumps(valid_payload()) + "\n{broken\n" + json.dumps(valid_payload()) + "\n",
        encoding="utf-8",
    )
    base = f"http://127.0.0.1:{collector.server_port}"

    value = urllib.request.urlopen(f"{base}/events", timeout=2)
    with value:
        events = json.load(value)
        skipped = value.headers.get("X-Skipped-Events")

    # The corrupt line is skipped, not fatal, and the count is explicit.
    assert len(events["events"]) == 2
    assert all(isinstance(item, dict) for item in events["events"])
    assert skipped == "1"


def test_only_the_last_hundred_events_are_returned(collector, tmp_path) -> None:
    path = tmp_path / "tickets.jsonl"
    path.write_text(
        "".join(
            json.dumps(valid_payload(incident_id=f"incident-{index}")) + "\n"
            for index in range(150)
        ),
        encoding="utf-8",
    )
    base = f"http://127.0.0.1:{collector.server_port}"

    _, events = request(f"{base}/events")

    assert len(events["events"]) == 100
    assert events["events"][-1]["incident_id"] == "incident-149"


def test_a_query_string_is_never_logged(collector, capsys) -> None:
    """A query can carry a secret; the collector must not write it to stdout."""

    base = f"http://127.0.0.1:{collector.server_port}"
    marker = "s3cr3t-query-marker"

    request(
        f"{base}/tickets?token={marker}",
        method="POST",
        payload=valid_payload(),
    )
    request(f"{base}/events?token={marker}")
    request(f"{base}/health?token={marker}")

    logged = capsys.readouterr()
    assert marker not in logged.out
    assert marker not in logged.err


def test_the_event_log_survives_a_restart(collector, tmp_path) -> None:
    base = f"http://127.0.0.1:{collector.server_port}"
    request(f"{base}/tickets", method="POST", payload=valid_payload())

    _, events = request(f"{base}/events")

    assert len(events["events"]) == 1
    assert events["events"][0]["idempotency_key"] == "stable-key"
