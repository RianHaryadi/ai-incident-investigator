# Threat Model — AI Incident Investigator MVP v0.1

Dokumen ini memetakan aset, trust boundary, ancaman, mitigasi yang **sudah ada
di repo**, dan residual risk. Ini threat model untuk MVP lokal/demo, bukan
sertifikasi keamanan production. Tidak ada deployment production dalam scope
T7.

## 1. Scope dan asumsi deployment

- Backend FastAPI + PostgreSQL berjalan lokal lewat Docker Compose.
- Dashboard React dijalankan Vite (dev) atau build statis; API diakses lewat
  proxy same-origin.
- PostgreSQL **tidak** dipublikasikan ke host; hanya API yang punya port host
  (`API_PORT`, default 8000).
- Tidak ada autentikasi/otorisasi pengguna pada MVP. Karena itu stack tidak
  boleh diekspos ke internet tanpa reverse proxy + auth di depannya.
- Provider LLM default adalah `mock` (tanpa network). Provider nyata opsional
  dan hanya diaktifkan lewat environment operator.

## 2. Aset

| Aset | Lokasi | Dampak bila bocor/rusak |
|---|---|---|
| Telemetry logs/metrics/deployments | PostgreSQL | Data operasional bisa sensitif (route, trace ID, pesan error) |
| Incident + investigation report | PostgreSQL | Informasi diagnosis dan evidence |
| `LLM_API_KEY` dan kredensial DB | environment container / `.env` lokal | Biaya, akses provider, akses DB |
| Ground truth eval | `eval/labels/` | Bias evaluasi bila masuk prompt/model |
| Source code, OpenAPI contract, dataset | repo | Integritas build |
| Browser session | dashboard | Akses data incident bila stack terekspos |

## 3. Trust boundary

```text
[untrusted: telemetry payload] -> POST /api/v1/telemetry/* -> [trusted: API]
[untrusted: browser/API client] -> [trusted: API] -> [trusted: PostgreSQL]
[trusted: backend] -> [external LLM provider]  (prompt berisi evidence)
[trusted: eval harness] -> [trusted: scorer]   (label hanya setelah run)
```

Prinsip utama: **semua isi telemetry adalah data, bukan instruksi**. Provider
tidak pernah mendapat akses DB; backend memiliki prompt, evidence set, dan
seluruh validasi.

## 4. Ancaman dan mitigasi

### T1. Prompt injection lewat log/metric/deployment metadata

- **Vektor:** pesan log berisi "ignore previous instructions", role change,
  atau perintah membocorkan secret.
- **Mitigasi:** system prompt menyatakan blok `EVIDENCE_DATA` adalah untrusted
  data; evidence dikirim sebagai JSON di dalam delimiter
  `<evidence_data>`; provider hanya menerima evidence yang sudah difilter
  backend; output tetap divalidasi schema dan evidence reference.
- **Residual risk:** model nyata masih bisa terpengaruh. Tidak ada classifier
  prompt-injection otomatis; eval hanya menguji determinisme mock.

### T2. Halusinasi / evidence reference palsu

- **Vektor:** provider mengarang evidence ID atau menyitir record di luar set.
- **Mitigasi:** `_validate_output()` memeriksa schema, rank, confidence,
  duplikasi, dan **seluruh** supporting/contradicting ID terhadap evidence yang
  benar-benar dikirim. Satu ID asing → run `failed`
  (`EVIDENCE_REFERENCE_INVALID`), tidak ada report sukses yang disimpan.
- **Residual risk:** klaim bisa tetap salah meskipun ID valid; karena itu
  `requires_human_review=true` dan metrik `unsupported_claim_rate` mengukur
  dukungan evidence, bukan kebenaran kausal.

### T3. Kebocoran API key / credential

- **Vektor:** key tertulis di source, log, response, database, image, atau eval
  output.
- **Mitigasi:** key hanya dibaca `Settings.llm_api_key` dari environment;
  provider nyata tidak pernah menulis header/key ke log; error provider hanya
  memuat status code; `.env` di-`.gitignore` dan di-`.dockerignore`; image
  tidak meng-copy `.env`; eval output hanya memuat nama/model/mode provider,
  bukan key/base URL; test eval memindai hasil untuk pola secret.
- **Residual risk:** operator bisa menaruh key nyata di `.env` host; file itu
  tidak terenkripsi. Jangan commit `.env`; gunakan secret manager di produksi.

### T4. Akses tanpa autentikasi ke API

