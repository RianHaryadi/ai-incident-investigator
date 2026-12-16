# AI Incident Investigator — MVP v0.1

Dashboard deployment punya form `/login`, satu akun admin, dan session delapan
jam dalam cookie `HttpOnly`. Logout mencabut session di PostgreSQL. Konfigurasi:
`DASHBOARD_BASIC_AUTH_USER`, `DASHBOARD_BASIC_AUTH_PASSWORD` (minimal 12 karakter),
dan `DASHBOARD_PUBLIC_URL` (origin HTTPS persis). Nama variabel lama dipertahankan;
mekanisme Basic Auth diganti session. Nginx membatasi percobaan login. HTTP hanya
diizinkan pada localhost untuk akses lewat SSH tunnel sebelum domain tersedia.

`infra/docker-compose.demo.yml` menjalankan demo pribadi dengan volume PostgreSQL
sendiri, port web loopback `18080`, laporan mock, tanpa integrasi kantor. Isi
`API_IMAGE` dan `WEB_IMAGE` dengan tag commit yang sama; simpan environment beserta
kredensial di file mode `600` di luar repository. Jalankan Compose memakai
`--env-file`. Setelah memasang domain, set `DASHBOARD_PUBLIC_URL=https://<domain>`
dan recreate service API. Port database dan API tetap privat.

Monitoring pribadi memakai `config/services.demo.yaml`: Inventaris diperiksa
setiap 30 detik, dua kegagalan berurutan membuat incident. Scheduler menjalankan
detection setiap 10 detik, otomatis membuat laporan, lalu mengirim alert incident,
laporan, dan recovery ke `ALERT_TELEGRAM_BOT_TOKEN` / `ALERT_TELEGRAM_CHAT_ID`.
Model default tetap `mock`; model nyata memakai `LLM_PROVIDER`, `LLM_MODEL`,
`LLM_BASE_URL`, dan `LLM_API_KEY` dari secret store pribadi.

Halaman `/monitoring` menampilkan hasil terakhir dan tombol **Check now** untuk
target terdaftar. Hasil kedaluwarsa ditandai unknown; daftar incident memperbarui
diri setiap 15 detik. Worker internal memakai `X-Operator-Key` untuk membaca
heartbeat; kredensial operator tetap tidak masuk browser.

Instance Inventaris uji memakai `infra/docker-compose.inventaris-demo.yml`,
MySQL/storage terpisah, dan port loopback `18081`. Kedua stack bergabung lewat
network Docker internal `investigator-monitoring` (buat sekali dengan
`docker network create --internal --label purpose=investigator-personal investigator-monitoring`).
Sediakan `INVENTARIS_TEST_IMAGE`, `INVENTARIS_APP_KEY`, `INVENTARIS_DB_PASSWORD`,
dan `INVENTARIS_DB_ROOT_PASSWORD` pada env file khusus uji, lalu jalankan Compose
dengan `--env-file`. Jangan salin env atau data produksi ke instance uji.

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
# (default proxy dashboard sudah :8000; override ini hanya bila API di :8010)
```

Ganti `8000` dengan `8010` pada contoh `curl` di bawah bila memakai override
tersebut.

```bash
curl -s http://localhost:8000/health/live   # {"status":"ok"}
curl -s http://localhost:8000/health/ready  # 200 jika DB siap, 503 jika tidak
```

### Dashboard web

Web adalah Vite + React + TypeScript. Pada development, Vite mem-proxy `/api`
ke `http://localhost:8000` secara default (lihat `apps/web/vite.config.ts`),
sesuai `API_PORT` di `.env.example`. Bila API berjalan di port lain (misalnya
`:8010` untuk demo lama), set `VITE_PROXY_API_URL`:

```bash
cd apps/web
npm ci
npm run dev          # http://localhost:5173, default proxy ke API :8000
# atau: VITE_PROXY_API_URL=http://localhost:8010 npm run dev
npm run build        # tsc --noEmit + vite build
npm test -- --run    # Vitest satu kali
```

