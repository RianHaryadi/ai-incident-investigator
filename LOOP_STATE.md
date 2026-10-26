# Goal
Selesaikan MVP v0.1 "AI Incident Investigator" sampai bisa didemokan: investigation engine + mock provider tervalidasi (T5), dashboard React 2 halaman (T6), eval harness + docs (T7), dan verifikasi E2E via Docker Compose (T8). T1–T4 sudah PASS (lihat `.loop/state.md`).

# Acceptance checks (runnable / objectively checkable)
- [x] A1 `docker compose -f infra/docker-compose.yml build api` lalu `run --rm api pytest -q` exit 0 (seluruh backend test, termasuk T5).
- [x] A2 T5 API: `POST /api/v1/incidents/{id}/investigations`, `GET /api/v1/investigations/{id}`, `GET /api/v1/incidents/{id}/investigations` ada dan mengembalikan report Pydantic valid (max 3 hipotesis, confidence 0..1).
- [x] A3 T5 guard: evidence ID karangan -> investigation `failed` dan tidak ada report sukses; evidence kurang -> `insufficient_evidence`; timeout & malformed JSON provider -> `failed` dengan error_code, tanpa 500.
- [x] A4 T5 determinisme/audit: rerun investigation membuat record baru (bukan menimpa); jalan tanpa `LLM_API_KEY` (mock); prompt tidak memuat ground truth/`database_connection_pool_exhaustion`.
- [x] A5 `cd apps/web && npm run build` exit 0 dan `npm test -- --run` exit 0; halaman `/incidents` (list, filter, pagination, loading/empty/error) dan `/incidents/:id` (evidence, tombol Investigate, report inline).
- [x] A6 Polling hanya saat investigation `queued`/`running`; tidak ada secret/API key di bundle (verifikasi: `grep -rE "LLM_API_KEY|sk-[A-Za-z0-9]{10,}" apps/web/dist` kosong; literal `sk-` hanya match substring CSS "mask-type" React runtime, bukan secret).
- [ ] A7 Eval harness machine-readable: >=15 kasus held-out dengan varian pengganggu; output top-1 accuracy, MRR, evidence validity, unsupported-claim rate; jelas menyebut provider mock = regression baseline.
- [ ] A8 E2E: `docker compose up -d --build` (API_PORT=8010) -> migrate -> scenario -> detection -> investigate (mock) -> report valid -> web terbuka; rerun tidak membuat incident/report duplikat; tanpa API key berbayar; no credential ter-commit.

# Limits
max_iterations: 8
max_same_failure: 2
confidential: yes
budget_note: model hanya DeepSeek V4.1 Flash + GLM-5.3 Flash; jangan kirim isi .env/credential ke model mana pun.

# Ownership
- Sesi orchestrator ini mengambil alih mulai 2026-10-23 10:44. Sesi lain yang sempat berjalan harus stand down agar tidak ada dua worker di file yang sama.
- Backend test di container: `docker compose -f infra/docker-compose.yml run --rm api pytest -q` (image TIDAK mount source; selalu `build api` setelah ubah kode).
- API host port: `API_PORT=8010` (8000 dipakai container lain). Web dev/build di host.

# Iteration log
## Iteration 1
- scope: verifikasi independen hasil T5 yang sudah ada di working tree sebelum lanjut T6.
- worker: (tidak ada — artefak T5 dari sesi sebelumnya)   verifier: glm-5.3-flash-free
- result: A1 PASS (90 pytest, 0 failed), A2 PASS (POST 202 + report valid, 2 hipotesis), A3 PASS (invalid ref -> failed/EVIDENCE_REFERENCE_INVALID, malformed -> LLM_INVALID_JSON, timeout -> LLM_TIMEOUT, insufficient -> conclusion insufficient_evidence), A4 PASS (3 run terpisah, mock tanpa key, prompt tanpa ground truth), A5 PASS
- next: T6 dashboard (iteration 2)
