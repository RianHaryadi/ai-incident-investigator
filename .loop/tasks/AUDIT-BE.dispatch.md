GOAL
Audit read-only arsitektur backend, pipeline incident, keamanan, migrasi, scheduler, dan kualitas implementasi pada working tree saat ini. Temukan fakta, risiko, dead code/wiring terputus, kontrak fail-open, serta prioritas berikutnya. Jangan implementasi.

PREREQUISITE
1. Muat skill Hermes `security-audit`, `implementation-completeness-check`, dan `systematic-debugging` lewat hermes-brain MCP (`hermes_skills_search` lalu `hermes_skill_get`) sebelum audit. Artefak wajib menyebut skill yang berhasil dimuat. Jika MCP tidak tersedia, catat jelas; ikuti prosedur inti di brief ini tanpa akses direktori luar repo.

OWNED READ SCOPE
- apps/api/**
- scripts/run_scheduler.py
- scripts/run_scenario.py
- infra/docker-compose.yml
- infra/docker/api.Dockerfile
- Makefile
- README.md bagian backend/runtime
- .loop/state.md sebagai riwayat, bukan bukti terkini

WRITE SCOPE
- Hanya `.loop/tasks/AUDIT-BE.result.md`.

FORBIDDEN
- Jangan edit source, test, config, docs lain.
- Jangan commit/stash/reset.
- Jangan migrasi atau mengubah DB.
- Jangan membuka/menampilkan `.env` atau secret.
- Jangan menjalankan full suite bersamaan dengan pane lain. Gate read-only ringan/scoped boleh; jangan Docker mutation.

AUDIT CHECKS
- Petakan alur ingest → telemetry persistence → detection/correlation → incident lifecycle → investigation/LLM → alert delivery.
- Buktikan tiap entrypoint punya caller/wiring produksi; definisi tanpa caller = belum selesai.
- Audit setiap endpoint ingest/mutasi: auth, constant-time comparison, default behavior, input limits, error handling.
- Audit scheduler registration, duplicate/idempotency semantics, transaction boundaries, best-effort alerting.
- Audit migration 0001–0004 vs models dan runtime expectations secara statis.
- Bedakan verified code evidence, inferred, unknown/live-only.
- Nilai apakah klaim `.loop/state.md` masih cocok dengan tree sekarang; jangan percaya self-report.

ACCEPTANCE
- Ringkasan arsitektur aktual.
- Daftar temuan P0/P1/P2 dengan `path:line`, impact, rekomendasi minimum.
- Daftar kekuatan yang benar-benar terbukti.
- Daftar unknown/runtime probes yang perlu dilakukan lead.
- Tidak ada source berubah.

ARTIFACT FORMAT
Tulis `.loop/tasks/AUDIT-BE.result.md`:
STATUS: done|blocked
SKILLS LOADED: ...
FILES CHANGED: hanya artifact
SUMMARY: ...
ARCHITECTURE: ...
FINDINGS: tabel severity/status/evidence/impact/minimum action
STRENGTHS: ...
RUNTIME PROBES: ...
EVIDENCE: perintah read-only dan hasil ringkas
NOTES: batas cakupan
Setelah menyimpan artefak, akhiri turn agar pane idle/done.