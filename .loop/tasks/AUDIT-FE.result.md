STATUS: done
SKILLS LOADED: `implementation-completeness-check` (v0.1.0), `requesting-code-review` (v2.1.1) — keduanya berhasil dimuat lewat hermes-brain MCP (`hermes_skills_search` → `hermes_skill_get`). Prosedur inti keduanya dipakai: verifikasi wiring (cari pemanggil/symbol), bedakan code presence vs verified, gate read-only, dan jangan anggap typecheck sebagai bukti UX.
FILES CHANGED: hanya `.loop/tasks/AUDIT-FE.result.md`. Tidak ada source/test/generated/config/docs lain yang diubah. Tidak ada commit/stash/reset.

SUMMARY: Produk saat ini = **MVP demo / internal tool**, bukan siap produksi. Backend + kontrak + dashboard read/lifecyclekyu sudah konsisten dan teruji statis, tetapi image web produksi tidak punya proxy API, SDK "packages" belum bisa di-install, lifecycle action belum punya test interaksi UI, dan investigasi berjalan in-process. Klaim "T1–T8 selesai / E2E terverifikasi" di README adalah klaim historis loop, bukan bukti live pada audit ini.

USER JOURNEY:
1. Setup: `cp .env.example .env` → Compose `up db` → `alembic upgrade head` → `up --build` (README.md:30-38). API `:8000`, Vite `:5173` dengan proxy `/api` (default `:8010`, override `VITE_PROXY_API_URL`) — README.md:45-76, apps/web/vite.config.ts:8-9.
2. Kirim telemetry: **bukan lewat UI**. curl / `scripts/run_scenario.py` / client SDK (README.md:83-150). Dashboard tidak punya route ingest/deploy/detection (apps/web/src/app/AppRoutes.tsx:24-35).
3. Detection: `POST /api/v1/detection/run` atau scheduler profil Compose (README.md:172-193, infra/docker-compose.yml:51-66). Incident muncul di `/incidents` setelah refresh (filter status/severity/service + pagination).
4. Lihat incident → `/incidents/:id`: facts, tombol Investigate / Acknowledge / Resolve, history investigasi, report + evidence (IncidentDetailPage.tsx:367-475). Polling 2 detik hanya saat `queued`/`running`, stop saat terminal, cleanup saat unmount/tab hidden (IncidentDetailPage.tsx:164-223).
5. Terima laporan: report inline di dashboard (validated hypotheses + evidence citations) dan/atau notifikasi best-effort Telegram/webhook (README.md:195-211). Tanpa alert config, laporan hanya di dashboard/API.

FINDINGS:

| Severity | Status | Evidence | Impact | Minimum action |
|---|---|---|---|---|
| P1 | Open | `apps/web/src/lib/api.ts:26` klaim "nginx does the same in the production web image"; `infra/docker/web.Dockerfile:12-14` hanya `COPY dist` ke nginx tanpa file konfigurasi; `infra/docker-compose.yml` tidak punya service `web` | Image web produksi/demo tidak mem-proxy `/api`; request `/api/v1/...` ke origin nginx akan 404. Klaim docs menyesatkan. | Tambah `nginx.conf` dengan `location /api/ { proxy_pass http://api:8000; }` ke image, atau hapus klaim proxy dan wajibkan `VITE_API_BASE_URL` absolut saat build. |
| P1 | Open | `packages/investigator-client-py/investigator_client.py` satu file, tidak ada `pyproject.toml`/`setup.py`/package dir; `packages/investigator-client-ts/investigator.ts` satu file, tidak ada `package.json`/tsconfig/build/exports; README.md:130-150 menyebut "client packages" dan import `from investigator_client` / `import ... from "./investigator"` | Integrator tidak bisa `pip install` / `npm i`; import Python gagal kecuali direktori dimasukkan `PYTHONPATH`; TS hanya bisa dipakai dengan copy file. | Tambah `pyproject.toml` + package dir untuk Python dan `package.json` + build/exports untuk TS — **atau** ubah README menjadi "single-file snippet, salin ke aplikasi", sesuai desain ponytail. |
| P1 | Open | `IncidentDetailPage.tsx:299-321` mengimplementasikan `handleAcknowledge`/`handleResolve`, tetapi `IncidentDetailPage.test.tsx` hanya 4 test (render report, polling, 409, unmount) — tidak ada test klik Acknowledge/Resolve; `App.test.tsx` hanya 404 | Tombol lifecycle utama tidak punya bukti interaksi/UX; regresi status update tidak terdeteksi. Typecheck tidak membuktikan button behavior. | Tambah 2 test: klik Acknowledge/Resolve → assert PATCH URL + status badge berubah; 1 test error path. |
| P2 | Open | `apps/api/app/api/v1/endpoints/investigations.py:42-49` memakai FastAPI `BackgroundTasks` (in-process); README.md:252 menyebut "worker latar" tanpa caveat | Investigation `queued`/`running` bisa stuck selamanya bila API restart; dashboard akan polling tanpa akhir. | Dokumentasikan batasan atau pindahkan ke durable queue/worker; minimal tambah timeout/recovery pada status. |
| P2 | Open | `packages/investigator-client-ts/investigator.ts:28-41` tidak mengecek `response.ok`; `investigator_client.py:84-85` swallow semua `Exception` tanpa log | 401 `INGEST_API_KEY_*`, 413, 422, atau URL salah tidak terlihat. Best-effort sesuai desain, tapi observability nol. | Tambah `console.warn`/`logging.warning` saat non-2xx / exception, tetap tanpa throw. |
| P2 | Open | `IncidentDetailPage.tsx:583-587` badge "No human review required" dirender untuk semua `report` termasuk status `running` (RUNNING_INVESTIGATION di test punya `requires_human_review:false`) | Kesimpulan tampak final padahal investigasi belum selesai. | Tampilkan badge human-review hanya saat `report.status === "completed"`. |
| P2 | Open | `apps/web/vite.config.ts:8-9` default proxy `:8010`; `.env.example:4` dan README.md:45 default API `:8000`; README.md:64-73 butuh override manual | Setup pemula: dashboard kosong/error sampai set `VITE_PROXY_API_URL`. | Samakan default proxy ke `:8000`, atau satu baris instruksi di README sebelum `npm run dev`. |
| P2 | Open | `apps/web/src/app/AppRoutes.tsx:24-35` hanya `/incidents` + detail; telemetry/detection/deploy hanya curl/SDK/script (README.md:83-193) | Journey "kirim telemetry → lihat incident" tidak bisa dari UI; cocok untuk internal demo, bukan self-service product. | Nyatakan eksplisit di README: console bersifat read/lifecycle-only; ingest via curl/SDK. |
| P2 | Open | README.md:8-18 "T1–T8 selesai … E2E terverifikasi"; `.loop/state.md:24-34` mencatat PASS dari iterasi sebelumnya | Audit ini tidak menjalankan E2E live; klaim dibaca sebagai fakta terkini padahal historis. | Cantumkan tanggal/versi bukti atau tandai sebagai "terverifikasi pada iterasi loop", bukan status live. |
| P2 | Open | `docs/threat-model.md` / README.md:80,117-128: ingest auth default OFF dan lifecycle endpoint tanpa auth (lihat juga `IncidentActionIn.description` di `openapi.json:340`: "No auth yet.") | Siap dipakai? Tidak: siapa pun yang bisa mencapai API bisa ack/resolve dan kirim telemetry saat key kosong. | Sebelum ekspos: set `INGEST_API_KEY`, dan dokumentasikan/terapkan auth untuk endpoint lifecycle. |

STRENGTHS:
- Generated contract bersih: regenerasi `openapi-typescript` dari `packages/contracts/openapi/openapi.json` menghasilkan `apps/web/src/types/api.ts` identik (diff 0 baris) — tidak ada generated drift.
- Semua 13 path OpenAPI ter-wiring di `apps/api/app/api/v1/router.py:14-20`; path/method yang dipanggil frontend (`api.ts:169-252`) persis cocok dengan OpenAPI (termasuk `service_id`, `limit`, `offset`, `IncidentActionIn` actor/note).
- Error envelope frontend (`api.ts:35-41,123-133`) cocok dengan `_error_response` di `apps/api/app/main.py:23-38` (code/message/request_id).
- Polling investigasi matang: in-flight guard, stop saat terminal, cleanup timer/listener, abaikan error abort, 409 `INVESTIGATION_IN_PROGRESS` diperlakukan sebagai status (IncidentDetailPage.tsx:164-282; test:198-332).
- Test UI ada dan relevan: 5 test list (render/empty/error-retry/pagination/filter) + 4 test detail + 1 route test; Testing Library terpasang (`apps/web/package.json:20-22`) — bukan sekadar typecheck.
- SDK stdlib-only, env-driven, timeout, best-effort tanpa throw, dukung `X-Ingest-Key`, dan tidak menyimpan secret di frontend bundle (TS memakai `process.env` server-side sesuai README.md:143-153).
- Footer UI jujur: provider default mock = regression baseline, bukan klaim kualitas AI (`Layout.tsx:36-40`).