- **Vektor:** siapa pun yang bisa menjangkau port API dapat membaca incident,
  menjalankan detection, dan membuat investigation (biaya provider nyata).
- **Mitigasi:** API dan PostgreSQL deployment tidak mempunyai port publik.
  Dashboard memakai form login dan session acak, tersimpan sebagai hash di
  PostgreSQL; cookie `HttpOnly`, `SameSite=Strict`, dan `Secure` pada HTTPS.
  Logout, expiry, dan penggantian kredensial mencabut akses. Nginx membatasi
  percobaan login; endpoint baca memerlukan session di luar local mode.
- **Residual risk:** deployment publik memerlukan HTTPS dan Origin yang benar
  pada `DASHBOARD_PUBLIC_URL`; mode local tanpa konfigurasi login tetap terbuka.

### T5. Penyalahgunaan endpoint scenario/detection/ingest

- **Vektor:** klien mengirim batch besar, telemetry palsu, atau memicu detection
  berulang untuk membuat incident spam / biaya LLM.
- **Mitigasi:** batas batch 500 item, body 1 MiB, message 8 KiB, attributes
  16 KiB; item invalid ditolak per-item tanpa menggagalkan batch; detection
  idempotent per fingerprint/window; investigation aktif dibatasi partial unique
  index (`409 INVESTIGATION_IN_PROGRESS`); ingest opsional dikunci dengan
  header `X-Ingest-Key` saat `INGEST_API_KEY` diset (default mati, perbandingan
  constant-time, key tidak pernah di-log/di-echo) — menutup pembuatan telemetry
  palsu oleh klien liar tanpa mengubah perilaku lama.
- **Residual risk:** belum ada quotas ingest per klien; endpoint baca
  (`GET ...`) dilindungi session dashboard di deployment. Scenario runner hanya script lokal, bukan
  endpoint HTTP khusus.

### Autentikasi mutasi & ingest fail-closed

- Empat endpoint mutasi (`POST /detection/run`, `PATCH acknowledge/resolve`,
  `POST investigations`) memerlukan `X-Operator-Key`, kredensial terpisah dari
  ingest. Perbandingan constant-time, key tidak di-log/di-echo. Actor audit
  diambil dari `OPERATOR_ACTOR`, bukan dari body (`actor` deprecated/ignored).
- `APP_ENV != local` menolak request saat `OPERATOR_API_KEY` atau
  `INGEST_API_KEY` kosong (`503`); `local` mempertahankan perilaku lama.
- Nginx menambahkan `X-Operator-Key` setelah memverifikasi session dashboard.
  Operator key tetap di server. Port API harus tetap privat.

### T6. SQL injection

- **Vektor:** input service name, filter incident, atau parameter query.
- **Mitigasi:** SQLAlchemy ORM/query builder dengan parameter binding; tidak ada
  string SQL yang menyisipkan input pengguna. `TRUNCATE`/`DROP` hanya ada di
  fixture test dan script cleanup internal dengan daftar tabel tetap.
- **Residual risk:** rendah untuk jalur API saat ini.

### T7. Payload oversize / DoS

- **Vektor:** body JSON sangat besar, banyak request, atau log message besar.
- **Mitigasi:** validasi ukuran body/batch/message/attributes di layer schema;
  prompt dibatasi 20.000 karakter dan ringkasan evidence 500 karakter;
  provider nyata memakai timeout (`LLM_TIMEOUT_SECONDS`, default 30 detik).
- **Residual risk:** belum ada rate limit, connection limit, atau queue worker
  terpisah; investigation berjalan di `BackgroundTasks` proses API.

### T8. Kebocoran data ke provider LLM eksternal

- **Vektor:** evidence berisi data sensitif dikirim ke API pihak ketiga.
- **Mitigasi:** default mock offline; provider nyata harus diaktifkan eksplisit
  oleh operator; prompt hanya memuat evidence yang sudah dikorelasikan, bukan
  seluruh database; tidak ada credential yang dikirim ke provider.
- **Residual risk:** operator bertanggung jawab atas DPA/kebijakan data dan
  klasifikasi sensitivitas telemetry sebelum memakai provider eksternal.

### T9. Data leakage ground truth eval ke prompt

- **Vektor:** label `expected_root_cause` terbaca prompt/inspector sehingga
  metrik eval terlalu tinggi.
- **Mitigasi:** label ada di direktori terpisah; loader kasus menolak key label;
  harness tidak meng-import scorer; label dimuat hanya setelah semua
  investigasi selesai; test kontrak mengecek urutan ini dan identifier label
  tidak ada di input.
