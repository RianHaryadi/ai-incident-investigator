# AI Incident Investigator — MVP v0.1

Backend FastAPI + PostgreSQL dan dashboard React untuk mendeteksi incident dari
telemetry, mengumpulkan evidence, lalu menghasilkan hipotesis root cause dengan
LLM yang output-nya divalidasi. Fokus MVP: satu skenario demo
(`db_pool_exhaustion`), berjalan lokal lewat Docker Compose.

Status saat ini: **T1–T8 selesai** — MVP v0.1 sudah diverifikasi end-to-end
lewat Docker Compose (skenario `db_pool_exhaustion` → incident → investigasi
mock → report tervalidasi → dashboard). Tersedia:
schema PostgreSQL lengkap (SQLAlchemy 2.x + Alembic), endpoint ingest
logs/metrics/deployments dengan validasi dan accepted/rejected counts, service
catalog, readiness check, dua rule detection (`error_rate_spike`,
`db_pool_exhaustion`) dengan fingerprint/dedup, evidence correlation per
service + time window, endpoint daftar/detail incident, investigasi AI
evidence-grounded lewat provider abstraction (mock deterministik sebagai
default), dashboard React untuk daftar/detail incident + report investigasi,
dan eval harness held-out yang menghasilkan metrik machine-readable.

Dashboard: `/incidents` dan `/incidents/:id`. Eval: lihat
[`docs/evaluation.md`](docs/evaluation.md) dan [`eval/`](eval/). Threat model:
[`docs/threat-model.md`](docs/threat-model.md).

## Prasyarat

- Docker + Docker Compose v2
- Node.js 22+ dan npm (hanya untuk menjalankan tooling web di host)
- `make` (opsional, tapi semua perintah di bawah tersedia lewat Makefile)

## Setup

```bash
cp .env.example .env          # placeholder dev, bukan secret
docker compose -f infra/docker-compose.yml config -q   # validasi
docker compose -f infra/docker-compose.yml up -d db    # PostgreSQL
docker compose -f infra/docker-compose.yml run --rm api alembic upgrade head
docker compose -f infra/docker-compose.yml up --build  # db + api
```

`alembic upgrade head` wajib dijalankan sekali pada database kosong (dan setiap
ada migration baru). Perintah ini idempotent. Cek status migration dengan
`docker compose -f infra/docker-compose.yml run --rm api alembic current`;
rollback penuh dengan perintah yang sama diakhiri `alembic downgrade base`.

API: <http://localhost:8000> · docs: <http://localhost:8000/docs>. Bila port
8000 sudah dipakai proses lain, jalankan Compose dengan `API_PORT=8010`:

```bash
API_PORT=8010 docker compose -f infra/docker-compose.yml up --build
# API: http://localhost:8010
# Dashboard dev: VITE_PROXY_API_URL=http://localhost:8010 npm run dev
```

Ganti `8000` dengan `8010` pada contoh `curl` di bawah bila memakai override
tersebut.

```bash
curl -s http://localhost:8000/health/live   # {"status":"ok"}
curl -s http://localhost:8000/health/ready  # 200 jika DB siap, 503 jika tidak
```

### Dashboard web

Web adalah Vite + React + TypeScript. Pada development, Vite mem-proxy `/api`
ke `http://localhost:8010` secara default (lihat `apps/web/vite.config.ts`) —
port yang dipakai demo lokal repo ini. Bila API berjalan di port lain (misalnya
`:8000` dari `.env.example`), set `VITE_PROXY_API_URL`:

```bash
cd apps/web
npm ci
npm run dev          # http://localhost:5173, default proxy ke API :8010
# atau: VITE_PROXY_API_URL=http://localhost:8000 npm run dev
npm run build        # tsc --noEmit + vite build
npm test -- --run    # Vitest satu kali
```

Halaman: `/incidents` (filter status/severity, pagination, loading/empty/error)
dan `/incidents/:id` (evidence, tombol Investigate, report inline; polling hanya
saat investigation `queued`/`running`). Frontend tidak memuat API key; seluruh
panggilan LLM terjadi di backend.

