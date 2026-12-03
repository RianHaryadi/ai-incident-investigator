"""Local alert collector: receives investigator webhooks and appends them to a
JSONL file so they can be inspected without a Telegram chat.

Use it only for local verification. In production point ALERT_WEBHOOK_URL at
the real notification service.

    python -m scripts.alert_collector --port 8099 --out /tmp/alerts.jsonl

The collector is deliberately strict, because it stands in for a ticket system
and a false acceptance would look like a successful verification:

* only ``POST /tickets`` accepts a body; every other path is 404;
* the body must be a JSON object of at most 64 KiB with a numeric
  ``Content-Length``;
* ``incident_id``, ``event`` and ``idempotency_key`` are required, and
  ``event`` must be one of ``create``, ``update``, ``resolve``;
* an invalid request is rejected and never reaches the event log;
* ``GET /events`` returns at most the last 100 stored events; a corrupt line
  is skipped and counted rather than crashing the request.
"""

from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

OUT_PATH = "/tmp/alerts.jsonl"

# The largest body the collector will read. A larger request is refused
# without reading it.
MAX_BODY_BYTES = 64 * 1024
# How many recent events ``GET /events`` returns.
MAX_EVENTS = 100
# The ticket events the TicketProvider may report.
ALLOWED_EVENTS = ("create", "update", "resolve")
# Fields every ticket payload must carry.
REQUIRED_FIELDS = ("incident_id", "event", "idempotency_key")

# The event log is appended from the request thread. ``HTTPServer`` is
# single-threaded, so the lock is belt and braces for a threaded server.
_APPEND_LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server_version = "alert-collector/1.0"

    def _json(self, status: int, payload: dict, headers: dict | None = None) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, code: str, detail: str) -> None:
        self._json(status, {"error": code, "detail": detail})

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._json(200, {"ok": True})
            return
        if path == "/events":
            events, skipped = _read_events(OUT_PATH)
            # The body stays exactly ``{"events": [...]}``; the count of
            # unreadable lines travels in a header.
            self._json(
                200,
                {"events": events},
                headers={"X-Skipped-Events": str(skipped)},
            )
            return
        self._json(404, {"error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        path = self.path.split("?", 1)[0]
        if path != "/tickets":
            self._json(404, {"error": "not_found"})
            return

        length = self._content_length()
        if length is None:
            self._error(400, "invalid_content_length", "Content-Length is required")
            return
        if length < 1:
            self._error(400, "invalid_content_length", "Content-Length must be positive")
            return
        if length > MAX_BODY_BYTES:
            self._error(
                413,
                "payload_too_large",
                f"body must be at most {MAX_BODY_BYTES} bytes",
            )
            return

        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._error(400, "invalid_json", "body must be a JSON object")
            return
        if not isinstance(payload, dict):
            self._error(400, "invalid_json", "body must be a JSON object")
            return

        problem = _validate_payload(payload)
        if problem is not None:
            self._error(400, "invalid_payload", problem)
            return

        _append_event(OUT_PATH, payload)

        ticket_id = f"LOCAL-{payload['incident_id']}"
        self._json(
            200,
            {"ticket_id": ticket_id, "ticket_url": f"/tickets/{ticket_id}"},
        )

    def _content_length(self) -> int | None:
        """The declared body length, or ``None`` when it is not usable."""

        raw = self.headers.get("Content-Length")
        if raw is None:
            return None
        try:
            return int(raw)
        except ValueError:
            return None

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - base API
        """Log the method and the path, never the query string.

        The default ``BaseHTTPRequestHandler`` log line contains the whole
        request target, so a query string with a token would land in the
        container log. The request line is rebuilt from the method and the
        path only.
        """

        message = format % args
        method = self.command
        path = urlsplit(self.path).path
        status = ""
        if message.startswith('"'):
            # The default format is: '"<request line>" <status> <bytes>'
            parts = message.split('"')
            if len(parts) >= 2:
                status = parts[2].strip()
        print(
            f"alert_collector: {method} {path} {status}".rstrip(),
            flush=True,
        )


def _validate_payload(payload: dict) -> str | None:
    """Return the reason the payload is invalid, or ``None`` when it is fine."""

    for name in REQUIRED_FIELDS:
        value = payload.get(name)
        if not isinstance(value, str) or not value.strip():
            return f"{name} must be a non-empty string"
    if payload["event"] not in ALLOWED_EVENTS:
        return "event must be one of " + ", ".join(ALLOWED_EVENTS)
    return None


def _append_event(path: str, payload: dict) -> None:
    """Append one event to the log, creating the parent directory if needed."""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with _APPEND_LOCK:
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload) + "\n")


def _read_events(path: str) -> tuple[list[dict], int]:
    """The last stored events and how many lines could not be parsed.

    A corrupt line is skipped instead of failing the request: one bad line
    must not make the whole history unreadable. The file is read from the end
    so a large log does not have to be held in memory.
    """

    target = Path(path)
    if not target.is_file():
        return [], 0
    try:
        with target.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - MAX_BODY_BYTES * 4))
            raw = handle.read()
    except OSError:
        return [], 0

    lines = raw.decode("utf-8", "replace").splitlines()
    events: list[dict] = []
    skipped = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            decoded = json.loads(line)
        except ValueError:
            skipped += 1
            continue
        if not isinstance(decoded, dict):
            skipped += 1
            continue
        events.append(decoded)
    return events[-MAX_EVENTS:], skipped


def main() -> None:
    global OUT_PATH

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--out", default=OUT_PATH)
    args = parser.parse_args()

    OUT_PATH = args.out

    server = HTTPServer(("0.0.0.0", args.port), Handler)
    print(f"alert_collector: listening on :{args.port} -> {OUT_PATH}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
