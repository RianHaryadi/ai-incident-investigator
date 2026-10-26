# Arsitektur — AI Incident Investigator (MVP v0.1)

Dokumen ini menjelaskan batas modul dan keputusan arsitektur yang sudah dibekukan
untuk MVP. Per T2, schema PostgreSQL, migration Alembic, dan endpoint ingestion
telemetry sudah tersedia; per T3, detection deterministik, fingerprinting,
siklus hidup incident, dan evidence correlation juga sudah tersedia; per T5,
investigation engine dengan provider abstraction, mock deterministik, dan
evidence-reference validation sudah tersedia. Dashboard menyusul pada T6.

## 1. Prinsip

- **Modular monolith.** Satu backend FastAPI dengan modul domain yang terpisah
  secara disiplin, bukan microservices.
- **Detection deterministik, LLM terpisah.** Detection tidak boleh memanggil LLM
  dan tetap berfungsi saat provider LLM mati atau tidak punya API key.
- **Evidence-first AI.** LLM hanya menerima evidence yang sudah dikumpulkan dan
  diffilter backend. Tidak ada akses langsung ke database dari provider.
- **Semua timestamp UTC.** Format API memakai ISO-8601 dengan suffix `Z`.
- **Safe defaults.** PostgreSQL tidak dipublikasikan ke host, secret hanya lewat
  environment, dan `.env` tidak masuk git.

## 2. Batas modul backend

```text
api/v1 (HTTP)  ->  services (business logic)  ->  repositories (query)  ->  models
                          |
                          +--> providers/llm (adapter, network boundary)
                          |
                          +--> schemas (kontrak input/output)
```

| Lapisan | Boleh berisi | Tidak boleh berisi |
|---|---|---|
| `app/api/v1` | routing, parsing request, dependency injection, status code, response shaping | query database langsung, aturan threshold, pemanggilan SDK LLM |
| `app/services` | business logic: detection, correlation, investigation orchestration, validasi evidence | `Request`/`Response`, HTTP status, SQL mentah |
| `app/repositories` | query SQLAlchemy, transaksi, pemetaan row ke model | keputusan bisnis, format response HTTP |
| `app/models` | tabel, kolom, constraint, index | logika detection, I/O jaringan |
| `app/schemas` | Pydantic enum dan model kontrak | akses database, side effect |
| `app/providers/llm` | adapter provider, prompt transport, parsing structured output | query database, aturan deteksi |
| `app/core` | config, database engine/session, logging, error type, request id | logika domain |

Aturan dependency satu arah: `api -> services -> repositories -> models`.
`providers` dipakai oleh `services`, bukan sebaliknya. `schemas` boleh dipakai
semua lapisan. Jangan membuat import melingkar.

## 3. Detection deterministik vs AI investigation

Dua proses ini sengaja dipisahkan:

1. **Detection** membaca metrik/log dari window waktu, memeriksa sample size,
   mengevaluasi rule threshold, lalu membuat atau memperbarui incident. Hasilnya
   harus sama untuk input yang sama (idempotent). Fingerprint incident diturunkan
   dari service + environment + rule.
2. **Investigation** berjalan setelah incident ada. Ia mengambil evidence yang
   sudah tersimpan, memanggil provider LLM (mock untuk test), lalu memvalidasi
   schema dan seluruh evidence reference sebelum menyimpan laporan.

Konsekuensi: kegagalan LLM tidak boleh menggagalkan detection, dan incident harus
tetap terlihat di dashboard dengan status investigation `failed`.

Implementasi T3:

- `incidents.fingerprint = sha256(service_id:environment:rule_id)` (hex) dan
  partial unique index `uq_incidents_active_fingerprint` membatasi satu incident
  aktif per fingerprint. Incident `resolved`/`closed` disimpan sebagai histori.
- `occurrence_count` hanya bertambah bila ada timestamp anomali baru setelah
  `last_detected_at`; `severity` selalu `max(lama, baru)`. Pada pembuatan
  incident, `started_at` = timestamp anomali paling awal dalam window dan
  `last_detected_at` = timestamp anomali terbaru.
- Evidence difilter ketat per `service_id` dan window evaluasi. Deployment hanya
  diambil dalam `DETECTION_DEPLOYMENT_WINDOW_SECONDS` (default 600 detik) sebelum
  `incident.started_at`, dan `relevance_reason` menyatakan korelasi bukan bukti
  kausal.
- Batas evidence per incident: 30 metric, 30 log, 5 deployment
  (`DETECTION_EVIDENCE_*_LIMIT`). Unique partial index pada `incident_evidence`
  membuat re-run tidak menduplikasi baris.

## 4. Alur investigasi

