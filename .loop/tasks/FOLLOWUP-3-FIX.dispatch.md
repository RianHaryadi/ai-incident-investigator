FOLLOWUP poin 3 — selesaikan gate dan commit

Read `.loop/tasks/FOLLOWUP-3.result.md`. Code dead-man sudah landed, focused 27 passed, build green. Jangan ulang implementasi.

WAJIB load `systematic-debugging` dan `test-driven-development` first.

Owned product files tetap:
- scripts/run_smoke.py
- apps/api/tests/test_smoke_runner.py
- infra/docker-compose.prod.yml
- .env.example
- test fixture/infrastructure file HANYA jika root cause order-dependent full-suite terbukti di sana dan fix generik minimum, dengan regression test.
- .loop/tasks/FOLLOWUP-3-FIX.result.md

Goal:
1. Reproduce full-suite order-dependent DB contamination from result. Diagnose root cause via failing test alone vs ordered subset/full suite. Jangan hapus/reset Docker volume, jangan ubah assertion untuk menutupi leak.
2. Fix root cause minimum bila repo test isolation broken. Bila clean rerun passes without change, record exact green run; do not invent fix.
3. Run focused dead-man 27 tests, `make test` sampai one real full green run, then `make build`.
4. Commit exact poin-3 paths plus any proven generic fixture fix. Never stage `.loop/*` or unrelated dirty files. Commit message `feat: add smoke runner dead-man ping`.
5. No push/deploy/external HTTP.

Artifact first line STATUS: done|blocked; sections ROOT CAUSE / FILES CHANGED / COMMIT / TESTS / NOTES. Exact counts. Print REPORT_READY and end.