"""CI and publish workflow contract.

The workflow files are the CI: they must parse, run the tests before any
image is published, and never carry production credentials.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml


def _locate_workflows_dir() -> Path | None:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / ".github" / "workflows"
        if candidate.is_dir():
            return candidate
    return None


WORKFLOWS = _locate_workflows_dir()
if WORKFLOWS is None:
    pytest.skip(
        "workflow contract requires a repository checkout",
        allow_module_level=True,
    )

CI_PATH = WORKFLOWS / "ci.yml"
PUBLISH_PATH = WORKFLOWS / "publish.yml"


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    """PyYAML reads the ``on:`` key as the boolean True."""
    return workflow.get("on", workflow.get(True))


CI = _load(CI_PATH)
PUBLISH = _load(PUBLISH_PATH)

# Third-party actions are pinned to a full commit SHA.
SHA_PIN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$")


def _steps(job: dict) -> list[dict]:
    return job.get("steps", [])


def _run_commands(job: dict) -> str:
    return "\n".join(step.get("run", "") for step in _steps(job))


def test_both_workflow_files_exist_and_parse() -> None:
    assert CI_PATH.is_file()
    assert PUBLISH_PATH.is_file()
    assert isinstance(CI.get("jobs"), dict)
    assert isinstance(PUBLISH.get("jobs"), dict)


def test_ci_runs_on_pull_requests_and_on_feature_and_main_pushes() -> None:
    triggers = _triggers(CI)

    assert "pull_request" in triggers
    branches = triggers["push"]["branches"]
    assert "main" in branches
    assert any(branch.startswith("feat/") for branch in branches)


def test_ci_declares_the_workflow_call_trigger() -> None:
    """The publish workflow calls this one; without the trigger it cannot run."""

    assert "workflow_call" in _triggers(CI)


def test_ci_uses_least_privilege_permissions_and_cancels_stale_runs() -> None:
    assert CI["permissions"] == {"contents": "read"}

    concurrency = CI["concurrency"]
    assert concurrency["cancel-in-progress"] is True
    assert "github.ref" in concurrency["group"]


def test_ci_backend_job_uses_postgres_16_with_a_healthcheck() -> None:
    backend = CI["jobs"]["backend"]
    postgres = backend["services"]["postgres"]

    assert postgres["image"] == "postgres:16"
    assert "pg_isready" in postgres["options"]
    assert postgres["env"]["POSTGRES_PASSWORD"]

    # Synthetic credentials only: no production secret reaches CI.
    for name, value in postgres["env"].items():
        assert "prod" not in value.lower(), name


def test_ci_backend_job_installs_the_api_dev_dependencies_and_runs_the_tests() -> None:
    backend = CI["jobs"]["backend"]
    commands = _run_commands(backend)

    assert 'pip install -e "apps/api[dev]"' in commands
    assert "alembic upgrade head" in commands
    assert "pytest" in commands

    setup_python = next(
        step for step in _steps(backend) if "actions/setup-python" in step["uses"]
    )
    assert setup_python["with"]["python-version"] == "3.12"


def test_alembic_and_pytest_steps_each_run_from_the_api_directory() -> None:
    """A misplaced step fails at runtime, not as an assertion error."""

    backend = CI["jobs"]["backend"]

    alembic_step = next(
        step for step in _steps(backend) if "alembic upgrade head" in step.get("run", "")
    )
    pytest_step = next(
        step for step in _steps(backend) if "pytest" in step.get("run", "")
    )

    assert alembic_step["working-directory"] == "apps/api"
    assert pytest_step["working-directory"] == "apps/api"


def test_backend_database_url_matches_the_postgres_service() -> None:
    """A typo in the URL is a connection error, not a test failure."""

    backend = CI["jobs"]["backend"]
    postgres = backend["services"]["postgres"]
    service_env = postgres["env"]
    url = backend["env"]["DATABASE_URL"]

    assert url == (
        f"postgresql+psycopg://"
        f"{service_env['POSTGRES_USER']}:{service_env['POSTGRES_PASSWORD']}"
        f"@localhost:{postgres['ports'][0].split(':')[0]}/"
        f"{service_env['POSTGRES_DB']}"
    )


def test_backend_import_path_covers_the_repository_root() -> None:
    """The backend tests import the top-level ``scripts`` package.

    The job runs pytest from ``apps/api``, so the repository root must be on
    the import path or five test modules fail to collect with
    ``No module named 'scripts'``. The path is derived from the GitHub
    workspace, never from a hardcoded runner directory.
    """

    backend = CI["jobs"]["backend"]

    pythonpath = backend["env"]["PYTHONPATH"]
    entries = pythonpath.split(":")

    assert "${{ github.workspace }}" in entries
    assert "${{ github.workspace }}/apps/api" in entries

    # No runner-specific absolute path: the workspace moves between runners.
    for entry in entries:
        assert not entry.startswith("/home/runner")
        assert not entry.startswith("/Users/")


def test_backend_job_creates_the_example_env_file_before_the_tests() -> None:
    """A GitHub checkout has no ``.env``, but Compose validates the one the
    service references.

    ``infra/docker-compose.yml`` declares ``env_file: ../.env``; Compose
    refuses to render the file when that path is missing, so the Compose
    contract test fails. The job copies the tracked example file - synthetic
    values only, no secrets.
    """

    backend = CI["jobs"]["backend"]
    steps = _steps(backend)

    env_index = next(
        (
            index
            for index, step in enumerate(steps)
            if "cp .env.example .env" in step.get("run", "")
        ),
        None,
    )
    pytest_index = next(
        index for index, step in enumerate(steps) if "pytest" in step.get("run", "")
    )

    assert env_index is not None, "the backend job must create .env"
    assert env_index < pytest_index, ".env must exist before the tests run"

    # Exactly the tracked example file, copied to the repository root.
    assert steps[env_index]["run"].strip() == "cp .env.example .env"

    # No secret is involved: the step reads the committed example file only.
    assert "secrets." not in steps[env_index]["run"]


def test_ci_backend_job_does_not_require_docker_compose() -> None:
    commands = _run_commands(CI["jobs"]["backend"])

    assert "docker compose" not in commands
    assert "docker-compose" not in commands


def test_ci_frontend_job_uses_node_22_and_runs_tests_and_build() -> None:
    frontend = CI["jobs"]["frontend"]
    commands = _run_commands(frontend)

    setup_node = next(
        step for step in _steps(frontend) if "actions/setup-node" in step["uses"]
    )
    assert setup_node["with"]["node-version"] == "22"

    assert "npm ci" in commands
    assert "npm test -- --run" in commands
    assert "npm run build" in commands


def test_ci_container_job_runs_after_the_tests_and_never_pushes() -> None:
    containers = CI["jobs"]["containers"]

    assert set(containers["needs"]) == {"backend", "frontend"}

    builds = [
        step for step in _steps(containers) if "docker/build-push-action" in step["uses"]
    ]
    assert len(builds) == 2

    targets = {build["with"]["file"]: build["with"]["target"] for build in builds}
    assert targets == {
        "infra/docker/api.Dockerfile": "runtime",
        "infra/docker/web.Dockerfile": "prod",
    }

    scopes = set()
    for build in builds:
        assert build["with"]["push"] is False
        cache_from = build["with"]["cache-from"]
        cache_to = build["with"]["cache-to"]
        assert cache_from.replace("type=gha,", "") == cache_to.replace(
            "type=gha,mode=max,", ""
        )
        scopes.add(cache_from)

    # Distinct cache scopes per image.
    assert len(scopes) == 2


def test_ci_has_no_production_secrets() -> None:
    text = CI_PATH.read_text(encoding="utf-8")

    assert "secrets." not in text
    assert "coolify" not in text.lower()
    assert "ssh" not in text.lower()


def test_publish_runs_only_on_main_push_or_manual_dispatch() -> None:
    triggers = _triggers(PUBLISH)

    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"]["branches"] == ["main"]
    assert triggers["workflow_dispatch"] is None


def test_publish_waits_for_the_ci_gates_before_publishing() -> None:
    ci_gates = PUBLISH["jobs"]["ci-gates"]
    assert ci_gates["uses"] == "./.github/workflows/ci.yml"

    publish = PUBLISH["jobs"]["publish"]
    assert "ci-gates" in publish["needs"]


def test_ci_gates_reusable_job_has_a_legal_shape() -> None:
    """``jobs.<id>.uses`` may not carry ``runs-on`` or ``steps``."""

    ci_gates = PUBLISH["jobs"]["ci-gates"]

    assert "runs-on" not in ci_gates
    assert "steps" not in ci_gates
    assert ci_gates["permissions"] == {"contents": "read"}
    assert "packages" not in ci_gates["permissions"]


def test_publish_job_only_runs_on_the_main_ref() -> None:
    """A manual dispatch from a feature ref must not overwrite ``:main``."""

    publish = PUBLISH["jobs"]["publish"]

    assert publish["if"] == "github.ref == 'refs/heads/main'"


def test_publish_uses_the_builtin_token_for_ghcr() -> None:
    assert PUBLISH["permissions"] == {"contents": "read", "packages": "write"}

    login = next(
        step
        for step in _steps(next(job for job in PUBLISH["jobs"].values() if "steps" in job))
        if "docker/login-action" in step["uses"]
    )
    assert login["with"]["registry"] == "ghcr.io"
    assert login["with"]["password"] == "${{ secrets.GITHUB_TOKEN }}"


def test_publish_pushes_immutable_sha_tags_and_the_main_tag() -> None:
    publish = next(job for job in PUBLISH["jobs"].values() if "steps" in job)
    builds = [
        step for step in _steps(publish) if "docker/build-push-action" in step["uses"]
    ]
    assert len(builds) == 2

    images = set()
    for build in builds:
        assert build["with"]["push"] is True
        tags = [
            line.strip()
            for line in build["with"]["tags"].splitlines()
            if line.strip()
        ]
        assert any(tag.endswith(":${{ github.sha }}") for tag in tags)
        assert any(tag.endswith(":main") for tag in tags)
        for tag in tags:
            image, _tag_name = tag.rsplit(":", 1)
            images.add(image)
            assert image == image.lower()
            assert image.startswith("ghcr.io/rianharyadi/ai-incident-investigator-")

    assert images == {
        "ghcr.io/rianharyadi/ai-incident-investigator-api",
        "ghcr.io/rianharyadi/ai-incident-investigator-web",
    }


def test_publish_has_no_deploy_step_and_no_production_secrets() -> None:
    text = PUBLISH_PATH.read_text(encoding="utf-8").lower()

    assert "coolify" not in text
    assert "ssh" not in text
    assert "deploy" not in text
    assert "${{ secrets." not in text or "secrets.github_token" in text


def test_third_party_actions_are_pinned_to_a_full_commit_sha() -> None:
    for path in (CI_PATH, PUBLISH_PATH):
        workflow = _load(path)
        for job in workflow["jobs"].values():
            for step in job.get("steps", []):
                uses = step.get("uses")
                if uses is None:
                    continue
                assert SHA_PIN.match(uses), uses
