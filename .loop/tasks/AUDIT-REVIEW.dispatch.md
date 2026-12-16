GOAL
Review independen dua hasil audit proyek. Verifikasi temuan prioritas terhadap worktree; koreksi false positive, konflik, severity, dan susun keputusan lead. Jangan implementasi.

INPUT
- `.loop/tasks/AUDIT-BE.result.md`
- `.loop/tasks/AUDIT-FE.result.md`
- Worktree saat ini sebagai sumber kebenaran.

PREREQUISITE
Muat skill Hermes `requesting-code-review`, `security-audit`, dan `implementation-completeness-check` via hermes-brain MCP. Jika gagal, catat.

WRITE SCOPE
Hanya `.loop/tasks/AUDIT-REVIEW.result.md`.

FORBIDDEN
Jangan edit source/test/config/docs lain. Jangan commit/stash/reset. Jangan membuka `.env` atau secret. Jangan Docker/DB mutation. Jangan full test suite.

VERIFY
- Verifikasi langsung semua P1 dari kedua audit dengan `path:line`.
- Spot-check minimal 4 P2 berisiko tinggi.
- Rekonsiliasi konflik/mismatch antara audit backend/frontend.
- Cek klaim nginx proxy, SDK packaging, auth endpoint mutasi, ingest fail-open, UI lifecycle test, BackgroundTasks durability.
- Pastikan source tidak berubah akibat auditor selain artifact/bytecode ignored.
- Susun klasifikasi akhir: blocker sebelum production, wajib sebelum demo, cleanup nanti.
- Jangan menambah fitur spekulatif. Pilih minimum roadmap berurutan.

ARTIFACT
STATUS: done|blocked
SKILLS LOADED: ...
VERDICT: ...
CONFIRMED: tabel severity/evidence/decision
CORRECTIONS: ...
FINAL PRIORITY: urutan tindakan minimum
VERIFICATION PLAN: gate nyata setelah implementasi
TREE INTEGRITY: ...
Setelah simpan, akhiri turn.