### Contoh ingest

```bash
# log event
curl -s -X POST http://localhost:8000/api/v1/telemetry/logs \
  -H 'Content-Type: application/json' \
  -d '{"events":[{"service_name":"checkout-api","environment":"demo",
       "occurred_at":"2026-10-23T01:32:00Z","severity":"error",
       "message":"Database connection timeout","trace_id":"trace-001",
       "attributes":{"route":"/api/checkout"}}]}'
# -> {"accepted":1,"rejected":0,"errors":[]}

# metric point (nama metrik bebas, unit wajib)
curl -s -X POST http://localhost:8000/api/v1/telemetry/metrics \
  -H 'Content-Type: application/json' \
  -d '{"points":[{"service_name":"checkout-api","environment":"demo",
       "metric_name":"db_pool_used","value":10,"unit":"connections",
       "recorded_at":"2026-10-23T01:32:00Z","labels":{}}]}'

# deployment event
curl -s -X POST http://localhost:8000/api/v1/deployments \
  -H 'Content-Type: application/json' \
  -d '{"service_name":"checkout-api","environment":"demo","version":"1.4.2",
       "deployed_at":"2026-10-23T01:20:00Z","metadata":{"commit":"abc123"}}'

# daftar service
curl -s http://localhost:8000/api/v1/services
```

Item invalid tidak menggagalkan seluruh batch: response menyebutkan
`accepted`, `rejected`, dan `errors[{index, reason}]`. Detail kontrak, limit
(batch 500, body 1 MiB, message 8 KiB), dan daftar kode error ada di
[docs/api.md](docs/api.md).

### Detection dan incident

```bash
# jalankan detection untuk window 5 menit terakhir (body opsional)
curl -s -X POST http://localhost:8000/api/v1/detection/run \
  -H 'Content-Type: application/json' -d '{"window_seconds":300}'

# atau lewat script di container (hanya memanggil API, tanpa akses DB langsung)
docker compose -f infra/docker-compose.yml run --rm --no-deps api \
  python scripts/run_detection.py --api-url http://api:8000 --window-seconds 300

# daftar incident + filter/pagination
curl -s 'http://localhost:8000/api/v1/incidents?status=open&limit=20&offset=0'
curl -s http://localhost:8000/api/v1/incidents/<incident-id>
```

Detection idempotent: run ulang dengan source data dan window yang sama tidak
membuat incident aktif atau evidence baru. Catatan: runner skenario tidak
mengirim event id, jadi menjalankan ulang runner akan menambah telemetry baru;
detection tetap mempertahankan satu incident aktif per fingerprint
(`service + environment + rule`) dan tidak menggandakan evidence untuk source
row yang sama. Threshold `DETECTION_*` berasal dari environment.

### Scenario demo `db_pool_exhaustion`

`scripts/run_scenario.py` mengisi telemetry skenario secara deterministik lewat
HTTP API, lalu detection bisa dijalankan pada window yang sama.

```bash
# di dalam Compose (API ada di service `api`)
docker compose -f infra/docker-compose.yml run --rm api \
  python -m scripts.run_scenario db_pool_exhaustion \
  --api-url http://api:8000 --base-time 2026-10-22T23:00:00Z --seed 7

# cleanup hanya telemetry run tersebut (wajib --base-time)
docker compose -f infra/docker-compose.yml run --rm api \
  python -m scripts.run_scenario db_pool_exhaustion \
  --api-url http://api:8000 --base-time 2026-10-22T23:00:00Z --cleanup
```

Jika menjalankan runner dari host (bukan container), install dependency backend
lebih dulu (`pip install -e 'apps/api[dev]'`) lalu arahkan `--api-url` ke
`http://localhost:<API_PORT>`. Untuk mengulang demo tanpa menumpuk telemetry,
jalankan cleanup dengan `--base-time` yang sama sebelum ingest ulang.

