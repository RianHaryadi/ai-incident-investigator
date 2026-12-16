GOAL
Implement batch frontend/deployment/demo hardening dari `.loop/tasks/AUDIT-REVIEW.result.md` memakai strict TDD. Jangan ulang audit.

SKILLS FIRST
Muat via hermes-brain MCP: `test-driven-development`, `design-system-implementation`, `systematic-debugging`. Artifact wajib mencantumkan skill. Ikuti RED→GREEN per behavior.

OWNED FILES
- apps/web/src/features/incidents/IncidentDetailPage.tsx
- apps/web/src/features/incidents/IncidentDetailPage.test.tsx
- apps/web/src/lib/api.ts hanya koreksi komentar/behavior base URL yang relevan
- apps/web/vite.config.ts
- infra/docker/web.Dockerfile
- file nginx config baru di infra/docker/ bila dipakai
- infra/docker-compose.yml hanya bila perlu wiring service web; hindari bila tidak perlu
- README.md bagian web/proxy/SDK/background worker
- packages/investigator-client-py/README atau TS README hanya bila existing; jangan package SDK
- `.loop/tasks/FIX-FE.result.md`

FORBIDDEN
- Semua apps/api/**, `.env.example`, contracts OpenAPI/types generated, docs/api.md, docs/threat-model.md.
- Jangan commit/stash/reset seluruh tree.
- Jangan membaca `.env`/secret, production, DB.
- Jangan full backend suite.

AUTHORITATIVE CONTRACT
1. Production web image harus proxy `/api/` ke `http://api:8000`; tambah nginx config minimum dan COPY ke image. Pertahankan SPA fallback `try_files $uri /index.html`.
2. Dev proxy default harus `http://localhost:8000`.
3. Human-review badge hanya tampil saat report `status === "completed"`; jangan tampil saat queued/running/failed.
4. Tambahkan interaction tests minimal: Acknowledge click mengirim PATCH benar dan badge/status berubah; Resolve sama; satu error path terlihat ke user. Gunakan existing test conventions.
5. README: SDK Python/TS adalah single-file snippets yang disalin, bukan installable packages. Jelaskan in-process BackgroundTasks dapat stuck saat restart sebagai MVP limitation. Koreksi story web proxy secara jujur.
6. Jangan membangun SDK packaging, durable queue, fitur UI baru.

TDD ACCEPTANCE
- RED: badge-running test gagal sebelum fix; lifecycle interaction/error tests gagal atau membuktikan gap; nginx static config check/probe red-capable sebelum config.
- GREEN: `npm test -- --run` pass; `npm run build` pass.
- Build web Docker image bila environment memungkinkan; probe config (`nginx -t` di image atau inspect copied config) dan laporkan nyata. Jangan mengeklaim bila tidak dijalankan.
- Secret grep dist untuk `LLM_API_KEY|sk-[A-Za-z0-9]{20,}` nihil.
- `git diff --check` scoped pass.

ARTIFACT
Tulis `.loop/tasks/FIX-FE.result.md`:
STATUS: done|blocked
SKILLS LOADED: ...
FILES CHANGED: ...
SUMMARY: ...
RED EVIDENCE: exact tests/probes + failures
GREEN EVIDENCE: exact commands + counts
DEPLOYMENT PROBE: ...
NOTES: setiap acceptance DONE atau SKIP+reason
Setelah simpan, akhiri turn.