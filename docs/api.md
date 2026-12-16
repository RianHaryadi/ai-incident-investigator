# API — v1 (T2 ingestion + T3 detection/incidents + T5 investigations + query analytics)

Dokumen ini merangkum kontrak HTTP yang sudah diimplementasikan pada T2
(schema database + telemetry ingestion), T3 (detection deterministik serta
pembacaan incident), dan T5 (investigasi AI evidence-grounded dengan provider
mock default).

- Base path domain: `/api/v1`
- Health check di root: `/health/live`, `/health/ready`
- Semua timestamp memakai ISO-8601 dan **wajib timezone-aware**
  (`2026-10-23T01:32:00Z` atau offset `+07:00`). Nilai dinormalisasi ke UTC
  sebelum disimpan (`timestamptz`).
- Semua response error memakai envelope blueprint §6:

```json
{
  "error": {
    "code": "BATCH_TOO_LARGE",
    "message": "Batch contains 3 items; the maximum is 2",
    "request_id": "req_..."
  }
}
```

`request_id` sama dengan header `X-Request-ID` pada response.

## Batas dan aturan validasi

| Aturan | Default | Konfigurasi | Pelanggaran |
|---|---|---|---|
| Jumlah item per batch | 500 | `TELEMETRY_BATCH_MAX` | `422 BATCH_TOO_LARGE` |
| Ukuran body request | 1 MiB | `TELEMETRY_MAX_BATCH_BYTES` | `413 PAYLOAD_TOO_LARGE` |
| Panjang `message` | 8192 byte UTF-8 | `TELEMETRY_MESSAGE_MAX_BYTES` | item ditolak |
| Ukuran `attributes`/`labels`/`metadata` (JSON terserialisasi) | 16384 byte | `TELEMETRY_ATTRIBUTES_MAX_BYTES` | item ditolak |
| Timestamp | wajib timezone-aware | — | item ditolak |
| `severity` | `debug`, `info`, `warning`, `error`, `critical` (input case-insensitive) | enum `app.schemas.enums.Severity` | item ditolak |
| Query `limit` (GET log/metric) | 1–100, default 50 | — | `422 VALIDATION_ERROR` |

Aturan ingestion:

1. Item divalidasi satu per satu. Item invalid masuk `errors[]` dengan `index`
   dan `reason`; item valid tetap disimpan (**partial accept**).
2. Semua item yang diterima disimpan dalam **satu transaksi**. Bila penulisan
   database gagal, seluruh batch di-rollback dan response `503 DATABASE_ERROR`.
3. Bila **semua** item invalid, response `422 ALL_ITEMS_REJECTED` (bukan
   `200` dengan `accepted=0`).
4. Service di-*get-or-create* berdasarkan `(service_name, environment)`. Service
   yang sama pada environment berbeda adalah baris berbeda.

## `GET /api/v1/services`

Daftar service yang sudah pernah mengirim telemetry/deployment, diurutkan
berdasarkan `name`, lalu `environment`.

```bash
curl -s http://localhost:8000/api/v1/services
```

```json
[
  {
    "id": "0f0b6f9e-6c2e-4c47-9b9c-2f3f3f0a1b2c",
    "name": "checkout-api",
    "environment": "demo",
    "created_at": "2026-10-23T01:30:00Z"
  }
]
```

## Autentikasi ingest (opsional, default OFF)

Setelan `INGEST_API_KEY` (environment backend) mengaktifkan autentikasi untuk
endpoint **ingest** saja:

| Endpoint | Dilindungi saat `INGEST_API_KEY` diset |
|---|---|
| `POST /api/v1/telemetry/logs` | ya |
| `POST /api/v1/telemetry/metrics` | ya |
| `POST /api/v1/deployments` | ya |
| `GET ...` (semua endpoint baca) | memakai session dashboard; terbuka hanya di local tanpa konfigurasi login |

- **Default OFF di `APP_ENV=local`:** nilai kosong = perilaku lama. Di environment lain, key kosong ditolak (`503 INGEST_NOT_CONFIGURED`).
- Header: `X-Ingest-Key: <nilai yang sama>`. Perbandingan memakai
  constant-time compare; nilai key tidak pernah ikut di-echo atau di-log.
- Gagal: `401 INGEST_API_KEY_MISSING` (header absen) atau
  `401 INGEST_API_KEY_INVALID` (nilai salah), dengan envelope error biasa.

