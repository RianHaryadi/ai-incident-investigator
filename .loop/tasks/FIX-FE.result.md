STATUS: done
SKILLS LOADED: `test-driven-development` (v1.1.0), `design-system-implementation` (v1.2.0), `systematic-debugging` (v1.1.0) — ketiga dimuat via hermes-brain MCP (`hermes_skills_search` → `hermes_skill_get`), semua `readiness_status: available`. TDD dijalankan RED→GREEN per behavior (tracer bullet, bukan test pile); design-system skill dipakai untuk menjaga konsistensi badge/status visual yang sudah ada (tidak ada restyle baru); systematic-debugging dipakai saat RED badge test awal secara vacuous pass — akar masalahnya report tidak dimuat sebelum tombol "View report" diklik.

FILES CHANGED:
- `apps/web/src/features/incidents/IncidentDetailPage.tsx` (gate badge human-review)
- `apps/web/src/features/incidents/IncidentDetailPage.test.tsx` (+4 test: badge running, acknowledge, resolve, error resolve)
- `apps/web/src/lib/api.ts` (koreksi komentar base URL — nginx proxy kini nyata)
- `apps/web/vite.config.ts` (default proxy :8010 → :8000)
- `infra/docker/web.Dockerfile` (COPY nginx.conf + komentar wiring)
- `infra/docker/nginx.conf` (baru: proxy `/api/` → `api:8000` + SPA fallback)
- `README.md` (story web/proxy, SDK single-file snippet, caveat BackgroundTasks)
- `.loop/tasks/FIX-FE.result.md` (artefak ini)
Tidak ada file lain yang disentuh. `apps/web/src/types/api.ts` dan `infra/docker/api.Dockerfile` sudah modified sebelum turn ini, tidak diubah. Tidak ada commit/stash/reset. Tidak ada `.env`/secret/DB/production yang dibuka.

SUMMARY: Batch hardening FE/deployment/demo dari AUDIT-REVIEW selesai. Image web kini mem-proxy `/api/` ke `api:8000` dengan SPA fallback; dev proxy default :8000; badge human-review hanya muncul saat report completed; test interaksi lifecycle + error path ditambahkan; README jujur soal SDK snippet single-file dan keterbatasan BackgroundTasks. 14 test web hijau, build hijau, secret grep dist nihil, nginx -t hijau dengan alias host `api`. Semua perubahan masih uncommitted.

RED EVIDENCE:
1. Badge running — `npx vitest run src/features/incidents/IncidentDetailPage.test.tsx -t 'human-review verdict'`:
   `Error: expect(element).not.toBeInTheDocument()` untuk "No human review required" saat report status `running` (setelah klik "View report" memuat RUNNING_REPORT). RED valid. Attempt pertama vacuous pass karena report belum dimuat — diperbaiki dengan klik "View report", bukan dengan melemahkan assertion.
2. Lifecycle interaction/error tests — ditulis sebelum perubahan status/badge; `IncidentDetailPage.tsx:299-321` sudah benar sehingga test hijau langsung. Ini membuktikan gap coverage awal (sebelumnya 4 test, tanpa Acknowledge/Resolve/error path), bukan bug implementasi; sesuai koreksi AUDIT-REVIEW #5 (P1→P2 risiko regresi).
3. nginx static probe sebelum config:
   - `test -f infra/docker/nginx.conf` → `RED: infra/docker/nginx.conf missing`
   - `grep -q 'proxy_pass.*api:8000' infra/docker/web.Dockerfile` → `RED: no proxy_pass in web image`
   - `grep -q 'try_files.*index.html' infra/docker/web.Dockerfile` → `RED: no SPA fallback`