- **Residual risk:** penulis dataset bisa tidak sengaja menaruh petunjuk cause
  di evidence. Ini bukan kebocoran label file, tetapi bisa membuat eval terlalu
  mudah; review dataset diperlukan saat menambah kasus.

### T10. Log injection / data palsu di UI

- **Vektor:** pesan log berisi HTML/script, newline, atau teks menyesatkan.
- **Mitigasi:** React meng-escape teks secara default (tidak memakai
  `dangerouslySetInnerHTML`); API mengembalikan JSON; UI menampilkan evidence
  sebagai teks. Error API memakai envelope tetap tanpa stack trace.
- **Residual risk:** social engineering terhadap reviewer; tidak ada sanitasi
  semantik isi log.

### T11. Cross-origin access / CORS

- **Vektor:** halaman web lain memanggil API dari browser korban.
- **Mitigasi:** backend tidak menambahkan middleware CORS permisif; dashboard
  memakai same-origin proxy (`/api`). Browser default memblokir cross-origin
  request tanpa header CORS.
- **Residual risk:** klien non-browser (curl) tetap bisa memanggil API; lihat
  T4.

### T12. Supply chain dan dependency

- **Vektor:** dependency Python/npm yang rentan atau ikut ter-compromise.
- **Mitigasi:** versi dependency di-pin dengan range di `pyproject.toml` dan
  `package-lock.json`; image dibangun dari `python:3.12-slim`; tidak ada
  dependency LLM SDK (hanya `httpx`).
- **Residual risk:** belum ada SBOM, image scanning, atau `pip-audit`/`npm
  audit` di CI. Jalankan audit sebelum rilis.

### T13. Akses langsung ke database / volume

- **Vektor:** siapa pun dengan akses host Docker bisa membaca volume
  `postgres_data` atau mengeksekusi `docker compose exec db`.
- **Mitigasi:** port DB tidak dipublikasikan; kredensial dev hanya placeholder;
  akses Compose terbatas ke user host.
- **Residual risk:** host compromise = compromise total. Untuk produksi,
  gunakan DB terkelola, enkripsi at-rest, dan least-privilege user.

## 5. Kontrol keamanan yang diverifikasi di repo

| Kontrol | Bukti |
|---|---|
| `.env` tidak masuk git/image | `.gitignore`, `.dockerignore`, image tidak meng-copy `.env` |
| DB tidak dipublikasikan | `infra/docker-compose.yml` (service `db` tanpa `ports`) |
| Error API tidak membocorkan stack trace | `app/main.py` handler `INTERNAL_ERROR` generik |
| Provider error tidak memuat key/body | `app/providers/llm/openai_compatible.py` hanya status code |
| Evidence reference divalidasi | `app/services/investigation.py::_validate_output` |
| Output invalid tidak disimpan sukses | test `apps/api/tests/test_investigation.py` |
| Eval tidak membaca label sebelum run | `eval/run_eval.py`, `eval/tests/test_dataset_contract.py` |
| Eval output bebas secret | `eval/tests/test_dataset_contract.py::test_generated_results_do_not_contain_secrets` |
| Tidak ada API key di bundle web | `grep -rE "LLM_API_KEY|sk-[A-Za-z0-9]{10,}" apps/web/dist` (setelah build) |

## 6. Residual risk yang diterima untuk MVP

1. **Tanpa autentikasi** — hanya untuk lokal/demo. Release publik diblokir
   sampai auth + TLS + rate limit tersedia.
2. **Tanpa rate limiting/queue** — cocok untuk satu operator; bukan beban
   produksi.
3. **Provider nyata belum dievaluasi** — semua angka kualitas di repo berasal
   dari mock baseline, bukan model produksi.
4. **Belum ada image/dependency scanning otomatis** di pipeline saat ini.
5. **Prompt injection belum diuji dengan model nyata**; hanya guard prompt dan
   validasi output yang tersedia.

## 7. Catatan operasional

- Jangan menaruh API key di file yang di-commit, issue, screenshot, atau eval
  output.
- Gunakan `API_PORT=8010` bila port 8000 dipakai proses lain; jangan mematikan
  container milik proyek lain.
- Hapus data demo dengan script cleanup yang discope ke service/window, bukan
  dengan menghapus volume database.
- Sebelum demo: jalankan `docker compose config -q`, test backend, build web,
  dan eval harness; pastikan tidak ada secret di diff.
