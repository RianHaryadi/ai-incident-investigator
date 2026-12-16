# SMOKE-3C — fix writable persistent version state

Read reviewer result `.loop/tasks/SMOKE-3-REVIEW.review.md` once when present; reproduced fact already known: runtime user uid 10001 cannot write root-owned named volume mount at `/var/lib/investigator-smoke`, causing `PermissionError` after live probe and before metric ingest.

Load `test-driven-development` first via Hermes Brain MCP if available.

## Owned files only
- `infra/docker-compose.yml`
- `infra/docker-compose.prod.yml`
- `infra/docker/api.Dockerfile` only if needed
- one focused test/probe under `apps/api/tests/` or existing `scripts/check_prod_config.py` if appropriate
- `.loop/tasks/SMOKE-3C-FIX.result.md`

## Requirements
1. Fix root cause with least code. Persistent state path must be writable by non-root runtime user, survive container recreation, and not run service as root.
2. Do not chmod host/system broadly. Prefer image-owned parent + named-volume mounting at a writable child/file pattern or a one-shot safe initializer only if native volume ownership cannot work.
3. Add regression that catches real container permission, not YAML text only.
4. Build runtime image; start/probe a disposable smoke container with mounted named volume and synthetic/local registry or direct `VersionStore` write. Prove uid non-root, state write succeeds, second container using same volume reads it. Do not contact pilot URLs.
5. Compose config and prod checker pass. No deploy/push/git mutation/secrets/Hermes-Office.
6. Do not edit runner/scheduler logic.

Artifact first line `STATUS: done|blocked`, then files, RED, GREEN, empirical persistence proof, notes. Print REPORT_READY and end.