Window = `[base_time - duration, base_time]`; `run_id` deterministik dari
scenario + seed + base_time. Semua item berada di window dan ground truth
(`scenarios/db_pool_exhaustion.yaml`) tidak pernah masuk ke payload. Flag
lengkap (`--dry-run`, `--report`, `--duration-seconds`, `--timeout`) dan contoh
output ada di [docs/api.md](docs/api.md).

### Investigasi AI (evidence-grounded)

Investigasi berjalan asynchronous. Backend mengambil evidence yang sudah
terhubung ke incident, membangun prompt ber-budget (maks 20.000 karakter,
ringkasan evidence maks 500 karakter per item), memanggil provider, lalu
memvalidasi schema **dan seluruh evidence reference** sebelum menyimpan
hipotesis. Provider gagal tidak menghapus incident.

```bash
# queue investigasi (202) -> worker latar transisi queued/running/completed|failed
curl -s -X POST http://localhost:8000/api/v1/incidents/<incident-id>/investigations

# riwayat (terbaru dulu) dan detail
curl -s http://localhost:8000/api/v1/incidents/<incident-id>/investigations
curl -s http://localhost:8000/api/v1/investigations/<investigation-id>
```

Submission ganda saat investigation masih `queued`/`running` ditolak dengan
`409 INVESTIGATION_IN_PROGRESS` (partial unique index). Setelah run selesai,
POST baru membuat **record audit baru** di riwayat; report lama tidak ditimpa
dan tetap bisa dibaca lewat ID-nya. Ini disengaja untuk audit, bukan duplikasi
report dalam satu run.

Default provider adalah **mock** yang deterministik dan offline, sehingga test
dan demo tidak membutuhkan API key. Mode mock dipilih lewat `LLM_MOCK_MODE`:
`valid`, `insufficient_evidence`, `invalid_reference`, `malformed_json`,
`timeout`, `contradicting`.

```bash
# jalankan API dengan mode mock tertentu (Compose)
LLM_MOCK_MODE=invalid_reference docker compose -f infra/docker-compose.yml up -d api

# provider nyata (opsional): key hanya di environment backend
LLM_PROVIDER=openai_compatible LLM_BASE_URL=https://api.openai.com/v1 \
LLM_MODEL=<model> LLM_API_KEY=<secret> docker compose -f infra/docker-compose.yml up -d api
```

Mock provider adalah regression baseline, **bukan klaim kualitas model**. Output
invalid, timeout, JSON rusak, atau evidence ID di luar set akan menghasilkan
investigation `failed` dengan `error_code` yang jelas; tidak ada report sukses
yang menyitir evidence di luar evidence set.

Port PostgreSQL **tidak** dipublikasikan ke host; akses hanya dari network
Compose. `.env` sudah di-gitignore. Jangan menaruh API key nyata di repo. API key
tidak pernah ditulis ke database, log, atau response.

### Eval held-out (T7)

Eval harness menjalankan **pipeline investigasi backend yang sebenarnya**
(prompt builder, mock provider, validasi schema + evidence reference,
persistence) terhadap 18 kasus held-out. Setiap kasus punya evidence
pengganggu (probe `/health`, batch job, deployment di luar window, insiden
serupa dengan root cause berbeda). Label ground truth disimpan terpisah di
`eval/labels/` dan hanya dibaca scorer **setelah** semua investigasi selesai,
sehingga prompt/inspector tidak pernah melihat label.

```bash
# DB harus hidup dan sudah dimigrasi (lihat Setup)
make eval
# atau tanpa make:
mkdir -p eval/results
docker compose -f infra/docker-compose.yml run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$(pwd)/eval/results:/app/eval/results" \
  api python -m eval.run_eval

# kontrak dataset + unit test metric (tanpa menulis hasil)
make test-eval
```

Output: `eval/results/latest.json` (metrik + per-kasus result) dan
`eval/results/latest.jsonl` (satu baris per kasus). Contoh ringkasan run
terakhir ada di [`docs/evaluation.md`](docs/evaluation.md).

