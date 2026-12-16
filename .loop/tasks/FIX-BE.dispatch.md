GOAL
Implement batch backend production blocker + demo hardening dari `.loop/tasks/AUDIT-REVIEW.result.md` memakai strict TDD. Jangan ulang audit.

SKILLS FIRST
Muat via hermes-brain MCP: `test-driven-development`, `security-audit`, `systematic-debugging`. Artifact wajib mencantumkan skill. Ikuti RED→GREEN per behavior; simpan output RED/GREEN ringkas.

OWNED FILES
- apps/api/app/core/config.py
- apps/api/app/api/v1/deps.py
- apps/api/app/api/v1/endpoints/detection.py
- apps/api/app/api/v1/endpoints/incidents.py
- apps/api/app/api/v1/endpoints/investigations.py
- apps/api/app/schemas/incidents.py bila perlu kontrak actor
- apps/api/app/services/incidents.py
- apps/api/tests/test_ingest_auth.py
- apps/api/tests/test_incidents_api.py
- apps/api/tests/test_detection.py
- apps/api/tests/test_investigation.py
- file test backend baru hanya bila fixture existing tidak cocok
- .env.example
- docs/api.md dan docs/threat-model.md hanya bagian auth
- packages/contracts/openapi/openapi.json hanya jika kontrak API berubah
- `.loop/tasks/FIX-BE.result.md`

FORBIDDEN
- Semua apps/web/**, infra/docker/web.Dockerfile, README.md, SDK packages.
- Jangan commit/stash/reset seluruh tree. Untuk bukti RED gunakan scoped test terhadap pre-fix behavior; jangan menghilangkan perubahan worker lain.
- Jangan membaca/menulis `.env`, secret, production, DB live.
- Jangan full suite; hanya scoped backend tests. Docker image uses COPY: rebuild sebelum container test bila memakai Docker.

AUTHORITATIVE CONTRACT
1. Tambahkan kredensial operator TERPISAH dari `INGEST_API_KEY`, header-only `X-Operator-Key`, constant-time compare, nilai tidak pernah dilog/echo.
2. Settings: `OPERATOR_API_KEY` opsional untuk local compatibility; `OPERATOR_ACTOR` default `operator`. Pada `APP_ENV != local`, operator key kosong harus fail-closed 401/503 aman. Di local, key kosong boleh backward-compatible; bila configured, wrong/missing header = 401.
3. Terapkan dependency operator pada 4 mutasi: POST detection/run, PATCH acknowledge, PATCH resolve, POST investigations.
4. Audit actor server-side: acknowledge/resolve wajib memakai identity dari dependency (`OPERATOR_ACTOR`), bukan `payload.actor`. Pertahankan field actor di request sementara untuk backward-compatible OpenAPI, tetapi abaikan nilainya dan dokumentasikan deprecated/ignored. Jangan memecahkan client saat ini.
5. Ingest: pada `APP_ENV != local`, `INGEST_API_KEY` kosong fail-closed. Local tetap perilaku lama. Configured behavior tetap `hmac.compare_digest`.
6. Ganti silent `except Exception: pass` di resolve alert dengan logger warning `exc_info=True`.
7. Update `.env.example` hanya placeholder/nama var; tidak ada secret nyata. Update auth docs/threat model minimal.
8. Regenerate OpenAPI hanya bila schema/header contract berubah, gunakan tooling repo. Jangan edit generated JSON manual.

TDD ACCEPTANCE
- RED tests membuktikan: production unset ingest ditolak; production unset operator ditolak; wrong operator ditolak; semua 4 endpoint memerlukan key; actor request palsu tidak masuk audit field; local compatibility tetap; alert failure logged.
- GREEN scoped tests pass. Pastikan test config tidak bocor lintas test.
- `python -m compileall` scoped pass; `git diff --check` scoped pass.
- Jangan jalankan global full suite selama frontend worker aktif.

ARTIFACT
Tulis `.loop/tasks/FIX-BE.result.md`:
STATUS: done|blocked
SKILLS LOADED: ...
FILES CHANGED: ...
SUMMARY: ...
RED EVIDENCE: exact tests + expected failures
GREEN EVIDENCE: exact commands + counts
CONTRACT NOTES: header/env/actor semantics
NOTES: setiap acceptance DONE atau SKIP+reason
Setelah simpan, akhiri turn.