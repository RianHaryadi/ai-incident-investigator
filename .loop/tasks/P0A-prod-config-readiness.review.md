VERDICT: FAIL

# Review WP0A — production config fail-fast + readiness migration gate

Alasan verdict FAIL (ringkas):
1. **Diff belum lengkap** — `HealthReady` menambah field `migrations`
   (`apps/api/app/schemas/health.py:15-19`) tetapi kontrak OpenAPI yang
   di-commit, types web, dan docs belum diregenerasi → repo berada pada
   state tidak konsisten (ISSUE-1).
2. **Perilaku inti yang di-review tidak terverifikasi end-to-end** — jalur
   "DB basi ⇒ ready 503" hanya terbukti lewat monkeypatch unit test, belum
   lewat `alembic_version` nyata + HTTP probe; suite penuh juga belum
   dijalankan ulang pada state ini (lihat COVERAGE LIMITS).
3. **Guard loopback DB belum lengkap** — `0.0.0.0` / `::1` /
   `host.docker.internal` lolos ke produksi (ISSUE-3), dan compose prod WP0B
   belum menyediakan env alert yang kini diwajibkan validator (ISSUE-7).

Logika inti fail-fast sudah benar dan terbukti tidak membocorkan nilai;
FAIL diberikan karena kombinasi di atas, bukan karena ada secret leak.

Read-only. Tidak ada file source diedit, tidak ada commit/push/deploy, `.env` tidak
dibaca, tidak ada secret dicetak. Test dijalankan hanya terhadap PostgreSQL
disposable (container `wp0b-review-pg`, port 15433) — DB shared tidak disentuh.

## EVIDENCE

### Fail-fast produksi — bekerja, tidak bocor nilai
- `apps/api/app/core/config.py:191-208` validator `mode="after"` pada `Settings`;
  `app_env != production` →_validator skip (kompatibilitas lokal).
- `config.py:206` melempar `ProductionConfigError` (subclass `Exception`, bukan
  `ValueError`) → pydantic **tidak** membungkusnya jadi `ValidationError`, jadi
  payload `input_value` (yang bisa memuat kredensial) tidak pernah tercetak.
  Bukti runtime (container image runtime, `APP_ENV=production` tanpa key):
  `app.core.config.ProductionConfigError: Production configuration is incomplete
  or unsafe. Set or fix these environment variables: DATABASE_URL,
  INGEST_API_KEY, OPERATOR_API_KEY, LLM_PROVIDER, LLM_MODEL,
  ALERT_WEBHOOK_URL, ALERT_TELEGRAM_BOT_TOKEN, ALERT_TELEGRAM_CHAT_ID`
  → **hanya nama env, tanpa nilai**.
- `config.py:60-101` `_production_config_problems()` hanya mengembalikan nama;
  `config.py:38-45` `ProductionConfigError.__init__` menyatukan nama saja.
- Test: `apps/api/tests/test_production_config.py:187-200` asserts nilai
  placeholder tidak ada di pesan error.

### Provider contract — konsisten dengan kode provider
- `config.py:26` `SUPPORTED_PRODUCTION_LLM_PROVIDERS = {openai_compatible, openai}`
  cocok dengan `apps/api/app/providers/llm/__init__.py:50-63` (`get_provider`
  menerima `mock | openai_compatible | openai`, else `ProviderConfigurationError`).
  `mock` sengaja dikecualikan di produksi (`config.py:22-25`).
- `config.py:29` `LLM_PROVIDERS_REQUIRING_API_KEY` = himpunan yang sama → key wajib
  hanya untuk provider real; `config.py:91-96` menolak `llm_model` `mock`/`mock-model`.

### Readiness migration gate — logika benar
- `apps/api/app/api/v1/endpoints/health.py:33-51` head diharapkan dari
  `ScriptDirectory.get_heads()` (file migrasi), `:54-69` head aktual dari
  `alembic_version` via `MigrationContext.get_current_heads()`.
- Bandingkan `set` (`:116`) → schema basi/sKosong ⇒ 503; DB kosong ⇒ `get_current_heads()`
  mengembalikan `()` ⇒ `set()` ⇒ 503 (`:64-69`).