Untuk image produksi, `infra/docker/web.Dockerfile` menyalin
`infra/docker/nginx.conf` yang mem-proxy `/api/` ke `http://api:8000` dan
menyediakan SPA fallback. Service `web` sudah terdaftar di
`infra/docker-compose.yml` dan publish ke `${WEB_PORT:-8012}`:

```bash
API_PORT=8011 WEB_PORT=8012 \
  docker compose -f infra/docker-compose.yml up -d --build web
# dashboard: http://localhost:8012/incidents
```

Catatan: `LLM_*`, `ALERT_*`, dan `INGEST_API_KEY` sengaja **tidak** diulang
di blok `environment:` service `api`. Compose meng-interpolasi `${...}` dari
direktori project (`infra/`), bukan `.env` di root repo, sehingga entri
eksplisit akan menimpa nilai `env_file` dengan default - diam-diam memaksa
provider LLM kembali ke `mock` atau mematikan alerting. Semuanya masuk lewat
`env_file: ../.env`.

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

**Auth ingest (opsional, default mati).** Selama `INGEST_API_KEY` kosong/tidak
diset, endpoint ingest tetap menerima request tanpa credential (perilaku lama).
Bila key diset, tiga endpoint ingest wajib mengirim header `X-Ingest-Key`:

```bash
curl -s -X POST http://localhost:8000/api/v1/telemetry/logs \
  -H 'Content-Type: application/json' \
  -H "X-Ingest-Key: $INGEST_API_KEY" \
  -d '{"events":[...]}'
# tanpa/salah key -> 401 {"error":{"code":"INGEST_API_KEY_MISSING"|
#                                 "INGEST_API_KEY_INVALID", ...}}
```

Dari aplikasi kamu, kirim log/metric lewat **single-file snippet** (bukan
package installable): salin `packages/investigator-client-py/investigator_client.py`
atau `packages/investigator-client-ts/investigator.ts` ke aplikasi kamu. Keduanya
membaca `INGEST_API_KEY` dari environment, jadi ikut bekerja saat key dinyalakan.

```python
# packages/investigator-client-py
from investigator_client import InvestigatorClient

client = InvestigatorClient.from_env()  # INVESTIGATOR_API_URL, INGEST_API_KEY
client.log_error("checkout-api", "demo", "Database connection timeout")
client.metric("checkout-api", "demo", "db_pool_used", 10, unit="connections")
client.deployment("checkout-api", "demo", "1.4.2")
```

```ts
// packages/investigator-client-ts (route handler / middleware Next.js)
import { reportError, reportLatency, reportDeployment } from "./investigator";

await reportError(err);                 // error -> POST /api/v1/telemetry/logs
await reportLatency(route, ms, "5xx");  //      -> POST /api/v1/telemetry/metrics
await reportDeployment("1.4.2");        //      -> POST /api/v1/deployments
```

Client bersifat best-effort (tidak pernah melempar error ke aplikasi) dan
tidak memuat secret di bundle frontend.

### Analytics log/metric (query read-only)

```bash
# log: filter service/environment/severity/trace/time range, terbaru dulu
curl -s 'http://localhost:8000/api/v1/telemetry/logs?service_name=checkout-api&environment=demo&severity=error&from=2026-10-23T01:00:00Z&to=2026-10-23T02:00:00Z&limit=50&offset=0'

# metric: filter nama metrik + window (p95/rate dihitung sendiri dari sini)
curl -s 'http://localhost:8000/api/v1/telemetry/metrics?metric_name=http_request_duration_ms&from=2026-10-23T01:00:00Z&limit=100'
```