**Penting:** provider mock adalah **regression baseline** untuk menguji
determinisme dan pipeline — bukan klaim kualitas model AI. Angka top-1/MRR dari
mock hanya menunjukkan perilaku baseline (mock memetakan `rule_id` ke cause),
bukan performa model produksi. Untuk mengklaim kualitas AI, jalankan provider
nyata pada dataset yang sama dan bandingkan hasilnya.

## Test

Semua test backend dijalankan **di dalam container** (Python 3.12), bukan Python
host. Test backend adalah **integration test PostgreSQL nyata** (bukan SQLite):
fixture session men-drop schema `public` lalu menjalankan `alembic upgrade head`,
dan setiap test mem-truncate tabel. Karena itu gunakan database development,
jangan arahkan `DATABASE_URL` ke database yang datanya ingin dipertahankan.

```bash
# seluruh test backend (menjalankan db bila belum hidup)
docker compose -f infra/docker-compose.yml run --rm api pytest -q

# satu file
docker compose -f infra/docker-compose.yml run --rm api pytest tests/test_ingest_logs.py -q

# kontrak dataset eval + unit test scoring (tanpa DB tambahan)
docker compose -f infra/docker-compose.yml run --rm api pytest eval/tests -q

# frontend
cd apps/web && npm ci && npm run build && npm test -- --run
```

## Perintah Makefile

```bash
make help
make env            # cp .env.example -> .env (tidak menimpa)
make config         # validasi compose
make build          # build image api
make up             # jalankan db + api
make migrate        # alembic upgrade head (butuh db hidup)
make down           # stop stack (volume DB dipertahankan)
make logs           # follow log api
make ps             # status service
make test           # test backend (container) + frontend (host)
make test-api       # pytest seluruh test backend
make test-api-file FILE=tests/test_health.py
make test-eval      # kontrak dataset + unit test metric eval
make eval           # eval harness held-out -> eval/results/latest.json
make test-web       # vitest satu kali
make build-web      # tsc + vite build
make install-web    # npm ci
make shell-api      # shell di container api
make scenario       # isi telemetry db_pool_exhaustion (BASE_TIME=... opsional)
make scenario-cleanup BASE_TIME=2026-10-22T23:00:00Z
```

## Struktur

```text
apps/api/app/{api/v1, core, models, schemas, repositories, services, providers/llm}
apps/api/tests, apps/api/migrations
apps/web/                 # Vite + React + TS + Tailwind + Vitest
infra/docker/             # api.Dockerfile, web.Dockerfile (belum dipakai compose)
infra/docker-compose.yml  # db + api
packages/contracts/openapi/
scripts/, scenarios/
eval/cases/               # 18 input held-out (model-visible saja)
eval/labels/              # ground truth, hanya dibaca scorer
eval/results/             # latest.json + latest.jsonl (hasil run)
docs/architecture.md
docs/api.md               # kontrak endpoint T2
docs/evaluation.md        # metodologi + hasil eval terakhir
docs/threat-model.md      # threat model MVP
docs/metric-taxonomy.md   # nama metrik dibekukan untuk T3/T4
```

## Kontrak penting

- Error API selalu berbentuk
  `{"error": {"code", "message", "request_id"}}`.
- `/health/live` tidak menyentuh database.
- Endpoint domain berada di `/api/v1`; health di root.
- Nama/unit/label metrik dibekukan di [docs/metric-taxonomy.md](docs/metric-taxonomy.md).
- Detection deterministik dan LLM adalah dua proses terpisah; incident tetap
  terdeteksi saat provider LLM gagal.

## Dokumen

- [docs/mvp-blueprint.md](docs/mvp-blueprint.md) — blueprint lengkap
- [docs/architecture.md](docs/architecture.md) — batas modul & alur
- [docs/api.md](docs/api.md) — kontrak endpoint (T2+T3+T5)
- [docs/evaluation.md](docs/evaluation.md) — dataset held-out, definisi metrik, hasil
- [docs/threat-model.md](docs/threat-model.md) — aset, ancaman, mitigasi, residual risk
- [docs/metric-taxonomy.md](docs/metric-taxonomy.md) — kontrak metrik v1
