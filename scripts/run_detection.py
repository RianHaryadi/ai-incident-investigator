#!/usr/bin/env python3
"""Trigger the deterministic detection run through the HTTP API.

Usage (host):
    python scripts/run_detection.py --window-seconds 300

Usage (inside the compose api image, with the api reachable):
    docker compose -f infra/docker-compose.yml run --rm api \
        python scripts/run_detection.py --api-url http://api:8000

The script only talks to the configured API; it never connects to PostgreSQL
or an LLM directly.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

import httpx


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run POST /api/v1/detection/run and print a JSON summary."
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("API_BASE_URL", "http://localhost:8000"),
        help="API base URL (default: env API_BASE_URL or http://localhost:8000)",
    )
    parser.add_argument("--service", dest="service_name", default=None)
    parser.add_argument("--environment", default=None)
    parser.add_argument("--window-seconds", type=int, default=None)
    parser.add_argument("--from", dest="from_", default=None, help="ISO-8601 UTC")
    parser.add_argument("--to", default=None, help="ISO-8601 UTC")
    parser.add_argument("--timeout", type=float, default=30.0)
    return parser.parse_args(argv)


def build_payload(args: argparse.Namespace) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    if args.service_name:
        payload["service_name"] = args.service_name
    if args.environment:
        payload["environment"] = args.environment
    if args.from_:
        payload["from"] = args.from_
    if args.to:
        payload["to"] = args.to
    if args.window_seconds is not None:
        payload["window_seconds"] = args.window_seconds
    return payload


def summarise(data: dict[str, Any]) -> dict[str, Any]:
    results = data.get("results", [])
    return {
        "evaluated_services": data.get("evaluated_services"),
        "evaluated_rules": data.get("evaluated_rules"),
        "incidents_created": data.get("incidents_created"),
        "incidents_updated": data.get("incidents_updated"),
        "triggered": [
            {
                "service": item.get("service"),
                "environment": item.get("environment"),
                "rule": item.get("rule"),
                "incident_id": item.get("incident_id"),
                "action": item.get("action"),
                "reason": item.get("reason"),
            }
            for item in results
            if item.get("triggered")
        ],
        "not_triggered_count": sum(1 for item in results if not item.get("triggered")),
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    url = args.api_url.rstrip("/") + "/api/v1/detection/run"
    payload = build_payload(args)

    try:
        with httpx.Client(timeout=args.timeout) as client:
            response = client.post(url, json=payload)
    except httpx.HTTPError as exc:
        print(
            json.dumps(
                {"error": {"code": "REQUEST_FAILED", "message": str(exc)}},
                indent=2,
            ),
            file=sys.stderr,
        )
        return 1

    try:
        body = response.json()
    except ValueError:
        body = {"error": {"code": "INVALID_RESPONSE", "message": response.text}}

    if response.status_code >= 400:
        print(json.dumps(body, indent=2, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps(summarise(body), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
