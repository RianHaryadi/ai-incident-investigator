# FIX-REVIEW — Review independen FIX-BE + FIX-FE & integrasi lintas paket

STATUS: done
SKILLS LOADED: `requesting-code-review` (v2.1.1), `security-audit` (v1.1.0), `implementation-completeness-check` (v0.1.0) — dimuat via hermes-brain MCP pada sesi ini (sebelum kegagalan provider), semua `readiness_status: available`.

VERDICT: FAIL

DECISIVE ISSUES:

1. **P1 — Browser tidak punya mekanisme mengirim `X-Operator-Key`; seluruh lifecycle UI mati di produksi non-local.**
   - Evidence: `apps/web/src/lib/api.ts:111-119` — `fetch` hanya mengirim `Accept`/`Content-Type`; grep `X-Operator-Key` di `apps/web/src` dan `vite.config.ts` → tidak ada (hanya kemunculan di komentar schema `types/api.ts:392` yang adalah `actor` default, bukan header). `apps/api/app/api/v1/deps.py:95-104,107-124` — saat `APP_ENV != local` dan key kosong → 503; saat key configured namun header missing → 401. Endpoint yang dipanggil UI: `api.ts:199-232` `acknowledgeIncident`/`resolveIncident`/`startInvestigation`; dipakai di `IncidentDetailPage.tsx:235,303,315,447-475`. `infra/docker/nginx.conf:8-14` hanya meneruskan header standar (`Host`, `X-Real-IP`, `X-Forwarded-*`) — tidak menyuntik `X-Operator-Key`.
   - Impact: Di `APP_ENV=local` UI masih hijau (auth fail-open, `deps.py:105`). Begitu部署 ke staging/produksi dengan `APP_ENV` non-local (kontrak fail-closed yang JUSTU diimplementasikan FIX-BE), klik Acknowledge/Resolve/Investigate → 401/503. Demo produksi tidak bisa memakai endpoint operator sama sekali. Ini bukan bug kecil: ini kegagalan tujuan integrasi review.
   - Minimum fix (tanpa secret di frontend): nginx menyuntik header server-side — `proxy_set_header X-Operator-Key "${OPERATOR_API_KEY}"` dengan `envsubst` pada startup container (standard nginx entrypoint `/etc/nginx/templates/*.template`), atau reverse proxy lain yang menyimpan key. JANGAN taruh kredensial di `VITE_*`/bundle/build-time; `api.ts` tidak boleh mengirim kunci. Pastikan header client `X-Operator-Key` DITIMPA nginx (`proxy_set_header` menimpa), bukan digabung, agar spoof dari browser tidak bisa menebak kunci. Perlu expose hanya di jalur proxy; API direct `:8000` tetap memerlukan kunci (lihat #2).

2. **P1 — Scheduler / script detection tidak mengirim `X-Operator-Key`; detection otomatis mati di produksi non-local.**
   - Evidence: `scripts/run_scheduler.py:22-29` POST `/api/v1/detection/run` dengan header `Content-Type` saja; `scripts/run_detection.py:84` dan `scripts/run_scenario.py:547,555-578` sama (hanya `X-Ingest-Key` untuk ingest, tidak ada operator header). Endpoint kini memakai `Depends(enforce_operator_auth)` (`endpoints/detection.py:31`). Compose `infra/docker-compose.yml:58-66` scheduler memanggil API via jaringan internal dengan `SCHEDULER_API_URL`.
   - Impact:Detection berjalan di local (`APP_ENV` default `local`, `config.py:24`), tetapi di produksi non-local scheduler menerima 401/503 terus-menerus — incident berhenti terdeteksi. `scripts/run_scenario.py` (digunakan README untuk demo) juga gagal pada langkah detection.
   - Minimum fix: satu sumber kredensial operator untuk internal callers — scheduler/scenario mengirim `X-Operator-Key` dari env (`OPERATOR_API_KEY`) via `urllib.request.Request(headers={...})`, atau (lebih rapi) endpoint internal detection dibedakan dari operator公开 endpoint (mis. network-scoped `/internal/detection/run`, bukan auth yang sama). Jangan hardcode.

3. **P2 — API tetap di-publish langsung `:8000`, sehingga nginx bukan satu-satunya pintu; kunci operator harus tetap di enforcement endpoint (sudah benar), tetapi story "proxy saja cukup" tidak benar.**
   - Evidence: `infra/docker-compose.yml:47-49` `ports: ${API_PORT:-8000}:8000`; web image tidak masuk compose (`FIX-FE.result.md:54`).
   - Impact: Even after nginx injects header, anyone reaching `:8000` directly still needs key — auth ada di handler (`deps.py:83-125`), jadi TIDAK ada bypass auth. Namun deeply: browser yang tahu alamat API langsung tidak bisa memanggil mutasi tanpa kunci → konsistensi UI bergantung pada proxy. Minimum fix: di produksi, jangan publish API port / batasi ke localhost, atau pastikan kontrak "UI hanya lewat proxy" didokumentasikan.

VERIFICATION (acceptance yang lolos):

- BE auth 4 endpoint: `deps.py:83-125` `hmac.compare_digest`, header-only, constant-time; `endpoints/detection.py:31`, `incidents.py:83,106`, `investigations.py:53` memakai `Depends(enforce_operator_auth)` — CONFIRMED via file:line.
- Fail-closed ingest & operator non-local: `deps.py:51-61,95-104` 503 `*_NOT_CONFIGURED`; local `deps.py:61,105` backward-compatible; test `test_operator_auth.py:37-49,75-85,208-211` — CONFIRMED.
- Actor spoof: `services/incidents.py:107,133`, `deps.py:105,125` actor dari `settings.operator_actor`; test `test_operator_auth.py:175-205` memaksa `actor="trusted-operator"` dan menolak `"forged-actor"` di DB — CONFIRMED (test HTTP `:135-173` hanya cek status, tapi test service-level mengunci field audit).
- Alert silent-failure: `services/incidents.py:155` `logger.warning(..., exc_info=True)`; test `test_operator_auth.py:214-258` — CONFIRMED.
- Config isolation test: `test_operator_auth.py:25-34` fixture autouse monkeypatch `app_env`/keys per test — CONFIRMED (tidak membaca `.env`).
- RED valid: `FIX-BE.result.md:9-13` menunjukkan 13 errors valid (field belum ada) → 10 failed/3 passed perilaku; FIX-FE badge RED vacuous pass diperbaiki dengan klik "View report" (`FIX-FE.result.md:18-20`) — CONFIRMED dari catatan, test file tidak dijalankan ulang di review ini (lihat COVERAGE LIMITS).
- FE badge: `IncidentDetailPage.tsx:583-587` badge dirender hanya saat `report` ada; FIX-FE menyatakan gate `status === "completed"` — tidak diverifikasi ulang baris gate karena file dibaca sebagian; lihat COVERAGE LIMITS.
- FE test lifecycle: `IncidentDetailPage.test.tsx:396-470` 3 test (ack, resolve, error) dengan fetchMock yang TIDAK memeriksa/mengirim `X-Operator-Key` — ini **green palsu** terhadap kontrak auth baru (lihat DECISIVE #1). Test membuktikan wiring UI→api.ts, bukan keberhasilan di produksi.
- nginx: `infra/docker/nginx.conf:8-18` proxy `/api/` → `api:8000`, `try_files $uri /index.html` fallback, header standar diteruskan; `web.Dockerfile:15` COPY config; `nginx -t` hijau dengan `--add-host api:127.0.0.1` (`FIX-FE.result.md:38`) — CONFIRMED statis. Service discovery `api` hanya resolve di compose network; web image belum di-compose.
- OpenAPI/types drift: `packages/contracts/openapi/openapi.json` berisi 401/503 descriptions menyebut `X-Operator-Key` (lines 1504,1776,1910,2010) TETAPI tidak ada `securitySchemes`/`parameters` yang mendeklarasikan header sebagai parameter kontrak; `apps/web/src/types/api.ts:388-396` masih berisi deskripsi lama "No auth yet." untuk `IncidentActionIn`. Drift nyata tapi bersifat dokumentasi (tidak memblokir runtime). FC regen OpenAPI tanpa FE regen types sesuai instruksi — mismatch aktual = deskripsi stale + tidak ada deklarasi header di kontrak.
- Secret logging/echo: grep `X-Operator-Key`, `operator_api_key`, `OPERATOR_API_KEY` di web/src, SDK, scripts → nihil; `deps.py` hanya log "missing/invalid/no key configured" tanpa nilai — CONFIRMED. Error semantics 401 (missing/wrong) vs 503 (unset non-local) benar.

COVERAGE LIMITS:

- Tidak menjalankan ulang test (dilarang full suite; scoped test sudah dijalankan worker). RED/GREEN dan angka 70 passed / 14 passed mengandalkan artifact worker.
- Tidak ada probe HTTP live nginx→API (worker skip; review juga skip — butuh Docker/network mutation).
- Tidak membaca `.env` / nilai secret; tidak ada DB/produksi mutation.
- `IncidentDetailPage.tsx` gate badge human-review tidak dibaca ulang barisnya di review ini (percayaartifactId FIX-FE + test).
- Tidak memverifikasi apakah `run_scenario.py` benar-benar dipanggil pada langkah detection dengan auth (diasumsikan dari grep header yang hanya `X-Ingest-Key`).

REQUIRED FOLLOW-UP:

- Owned files: `infra/docker/nginx.conf` + template/envsubst entrypoint di `infra/docker/web.Dockerfile` (suntik `X-Operator-Key` server-side, timpa header client); `scripts/run_scheduler.py`, `scripts/run_detection.py`, `scripts/run_scenario.py` (kirim header dari env untuk internal detection); `apps/web/src/lib/api.ts` + `IncidentDetailPage.test.tsx` (jangan tambah secret di client; tambah test yang menyatakan TIDAK ada `X-Operator-Key` di request browser); `packages/contracts/openapi/openapi.json` (deklarasi header parameter/security scheme) dan regenerate `apps/web/src/types/api.ts` bila diizinkan; `README.md` (story auth produksi).
- Gates: `cd apps/web && npm test -- --run && npm run build`; scoped backend `pytest tests/test_operator_auth.py tests/test_ingest_auth.py`; `docker build web image` + `nginx -t`; probe HTTP nyata `curl <origin>/api/v1/...` dengan header disuntik nginx; test scheduler/scenario di `APP_ENV=production` dengan key configured → detection 200.

TREE INTEGRITY: `git status --short` → 40 modified + 12 untracked; bertambah dari 44 entri sebelumnya sesuai perubahan worker (`test_operator_auth.py`, `nginx.conf`, dll). Review hanya menulis `.loop/tasks/FIX-REVIEW.result.md`. Tidak ada commit/stash/reset, `.env`/secret dibuka, Docker/DB mutation, atau full test suite.
