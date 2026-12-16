GOAL
Audit read-only product flow, frontend, OpenAPI/contracts, client SDK, dokumentasi, dan kesiapan pengguna pada working tree saat ini. Temukan mismatch, UX gap, dead integration, generated drift, serta prioritas berikutnya. Jangan implementasi.

PREREQUISITE
1. Muat skill Hermes `implementation-completeness-check` dan `requesting-code-review` lewat hermes-brain MCP (`hermes_skills_search` lalu `hermes_skill_get`) sebelum audit. Artefak wajib menyebut skill yang berhasil dimuat. Jika MCP tidak tersedia, catat jelas; ikuti prosedur inti di brief ini tanpa akses direktori luar repo.

OWNED READ SCOPE
- apps/web/**
- packages/contracts/**
- packages/investigator-client-py/**
- packages/investigator-client-ts/**
- docs/**
- README.md
- .env.example hanya nama variabel, jangan nilai secret
- .loop/state.md sebagai riwayat, bukan bukti terkini

WRITE SCOPE
- Hanya `.loop/tasks/AUDIT-FE.result.md`.

FORBIDDEN
- Jangan edit source, test, generated files, config, docs lain.
- Jangan commit/stash/reset.
- Jangan membuka/menampilkan `.env` atau secret.
- Jangan menjalankan full suite bersamaan dengan pane lain. Gate host scoped/read-only boleh bila murah.

AUDIT CHECKS
- Petakan user journey: setup → kirim telemetry → lihat incident → acknowledge/resolve/investigate → menerima laporan.
- Cocokkan frontend calls/types dengan OpenAPI dan endpoint yang didokumentasikan.
- Periksa generated contract drift secara statis; bedakan generated presence vs actual wiring.
- Audit SDK Python/TS: packaging/importability, env config, timeouts, validation, best-effort semantics, server-only secret safety.
- Periksa setiap UI feature punya render/interaction test relevan; typecheck bukan UX proof.
- Identifikasi klaim docs yang tidak terbukti atau setup yang membingungkan.
- Nilai apakah produk saat ini MVP demo, internal tool, atau siap dipakai; buktikan.

ACCEPTANCE
- Ringkasan product architecture/journey aktual.
- Daftar temuan P0/P1/P2 dengan `path:line`, impact, rekomendasi minimum.
- Daftar kekuatan terbukti.
- Daftar unknown/browser/live probes untuk lead.
- Tidak ada source berubah.

ARTIFACT FORMAT
Tulis `.loop/tasks/AUDIT-FE.result.md`:
STATUS: done|blocked
SKILLS LOADED: ...
FILES CHANGED: hanya artifact
SUMMARY: ...
USER JOURNEY: ...
FINDINGS: tabel severity/status/evidence/impact/minimum action
STRENGTHS: ...
LIVE PROBES: ...
EVIDENCE: perintah read-only dan hasil ringkas
NOTES: batas cakupan
Setelah menyimpan artefak, akhiri turn agar pane idle/done.