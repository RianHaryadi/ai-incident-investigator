STATUS: done

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP.

## FILES CHANGED

- `scripts/run_scheduler.py`
  - Added one heartbeat query per scheduler cycle against `GET /api/v1/telemetry/metrics?metric_name=smoke_runner_heartbeat&limit=1`.
  - Added missing/stale warning and existing `app.services.alerting.send_telegram` call.
  - Added transition state: one alert while unhealthy, healthy heartbeat rearms future alert.
  - Kept detection POST request unchanged and isolated heartbeat failures from loop.
- `apps/api/tests/test_scheduler_heartbeat.py` (new)
  - Missing heartbeat alerts once.
  - Stale -> healthy -> missing alerts twice, proving recovery rearm.
  - Query/Telegram failures stay best-effort.
  - Existing detection POST URL/body/operator header/timeout remain unchanged.
- `infra/docker-compose.yml`
  - Added API readiness healthcheck.
  - Added `smoke` service using root `.env`, `python -m scripts.run_smoke`, healthy API dependency, and persistent `smoke_version_state` volume.
- `infra/docker-compose.prod.yml`
  - Added `smoke` service with required `INGEST_API_KEY`, healthy API dependency, and persistent version-state volume.
  - No operator key passed: actual deployment endpoint uses `X-Ingest-Key`, not `X-Operator-Key` (`apps/api/app/api/v1/endpoints/deployments.py`).
- `.loop/tasks/SMOKE-3B.result.md`

## RED EVIDENCE

Focused isolated test before implementation:

```text
AttributeError: module 'scripts.run_scheduler' has no attribute 'HeartbeatMonitor'
1 failed
```

Command used after host pytest was unavailable and repository `conftest.py` tried to connect to PostgreSQL:

```bash
PYTHONPATH=.:apps/api uv run --project apps/api --with pytest pytest --noconftest -q apps/api/tests/test_scheduler_heartbeat.py
```

This failed for expected missing heartbeat implementation, not a test typo.

## GREEN EVIDENCE

Focused scheduler heartbeat test:

```text
....                                                                     [100%]
4 passed in 0.42s
```

Final command avoided project lock generation:

```bash
PYTHONPATH=.:apps/api uv run --no-project --with pytest --with fastapi --with 'pydantic-settings' --with sqlalchemy --with 'psycopg[binary]' --with alembic --with pyyaml --with httpx pytest --noconftest -q -p no:cacheprovider apps/api/tests/test_scheduler_heartbeat.py
```

Additional gates passed with no output:

```bash
python -m py_compile scripts/run_scheduler.py apps/api/tests/test_scheduler_heartbeat.py
docker compose --env-file .env.example -f infra/docker-compose.yml config -q
env POSTGRES_DB=app_db POSTGRES_USER=app POSTGRES_PASSWORD=placeholder DATABASE_URL=postgresql+psycopg://app:placeholder@db:5432/app_db LLM_PROVIDER=openai_compatible LLM_MODEL=placeholder-model LLM_API_KEY=placeholder INGEST_API_KEY=placeholder OPERATOR_API_KEY=placeholder ALERT_TELEGRAM_BOT_TOKEN=placeholder ALERT_TELEGRAM_CHAT_ID=placeholder DASHBOARD_BASIC_AUTH_USER=placeholder DASHBOARD_BASIC_AUTH_PASSWORD=placeholder docker compose -f infra/docker-compose.prod.yml config -q
git diff --check -- scripts/run_scheduler.py apps/api/tests/test_scheduler_heartbeat.py infra/docker-compose.yml infra/docker-compose.prod.yml
```

Only placeholder values were used. No live HTTP, deploy, DB mutation, secret read/print, stage, or commit.

## NOTES

- `scripts/run_smoke.py` remains absent, as allowed. Compose syntax validates; service will become runnable when SMOKE-3 worker lands runner.
- Newly generated out-of-scope `apps/api/uv.lock` removed. Final status confirms absent.
- Other working-tree changes pre-existed or appeared from parallel SMOKE work: `.loop/state.md`, `eval/results/latest.json`, smoke probe/runner tests, collector/forwarder/client files. None edited by this slice.
- Compose files are shared owned files for SMOKE-3/3B. Final content includes only this slice's API healthcheck and smoke service/volume additions from this slice; no source outside ownership edited.
- Heartbeat alert settings are read from environment into a minimal object for existing `send_telegram`; this avoids production `Settings` requiring unrelated DB/LLM credentials inside scheduler container.
