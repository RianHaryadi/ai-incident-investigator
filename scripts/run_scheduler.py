"""Detection scheduler: POST /api/v1/detection/run on an interval (A).

Runs inside the compose network. Enable via compose profile `scheduler`.
Env: SCHEDULER_API_URL (default http://api:8000),
     SCHEDULER_INTERVAL_SECONDS (default 60),
     SCHEDULER_WINDOW_SECONDS (default 300).
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Callable

from app.core.config import Settings
from app.services import alerting

API_URL = os.environ.get("SCHEDULER_API_URL", "http://api:8000").rstrip("/")
INTERVAL = int(os.environ.get("SCHEDULER_INTERVAL_SECONDS", "60"))
WINDOW = int(os.environ.get("SCHEDULER_WINDOW_SECONDS", "300"))
# POST /api/v1/detection/run is a mutation endpoint: it requires the operator
# credential whenever one is configured. Without this header the scheduler
# gets 401 in every non-local deployment.
OPERATOR_KEY = os.environ.get("OPERATOR_API_KEY") or ""
HEARTBEAT_METRIC = "smoke_runner_heartbeat"


def heartbeat_stale_seconds() -> int:
    """The heartbeat stale threshold, in seconds.

    ``SMOKE_HEARTBEAT_STALE_SECONDS`` overrides it. The fallback comes from
    the application ``Settings`` field definition, so the number has exactly
    one source of truth. The field default is read directly - the scheduler
    never builds a full ``Settings``, which would drag it through the
    application-wide production validator.
    """

    raw = os.environ.get("SMOKE_HEARTBEAT_STALE_SECONDS")
    if raw:
        return int(raw)
    return int(Settings.model_fields["smoke_heartbeat_stale_seconds"].default)


class HeartbeatMonitor:
    """Alert once per missing/stale transition; recovery rearms it.

    A *missing* heartbeat is not alert-worthy during the start-up grace: the
    runner may simply not have posted one yet. The grace ends once the stale
    threshold has elapsed since this monitor was created. A heartbeat that
    exists but is old ("stale") is proof that the runner stopped, so it
    alerts immediately - the grace only covers the "never posted" case.
    """

    def __init__(
        self,
        settings: Any,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.alerted = False
        self.created_at = self.now()

    def check(self) -> None:
        try:
            query = urllib.parse.urlencode(
                {"metric_name": HEARTBEAT_METRIC, "limit": 1}
            )
            request = urllib.request.Request(
                f"{API_URL}/api/v1/telemetry/metrics?{query}",
                headers={"X-Operator-Key": OPERATOR_KEY} if OPERATOR_KEY else {},
                method="GET",
            )
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
            items = payload.get("items") or []
            reason = "missing"
            age_seconds = None
            if items:
                recorded_at = datetime.fromisoformat(
                    str(items[0]["recorded_at"]).replace("Z", "+00:00")
                )
                age_seconds = (self.now() - recorded_at).total_seconds()
                reason = (
                    "stale"
                    if age_seconds
                    > self.settings.smoke_heartbeat_stale_seconds
                    else "healthy"
                )
            if reason == "healthy":
                self.alerted = False
                return
            if self.alerted:
                return
            if reason == "missing" and not self._grace_elapsed():
                # The runner may not have posted a heartbeat yet. Stay quiet
                # until the stale threshold has elapsed since start-up.
                return
            detail = (
                f"stale by {int(age_seconds)}s"
                if age_seconds is not None
                else "missing"
            )
            print(
                "scheduler: smoke runner heartbeat %s; probes may have stopped"
                % detail,
                flush=True,
            )
            alerting.send_telegram(
                self.settings,
                text=(
                    "[investigator] smoke runner heartbeat "
                    f"{detail}; probes may have stopped"
                ),
            )
            self.alerted = True
        except Exception as exc:  # best-effort, never stop detection
            print(f"scheduler: heartbeat check failed: {exc}", flush=True)

    def _grace_elapsed(self) -> bool:
        """True once the stale threshold has elapsed since monitor creation."""

        elapsed = (self.now() - self.created_at).total_seconds()
        return elapsed > self.settings.smoke_heartbeat_stale_seconds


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
    heartbeat = HeartbeatMonitor(
        SimpleNamespace(
            smoke_heartbeat_stale_seconds=heartbeat_stale_seconds(),
            alert_telegram_bot_token=os.environ.get("ALERT_TELEGRAM_BOT_TOKEN"),
            alert_telegram_chat_id=os.environ.get("ALERT_TELEGRAM_CHAT_ID"),
            alert_timeout_seconds=float(
                os.environ.get("ALERT_TIMEOUT_SECONDS", "5")
            ),
        )
    )
    while True:
        try:
            run_once()
        except Exception as exc:  # best-effort, never exit the loop
            print(f"scheduler: detection failed: {exc}", flush=True)
        heartbeat.check()
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
