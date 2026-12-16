GOAL
Review independen hasil FIX-BE + FIX-FE dan integrasi lintas paket. Fokus keamanan serta apakah UI production masih dapat memakai endpoint operator setelah auth baru. Jangan implementasi.

INPUT
- `.loop/tasks/FIX-BE.result.md`
- `.loop/tasks/FIX-FE.result.md`
- `.loop/tasks/AUDIT-REVIEW.result.md`
- Worktree sekarang sumber kebenaran.

SKILLS FIRST
Muat `requesting-code-review`, `security-audit`, `implementation-completeness-check` via hermes-brain MCP.

WRITE SCOPE
Hanya `.loop/tasks/FIX-REVIEW.result.md`.

FORBIDDEN
Jangan edit source/test/config/docs. Jangan commit/stash/reset. Jangan buka `.env`/secret. Jangan DB/prod mutation. Jangan full test suite dulu.

REVIEW
1. Verifikasi semua acceptance backend dan frontend dengan path:line.
2. Audit cross-package contract baru: bagaimana browser mengirim `X-Operator-Key`? Jangan menyarankan secret build-time/frontend. Pastikan API direct exposure tidak membypass proxy.
3. Tentukan apakah perubahan auth mematahkan Acknowledge/Resolve/Investigate/detection dari UI/scripts/scheduler/scenario. Trace setiap production caller.
4. Verifikasi OpenAPI/types drift: worker BE regen OpenAPI tetapi FE dilarang regenerate types; nilai mismatch aktual.
5. Audit nginx: header forwarding/injection, service discovery, API exposure, SPA fallback, health/runtime viability.
6. Review tests: RED valid, config isolation, actor spoof prevention, UI interaction tests apakah mock mengabaikan auth sehingga memberi green palsu.
7. Spot-check no secret logging/echo; error semantics 401/503; local/nonlocal policy.
8. Stop pada decisive integration FAIL; tulis yang belum direview di COVERAGE LIMITS.

ARTIFACT
STATUS: done|blocked
SKILLS LOADED: ...
VERDICT: PASS|FAIL
DECISIVE ISSUES: severity, path:line, impact, minimum fix
VERIFIED: ...
COVERAGE LIMITS: ...
REQUIRED FOLLOW-UP: exact owned files/tests/gates
TREE INTEGRITY: ...
Setelah simpan, akhiri turn.