```bash
curl -s -X POST http://localhost:8000/api/v1/telemetry/logs \
  -H 'Content-Type: application/json' \
  -H "X-Ingest-Key: $INGEST_API_KEY" \
  -d '{"events":[...]}'
```

Client packages (`packages/investigator-client-py`, `...-ts`) dan
`scripts/run_scenario.py` membaca `INGEST_API_KEY` dari environment (client TS/Py
juga menerima `INVESTIGATOR_INGEST_KEY`, runner juga menerima `--ingest-key`)
dan mengirimkannya secara otomatis, sehingga tooling internal tetap jalan bila
key dinyalakan.

## Autentikasi operator (mutasi)

Dashboard memakai form `/login` dan cookie `HttpOnly`, `SameSite=Strict`.
Nginx memverifikasi session sebelum menambahkan `X-Operator-Key`; browser tidak
menyimpan operator key. Request mutasi dengan cookie juga memerlukan Origin yang
sama dengan `DASHBOARD_PUBLIC_URL`. Logout menghapus session dari database;
session kedaluwarsa setelah delapan jam atau saat kredensial admin diganti.
Ingest dan scheduler internal tetap memakai key masing-masing.

Empat endpoint yang mengubah state memerlukan `X-Operator-Key` yang nilainya
sama dengan `OPERATOR_API_KEY` (terpisah dari `INGEST_API_KEY`):

| Endpoint | Dilindungi |
|---|---|
| `POST /api/v1/detection/run` | ya |
| `PATCH /api/v1/incidents/{id}/acknowledge` | ya |
| `PATCH /api/v1/incidents/{id}/resolve` | ya |
| `POST /api/v1/incidents/{id}/investigations` | ya |

Perbandingan memakai `hmac.compare_digest`; nilai key tidak di-log/di-echo.
Di `APP_ENV=local`, key kosong masih membuka endpoint (kompatibilitas lama);
di environment lain key kosong menolak dengan `503 OPERATOR_NOT_CONFIGURED`.
Header absen -> `401 OPERATOR_API_KEY_MISSING`; salah -> `401 OPERATOR_API_KEY_INVALID`.

Audit actor berasal dari `OPERATOR_ACTOR` (default `operator`), bukan dari body.
Field `actor` di `PATCH acknowledge/resolve` tetap diterima untuk kompatibilitas,
tetapi **deprecated dan diabaikan**.

## `POST /api/v1/telemetry/logs`

Body: `{"events": [LogEvent, ...]}`. Setiap event:

| Field | Tipe | Wajib | Catatan |
|---|---|---|---|
| `service_name` | string 1–200 | ya | trim spasi |
| `environment` | string 1–50 | ya | |
| `occurred_at` | datetime | ya | timezone-aware |
| `severity` | enum | ya | case-insensitive, disimpan lowercase |
| `message` | string | ya | maks 8192 byte |
| `trace_id` | string ≤128 | tidak | nullable, diindeks |
| `attributes` | object JSON | tidak | default `{}` |

```bash
curl -s -X POST http://localhost:8000/api/v1/telemetry/logs \
  -H 'Content-Type: application/json' \
  -d '{
    "events": [
      {
        "service_name": "checkout-api",
        "environment": "demo",
        "occurred_at": "2026-10-23T01:32:00Z",
        "severity": "error",
        "message": "Database connection timeout",
        "trace_id": "trace-001",
        "attributes": {"route": "/api/checkout", "error_type": "ConnectionTimeout"}
      }
    ]
  }'
```

Response `200`:

```json
{"accepted": 1, "rejected": 0, "errors": []}
```

Partial accept (`200`):

```json
{
  "accepted": 1,
  "rejected": 1,
  "errors": [
    {"index": 1, "reason": "severity: Input should be 'debug', 'info', 'warning', 'error' or 'critical'"}
  ]
}
```

## `POST /api/v1/telemetry/metrics`

Body: `{"points": [MetricPoint, ...]}`. Setiap point:

| Field | Tipe | Wajib | Catatan |
|---|---|---|---|
| `service_name` | string 1–200 | ya | |
| `environment` | string 1–50 | ya | |
| `metric_name` | string 1–200 | ya | **tidak** divalidasi terhadap taxonomy |
| `value` | float | ya | `NaN`/`Infinity` ditolak |
| `unit` | string 1–50 | ya | non-empty |
| `recorded_at` | datetime | ya | timezone-aware |
| `labels` | object JSON | tidak | default `{}` |

