STATUS: done
SKILLS LOADED: `test-driven-development` (v1.1.0), `security-audit` (v1.1.0), `systematic-debugging` (v1.1.0) — semua dimuat via hermes-brain MCP (`hermes_skills_search` + `hermes_skill_get`), `readiness_status: available`. RED→GREEN per behavior dipakai; output diringkas di bawah.
FILES CHANGED: `.env.example`; `apps/api/app/core/config.py`; `apps/api/app/api/v1/deps.py`; `apps/api/app/api/v1/endpoints/{detection,incidents,investigations}.py`; `apps/api/app/services/incidents.py`; `apps/api/tests/test_ingest_auth.py`; `apps/api/tests/test_investigation.py`; `apps/api/tests/test_operator_auth.py` (baru); `docs/api.md`; `docs/threat-model.md`; `packages/contracts/openapi/openapi.json` (regenerated via tooling); artifact ini. Tidak ada file apps/web/**, SDK packages, README.md, atau infra/docker/web.Dockerfile yang disentuh. Tidak ada commit/stash/reset; `.env`/production/DB live tidak dibaca; hanya scoped backend tests.

SUMMARY: Blocker produksi ditutup. Kredensial operator terpisah (`OPERATOR_API_KEY`, header `X-Operator-Key`, `hmac.compare_digest`) dipasang pada 4 endpoint mutasi; actor audit diambil dari `OPERATOR_ACTOR` server-side, field `actor` request tetap diterima tapi diabaikan/deprecated. Ingest kini fail-closed saat `APP_ENV != local` dan `INGEST_API_KEY` kosong; local tetap backward-compatible. Hook alert resolve yang silent kini log warning dengan `exc_info=True`. Config/env/docs/OpenAPI diperbarui. Semua perubahan diverifikasi scoped: 70 passed.

RED EVIDENCE:
- File baru `apps/api/tests/test_operator_auth.py`, dijalankan terhadap image pre-fix:
  - Perintah: `docker compose -f infra/docker-compose.yml build api && docker compose -f infra/docker-compose.yml run --rm api pytest -q tests/test_operator_auth.py`
  - RED pertama: 13 errors — `Settings` belum punya field `operator_api_key`/`operator_actor` (valid `AttributeError`, bukan typo). Fixture disesuaikan agar RED mengukur perilaku, bukan keberadaan field.
  - RED final (sebelum implementasi): `10 failed, 3 passed` — `test_production_unset_ingest_key_is_rejected`: `assert 200 in (401,503)` (ingest fail-open); `test_production_unset_operator_key_is_rejected`: `assert 200 in (401,503)`; 4 parametrisasi `test_every_mutation_requires_operator_key` menerima 200/404/202 tanpa header; `test_local_operator_key_configured_*`: `AttributeError` field belum ada; `test_forged_actor...`: field belum ada; `test_resolve_alert_failure_is_logged`: field belum ada. 3 yang lulus: local empty ingest, production ingest with key, local operator unset — sesuai kontrak backward-compatible.
  - Setiap perilaku di-loop RED→GREEN terpisah: (1) ingest fail-closed, (2) config fields, (3) operator dependency + 4 endpoint, (4) actor server-side, (5) alert logging.
- Regresi warna merah tambahan saat scoped suite pertama: `test_ingest_auth.py` 2 failed (`INGEST_API_KEY` ambient dari `.env` image) dan `test_investigation.py::test_ground_truth...` 1 failed (scenario runner kena 401); diperbaiki dengan fixture autouse di owned test files, bukan dengan mengubah config produksi atau membaca `.env`.

GREEN EVIDENCE:
- `docker compose -f infra/docker-compose.yml build api` → exit 0 (image COPY source, rebuild sebelum test).
- `docker compose -f infra/docker-compose.yml run --rm api pytest -q tests/test_operator_auth.py` → `14 passed, 1 warning in 2.57s`.
- `docker compose -f infra/docker-compose.yml run --rm api pytest -q tests/test_ingest_auth.py` → `9 passed, 1 warning in 0.86s`.
- Final scoped: `docker compose ... run --rm api pytest -q tests/test_operator_auth.py tests/test_ingest_auth.py tests/test_incidents_api.py tests/test_detection.py tests/test_investigation.py tests/test_lifecycle.py tests/test_new_rules.py` → `70 passed, 1 warning in 36.51s`. Warning = StarletteDeprecationWarning library, bukan failure.
- `python3 -m compileall -q apps/api/app apps/api/tests/test_operator_auth.py apps/api/tests/test_ingest_auth.py apps/api/tests/test_investigation.py scripts/export_openapi.py` → `compile-ok`.
- `git diff --check -- <owned files>` → bersih (exit 0, tanpa output).
- OpenAPI regenerated: `docker compose -f infra/docker-compose.yml run --rm -v "$PWD/packages/contracts/openapi:/contracts" api python -m scripts.export_openapi --output /contracts/openapi.json` → `wrote /contracts/openapi.json`. Tidak ada edit JSON manual.

CONTRACT NOTES:
- Header: `X-Operator-Key` (operator, terpisah) dan `X-Ingest-Key` (ingest). Keduanya header-only, constant-time via `hmac.compare_digest`, tidak pernah di-log/di-echo. Tidak ada penerimaan dari query string.
- Env: `OPERATOR_API_KEY` opsional; `OPERATOR_ACTOR` default `operator`; `INGEST_API_KEY` opsional. `APP_ENV=local` (case-insensitive, strip) = backward-compatible saat key kosong. Semua `APP_ENV` lain: key kosong → `503` (`OPERATOR_NOT_CONFIGURED` / `INGEST_NOT_CONFIGURED`). Key configured + header missing → `401 *_MISSING`; wrong → `401 *_INVALID`.
- Actor: dependency mengembalikan `settings.operator_actor`; endpoint PATCH meneruskannya ke `acknowledge_incident(..., actor=...)`/`resolve_incident(..., actor=...)`. `payload.actor` hanya fallback saat layanan dipanggil langsung (tanpa dependency), bukan dari HTTP. Field request tetap ada untuk kompatibilitas OpenAPI, didokumentasikan deprecated/ignored.
- Endpoint terlindung: `POST /api/v1/detection/run`, `PATCH /api/v1/incidents/{id}/acknowledge`, `PATCH /api/v1/incidents/{id}/resolve`, `POST /api/v1/incidents/{id}/investigations`. GET tidak berubah.
- Alert: `except Exception` di resolve kini `logger.warning("Resolve alert hook failed", exc_info=True)`; test menyuntik kegagalan via monkeypatch `alerting.notify_incident_resolved` dan spy logger tanpa membaca/menampilkan kredensial.

NOTES:
- RED — DONE (10 failures + 3 errors awal, dicatat di atas).
- GREEN — DONE (14/14 test baru; 70/70 scoped).
- Fail-closed ingest non-local — DONE.
- Fail-closed operator non-local — DONE.
- Constant-time compare + header-only + no log/echo — DONE (`deps.py`).
- 4 endpoint memerlukan key — DONE (parametrized test 4 kasus).
- Actor palsu tidak masuk audit field — DONE (test service-level `test_service_ignores_forged_actor_when_identity_supplied`).
- Local compatibility — DONE (3 test: ingest empty, operator unset, operator valid).
- Alert failure logged — DONE.
- `.env.example` placeholder/nama var saja — DONE. Tidak ada secret nyata ditulis.
- Auth docs + threat model — DONE (bagian auth saja).
- OpenAPI regenerate via tooling — DONE (kontrak berubah: security header + 401/503 responses).
- `compileall` scoped — DONE. `git diff --check` scoped — DONE.
- Full suite — SKIP, sesuai larangan saat frontend worker aktif; hanya scoped backend tests dijalankan.
- Docker mutation — SKIP selain `build api` + `run --rm` scoped tests + `up -d db` untuk fixture DB; tidak ada produksi/DB live disentuh.
- Catatan residual (di luar scope penugasan ini): UI/client belum mengirim `X-Operator-Key`; reverse proxy atau pembaruan client diperlukan sebelum expose. Tidak diubah di sini karena apps/web/** dan SDK dilarang.