LIVE PROBES (untuk lead; tidak dijalankan pada audit read-only ini):
1. `docker compose -f infra/docker-compose.yml up --build` + `cd apps/web && VITE_PROXY_API_URL=http://localhost:8000 npm run dev`, lalu jalankan `scripts/run_scenario` + detection, buka `/incidents`, refresh, klik Investigate → tunggu report.
2. Build `infra/docker/web.Dockerfile`, serve image, `curl <origin>/api/v1/services` — dugaan 404 (proxy缺失). Jika 200, koreksi temuan P1 pertama.
3. Dari clean interpreter tanpa `PYTHONPATH`: `python -c "import investigator_client"` — dugaan ModuleNotFoundError. Dari clean project: `npm i ./packages/investigator-client-ts` — dugaan gagal (no package.json).
4. Browser/UX: klik Acknowledge dan Resolve, lalu verifikasi badge status + body PATCH; klik citation evidence saat report aktif.
5. Restart API saat investigation `queued`/`running`, lalu buka detail — cek apakah status stuck (validasi P2 BackgroundTasks).
6. Set `INGEST_API_KEY`, coba SDK Python/TS tanpa header → 401; verifikasi client mengirim header otomatis.

EVIDENCE (perintah read-only + hasil ringkas):
- `git status --short`: 34 modified, 10 untracked (termasuk SDK packages, alerting, migration 0004) — kerjaan uncommitted tetap menjadi bagian dari jawaban.
- `find apps/web packages/contracts packages/investigator-client-py packages/investigator-client-ts docs -type f`: 39 file; SDK masing-masing hanya 1 file; `apps/web/src/features/investigations|telemetry|hooks` hanya `.gitkeep` (tidak ada implementasi).
- `git diff --stat HEAD -- README.md docs apps/web packages/contracts .env.example`: 8 file berubah, +1518/-51; `apps/web/src/types/api.ts` +383, `openapi.json` +835.
- `npx openapi-typescript ../../packages/contracts/openapi/openapi.json -o /tmp/api.ts.regen` lalu `diff -u apps/web/src/types/api.ts /tmp/api.ts.regen`: exit 0, 0 baris diff.
- Python `json.load` OpenAPI: 13 path/operasi; 36 schema; semua schema yang direferensikan frontend ada; `IncidentActionIn` = actor (default "operator") + optional note.
- `Read` pada file-file web, SDK, docs, compose, Dockerfile seperti dikutip di tabel; `.env.example` hanya dibaca untuk nama variabel, tidak ada `.env` / secret yang dibuka.
- Gate `npx tsc --noEmit`, `npm test -- --run`, `git diff --check` tidak berhasil dijalankan karena classifier perintah Bash Timeout berulang; tidak diklaim sebagai hasil. Temuan UX di atas murni dari inspeksi kode + test yang ada, bukan dari eksekusi gate.
- Dua subagent pendukung (SDK & docs) dihentikan setelah ~38 menit tanpa hasil karena classifier Bash yang sama; cakupan SDK/docs pada artefak ini dikerjakan langsung dengan `Read`, bukan dari subagent.

NOTES:
- Cakupan tulis hanya artefak ini. File di luar owned scope (`apps/api/**`, `infra/**`, `scripts/**`) dibaca secukupnya hanya untuk memverifikasi wiring/klaim, tidak diubah.
- `.loop/state.md` diperlakukan sebagai riwayat, bukan bukti terkini; angka test_PASS di sana tidak diulang sebagai hasil audit ini.
- Tidak ada live browser/live API probe; status "siap dipakai" dinilai dari wiring + test statis + konfigurasi, bukan dari demo langsung.
- Rekomendasi prioritas: (1) perbaiki proxy image web / buat jelas deployment story, (2) kemas SDK atau koreksi docs, (3) tambah test Acknowledge/Resolve, (4) putuskan durasi worker investigasi sebelum ekspos.
