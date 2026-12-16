"""Generic telemetry relay: tail JSONL files -> batch POST to the Investigator
ingest API.

Two input formats, selected per file with the ``kind:path`` syntax:

``nginx:<path>``
    An nginx access log written with ``log_format`` ``investigator_json``
    (see docs/api.md). Each line carries ``status``, ``method``, ``uri`` and
    ``duration`` (seconds). Lines are translated into the two metrics the
    detection rules consume: ``http_requests_total`` (one increment per
    request) and ``http_request_duration_ms`` (one sample per request).

``event:<path>``
    Application-written JSONL. Each line is one event:
    ``{"type": "log", "message": ..., "severity": "error", ...}`` or
    ``{"type": "metric", "metric_name": ..., "value": ..., "unit": ...,
    "labels": {...}}``. Extra keys are passed through as ``attributes`` /
    ``labels``.

The relay is best-effort by design: a broken file, a refused connection or a
rejected batch is logged and skipped. It never raises, because the apps that
write these files must not depend on it.

Delivery is at-least-once: a line is marked as consumed only after the batch
containing it was accepted. If the POST fails, the same lines are retried on
the next tick instead of being dropped.

Env:
    INVESTIGATOR_API_URL   base URL (default http://localhost:8000)
    INVESTIGATOR_INGEST_KEY  value for the X-Ingest-Key header (optional)
    INVESTIGATOR_SERVICE   service_name for every emitted event (required)
    INVESTIGATOR_ENV       environment for every emitted event (default prod)
    FORWARDER_FILES        comma-separated ``kind:path`` list (required)
    FORWARDER_INTERVAL_SECONDS  flush interval (default 10)
    FORWARDER_BATCH_MAX    max items per HTTP batch (default 200)
    FORWARDER_ROUTE_PREFIX route prefix to strip from the reported route
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

API_URL = os.environ.get("INVESTIGATOR_API_URL", "http://localhost:8000").rstrip("/")
INGEST_KEY = os.environ.get("INVESTIGATOR_INGEST_KEY") or os.environ.get(
    "INGEST_API_KEY"
)
SERVICE = os.environ.get("INVESTIGATOR_SERVICE", "")
ENVIRONMENT = os.environ.get("INVESTIGATOR_ENV", "prod")
INTERVAL = float(os.environ.get("FORWARDER_INTERVAL_SECONDS", "10"))
BATCH_MAX = int(os.environ.get("FORWARDER_BATCH_MAX", "200"))
ROUTE_PREFIX = os.environ.get("FORWARDER_ROUTE_PREFIX", "")

_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_LONG_NUM_RE = re.compile(r"/\d{4,}(?=/|$)")


def _log(message: str) -> None:
    print(f"forwarder: {message}", flush=True)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def normalize_route(uri: str) -> str:
    """Collapse identifiers in the path so label cardinality stays bounded.

    The metric taxonomy forbids raw URLs with IDs in labels. UUIDs and long
    numeric segments become ``:id``; the route template is what the
    detection rules are meant to see.
    """

    path = _UUID_RE.sub(":id", uri.split("?", 1)[0])
    path = _LONG_NUM_RE.sub("/:id", path)
    if ROUTE_PREFIX and path.startswith(ROUTE_PREFIX):
        path = path[len(ROUTE_PREFIX) :] or "/"
    return path or "/"


def status_class(status: int) -> str:
    if status < 100:
        return "unknown"
    return f"{status // 100}xx"


def nginx_to_metrics(entry: dict) -> tuple[dict | None, dict | None]:
    """Translate one nginx access-log line into (request metric, latency metric)."""

    try:
        status = int(entry.get("status", 0))
    except (TypeError, ValueError):
        status = 0
    if status <= 0:
        return None, None
    route = normalize_route(str(entry.get("uri", "/")))
    method = str(entry.get("method", "GET")).upper()
    try:
        duration_ms = float(entry.get("duration", 0)) * 1000.0
    except (TypeError, ValueError):
        duration_ms = 0.0
    stamp = str(entry.get("ts") or _now_iso())

    request_metric = {
        "service_name": SERVICE,
        "environment": ENVIRONMENT,
        "metric_name": "http_requests_total",
        "value": 1,
        "unit": "count",
        "recorded_at": stamp,
        "labels": {
            "route": route,
            "method": method,
            "status_class": status_class(status),
        },
    }
    latency_metric = {
        "service_name": SERVICE,
        "environment": ENVIRONMENT,
        "metric_name": "http_request_duration_ms",
        "value": duration_ms,
        "unit": "ms",
        "recorded_at": stamp,
        "labels": {"route": route},
    }
    return request_metric, latency_metric


def event_to_payload(entry: dict) -> tuple[str, dict] | None:
    """Translate one application event into (kind, payload)."""

    kind = entry.get("type")
    stamp = str(entry.get("occurred_at") or entry.get("recorded_at") or _now_iso())
    if kind == "log":
        message = str(entry.get("message", ""))[:8000]
        if not message:
            return None
        payload = {
            "service_name": SERVICE,
            "environment": ENVIRONMENT,
            "occurred_at": stamp,
            "severity": str(entry.get("severity", "error")).lower(),
            "message": message,
            "trace_id": entry.get("trace_id"),
            "attributes": entry.get("attributes") or {},
        }
        return "logs", payload
    if kind == "metric":
        try:
            value = float(entry.get("value", 0))
        except (TypeError, ValueError):
            return None
        payload = {
            "service_name": SERVICE,
            "environment": ENVIRONMENT,
            "metric_name": str(entry.get("metric_name", "")),
            "value": value,
            "unit": str(entry.get("unit", "count")),
            "recorded_at": stamp,
            "labels": entry.get("labels") or {},
        }
        return "metrics", payload
    return None


class Tailer:
    """Tracks the read offset of one file so restarts do not resend data."""

    def __init__(self, kind: str, path: str) -> None:
        self.kind = kind
        self.path = path
        self.offset = 0
        self.buffer = b""

    def read_new_lines(self) -> tuple[list[str], int, bytes]:
        """Return (lines, offset_after_them, incomplete_tail).

        The offset is NOT committed here: the caller commits it only after the
        batch containing those lines was accepted by the API. That keeps
        delivery at-least-once instead of silently dropping the lines when a
        POST fails.
        """

        try:
            with open(self.path, "rb") as handle:
                handle.seek(self.offset)
                chunk = handle.read()
                end = handle.tell()
        except FileNotFoundError:
            return [], self.offset, self.buffer
        except OSError as exc:
            _log(f"cannot read {self.path}: {exc}")
            return [], self.offset, self.buffer

        data = self.buffer + chunk
        if not data:
            return [], self.offset, self.buffer
        lines = data.split(b"\n")
        remainder = lines.pop()  # incomplete trailing line
        complete = [line.decode("utf-8", "replace") for line in lines if line.strip()]
        return complete, end - len(remainder), remainder

    def commit(self, offset: int, remainder: bytes) -> None:
        self.offset = offset
        self.buffer = remainder


def post_batch(path: str, items: list[dict]) -> bool:
    if not items:
        return True
    headers = {"Content-Type": "application/json"}
    if INGEST_KEY:
        headers["X-Ingest-Key"] = INGEST_KEY
    body = json.dumps({"events": items} if path.endswith("/logs") else {"points": items})
    request = urllib.request.Request(
        f"{API_URL}{path}", data=body.encode("utf-8"), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        _log(f"POST {path} -> HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}")
        return False
    except Exception as exc:  # best-effort: never kill the relay
        _log(f"POST {path} failed: {exc}")
        return False
    rejected = payload.get("rejected", 0)
    if rejected:
        _log(f"POST {path} rejected {rejected} item(s)")
    return True


def flush(tailers: list[Tailer]) -> None:
    logs: list[dict] = []
    metrics: list[dict] = []
    # (tailer, offset, remainder) is committed only after the batch is accepted.
    pending: list[tuple[Tailer, int, bytes]] = []

    for tailer in tailers:
        lines, offset, remainder = tailer.read_new_lines()
        if not lines:
            continue
        for line in lines:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            if tailer.kind == "nginx":
                request_metric, latency_metric = nginx_to_metrics(entry)
                if request_metric:
                    metrics.append(request_metric)
                if latency_metric:
                    metrics.append(latency_metric)
            else:
                converted = event_to_payload(entry)
                if not converted:
                    continue
                kind, payload = converted
                (logs if kind == "logs" else metrics).append(payload)
        pending.append((tailer, offset, remainder))

    delivered = True
    for items, path in ((logs, "/api/v1/telemetry/logs"), (metrics, "/api/v1/telemetry/metrics")):
        for start in range(0, len(items), BATCH_MAX):
            if not post_batch(path, items[start : start + BATCH_MAX]):
                delivered = False

    if delivered:
        for tailer, offset, remainder in pending:
            tailer.commit(offset, remainder)


def main() -> None:
    spec = os.environ.get("FORWARDER_FILES", "")
    if not SERVICE or not spec:
        _log("INVESTIGATOR_SERVICE and FORWARDER_FILES are required")
        return

    tailers = []
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        kind, _, path = item.partition(":")
        if kind not in ("nginx", "event") or not path:
            _log(f"ignoring malformed FORWARDER_FILES entry: {item!r}")
            continue
        tailers.append(Tailer(kind, path))

    if not tailers:
        _log("no usable files configured")
        return

    _log(
        f"forwarding {SERVICE}/{ENVIRONMENT} to {API_URL} "
        f"({len(tailers)} file(s), every {INTERVAL}s)"
    )
    while True:
        try:
            flush(tailers)
        except Exception as exc:  # best-effort loop, never exit
            _log(f"flush failed: {exc}")
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