Nama metrik sengaja tidak dibatasi ke `docs/metric-taxonomy.md` agar ingest
tetap fleksibel; kontrak nama/unit untuk detection tetap dibekukan di dokumen
taxonomy.

```bash
curl -s -X POST http://localhost:8000/api/v1/telemetry/metrics \
  -H 'Content-Type: application/json' \
  -d '{
    "points": [
      {
        "service_name": "checkout-api",
        "environment": "demo",
        "metric_name": "http_request_duration_ms",
        "value": 1834.5,
        "unit": "ms",
        "recorded_at": "2026-10-23T01:32:00Z",
        "labels": {"route": "/api/checkout"}
      }
    ]
  }'
```

Response sama dengan ingest logs: `{"accepted", "rejected", "errors"}`.

## `POST /api/v1/deployments`

Mencatat satu deployment event dan membuat service bila belum ada.

| Field | Tipe | Wajib |
|---|---|---|
| `service_name` | string 1–200 | ya |
| `environment` | string 1–50 | ya |
| `version` | string 1–200 | ya |
| `deployed_at` | datetime | ya (timezone-aware) |
| `metadata` | object JSON | tidak |

```bash
curl -s -X POST http://localhost:8000/api/v1/deployments \
  -H 'Content-Type: application/json' \
  -d '{
    "service_name": "checkout-api",
    "environment": "demo",
    "version": "1.4.2",
    "deployed_at": "2026-10-23T01:20:00Z",
    "metadata": {"commit": "abc123", "actor": "ci"}
  }'
```

Response `201`:

```json
{
  "id": "uuid",
  "service_id": "uuid",
  "version": "1.4.2",
  "environment": "demo",
  "deployed_at": "2026-10-23T01:20:00Z",
  "metadata": {"commit": "abc123", "actor": "ci"}
}
```

## `GET /api/v1/telemetry/logs`

Query read-only untuk analitik insiden: filter + pagination, **tanpa**
full-text search dan tanpa agregasi (lihat "Batasan analitik" di bawah).

| Query param | Tipe | Default | Catatan |
|---|---|---|---|
| `service_name` | string | — | exact match |
| `environment` | string | — | exact match |
| `severity` | enum | — | `debug`…`critical` |
| `trace_id` | string ≤128 | — | exact match |
| `from` | datetime | — | inclusive, wajib timezone-aware |
| `to` | datetime | — | inclusive, wajib timezone-aware |
| `limit` | int 1–100 | 50 | di luar rentang → `422 VALIDATION_ERROR` |
| `offset` | int ≥0 | 0 | di luar rentang → `422 VALIDATION_ERROR` |

Urutan **deterministik**: `occurred_at` DESC lalu `id` DESC (pagination tidak
menggeser baris dengan timestamp sama). `from` > `to` →
`422 TELEMETRY_INVALID_TIME_RANGE`.

```bash
curl -s 'http://localhost:8000/api/v1/telemetry/logs?service_name=checkout-api&environment=demo&severity=error&from=2026-10-23T01:00:00Z&to=2026-10-23T02:00:00Z&limit=50&offset=0'
```

Response `200`:

```json
{
  "items": [
    {
      "id": "uuid",
      "service_name": "checkout-api",
      "environment": "demo",
      "severity": "error",
      "message": "Database connection timeout",
      "trace_id": "trace-001",
      "occurred_at": "2026-10-23T01:32:00Z",
      "attributes": {"route": "/api/checkout", "error_type": "ConnectionTimeout"}
    }
  ],
  "total": 1,
  "limit": 50,
  "offset": 0
}
```

`total` adalah jumlah **semua** baris yang cocok dengan filter (bukan hanya
halaman ini).

## `GET /api/v1/telemetry/metrics`

Kontrak yang sama dengan query logs, dengan param `metric_name` (exact match)
pengganti `severity`/`trace_id`, dan urutan `recorded_at` DESC lalu `id` DESC.

```bash
curl -s 'http://localhost:8000/api/v1/telemetry/metrics?metric_name=http_request_duration_ms&from=2026-10-23T01:00:00Z&limit=20'
```

Response `200`:

