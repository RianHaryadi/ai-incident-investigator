TASK: Implement GitHub-hosted CI + GHCR publishing, no deploy

Load skills `test-driven-development` and `github` first. Repo `/home/kennyh/Documents/Kerjaan/ai-incident-investigator`, branch `feat/smoke-monitoring`, private GitHub repo `RianHaryadi/ai-incident-investigator`. Preserve all unrelated dirty/untracked files; especially `.loop/state.md`, `.loop/tasks`, `eval/results/latest.json`, `apps/api/uv.lock`, log-forwarder/client files. No push, no merge, no deploy; parent handles remote actions.

Goal: laptop need no Docker. GitHub-hosted runners perform tests/builds. Production Compose consumes prebuilt GHCR images instead of building on VPS.

Owned files:
- `.github/workflows/ci.yml` (new)
- `.github/workflows/publish.yml` (new)
- `infra/docker-compose.prod.yml`
- minimum tests validating production Compose image-only contract, in existing/new tracked test file under `apps/api/tests/`
- `.loop/tasks/GITHUB-CICD.result.md`

Architecture contract:
1. CI workflow triggers pull_request and pushes to feat/** and main. Use ubuntu-latest, least permissions `contents: read`, concurrency cancellation.
2. Backend test job: PostgreSQL 16 service with healthcheck; setup Python 3.12; install `apps/api` dev dependencies; run Alembic/tests from correct cwd/env. Do not require Docker Compose. Use only synthetic CI DB credentials in workflow, no production secrets.
3. Frontend job: Node 22, `npm ci`, `npm test -- --run`, `npm run build`.
4. Container-build job after tests: Docker Buildx builds API `runtime` and web `prod`, push false, cache-to/from gha with distinct scopes. No production secrets.
5. Publish workflow runs only push main and workflow_dispatch. Repeat or call trusted CI gates before publish; never publish untested commit. Login GHCR with built-in GITHUB_TOKEN, permissions contents read/packages write. Build+push two images with immutable `${github.sha}` tags and `main` tags. Image names lowercase: `ghcr.io/rianharyadi/ai-incident-investigator-api` and `...-web`. Pin third-party action versions to full commit SHA where practical; official current stable major acceptable only if schemas validate, but prefer full SHA.
6. Production Compose: replace every API-family `build:` (migrate/api/smoke/scheduler) with `image: ${API_IMAGE:?API_IMAGE is required}` and `pull_policy: always`; web with `${WEB_IMAGE:?WEB_IMAGE is required}` and pull always. DB remains postgres image. No build keys for app services. Ensure same API image reused.
7. Do not add deploy job, SSH, Coolify token, production secrets, or automatic main merge.
8. Test-first: add contract test that fails on current Compose then pass after changes; validate YAML workflows parse, Compose interpolation/render with safe placeholders, and image-only contract.
9. Run affected tests, full `make test`, `make build` locally as existing project gate (Docker is available here now), and syntax validation. Do not commit.

Artifact first line STATUS: done|blocked. Include SKILLS LOADED / FILES CHANGED / DESIGN / RED-GREEN / GATES / REQUIRED GITHUB SETTINGS / NOTES. Print REPORT_READY and end.