- Bukti: disposable DB di-downgrade ke `0002_detection_incident_fields`
  (`alembic downgrade 0002`, `alembic_version` = 0002) — head file = 0004 ⇒
  tidak sama ⇒ ready 503 (jalur tervalidasi lewat unit test, lihat di bawah).
- Tidak ada kebocoran detail: `health.py:30` pesan konstanta `"Service is not ready"`;
  `health.py:72-83` `_not_ready_response` hanya menulis `code/message/request_id`;
  alasan internal (`health.py:73`) hanya ke log, tidak ke body.
- `health.py:86-88` `/health/live` tidak menyentuh DB; test
  `apps/api/tests/test_readiness.py:109-119` menyuntikkan fungsi yang **melempar
  AssertionError** ke `_current_migration_heads` ⇒ live tetap 200 (bukti isolation).

### Kompatibilitas lokal
- `config.py:193-195`: validator hanya aktif untuk `app_env == "production"`.
  Default `app_env="local"` (`config.py:113`) ⇒ jalur lokal tidak berubah.
- `apps/api/tests/test_production_config.py:203-210` menguji default modul
  (`llm_provider == "mock"`) — nilainya **dibaca** dari default modul, bukan
  diteruskan sebagai argumen.

### Test suite (narrow, disposable DB)
`docker run --rm --network host … pytest tests/test_readiness.py
tests/test_production_config.py -q` → **26 passed**, exit 0, DB =
`postgresql+psycopg://…@127.0.0.1:15433` (container disposable).
`pytest` dipasang ke dalam image runtime (image prod tidak membawa `[dev]`).

## ISSUES

**ISSUE-1 (blocking untuk acceptance repo, bukan untuk logika) — kontrak OpenAPI
ketinggalan field baru.**
`apps/api/app/schemas/health.py:15-19` menambah `migrations: Literal["current"]`
ke `HealthReady`, tetapi kontrak yang di-commit masih bentuk lama:
- `packages/contracts/openapi/openapi.json:320-337` (`HealthReady` hanya
  `database` + `status`),
- `apps/web/src/types/api.ts:370-381` ( Generated types, sama),
- `docs/api.md:344` masih menulis `200 {"status": "ready", "database": "ok"}`.
Harus regenerate openapi (`scripts/export_openapi.py`) + types web + docs.

**ISSUE-2 (deployment fragility, medium) — lookup direktori migrasi terikat layout install.**
`health.py:33-43` mencari migrasi via `Path(app.__file__).parent.parent/"migrations"`.
Berlaku saat paket `app` adalah *sibling* direktori `migrations` (`/app/app` +
`/app/migrations`, seperti image repo & image WP0B runtime). Bila `import app`
resolve ke site-packages (wheel install, atau proses dijalankan tanpa cwd/app-dir
yang benar), path menjadi `site-packages/../migrations` → `ScriptDirectory`
melempar → `health.py:107-111` ⇒ **ready 503 permanen** meski DB benar-benar
head.-verifikasi: di image runtime `import app` → `/app/app/__init__.py` dan
`/app/migrations` ada (`True`), jadi jalur saat ini hijau; tapi asumsi
"migrations di sebelah paket" tidak dijamin packaging (pyproject hanya
meng-*include* `app*`, `migrations` tidak dipaketkan). Lebih kokoh:_andalkan
`alembic.ini`/variabel env, atau salin `migrations` ke dalam paket.

**ISSUE-3 (false-READY gap, medium) — guard loopback DB tidak lengkap.**
`config.py:70-78` menolak `localhost` dan `127.0.0.1` (substring). Yang lolos:
`0.0.0.0`, `::1` / `[::1]`, `host.docker.internal`, dan path unix-socket —
semuanya bisa menunjuk DB dev di mesin yang sama. Tambahkan +
`test_…rejects_ipv6_loopback`.

**ISSUE-4 (false-positive, low) — guard substring `localhost`.**
Host prod legitimate yang mengandung substring "localhost" (mis.
`mydb.localhost.example`) ditolak. Arahnya fail-closed (aman), tapi pesan
"set DATABASE_URL" menyesatkan. Lebih baik parse host/port.

