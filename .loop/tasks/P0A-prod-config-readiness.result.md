STATUS: done

SKILLS LOADED:
- `test-driven-development` v1.1.0 (software-development) — via hermes-brain MCP `hermes_skills_search` → `hermes_skill_get`; `readiness_status: available`, `setup_needed: false`, `setup_skipped: false`. Dipakai: RED harus gagal karena fitur hilang, GREEN setelah implementasi minimum, satu siklus per perilaku, tidak lemahkan assertion.
- `security-audit` v1.1.0 (software-development) — via hermes-brain MCP `hermes_skills_search` → `hermes_skill_get`; `readiness_status: available`, `setup_needed: false`. Dipakai: sebut nama env var saja jangan nilai secret, fail-closed saat guard hilang, verify klaim lewat kode, laporkan gap yang belum ditutup.
- `database-backed-feature-development` v1.0.0 (software-development) — via hermes-brain MCP `hermes_skills_search` → `hermes_skill_get`; `readiness_status: available`, `setup_needed: false`. Dipakai: verifikasi migration benar-benar berjalan (bukan asumsi), grundasi DB harus disposable, laporkan blocker honestly.

FILES CHANGED:
- `apps/api/app/core/config.py` — tambah `ProductionConfigError` (config.py:35-47), `_production_config_problems()` (config.py:50-100), konstanta `DEFAULT_DEVELOPMENT_DATABASE_URL` / `SUPPORTED_PRODUCTION_LLM_PROVIDERS` / `LLM_PROVIDERS_REQUIRING_API_KEY` (config.py:22-32), `database_url` memakai konstanta dev (config.py:116-117), dan `@model_validator(mode="after") _enforce_production_safety` pada `Settings` (config.py:195-209).
- `apps/api/app/api/v1/endpoints/health.py` — rewrite endpoint readiness: cek `SELECT 1` **dan** bandingkan `_current_migration_heads(connection)` dengan `_expected_migration_heads()`; pesan 503 generik `NOT_READY`; helper `_migrations_directory()` (health.py:33-43), `_expected_migration_heads()` (health.py:46-51), `_current_migration_heads()` (health.py:54-69), `_not_ready_response()` (health.py:72-83), handler `ready()` (health.py:91-120); `live()` tetap tanpa DB (health.py:86-88).
- `apps/api/app/schemas/health.py` — `HealthReady` tambah field `migrations: Literal["current"] = "current"` (schemas/health.py:10-15).
- `apps/api/tests/test_readiness.py` — tambah 4 test: schema stale → 503, schema empty → 503, pesan 503 tidak membocorkan detail internal, `/health/live` tidak menyentuh migration state; plus assertion `migrations: "current"` pada respons 200.
- `apps/api/tests/test_production_config.py` (baru) — 19 test kontrak konfigurasi production.

SUMMARY:
Tahap 0 WP0A selesai. `Settings` sekarang gagal cepat (`ProductionConfigError`) saat `APP_ENV=production` dan konfigurasi aman belum lengkap: `DATABASE_URL` (harus eksplisit, bukan default dev, bukan localhost/127.0.0.1), `INGEST_API_KEY`, `OPERATOR_API_KEY`, `LLM_PROVIDER` (harus provider nyata yang didukung kode: `openai_compatible`/`openai`), `LLM_MODEL` (bukan kosong/`mock-model`), `LLM_API_KEY` untuk provider yang butuh kredensial, dan minimal satu kanal alert lengkap (`ALERT_WEBHOOK_URL` ATAU pasangan Telegram token+chat_id; Telegram setengah konfigurasi ditolak). Pesan error hanya berisi **nama env var**, tidak pernah nilai secret. `INVESTIGATION_AUTO_TRIGGER` sengaja tidak divalidasi (dikelola compose production).
Readiness kini memeriksa DB (`SELECT 1`) **dan** state migration: head revision dari `ScriptDirectory` dibandingkan dengan revision yang tercatat di DB via `MigrationContext.get_current_heads()`. Schema stale/kosong → `503 NOT_READY` dengan pesan generik `"Service is not ready"` (tanpa revision id, nama tabel, atau detail koneksi). Respons 200 menambah `migrations: "current"` sebagai label kasar — revision id tidak pernah keluar. `/health/live` tetap tidak menyentuh DB maupun migration state (dibuktikan test).
Dev/local tetap kompatibel: default `APP_ENV=local` melewati validator sepenuhnya; suite penuh tetap hijau (156 passed).

RED EVIDENCE:
1. `docker compose --env-file .env -f infra/docker-compose.yml build api` → `docker compose ... run --rm api python -m pytest tests/test_production_config.py -q`:
   `16 failed, 3 passed` — gagal karena `ProductionConfigError` belum ada / validasi belum ada (mis. `test_get_settings_fails_fast_in_an_incomplete_production_environment` → `Failed: DID NOT RAISE <class 'app.core.config.ProductionConfigError'>`). Semua 16 gagal karena fitur hilang, bukan salah ketik.