```text
demo/scenario runner
        |
        v
POST /api/v1/telemetry/*        (T2)
        |
        v
PostgreSQL  <--- repositories --- services/detection (T3)
                                     |
                                     v
                              incident + evidence
                                     |
                     POST /incidents/{id}/investigations  (T5)
                                     |
                          evidence retrieval + ranking
                                     |
                          provider/llm (mock | real)
                                     |
                     schema + evidence-reference validation
                                     |
                                     v
                    investigation report (completed incl. insufficient_evidence
                                         conclusion, or failed)
                                     |
                                     v
                          React dashboard (T6)
```

Ground truth skenario hanya dipakai test/eval harness dan tidak pernah masuk
prompt LLM (lihat `docs/mvp-blueprint.md` §8).

### 4.1 Implementasi T5

- **Provider abstraction.** `app/providers/llm/base.py` mendefinisikan
  `InvestigationRequest` (metadata incident, window, evidence id/tipe/ringkasan/
  timestamp/relevance, `prompt_version`, budget) dan
  `InvestigationProvider.investigate() -> InvestigationResult` (raw JSON +
  provider/model/usage). `mock.py` deterministik tanpa network; mode dipilih
  lewat constructor/`LLM_MOCK_MODE`. `openai_compatible.py` memakai `httpx`
  dengan timeout dan key hanya dari environment; key kosong menghasilkan
  `LLM_PROVIDER_UNAVAILABLE`, bukan crash import.
- **Backend memiliki prompt dan angka.** Service mengambil evidence, menyusun
  prompt JSON dengan delimiter jelas, menghitung ringkasan metrik (error ratio,
  p95, pool ratio, counts) dari data mentah, dan membatasi total prompt 20.000
  karakter serta ringkasan evidence 500 karakter per item secara deterministik.
  Evidence di luar budget tidak dikirim dan tidak boleh dikutip.
- **Untrusted telemetry.** System prompt menyatakan seluruh blok evidence
  adalah data, bukan instruksi; prompt injection di log hanya muncul sebagai
  data dan tidak mengubah validasi.
- **Validasi sebelum simpan.** Pydantic memeriksa summary, maksimal tiga
  hipotesis, rank unik 1..n, cause, confidence 0..1, rationale, next_checks,
  conclusion enum, dan `requires_human_review`. Backend lalu memastikan setiap
  `supporting_evidence_ids`/`contradicting_evidence_ids` ada di evidence set
  yang dikirim. Satu ID asing -> run `failed` dengan
  `EVIDENCE_REFERENCE_INVALID`, tanpa baris hipotesis/report sukses.
- **Audit dan lifecycle.** `investigations` menyimpan provider, model,
  `prompt_version`, `latency_ms`, `usage` (prompt/completion tokens),
  `error_code`, `summary`, `conclusion`, `requires_human_review`, dan status
  `queued -> running -> completed | failed`. Re-run selalu membuat baris baru.
  Partial unique index `(incident_id) WHERE status IN ('queued','running')`
  mencegah dua run aktif; API mengembalikan `409 INVESTIGATION_IN_PROGRESS`.
- **Eksekusi asynchronous.** Endpoint membalas `202` setelah insert `queued`,
  lalu FastAPI `BackgroundTasks` menjalankan `execute_investigation` dengan
  session database baru (bukan session request). Kegagalan provider hanya
  mengubah investigation menjadi `failed`; incident tetap ada dan tetap bisa
  dibaca.
- **Relasi evidence.** `hypothesis_evidence.relationship` menyimpan
  `supporting` atau `contradicting`; detail API mengembalikan ID tersebut dan
  seluruh evidence incident agar setiap klaim dapat ditelusuri.

## 5. Kontrak HTTP dan observability

- Semua endpoint domain berada di bawah `/api/v1`.
- `/health/live` membuktikan proses hidup dan **tidak menyentuh database**.
- `/health/ready` menjalankan `SELECT 1`; mengembalikan 503 bila database gagal.
- Setiap request mendapat `X-Request-ID` (dari header klien bila ada, atau
  digenerate `req_<hex>`). ID yang sama muncul di response error.
- Format error mengikuti blueprint §6:

  ```json
  {"error": {"code": "INCIDENT_NOT_FOUND", "message": "Incident not found", "request_id": "req_example"}}
  ```

- Nama metrik internal dibekukan di [`docs/metric-taxonomy.md`](metric-taxonomy.md).
  T3/T4 wajib memakai nama, unit, dan label yang sama.

## 6. Frontend

- React + TypeScript + Vite, styling Tailwind CSS v4 (`@tailwindcss/vite`).
- Tipe data dashboard idealnya diambil dari kontrak OpenAPI di
  `packages/contracts/openapi/` (T6).
- Halaman tidak boleh memuat secret apa pun; API key hanya ada di backend.

## 7. Non-goal MVP

- Autonomous remediation, rollback, atau restart production.
- Integrasi Kubernetes.
- Multi-agent orchestration.
- Streaming real-time (WebSocket).
- Dukungan semua format log vendor.
- Multi-tenant SaaS dan billing.
- Klaim kualitas AI sebelum eval harness dijalankan; mock provider adalah
  regression baseline, bukan bukti kualitas model.
