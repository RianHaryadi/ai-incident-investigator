STATUS: blocked (partial — runtime gate pada disposable stack belum dijalankan)

# WP0B — Production compose + hardened images + dashboard Basic Auth

## SKILLS LOADED
- `app-observability-telemetry` — loaded via Hermes MCP (`hermes_skills_search` → `hermes_skill_get`), `readiness_status: available`.
- `security-audit` — loaded via Hermes MCP, `readiness_status: available`.
- `test-driven-development` — loaded via Hermes MCP, `readiness_status: available`.

## FILES CHANGED (semua di dalam scope WP0B)
- `infra/docker-compose.prod.yml` (BARU) — stack produksi: db, migrate (one-shot), api, scheduler (1 replika), web. Tanpa alert-collector. Tidak ada host port untuk db/api/scheduler/web. Semua env wajib `${VAR:?message}`.
- `infra/docker/api.Dockerfile` (REWRITE) — dua stage: `runtime` (default produksi: tanpa `[dev]`, tanpa COPY tests/eval/scenarios/packages, hanya app + aset Alembic + `scripts/run_scheduler.py`, non-root uid 10001) dan `dev` (default build terakhir, menjaga alur compose lokal yang tidak boleh disentuh).
- `infra/docker/web.Dockerfile` (REWRITE) — stage `spa` (build React), `prod` (nginx unprivileged, USER nginx, basic auth via entrypoint), `local` (default, menjaga compose lokal).
- `infra/docker/nginx.conf` (REWRITE) — `include /tmp/nginx-auth/*.conf;` di level server, `location = /healthz` dengan `auth_basic off` (satu-satunya lokasi tanpa auth), resolver Docker-DNS per request, hashed asset tetap 404.
- `infra/docker/web-entrypoint.sh` (BARU) — generate htpasswd (sha512) dari env runtime; keluar 1 bila kredensial kosong; tidak pernah mencetak password.
- `scripts/check_prod_config.py` (BARU) — static/self-check (paling kecil dari dua opsi yang diizinkan).

Catatan: `apps/api/app/core/config.py` berubah **bukan oleh saya** (rekaman lain, WP0A) saat saya bekerja — kini ada validator `_enforce_production_safety` yang menolak `APP_ENV=production` tanpa kredensial lengkap. `apps/api/app/**` ada di file terlarang, jadi saya tidak menyentuhnya; compose prod disesuaikan terhadap validator itu (lihat NOTES).

## SUMMARY
- Compose produksi baru, compose lokal tidak disentuh._services: db, migrate, api, scheduler, web.
- Tidak ada default password/demo/provider: 15 env wajib pakai `${VAR:?message}`; compose gagal start saat env hilang.
- `migrate` menjalankan `alembic upgrade head`; `api` `depends_on: migrate {condition: service_completed_successfully}` + `db {service_healthy}`; `scheduler` `depends_on: api {service_healthy}` dan memakai `OPERATOR_API_KEY`; api healthcheck `/health/ready`.
- Image api runtime-only + non-root; image web non-root (`nginxinc/nginx-unprivileged`) + Basic Auth fail-closed; `/healthz` satu-satunya endpoint tanpa auth.
- Tidak ada domain hardcoded; `INVESTIGATOR_NETWORK_NAME` default `investigator-internal` (external, API saja yang bergabung; db tidak).

## RED EVIDENCE (sebelum implementasi)
`python3 scripts/check_prod_config.py` → `FAIL: 44 production-config check(s) failed`, antara lain:
- `infra/docker-compose.prod.yml does not exist`
- `service set must be exactly db/migrate/api/scheduler/web (got [])`
- `api image must not install the dev extra` / `must not COPY tests|eval|scenarios|packages/`
- `api image must run as a non-root user`, `web image must run as a non-root user`
- `the /healthz location must disable basic auth`, `nginx config must enable auth_basic`
- `the entrypoint must exit non-zero when a credential is missing`
- `the compose file must declare an external network`, `api must wait for migrate to complete successfully`
Exit code 1.

## GREEN EVIDENCE (perintah nyata + hasil)
1. `python3 scripts/check_prod_config.py` → `OK: production compose + image checks passed` (exit 0).
2. `docker compose --env-file /tmp/wp0b-test.env -f infra/docker-compose.prod.yml config -q` → exit 0.
3. `env -i PATH=... docker compose -f infra/docker-compose.prod.yml config -q` → **gagal** dengan 15 error `required variable ... is missing a value` (DATABASE_URL, INGEST_API_KEY, OPERATOR_API_KEY, LLM_PROVIDER, LLM_MODEL, LLM_API_KEY, POSTGRES_*, DASHBOARD_BASIC_AUTH_*) — env hilang = compose menolak start.
4. `docker build -f infra/docker/api.Dockerfile --target runtime -t wp0b-api-runtime:test .` → sukses (image 335MB base, non-root).
   Build pertama gagal di `RUN chmod +x` (base image sudah non-root → EACCES); diperbaiki ke `COPY --chmod=0755`.
