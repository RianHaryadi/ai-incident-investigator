# Loop State
Goal: MVP v0.1 "AI Incident Investigator" — demo service menghasilkan telemetry db_pool_exhaustion, detection deterministik membuat incident, evidence dikorelasi, LLM (mock) menghasilkan hipotesis tervalidasi, dashboard React menampilkan laporan. Semua jalan via Docker Compose.
Spec: docs/mvp-blueprint.md (cut-down: 1 skenario, 2 halaman, Playwright & skenario lain ditunda)
Max iterations per task: 3
Status: done

## Konvensi
- Backend & test di container: `docker compose run --rm api pytest`
- Python 3.12. Timestamp UTC. Endpoint `/api/v1` kecuali `/health/*`.
- Metrik dibekukan di `docs/metric-taxonomy.md` (`http_requests_total` = 1 point 1 increment, window SUM).
- Subagent: worker `opencode/deepseek-v4.1-flash-free`, reviewer `opencode/glm-5.3-flash-free`.
- Port 8000 host dipakai container lain → pakai `API_PORT` override, jangan matikan container orang lain.
- Jangan ada aksi production di loop ini.

## Tasks
- [x] T1 — Skeleton repo + contracts + compose(db,api) + health
- [x] T2 — DB models + alembic + ingest API (43 test)
- [x] T3 — Detection + evidence correlation (2 rule, partial unique index active fingerprint)
- [x] T3-fix — evidence cap via `RETURNING` (bukan rowcount), limit 30/30/5 ditegakkan, incidents_updated akurat
- [x] T4 — Scenario db_pool_exhaustion + ground truth terpisah (77 test)
- [x] T5 — Investigation engine + provider interface + mock + validasi
      acceptance: output Pydantic valid; evidence ID karangan -> gagal & tidak ada report sukses; max 3 hipotesis; insufficient_evidence; timeout/malformed JSON ditangani; rerun record baru; test tanpa API key; POST/GET investigations + GET /investigations/{id}; prompt budget & ground truth isolation diuji.
- [x] T6 — React dashboard (2 halaman)
      acceptance: `/incidents` (list+filter+pagination+loading/empty/error) dan `/incidents/:id` (evidence + Investigate + report inline); tipe dari OpenAPI; polling hanya saat queued/running; `npm run build` + `npm test` lulus; no secret di bundle.
- [x] T7 — Eval harness + docs
      acceptance: >=15 kasus held-out dengan varian pengganggu; top-1 accuracy, MRR, evidence validity, unsupported-claim rate; hasil machine-readable; jelas provider mana (mock = regression baseline, bukan klaim kualitas AI); README + threat model sesuai.
- [x] T8 — Final verification E2E
      owner: worker sesi 3
      acceptance: compose up --build -> migrate -> skenario -> incident -> investigate (mock) -> report valid -> web kebuka; rerun tidak duplicate; tanpa API key berbayar; no credential ter-commit; README akurat.

## Log
- plan: scope dipotong (1 skenario, 2 halaman, Playwright ditunda) atas persetujuan user.
- T1 iter1: PASS (compose config, build api, 4 pytest, web build+test).
- T2 iter1: PASS (43 pytest, migration kosong, partial accept, CHECK exactly-one via psql, readiness 200/503).
- T3 iter1: PASS (63 pytest, partial unique index di DDL, boundary 10%/0.90, idempotent, evidence isolation, threshold dari env).
- T4 iter1: worker menemukan bug T3 (rowcount=-1) -> T3-fix RETURNING; reviewer PASS gabungan (77 pytest, determinisme hash identik, cap 30/30/2 di DB, cleanup tanpa orphan, production guard, HTTP-only generation).
- T5 iter1 (sesi 2): verifier PASS — 90 pytest, migration 0003 fresh DB, endpoint live 202/report, fabricated evidence -> failed, malformed/timeout/insufficient handled, rerun record baru, no API key, ground truth isolation.
- T6 iter1: reviewer FAIL (4/10 web test gagal: DOM leak tanpa cleanup + query ambigu teks ganda) -> T6-fix worker tambah afterEach(cleanup) di setup.ts + within() scoping -> T6 iter2 reviewer PASS (10/10 test, build 0, grep secret kosong). Catatan: grep literal `sk-` kena substring "mask-type" React runtime (bukan secret).
- T7 iter1 (sesi 3): reviewer PASS — 11 test eval lulus, run_eval 18/18 kasus held-out (>=15) dengan distractor, metrik top1=0.333 MRR=0.361 evidence_validity=1.0 unsupported=0.222, hasil reproducible di eval/results/ (JSON+JSONL), anti-leakage (mock dipaksa, label di luar prompt), README+evaluation.md sebut mock = regression baseline, threat-model ada, secret scan nihil. Catatan: repo belum ada commit sama sekali (semua untracked).
- T8 iter1: worker E2E full (migrate 0001-0003 -> scenario -> 2 incident -> investigate mock 202/completed -> report Pydantic valid -> dashboard headless tampil), perbaiki README perintah host-only -> container. Reviewer PASS (verifikasi independen dari stack fresh, port 8010; idempotency created=0/unchanged; rerun eval metrik identik; 90+11+10 test lulus; secret nihil). Catatan non-blocking: pytest drop DB dev (sudah diberi warning di README); repo belum ada commit.

Status: done — T1..T8 semua PASS. Final verification dijalankan reviewer sebagai bagian T8.
