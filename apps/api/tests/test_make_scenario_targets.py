"""Make scenario targets keep user values inert and validated."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


def _repo_root() -> Path | None:
    start = Path(__file__).resolve().parent
    for candidate in (start, *start.parents):
        if (candidate / "Makefile").is_file():
            return candidate
    return None


ROOT = _repo_root()
if ROOT is None or shutil.which("make") is None:
    pytest.skip(
        "Make scenario contract requires repository Makefile and make executable",
        allow_module_level=True,
    )


def make(*args: str, dry_run: bool = True):
    command = ["make"]
    if dry_run:
        command.append("-n")
    return subprocess.run(
        [*command, *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_scenario_allowlist_rejects_shell_payload() -> None:
    result = make("scenario", "SCENARIO=db_pool_exhaustion; printf INJECTED")

    assert result.returncode != 0
    assert "SCENARIO must be one of" in result.stderr
    assert "docker compose" not in result.stdout


@pytest.mark.parametrize(
    "payload",
    [
        "2025-12-03T12:00:00Z; printf INJECTED",
        "2025-12-03T12:00:00Z$(printf INJECTED)",
        "2025-12-03T12:00:00Z with-space",
        '2025-12-03T12:00:00Z"bad',
    ],
)
def test_base_time_payload_stays_one_inert_argv_and_fails(payload: str) -> None:
    result = make("scenario-cleanup", "SCENARIO=bad_deploy", f"BASE_TIME={payload}")

    assert result.returncode == 0, result.stderr
    command = next(line for line in result.stdout.splitlines() if "run_scenario" in line)
    assert '"$$BASE_TIME"' in command or '"$BASE_TIME"' in command
    assert "printf INJECTED" not in command
    assert "BASE_TIME must be timezone-aware ISO-8601" in result.stdout

    executed = make(
        "validate-cleanup-args",
        "SCENARIO=bad_deploy",
        f"BASE_TIME={payload}",
        dry_run=False,
    )
    assert executed.returncode != 0
    assert "BASE_TIME must be timezone-aware ISO-8601" in executed.stderr


def test_safe_arguments_pass_without_docker() -> None:
    result = make(
        "validate-cleanup-args",
        "SCENARIO=bad_deploy",
        "BASE_TIME=2025-12-03T12:00:00Z",
        dry_run=False,
    )

    assert result.returncode == 0, result.stderr


def test_bad_deploy_uses_dedicated_scenario_api_and_bootstraps_stack() -> None:
    result = make("bad-deploy", "BASE_TIME=2025-12-03T12:00:00Z")

    assert result.returncode == 0, result.stderr
    output = result.stdout
    assert "--profile scenario build scenario-api alert-collector" in output
    assert "--profile scenario up -d db alert-collector" in output
    assert "--profile scenario run --rm scenario-api alembic upgrade head" in output
    assert "--profile scenario up -d --build --wait scenario-api" in output
    assert "--api-url http://scenario-api:8000" in output
    assert "--collector-url http://alert-collector:8099" in output
    assert "http://api:8000" not in output


def test_bad_deploy_down_only_removes_task_services() -> None:
    result = make("bad-deploy-down")

    assert result.returncode == 0, result.stderr
    assert "rm -f -s scenario-api alert-collector" in result.stdout
    assert " down" not in result.stdout
    assert "-v" not in result.stdout
