"""Runtime image keeps smoke version state writable and persistent."""

from __future__ import annotations

import json
import os
import subprocess
import uuid

import pytest


def run_container(image: str, volume: str, code: str) -> dict:
    completed = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{volume}:/var/lib/investigator-smoke",
            "--entrypoint",
            "python",
            image,
            "-c",
            code,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def test_runtime_user_writes_and_reuses_named_volume() -> None:
    image = os.environ.get("SMOKE_RUNTIME_TEST_IMAGE")
    if not image:
        pytest.skip("set SMOKE_RUNTIME_TEST_IMAGE to run the container regression")
    volume = f"smoke-state-test-{uuid.uuid4().hex}"
    writer = """
import json, os
from pathlib import Path
from app.smoke.probe import VersionStore
service = type('Service', (), {'name': 'demo', 'environment': 'test'})()
check = type('Check', (), {'name': 'health'})()
store = VersionStore(Path('/var/lib/investigator-smoke/versions.json'))
store.set(service, check, 'v1')
print(json.dumps({'uid': os.getuid(), 'value': store.get(service, check)}))
"""
    reader = """
import json, os
from pathlib import Path
from app.smoke.probe import VersionStore
service = type('Service', (), {'name': 'demo', 'environment': 'test'})()
check = type('Check', (), {'name': 'health'})()
store = VersionStore(Path('/var/lib/investigator-smoke/versions.json'))
print(json.dumps({'uid': os.getuid(), 'value': store.get(service, check)}))
"""
    try:
        first = run_container(image, volume, writer)
        second = run_container(image, volume, reader)
    finally:
        subprocess.run(
            ["docker", "volume", "rm", "-f", volume],
            check=False,
            capture_output=True,
            text=True,
        )

    assert first == {"uid": 10001, "value": "v1"}
    assert second == {"uid": 10001, "value": "v1"}
