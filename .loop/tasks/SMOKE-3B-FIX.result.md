STATUS: done

## FILES CHANGED

- `infra/docker/api.Dockerfile`
  - Runtime stage now copies exactly `scripts/run_scheduler.py`, `scripts/run_smoke.py`, and `scripts/__init__.py`.
  - Comment now describes both runtime service entrypoints.
- `scripts/check_prod_config.py`
  - Production service-set expectation includes existing `smoke` service.
  - Runtime script allowlist requires exactly scheduler, smoke runner, and package initializer; other scripts remain rejected.
- `.loop/tasks/SMOKE-3B-FIX.result.md`

No compose, scheduler, test, git state, or other source file edited.

## EVIDENCE

Production config checker:

```text
$ python scripts/check_prod_config.py
OK: production compose + image checks passed
```

Runtime image build:

```text
$ docker build --target runtime -f infra/docker/api.Dockerfile -t ai-incident-investigator-smoke3b-runtime .
...
#16 DONE 0.1s
```

Runtime import proof:

```text
$ docker run --rm --entrypoint python ai-incident-investigator-smoke3b-runtime -c "import scripts.run_smoke"
# exit 0, no output
```

Runtime script allowlist proof:

```text
$ docker run --rm --entrypoint sh ai-incident-investigator-smoke3b-runtime -c 'find /app/scripts -maxdepth 1 -type f -printf "%f\n" | sort'
__init__.py
run_scheduler.py
run_smoke.py
```

Formatting/syntax gate:

```text
$ git diff --check -- infra/docker/api.Dockerfile scripts/check_prod_config.py
$ python -m py_compile scripts/check_prod_config.py
# both exit 0
```

Scope check showed only:

```text
 M infra/docker/api.Dockerfile
 M scripts/check_prod_config.py
```

No live service, deploy, secrets, stage, commit, or push.
