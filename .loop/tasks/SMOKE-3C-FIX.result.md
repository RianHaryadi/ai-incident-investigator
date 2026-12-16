STATUS: done

## SKILLS LOADED

- `test-driven-development` loaded first through Hermes Brain MCP.
- Read `.loop/tasks/SMOKE-3-REVIEW.review.md` once. Confirmed reported root cause: fresh named volume mounted over absent image directory became root-owned and blocked uid 10001.

## FILES CHANGED

- `infra/docker/api.Dockerfile`
  - Runtime image now creates `/var/lib/investigator-smoke` as `app:app` before `USER app`.
  - Docker seeds a fresh named volume from this image mountpoint, preserving uid/gid 10001 ownership.
- `scripts/check_prod_config.py`
  - Production checker now requires runtime Dockerfile to create smoke state directory owned by `app`.
- `apps/api/tests/test_smoke_state_volume.py` (new)
  - Real Docker regression: mounts a disposable named volume, writes through actual `VersionStore` as runtime image user, then reads same value from second container using same volume.
  - Skips unless `SMOKE_RUNTIME_TEST_IMAGE` is set, so ordinary backend suite does not require Docker/image setup.
- `.loop/tasks/SMOKE-3C-FIX.result.md`

Compose files required no change. Existing named-volume mount path remains `/var/lib/investigator-smoke`; image ownership fixes native volume initialization. Runner/scheduler logic untouched.

## RED EVIDENCE

Focused real-container test against pre-fix runtime image:

```text
FAILED apps/api/tests/test_smoke_state_volume.py::test_runtime_user_writes_and_reuses_named_volume
subprocess.CalledProcessError: docker run ... returned non-zero exit status 1
1 failed
```

Direct pre-fix reproduction:

```text
PermissionError: [Errno 13] Permission denied: '/var/lib/investigator-smoke/versions.json.tmp'
```

This used actual runtime uid and named-volume mount, not YAML/source text.

## GREEN EVIDENCE

Runtime image build:

```text
$ docker build --target runtime -f infra/docker/api.Dockerfile -t ai-incident-investigator-smoke3c-runtime .
...
#17 DONE 0.4s
```

Focused real-container regression:

```text
$ SMOKE_RUNTIME_TEST_IMAGE=ai-incident-investigator-smoke3c-runtime ... pytest ... apps/api/tests/test_smoke_state_volume.py
.                                                                        [100%]
1 passed in 3.44s
```

Default suite behavior without prepared image:

```text
s                                                                        [100%]
1 skipped in 0.01s
```

Production checker and Compose gates:

```text
$ python scripts/check_prod_config.py
OK: production compose + image checks passed

$ docker compose --env-file .env.example -f infra/docker-compose.yml config -q
# exit 0

$ env <safe placeholders> docker compose -f infra/docker-compose.prod.yml config -q
# exit 0
```

Image identity/ownership:

```text
$ docker image inspect ai-incident-investigator-smoke3c-runtime --format '{{.Config.User}}'
app

$ docker run --rm --entrypoint sh ai-incident-investigator-smoke3c-runtime -c 'stat -c "%u:%g %a %n" /var/lib/investigator-smoke'
10001:10001 755 /var/lib/investigator-smoke
```

Formatting/syntax:

```text
$ git diff --check -- infra/docker/api.Dockerfile scripts/check_prod_config.py apps/api/tests/test_smoke_state_volume.py
$ python -m py_compile scripts/check_prod_config.py apps/api/tests/test_smoke_state_volume.py
# both exit 0
```

## EMPIRICAL PERSISTENCE PROOF

Two separate containers, one disposable named volume, actual `VersionStore`:

```text
{"uid": 10001, "value": "v1"}
{"uid": 10001, "value": "v1"}
```

First container wrote atomically. Second container read same value after first container was removed. Disposable volume removed afterward.

## NOTES

- Least-code fix: one image directory creation/ownership command. No root service, broad host chmod, initializer container, runner exception suppression, or file-level bind mount.
- Persistence remains native named-volume behavior in local and production Compose.
- No pilot URLs contacted. No live service stack, deploy, push, git mutation, secret read/print, or Hermes-Office access.
- Reviewer also identified unrelated production Settings/startup and heartbeat semantics issues. This slice fixed only requested writable persistent state root cause.