**ISSUE-5 (duplikasi konstanta, low) — daftar provider di dua tempat.**
`config.py:26` menduplikasi himpunan provider yang sebenarnya di
`apps/api/app/providers/llm/__init__.py:50-63`. Provider baru = prod validator
tahu provider yang kode tidak jalankan (atau sebaliknya). Lebih baik konstanta
di modul provider lalu di-import.

**ISSUE-6 (test gap, low) — `LLM_MODEL` hanya menolak exact match.**
`config.py:91-96` menolak `mock`/`mock-model` saja; `mock-model-v2` lolos.
Tidak fatal (provider `mock` sudah ditolak), tapi mudah diperketat.

**ISSUE-7 (koordinasi lintas paket, medium) — compose WP0B vs validator WP0A.**
Validator WP0A **wajib** punya ≥1 kanal alert di produksi
(`config.py:97-108` → tanpa `ALERT_WEBHOOK_URL` **dan** tanpa pasangan Telegram
→ `ProductionConfigError`). `infra/docker-compose.prod.yml` (WP0B) meneruskan
`ALERT_TELEGRAM_BOT_TOKEN/CHAT_ID/WEBHOOK_URL` dengan default kosong ⇒ pada
deploy nyata container `api`/`migrate` akan gagal start.romyzy compose prod
meny Producción; env alert harus jadi wajib (`:?`) di compose prod, atau
validator dilonggarkan. (Belum saya ubah — review read-only.)

**ISSUE-8 (ergonomik ambient env, low) — suite test tidak bisa jalan dengan
`APP_ENV=production` di `.env` developer.**
`Settings` memvalidasi saat konstruksi (`config.py:191`), jadi `get_settings()`
di-`import` sudah melempar sebelum fixture `conftest.py:93-113` sempat
men-set `app_env="local"` pada instance cache.Dua sisi: developer dengan
`APP_ENV=production` di `.env` lokal mendapat hard-failure suite, bukan error 401 pada test auth. Fail-fast memang dikehendaki, tapi environment
ambient = test suite runner perlu diUSER-isolated dari `.env`.

**ISSUE-9 (minor, low) — teks pesan 503 berubah.**
`"Database is not ready"` → `"Service is not ready"` (`health.py:30`). Konsumen
yang mencocokkan string (health-check Coolify berbasis teks) ikut berubah;
status code tetap 503.

## COVERAGE LIMITS

- **Stale-schema readiness BELUM diverifikasi live**: downgrade ke 0002 di DB
  disposable berhasil (`alembic_version` = 0002), tetapi probe HTTP ke container
  dengan DB basi ditolak/dihentikan sebelum hasilnya diambil. Yang terbukti
  adalah jalur unit (monkeypatch `health_endpoint._current_migration_heads`,
  `test_readiness.py:47-100`) — bukan `MigrationContext.get_current_heads()`
  membaca tabel `alembic_version` nyata. Perbedaan yang belum tersentuh:
  `get_current_heads()` mengembalikan **semua** baris `version_num`
  (alembic 1.20.1), bukan hanya head → untuk stream linear tetap satu baris (aman), tetapi multi-branch akan membuat set tak sama ⇒ 503 (fail-closed, OK).
- Hanya 2 file test yang dijalankan (26 test). Suite penuh `pytest -q`
  (133 test, pada state sebelumnya) **tidak** dijalankan ulang pada state ini →
  regresi di luar 5 file yang direview belum tersaring.
- `tests/test_production_config.py` berstatus untracked (`??`) — file baru,
  belum masuk git.
- Tidak diuji: image produksi WP0B digabung dengan validator WP0A pada stack
  utuh (start-up `api` dengan `APP_ENV=production` + semua env lengkap);
  yang terbukti hanya `alembic upgrade head` gagal-appropriat saat env kurang
  (bagian ISSUE-7).
- Tidak diuji multi-head/branch migration, DB dengan `alembic_version` rusak,
  dan `alembic_version` berisi baris tambahan.
- `apps/api/app/**` berada di file terlarang WP0B: review ini murni membaca.