Response selalu `{items, total, limit, offset}` dengan urutan deterministik
(`occurred_at`/`recorded_at` DESC lalu `id` DESC) supaya pagination stabil;
`limit` 1–100 (default 50), `offset` ≥ 0. **Batasan:** ini analitik insiden
(filter + range + halaman), **bukan** full-log-analytics — tidak ada
full-text search, parser, group-by, atau agregasi server-side; repo ini fokus
pada deteksi/incident, bukan menggantikan backend log kamu.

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

### Laporan ke Telegram/webhook

Supaya laporan langsung sampai ke kamu, isi konfigurasi alert di root `.env`
(Compose membacanya lewat `env_file`), lalu restart API:

```bash
ALERT_TELEGRAM_BOT_TOKEN=<token dari @BotFather>
ALERT_TELEGRAM_CHAT_ID=<chat/group id>
ALERT_WEBHOOK_URL=https://example.com/hooks/investigator
ALERT_TIMEOUT_SECONDS=5
```

Saat incident dibuat/diselesaikan dan saat investigation selesai, backend
mengirim pesan (Telegram + payload JSON webhook) **best-effort**: kegagalan
kirim hanya menghasilkan log warning, tidak pernah menggagalkan detection,
investigasi, maupun ingest. Kosongkan ketiga nilai untuk mematikan. Jangan
taruh token nyata di repo/screenshot — `.env` sudah di-gitignore.

### Integrasi aplikasi live (relay)

Aplikasi live tidak memanggil API ingest secara langsung per event. Pola yang
dipakai: aplikasi menulis JSONL, relay men-tail file itu lalu mengirim batch
ke ingest API. Aplikasi tidak pernah gagal atau melambat karena
observability.

`scripts/log_forwarder.py` (image `ai-incident-investigator-api`) mendukung dua
format input, dipilih per file lewat `kind:path`:

- `nginx:<path>` - access log nginx dengan `log_format` `investigator_json`.
  Diterjemahkan jadi dua metrik: `http_requests_total` (satu increment per
  request) dan `http_request_duration_ms` (satu sample per request).
- `event:<path>` - JSONL dari aplikasi. `{"type":"log",...}` jadi log event,
  `{"type":"metric",...}` jadi metric point. Key lain jadi `attributes`.

```bash
docker run -d --name investigator-relay \
  --network investigator \
  -e INVESTIGATOR_API_URL=http://investigator-api:8000 \
  -e INVESTIGATOR_SERVICE=growvia \
  -e INVESTIGATOR_ENV=prod \
  -e INVESTIGATOR_INGEST_KEY=<key yang sama dengan INGEST_API_KEY> \
  -e FORWARDER_FILES=nginx:/var/log/nginx/access.log,event:/app/logs/events.jsonl \
  -v /var/log/nginx:/var/log/nginx:ro \
  ai-incident-investigator-api python -m scripts.log_forwarder
```

Normalisasi route dilakukan di relay: UUID dan segmen numerik panjang jadi
:id`, supaya cardinality label tidak meledak.

### Auto-investigate (tanpa klik)

Dengan `INVESTIGATION_AUTO_TRIGGER=true`, setiap incident yang **baru
dibuat** langsung mendapat investigation queued - operator tidak perlu
menekan tombol Investigate. Update atas incident yang sudah ada tidak
di-investigate ulang (supaya scheduler tidak memicu LLM tiap 5 menit).

```bash
INVESTIGATION_AUTO_TRIGGER=true
```

Default `false` karena setiap investigation adalah satu panggilan LLM.

### Smoke monitoring dan ticket lokal

`config/services.yaml` adalah registry layanan nyata. Setiap check wajib punya
assertion body (`expect_json` atau `expect_contains`), bukan status HTTP saja;
lihat TODO pilot di YAML sebelum mengganti endpoint. Tier `critical` memakai
interval/threshold default 60 detik/2 kegagalan berturut-turut, `standard`
300 detik/3. Atur lewat `SMOKE_*` di `.env`.

Untuk verifikasi lokal ticket tanpa Telegram/provider eksternal:

```bash
TICKET_PROVIDER=webhook
TICKET_WEBHOOK_URL=http://alert-collector:8099/tickets
SCENARIO_COLLECTOR_URL=http://alert-collector:8099
LLM_PROVIDER=mock
LLM_MODEL=mock-model
```

Collector hanya ada di Compose lokal. Health: `http://localhost:8013/health`;
event: `http://localhost:8013/events`. Production tetap tanpa collector.