2. Readiness: `... run --rm api python -m pytest tests/test_readiness.py -q` → `5 failed, 2 passed`; failure nyata:
   - `test_ready_returns_200_when_database_is_up` → AssertionError (respons belum punya `migrations`).
   - 3 test → `AttributeError: <module 'app.api.v1.endpoints.health'> has no attribute '_current_migration_heads'`.
   - `test_live_does_not_check_the_migration_state` → AttributeError yang sama.
   RED valid: tidak ada test yang lulus karena kebetulan.

GREEN EVIDENCE:
- `... run --rm api python -m pytest tests/test_readiness.py tests/test_production_config.py -q` → `26 passed, 1 warning`.
- `... run --rm api python -m pytest -q` (suite penuh backend) → `156 passed, 1 warning in 190.64s` — tanpa regresi pada test auth/operator/ingest/lifecycle yang sudah ada.
- `... run --rm api python -m pytest eval/tests -q` → `16 passed`.
- Smoke live (DB disposable lokal Investigator, container `api`):
  - `_expected_migration_heads()` → `{'0004_incident_lifecycle'}`; `_current_migration_heads(conn)` → `{'0004_incident_lifecycle'}` (head cocok dengan DB yang sudah dimigrasi).
  - Fail-fast: `APP_ENV=production` + `INGEST_API_KEY=` + `OPERATOR_API_KEY=` + `LLM_PROVIDER=mock` → `ProductionConfigError : Production configuration is incomplete or unsafe. Set or fix these environment variables: INGEST_API_KEY, OPERATOR_API_KEY, LLM_PROVIDER` (nilai secret tidak muncul di pesan).
  - Konfigurasi production lengkap dengan placeholder → `OK app_env= production provider= openai_compatible`.
- `git diff --check` pada 4 file yang diubah → exit 0, tanpa whitespace error; tidak ada CR/CRLF yang tercipta.

NOTES:
- Scope dijaga: hanya 5 file di atas yang saya sentuh. `infra/*`, `packages/contracts/openapi/openapi.json`, `apps/web/src/types/api.ts`, `README/docs`, `.env*`, dan migration **tidak** saya ubah. Tidak ada commit/push/deploy, tidak ada stash/reset/revert, tidak membaca/menampilkan nilai credential, tidak ada DB shared/prod yang disentuh (DB uji = container postgres lokal Investigator, disposable).
- Konsistensi internal terverifikasi lewat pembacaan ulang file sumber: nomor baris yang dikutip di FILES CHANGED merujuk pada kondisi akhir file (`config.py` validator di 195-209, `health.py` handler `ready()` di 91-120, `schemas/health.py` `HealthReady` di 10-15). Tidak ada perubahan kode tambahan setelah run GREEN terakhir.
- **Drift kontrak yang belum saya perbaiki (di luar scope file saya):** `packages/contracts/openapi/openapi.json` masih mendeskripsikan `HealthReady` tanpa field `migrations` (openapi.json:320-335), dan `docs/api.md:344` masih menulis `200 {"status": "ready", "database": "ok"}`. Keduanya perlu regenerasi/dokumentasi ulang oleh pemilik file tersebut; `apps/web/src/types/api.ts` ikut turun dari kontrak itu.
- **Catatan lingkungan (bukan berasal dari paket ini):** `infra/docker/api.Dockerfile` berubah menjadi dua stage (runtime/dev) dan image berjalan sebagai user non-root `app` (uid 10001). Akibatnya `pytest` tidak ada di `PATH` (`/home/app/.local/...`), jadi `docker compose run --rm api pytest` gagal dengan `exec: "pytest": executable file not found in $PATH`. Semua perintah test di atas memakai `python -m pytest` sebagai gantinya. Perintah `make test-api` di Makefile masih memakai `pytest -q` → perlu disesuaikan oleh pemilik Makefile (Makefile bukan file saya).
- `infra/docker-compose.prod.yml` (di luar scope saya) sudah menyetel `APP_ENV: production` + `INGEST_API_KEY`/`OPERATOR_API_KEY` wajib → validator ini sejalan dengan compose production tersebut, tapi `ALERT_WEBHOOK_URL`/Telegram di sana masih opsional (`${...:-}`), sehingga deployment dengan keduanya kosong akan gagal start; itu perilaku yang diminta (minimal satu kanal alert lengkap).
- Residual (bukan temuan baru, sudah terdokumentasi sebelumnya dan di luar Tahap 0): read endpoint tanpa auth (`GET /api/v1/telemetry/*`, `/api/v1/incidents`), dashboard/browser belum punya jalur `X-Operator-Key`, dan `scripts/run_detection.py` + SDK `.detect()` belum mengirim operator key. Tahap 0 tidak menyentuhnya.
- Tidak ada penambahan rate limit maupun loading queue; validasi hanya menolak konfigurasi, tidak mengubah perilaku runtime endpoint.