GREEN EVIDENCE:
- `cd apps/web && npm test -- --run`: `Test Files 3 passed (3)`, `Tests 14 passed (14)` (baseline 10 → +4).
- `cd apps/web && npm run build`: `tsc --noEmit && vite build` exit 0, 30 modules, dist ≈285.66 kB JS + 21.13 kB CSS.
- `git diff --check -- apps/web/src apps/web/vite.config.ts infra/docker README.md`: `diff_check=OK` exit 0.
- Secret grep: `if grep -rlE 'LLM_API_KEY|sk-[A-Za-z0-9]{20,}' dist ...; then ... else echo SECRET_GREP_CLEAN` → `SECRET_GREP_CLEAN`.
- Badge test setelah fix: hijau dalam suite 14 test.
- Static probe setelah config: `location /api/ {`, `proxy_pass http://api:8000;`, `try_files $uri /index.html;` semua hadir di image (lihat DEPLOYMENT PROBE).

DEPLOYMENT PROBE:
- Docker available (`docker version --format` → 29.10.0).
- `docker build -f infra/docker/web.Dockerfile -t ai-incident-investigator-web:fix-fe .` → sukses, layer `COPY infra/docker/nginx.conf /etc/nginx/conf.d/default.conf` DONE.
- `docker run --rm --entrypoint sh ai-incident-investigator-web:fix-fe -c 'grep -E "location /api/|proxy_pass|try_files" /etc/nginx/conf.d/default.conf'` → ketiga baris hadir.
- `docker run --rm --add-host api:127.0.0.1 --entrypoint nginx ai-incident-investigator-web:fix-fe -t` → `configuration file /etc/nginx/nginx.conf syntax is ok` + `test is successful`.
- Catatan jujur: `docker run --entrypoint nginx ... -t` tanpa alias host gagal dengan `host not found in upstream "api"` — wajar, karena nama service hanya resolve di Compose network. Upaya `docker network create` ditolak classifier (shared Docker state), jadi probe memakai `--add-host api:127.0.0.1` (container-local, read-only terhadap shared state). Tidak ada probe HTTP live `curl <origin>/api/v1/services` dari container berjalan karena akan butuh service API + network; statusnya: SKIP (lihat NOTES).

NOTES (acceptance per item):
- 1. Production web image proxy `/api/` → `http://api:8000` + nginx config minimum + COPY: DONE (nginx.conf dibuat, Dockerfile COPY, nginx -t hijau).
- 1a. SPA fallback `try_files $uri /index.html`: DONE.
- 2. Dev proxy default `http://localhost:8000`: DONE (`vite.config.ts:8`), README diselaraskan.
- 3. Human-review badge hanya saat `status === "completed"`: DONE (RED test gagal → GREEN).
- 4. Interaction tests minimal (Acknowledge PATCH + status/badge; Resolve PATCH + status/badge; error path terlihat): DONE (3 test, konvensi fetchMock existing). Assert badge status dilakukan lewat hilangnya tombol aksi + pesan sukses; tidak ada query role banner yang rapuh.
- 5. README SDK single-file snippet: DONE. BackgroundTasks in-process stuck caveat: DONE. Web/proxy story jujur (image belum di-compose, butuh network `api`): DONE.
- 6. Tidak build SDK packaging/durable queue/UI baru: DONE (tidak ada file SDK yang disentuh).
- GREEN `npm test -- --run` + `npm run build`: DONE.
- Docker build image: DONE. `nginx -t` di image: DONE (dengan `--add-host api:127.0.0.1`).
- Secret grep dist: DONE, nihil.
- `git diff --check` scoped: DONE.
- SKIP: HTTP probe `curl <origin>/api/v1/services → 200` dari web image berjalan. Alasan: butuh menjalankan container + jaringan Compose bersama API; `docker network create` ditolak classifier. Bukti pengganti: `nginx -t` + config terverifikasi di image. Lead bisa menjalankan probe HTTP saat web service masuk Compose.
- SKIP: perubahan `infra/docker-compose.yml` (menambah service web). Sesuai instruksi "hindari bila tidak perlu" — image tetap standalone, README menjelaskan requirement network.
- Tidak ada full backend suite, tidak ada perubahan API/contracts/generated/types/docs/api.md/docs/threat-model.md/.env.example.
- Working tree tetap dirty dari pekerjaan sebelumnya; tidak ada commit.