### Scenario demo `db_pool_exhaustion` dan `bad_deploy`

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

`bad_deploy` memakai service sintetis dari `scenarios/bad_deploy.yaml` (juga
registry lokal untuk detection), membuat deployment + 2 kegagalan smoke,
menjalankan pipeline nyata sampai ticket/investigation/auto-resolve pada test
E2E. Prasyarat hanya Docker; target menyalakan DB + collector, menjalankan
migration, build/wait API lokal khusus, lalu verifikasi penuh:

```bash
BASE_TIME=2025-12-03T12:00:00Z make bad-deploy
make bad-deploy-down  # hapus scenario-api + collector; volume DB tetap ada
# cleanup telemetry/deployment saja; incident/investigation/ticket tetap audit history
SCENARIO=bad_deploy BASE_TIME=2025-12-03T12:00:00Z make scenario-cleanup
```

`bad-deploy` memakai `scenario-api` profile lokal dengan registry sintetis
`scenarios/bad_deploy.yaml`, mock LLM, ticket collector internal, dan tanpa host
port. Target tidak memakai API normal, pilot URL, atau deploy production.
Collector URL tetap `http://alert-collector:8099` di jaringan Compose.
Cleanup dibatasi service sintetis + environment + window eksplisit, tetapi tidak
menghapus incident/investigation/ticket/service. Jangan pakai identitas service nyata.

Jika menjalankan runner dari host (bukan container), install dependency backend
lebih dulu (`pip install -e 'apps/api[dev]'`) lalu arahkan `--api-url` ke
`http://localhost:<API_PORT>`. Untuk mengulang demo tanpa menumpuk telemetry,
jalankan cleanup dengan `--base-time` yang sama sebelum ingest ulang.

Window = `[base_time - duration, base_time]`; `run_id` deterministik dari
scenario + seed + base_time. Semua item berada di window dan ground truth
(`scenarios/db_pool_exhaustion.yaml`) tidak pernah masuk ke payload. Flag
lengkap (`--dry-run`, `--report`, `--duration-seconds`, `--timeout`,
`--ingest-key`) dan contoh output ada di [docs/api.md](docs/api.md). Bila API
memakai `INGEST_API_KEY`, runner mengirimkannya sebagai `X-Ingest-Key`
otomatis dari environment.

### Investigasi AI (evidence-grounded)

Investigasi berjalan asynchronous. Backend mengambil evidence yang sudah
terhubung ke incident, membangun prompt ber-budget (maks 20.000 karakter,
ringkasan evidence maks 500 karakter per item), memanggil provider, lalu
memvalidasi schema **dan seluruh evidence reference** sebelum menyimpan
hipotesis. Provider gagal tidak menghapus incident.

```bash
# queue investigasi (202) -> FastAPI BackgroundTasks in-process transisi
# queued/running/completed|failed. MVP limitation: jika proses API restart saat
# investigasi berjalan, status bisa stuck; belum ada durable queue/worker.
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
make scenario SCENARIO=db_pool_exhaustion  # BASE_TIME opsional
make bad-deploy BASE_TIME=2026-12-03T12:00:00Z
make scenario-cleanup SCENARIO=bad_deploy BASE_TIME=2026-12-03T12:00:00Z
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
- Autentikasi ingest bersifat opsional: `X-Ingest-Key` hanya diwajibkan bila
  `INGEST_API_KEY` diset; default mati = perilaku lama tanpa auth.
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