```json
{
  "items": [
    {
      "id": "uuid",
      "service_name": "checkout-api",
      "environment": "demo",
      "metric_name": "http_request_duration_ms",
      "value": 1834.5,
      "unit": "ms",
      "recorded_at": "2026-10-23T01:32:00Z",
      "labels": {"route": "/api/checkout"}
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

### Batasan analitik

Kedua endpoint ini **incident analytics**, bukan platform log analytics:

- Tidak ada full-text search pada `message`, tidak ada parser/grok, tidak ada
  pencarian lintas `attributes`.
- Tidak ada agregasi server-side (rate, p95, group-by): caller menghitung dari
  halaman metric yang diambil (mis. `limit=100` per window).
- Tidak ada retensi/rollup/export. Untuk kebutuhan itu gunakan backend log
  khusus (Loki/Stackdriver/dll.) dan biarkan repo ini fokus pada deteksi
  incident.

## Health

| Endpoint | Sukses | Gagal |
|---|---|---|
| `GET /health/live` | `200 {"status": "ok"}` | — |
| `GET /health/ready` | `200 {"status": "ready", "database": "ok", "migrations": "current"}` | `503 NOT_READY` |

`/health/live` tidak menyentuh database. `/health/ready` menjalankan `SELECT 1`
**dan** membandingkan revision Alembic yang tercatat di database dengan seluruh
head migration; bila koneksi database gagal, `DATABASE_URL` tidak valid, atau
skema belum sama dengan head migration, respons `503 NOT_READY` dengan pesan
generik `"Service is not ready"` (tanpa menyebut revision atau nama tabel).
Field `migrations` bernilai `"current"` hanya ketika skema sudah sama dengan
head migration. Lokasi script migration dibaca dari `ALEMBIC_SCRIPT_LOCATION`
(nilai relatif relatif terhadap working directory; produksi memakai path absolut).

## Daftar kode error T2

| HTTP | code | Penyebab |
|---|---|---|
| 401 | `INGEST_API_KEY_MISSING` | `INGEST_API_KEY` diset, header `X-Ingest-Key` absen |
| 401 | `INGEST_API_KEY_INVALID` | nilai `X-Ingest-Key` tidak cocok |
| 413 | `PAYLOAD_TOO_LARGE` | body melebihi `TELEMETRY_MAX_BATCH_BYTES` |
| 422 | `VALIDATION_ERROR` | envelope/field tidak valid (termasuk timestamp naive pada `/deployments`) |
| 422 | `BATCH_TOO_LARGE` | jumlah item melebihi `TELEMETRY_BATCH_MAX` |
| 422 | `ALL_ITEMS_REJECTED` | seluruh item batch invalid |
| 422 | `TELEMETRY_INVALID_TIME_RANGE` | `from` lebih akhir dari `to` pada query log/metric |
| 503 | `DATABASE_ERROR` | penulisan database gagal |
| 503 | `NOT_READY` | readiness check database gagal |
| 500 | `INTERNAL_ERROR` | error tak terduga (tanpa detail SQL/secret) |

## `POST /api/v1/detection/run`

Menjalankan dua rule deterministik (`error_rate_spike`, `db_pool_exhaustion`)
untuk setiap service yang cocok. Body **opsional**; boleh kosong.

```json
{
  "service_name": "checkout-api",
  "environment": "demo",
  "from": "2026-10-23T01:27:00Z",
  "to": "2026-10-23T01:32:00Z",
  "window_seconds": 300
}
```

- `from`/`to` opsional. Bila hanya salah satu diberikan, batas lainnya dihitung
  dari `window_seconds` (default `DETECTION_WINDOW_SECONDS`, 300 detik).
- Tanpa `from`/`to`, window berakhir pada waktu UTC saat request.
- Window maksimum `DETECTION_MAX_WINDOW_SECONDS` (default 86400 detik).
- Threshold dan minimum sample berasal dari environment (`DETECTION_*`), bukan
  hardcode. Ringkasan default ada di `docs/metric-taxonomy.md` dan `.env.example`.

Response:

```json
{
  "evaluated_services": 1,
  "evaluated_rules": 2,
  "incidents_created": 1,
  "incidents_updated": 0,
  "results": [
    {
      "service": "checkout-api",
      "environment": "demo",
      "rule": "error_rate_spike",
      "triggered": true,
      "reason": "error ratio 0.1500 (3/20 requests are 5xx) > threshold 0.10 in 300s window",
      "incident_id": "uuid",
      "action": "created"
    }
  ]
}
```

`action` bernilai `created`, `updated`, `unchanged`, `not_triggered`,
`insufficient_sample`, atau `auto_resolved` (clear-window tanpa deteksi baru
menutup incident `open`/`investigating` otomatis). Endpoint idempotent: menjalankan ulang dengan data dan
window identik tidak membuat incident/evidence baru (`incidents_created=0`,
`incidents_updated=0`, `action=unchanged`).

## `GET /api/v1/incidents`

Filter: `status`, `severity`, `service_id`, `from`, `to` (berdasarkan
`started_at`). Pagination: `limit` (1–100, default 20) dan `offset` (default 0).

```json
{
  "items": [
    {
      "id": "uuid",
      "title": "Elevated API error rate",
      "severity": "critical",
      "status": "open",
      "service": {"name": "checkout-api", "environment": "demo"},
      "rule_id": "error_rate_spike",
      "started_at": "2026-10-23T01:32:27Z",
      "resolved_at": null,
      "last_detected_at": "2026-10-23T01:32:29Z",
      "occurrence_count": 1,
      "evidence_count": 7,
      "created_at": "2026-10-23T01:35:00Z",
      "updated_at": "2026-10-23T01:35:00Z"
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

## `GET /api/v1/incidents/{id}`

Detail incident + `evidence_count` + `fingerprint` (sha256 hex dari
`service_id`, `environment`, `rule_id`). Incident yang tidak ada mengembalikan
`404` dengan envelope blueprint:

```json
{"error": {"code": "INCIDENT_NOT_FOUND", "message": "Incident not found", "request_id": "req_..."}}
```

## `PATCH /api/v1/incidents/{id}/acknowledge` dan `PATCH /api/v1/incidents/{id}/resolve`

Transisi lifecycle incident (body opsional, `application/json`):

```json
{"actor": "operator", "note": "sedang dicek oncall"}
```

| Endpoint | Transisi | Keadaan |
| --- | --- | --- |
| `PATCH .../acknowledge` | `open -> investigating` | `404 INCIDENT_NOT_FOUND`, `409` bila sudah `resolved`/`closed` |
| `PATCH .../resolve` | `open`/`investigating -> resolved` | `404 INCIDENT_NOT_FOUND`, `409` bila sudah `resolved`/`closed` |

Respons sukses: `200` dengan body `IncidentDetailOut` (status terbaru, termasuk
`resolved_at` yang terisi pada resolve). Tanpa body, backend memakai default
`{"actor": "operator", "note": null}`.

## Investigasi AI (T5)

Investigasi berjalan **asynchronous**. `POST` hanya memasukkan run ke antrean
(`202`, status `queued`); worker latar memakai session database baru dan
mentransisikan `queued -> running -> completed | failed`. Riwayat lama tidak
berubah saat re-run.

Alur validasi backend:

1. Evidence diambil dari `incident_evidence` milik incident (sudah dibatasi
   saat correlation), diurutkan deterministik berdasarkan relevance lalu
   timestamp.
2. Ringkasan metrik (`request_count`, `error_count`, `error_ratio`, p95, pool
   ratio, jumlah evidence) dihitung backend dari data mentah — bukan dari LLM.
3. Prompt dibatasi maksimum 20.000 karakter total; setiap ringkasan evidence
   dipotong deterministik pada 500 karakter. Evidence yang tidak muat tidak
   dikirim dan tidak boleh dikutip.
4. Semua field di blok evidence diperlakukan sebagai **data tidak tepercaya**;
   system prompt melarang mengikuti instruksi di dalam log/atribut.
5. Output provider divalidasi: maksimal 3 hipotesis, rank unik 1..n, confidence
   0..1, conclusion enum, dan **semua** evidence ID harus ada di evidence set
   yang dikirim. Satu ID asing menggagalkan seluruh run
   (`EVIDENCE_REFERENCE_INVALID`) tanpa menyimpan hipotesis.

### `POST /api/v1/incidents/{id}/investigations`

Response `202`:

```json
{"id": "uuid", "status": "queued"}
```

- `404 INCIDENT_NOT_FOUND` bila incident tidak ada.
- `409 INVESTIGATION_IN_PROGRESS` bila sudah ada run `queued`/`running` untuk
  incident tersebut (dijaga juga oleh partial unique index di database).

### `GET /api/v1/incidents/{id}/investigations`

Riwayat run, terbaru lebih dulu:

```json
{
  "items": [
    {
      "id": "uuid",
      "incident_id": "uuid",
      "status": "completed",
      "provider": "mock",
      "model": "mock-model",
      "prompt_version": "investigation-v1",
      "summary": "Mock analysis of 36 evidence item(s) ...",
      "conclusion": "likely_cause",
      "requires_human_review": true,
      "error_code": null,
      "latency_ms": 1,
      "usage": {"prompt_tokens": 3467, "completion_tokens": 237},
      "created_at": "2026-10-23T12:00:00Z"
    }
  ],
  "total": 1
}
```

### `GET /api/v1/investigations/{id}`

Detail + hipotesis + evidence yang bisa dirujuk:

```json
{
  "id": "uuid",
  "incident_id": "uuid",
  "status": "completed",
  "provider": "mock",
  "model": "mock-model",
  "prompt_version": "investigation-v1",
  "summary": "Mock analysis of 36 evidence item(s) ...",
  "conclusion": "likely_cause",
  "requires_human_review": true,
  "error_code": null,
  "latency_ms": 1,
  "usage": {"prompt_tokens": 3467, "completion_tokens": 237},
  "created_at": "2026-10-23T12:00:00Z",
  "hypotheses": [
    {
      "id": "uuid",
      "rank": 1,
      "cause": "database_connection_pool_exhaustion",
      "confidence": 0.82,
      "rationale": "Mock provider: ...",
      "next_checks": ["Inspect the cited evidence records"],
      "supporting_evidence_ids": ["incident-evidence-uuid"],
      "contradicting_evidence_ids": []
    }
  ],
  "evidence": [
    {
      "id": "incident-evidence-uuid",
      "type": "metric",
      "summary": "metric db_pool_used=10.0 unit=connections ...",
      "timestamp": "2026-10-22T22:59:50Z",
      "relevance_reason": "pool ratio 1.00 (10/10) ..."
    }
  ]
}
```

`estimated_cost`/harga provider tidak dihitung pada T5; `usage` berisi token
prompt/completion (mock mengisi nilai deterministik).

### Status dan `error_code`

| Status | Arti |
|---|---|
| `queued` | run dibuat, menunggu worker |
| `running` | provider sedang dipanggil |
| `completed` | output valid dan hipotesis tersimpan |
| `failed` | provider/validasi gagal; tidak ada hipotesis tersimpan |

`conclusion` untuk run `completed`: `likely_cause`, `possible_cause`,
`uncertain`, atau `insufficient_evidence` (run sukses tanpa hipotesis).

| `error_code` | Penyebab |
|---|---|
| `LLM_TIMEOUT` | provider melewati timeout |
| `LLM_PROVIDER_UNAVAILABLE` | provider nyata tanpa API key / konfigurasi |
| `LLM_PROVIDER_ERROR` | HTTP error/response provider tidak valid |
| `LLM_INVALID_JSON` | output provider bukan JSON valid |
| `LLM_OUTPUT_INVALID` | schema/rank/confidence/duplikasi evidence tidak valid |
| `EVIDENCE_REFERENCE_INVALID` | ada evidence ID di luar evidence set yang dikirim |
| `INVESTIGATION_ERROR` | kegagalan tak terduga (detail tidak dibocorkan) |

### Provider

- `LLM_PROVIDER=mock` (default): offline dan deterministik. Mode lewat
  `LLM_MOCK_MODE`: `valid`, `insufficient_evidence`, `invalid_reference`,
  `malformed_json`, `timeout`, `contradicting`.
- `LLM_PROVIDER=openai_compatible`: memakai `httpx` ke
  `{LLM_BASE_URL}/chat/completions`, JSON schema ada di prompt. API key hanya
  dibaca dari environment backend; bila kosong provider unavailable (bukan
  crash saat import). Key tidak pernah masuk DB, log, atau response.

Mock provider adalah **regression baseline**, bukan klaim kualitas model.

## Script detection

```bash
python scripts/run_detection.py --window-seconds 300
python scripts/run_detection.py --from 2026-10-23T01:27:00Z --to 2026-10-23T01:32:00Z
```

Script hanya memanggil API (`POST /api/v1/detection/run`) dan mencetak JSON
ringkas berisi jumlah incident serta rule yang terpicu.

## Script scenario

`scripts/run_scenario.py` mengisi telemetry demo secara deterministik lewat
HTTP API (logs + metrics; deployment hanya untuk skenario yang memerlukannya).
Jalur generate + ingest **tidak** membuka koneksi database dan tidak memanggil
LLM.

```bash
# generate + ingest (default seed & durasi dari YAML, window berakhir sekarang)
python -m scripts.run_scenario db_pool_exhaustion

# window eksplisit + laporan JSON
python -m scripts.run_scenario db_pool_exhaustion \
  --api-url http://localhost:8000 \
  --base-time 2026-10-22T23:00:00Z \
  --seed 7 \
  --report reports/db_pool_exhaustion.json

# hanya generate, tanpa HTTP
python -m scripts.run_scenario db_pool_exhaustion --dry-run

# hapus hanya telemetry run ini (butuh --base-time eksplisit)
python -m scripts.run_scenario db_pool_exhaustion --cleanup \
  --base-time 2026-10-22T23:00:00Z

# bila API memakai INGEST_API_KEY: key diambil dari environment secara
# otomatis, atau berikan eksplisit
python -m scripts.run_scenario db_pool_exhaustion --ingest-key "$INGEST_API_KEY"
```

Di dalam Compose, arahkan ke service `api`:

```bash
docker compose -f infra/docker-compose.yml run --rm api \
  python -m scripts.run_scenario db_pool_exhaustion --api-url http://api:8000 \
  --base-time 2026-10-22T23:00:00Z --seed 7
```

| Flag | Default | Fungsi |
|---|---|---|
| `--api-url` | env `API_BASE_URL` atau `http://localhost:8000` | base URL API |
| `--seed` | nilai `seed` di YAML | override seed RNG |
| `--base-time` | sekarang (UTC, truncate ke detik) | akhir window ISO-8601 UTC |
| `--duration-seconds` | `duration_seconds` di YAML | override panjang window |
| `--dry-run` | — | generate + ringkasan saja, tanpa HTTP |
| `--report PATH` | — | tulis JSON summary ke file |
| `--cleanup` | — | hapus telemetry run ini (wajib `--base-time`) |
| `--timeout` | `30` | timeout HTTP (detik) |

Window selalu `[base_time - duration, base_time]`. `run_id` adalah hash
deterministik dari `scenario + seed + base_time`. Semua timestamp payload
berada di dalam window dan berasal dari `random.Random(seed)`; tidak ada
`datetime.now()`/`time.time()` pada jalur generate.

Stdout adalah JSON summary: `run_id`, `window`, `item_counts`, `aggregates`
(`metric_points`, `log_events`, `request_count`, `error_count`, `error_rate`,
`p95_latency_ms`, `max_pool_ratio`, `connection_timeout_logs`), dan `api`
(accepted/rejected per endpoint). Kegagalan HTTP (4xx/5xx, item ditolak, atau
koneksi gagal) menghasilkan exit code non-zero dan pesan error di stderr.

Ground truth hanya dibaca dari `scenarios/db_pool_exhaustion.yaml` untuk
metadata/evaluasi. Nilai seperti `database_connection_pool_exhaustion` tidak
pernah dikirim ke payload telemetry maupun prompt AI.

### Cleanup

`--cleanup` menghapus **hanya** baris `telemetry_events`, `metric_points`, dan
`deployment_events` milik service + environment skenario yang timestamp-nya di
dalam window run (`from`/`to` eksplisit). Script menolak (exit code `2`) bila
`--base-time` tidak diberikan atau window kosong. Incidents dan investigations
tidak dihapus pada T4. Cleanup memakai `app.core.database`; ini satu-satunya
jalur yang menyentuh database langsung.


## Kode error tambahan T3

| HTTP | code | Penyebab |
|---|---|---|
| 422 | `DETECTION_INVALID_WINDOW` | `from` tidak lebih awal dari `to` |
| 422 | `DETECTION_WINDOW_TOO_LARGE` | window melebihi `DETECTION_MAX_WINDOW_SECONDS` |
| 404 | `INCIDENT_NOT_FOUND` | ID incident tidak ditemukan |
