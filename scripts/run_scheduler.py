"""Detection scheduler: POST /api/v1/detection/run on an interval (A).

Runs inside the compose network. Enable via compose profile `scheduler`.
Env: SCHEDULER_API_URL (default http://api:8000),
     SCHEDULER_INTERVAL_SECONDS (default 300),
     SCHEDULER_WINDOW_SECONDS (default 300).
"""

from __future__ import annotations

import json
import os
import time
import urllib.request

API_URL = os.environ.get("SCHEDULER_API_URL", "http://api:8000").rstrip("/")
INTERVAL = int(os.environ.get("SCHEDULER_INTERVAL_SECONDS", "300"))
WINDOW = int(os.environ.get("SCHEDULER_WINDOW_SECONDS", "300"))
# POST /api/v1/detection/run is a mutation endpoint: it requires the operator
# credential whenever one is configured. Without this header the scheduler
# gets 401 in every non-local deployment.
OPERATOR_KEY = os.environ.get("OPERATOR_API_KEY") or ""


def run_once() -> None:
    body = json.dumps({"window_seconds": WINDOW}).encode("utf-8")
    request = urllib.request.Request(
        API_URL + "/api/v1/detection/run",
        data=body,
        headers={
            "Content-Type": "application/json",
            **({"X-Operator-Key": OPERATOR_KEY} if OPERATOR_KEY else {}),
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read().decode("utf-8")
    summary = json.loads(raw)
    print(
        "scheduler: created=%s updated=%s services=%s" % (
            summary.get("incidents_created"),
            summary.get("incidents_updated"),
            summary.get("evaluated_services"),
        ),
        flush=True,
    )


def main() -> None:
    print(
        f"scheduler: POST {API_URL}/api/v1/detection/run every {INTERVAL}s",
        flush=True,
    )
    while True:
        try:
            run_once()
        except Exception as exc:  # best-effort, never exit the loop
            print(f"scheduler: detection failed: {exc}", flush=True)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