5. `docker build -f infra/docker/web.Dockerfile --target prod -t wp0b-web-prod:test .` → sukses setelah perbaikan yang sama.
6. Image api runtime, container disposable: `GET /health/live` → 200, `GET /health/ready` → 200.
7. Migrasi di image runtime: `alembic upgrade head` → `Running upgrade 0001…→0002→0003→0004` (chain penuh 0001_initial_schema … 0004_incident_lifecycle) sukses.
8. Fail-closed validator backend terkonfirmasi: tanpa `ALERT_WEBHOOK_URL`/key → `ProductionConfigError: … Set or fix these environment variables: DATABASE_URL, INGEST_API_KEY, OPERATOR_API_KEY, LLM_PROVIDER, LLM_MODEL, ALERT_WEBHOOK_URL, ALERT_TELEGRAM_BOT_TOKEN, ALERT_TELEGRAM_CHAT_ID` (nama saja, tanpa nilai).
9. Image web prod (container disposable, host 18099→80):
   - `GET /healthz` tanpa auth → **200**
   - `GET /` tanpa auth → **401**
   - `GET /api/v1/services` tanpa auth → **401**
   - `GET /` dengan Basic Auth placeholder → **200**
   - `GET /api/v1/services` dengan Basic Auth → 502 (upstream `api` memang tidak ada di container terisolasi itu; proxy pathHijau terkonfirmasi resolve)
10. Entry point fail-closed: container tanpa `DASHBOARD_BASIC_AUTH_PASSWORD` → exit code 1, pesan `dashboard basic auth is not configured: set DASHBOARD_BASIC_AUTH_USER and DASHBOARD_BASIC_AUTH_PASSWORD`; tidak ada password di log.
11. Scheduler dari image runtime: `python -m scripts.run_scheduler` → `scheduler: POST http://…/api/v1/detection/run every 3600s` lalu `detection failed: <urlopen error [Errno 111] Connection refused>` (modul ada & jalan; target memang mati).

## NOTES
- **Gate yang belum selesai (blocker)**:
  - **Disposable stack compose belum dijalankan.** `docker compose -p wp0b-test … up -d` ditolak user pada giliran terakhir. Akibatnya yang **hanya terverifikasi statis** (config -q + check script), **belum runtime**: urutan `depends_on` (migrate gate, db healthy → api healthy → scheduler), `restart: unless-stopped`, healthcheck gating, API join external network, web→api proxy end-to-end via nginx, dan "API tidak punya published host port" pada stack utuh.
  - **Probe auth API (401 tanpa `X-Operator-Key` / `X-Ingest-Key`) tidak dijalankan** — classifier menolak POST/curl terhadap API. Verifikasi 401 pada API hanya level kode (`apps/api/app/api/v1/deps.py:38-125`), bukan empiris.
  - **Build lewat compose (`context: ..`, `target:`) belum diuji**; image dibangun via `docker build` ad-hoc (tag `wp0b-api-runtime:test`, `wp0b-web-prod:test`).
  - **External network tidak dibuat** (creation ditolak classifier) → `investigator-internal` (default) / `wp0b-test-net` (test) harus dibuat manual oleh operator: `docker network create investigator-internal`. Compose lokal yang sudah berjalan memakai network `investigator` (beda nama, tidak bentrok).
- **Sisa container disposable yang masih hidup** (belum di-cleanup karena probe dihentikan): `wp0b-web-test` (host 18099), `wp0b-api-test` (host 18097), `wp0b-pg`, plus dua container scheduler anonim (`hardcore_poincare`, `awesome_haslett`). Hapus manual: `docker rm -f wp0b-web-test wp0b-api-test wp0b-pg hardcore_poincare awesome_haslett` dan `docker rmi wp0b-api-runtime:test wp0b-web-prod:test`.
- **Basic Auth di compose lokal**: `local` stage memakai nginx root tanpa auth snippet (direktori `/tmp/nginx-auth` kosong → `include` wildcard tidak match → tanpa auth), jadi alur dev lokal tidak berubah. Compose lokal tidak saya sentuh.
- **Port 80 di container non-root**: image `nginxinc/nginx-unprivileged` memakai `net.ipv4.ip_unprivileged_port_start=0` di host ini (terverifikasi), jadi nginx non-root bisa bind 80. Untuk host dengan default 1024, compose prod sudah menambah `cap_add: [NET_BIND_SERVICE]` pada web. Port container = 80, host port tidak dipublish (Coolify proxy достигает через jaringan compose) — kontraknya "expose 80" terpenuhi via `expose`.
- **Alert env**: compose meneruskan `ALERT_TELEGRAM_BOT_TOKEN/CHAT_ID/WEBHOOK_URL` apa adanya (default kosong); backend validator yang menentukan kelengkapan (sesuai kontrak "validator backend menentukan kelengkapan"). Praktisnya operator wajib menyetel minimal `ALERT_WEBHOOK_URL` **atau** pasangan Telegram, jika tidak container api/migrate berhenti saat boot.
- `LLM_PROVIDER` wajib dari env (bukan `mock`): validator backend menolak `mock`/`mock-model` di produksi; compose tidak memberi default.
- Tidak ada commit/push/deploy, tidak ada perubahan secret, `.env` tidak dibaca/dicetak, Growvia tidak disentuh, `apps/api/app/**` dan file test milik WP0A tidak disentuh.
