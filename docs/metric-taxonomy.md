# Metric Taxonomy — v1 (FROZEN)

Status: **dibekukan pada T1**. T3 (detection) dan T4 (scenario generator) wajib
memakai nama, unit, label, dan semantik di dokumen ini. Perubahan berikutnya
harus mengubah dokumen ini lebih dulu dan disepakati, bukan diam-diam di kode.

Nama metrik disimpan di kolom `metric_points.metric_name`; unit di
`metric_points.unit`; label di `metric_points.labels` (JSON object). Nilai
`value` bertipe float. Semua timestamp UTC.

## Ringkasan kontrak

| Metric name | Tipe | Unit | Label wajib | Sumber |
|---|---|---|---|---|
| `http_requests_total` | counter | count | `route`, `method`, `status_class` | demo service / API |
| `http_request_duration_ms` | sample per request | ms | `route` | demo service / API |
| `db_pool_used` | gauge | connections | — | demo service |
| `db_pool_max` | gauge | connections | — | demo service |

Nama metrik memakai `snake_case`, satuan sudah terkandung di nama bila relevan
(`_ms`, `_total`). Jangan menambahkan suffix `_seconds` atau mengubah unit di
tengah jalan.

## 1. `http_requests_total`

- **Definisi (klarifikasi T3, mengikat):** setiap metric point merepresentasikan
  **satu increment request** dengan `value = 1`, dipisah per `route`, `method`,
  dan `status_class`. Jumlah request dalam window adalah `SUM(value)`, bukan
  selisih counter antar-scrape. Ini menggantikan kalimat "counter monotonik;
  hitung kenaikan max-min" pada versi T1.
- **Tipe:** event increment per request (bukan snapshot nilai kumulatif proses).
  Karena itu `value` selalu `1` untuk data yang dihasilkan demo service.
- **Unit:** `count` (integer, dikirim sebagai float).
- **Label wajib:**
  - `route` — template route, mis. `/api/checkout`, bukan URL mentah dengan ID.
  - `method` — `GET`, `POST`, dst. (uppercase).
  - `status_class` — `2xx`, `3xx`, `4xx`, `5xx`.
- **Pengambilan sampel:** satu point per request, `recorded_at` = waktu request
  selesai. Jangan mengirim nilai kumulatif periodik.
- **Dipakai untuk:** error rate (`SUM(value) WHERE status_class = '5xx'` dibagi
  `SUM(value)`), request rate, dan minimum sample size (blueprint: minimal 20
  request per window 5 menit untuk rule error rate).
- **Larangan:** jangan memakai user ID, trace ID, atau path mentah di label
  (cardinality tinggi).

## 2. `http_request_duration_ms`

- **Definisi:** durasi satu request HTTP dalam milidetik.
- **Tipe:** **satu sample per request** (bukan histogram, bukan pre-agregated,
  bukan p95 yang sudah dihitung).
- **Unit:** `ms` (float).
- **Label wajib:** `route`.
- **Pengambilan sampel:** setiap request menghasilkan tepat satu point dengan
  `recorded_at` = waktu request selesai. Jangan mengirim bucket histogram.
- **Dipakai untuk:** p95 latency (blueprint: threshold 2 detik).
- **Larangan:** jangan mengirim `http_request_duration_p95` atau nilai
  pre-agregated lain. Agregasi adalah tanggung jawab detection.

### Cara menghitung p95 (kontrak T3/T4)

p95 **dihitung dari sampel mentah** `http_request_duration_ms` di dalam window,
bukan dibaca dari metrik yang sudah diagregasi:

1. Ambil semua sample dengan `metric_name = 'http_request_duration_ms'` untuk
   service dan window yang sama.
2. Pastikan jumlah sample memenuhi minimum (blueprint: 20).
3. Urutkan nilai ascending.
4. `rank = ceil(0.95 * n)`, p95 = nilai pada index `rank - 1` (nearest-rank,
   tanpa interpolasi).

Karena satu request = satu sample, p95 dapat direproduksi dan diuji. Jangan
menghitung p95 dari rata-rata per interval.

## 3. `db_pool_used`

- **Definisi:** jumlah koneksi database yang sedang terpakai dari pool.
- **Tipe:** gauge (boleh naik/turun).
- **Unit:** `connections`.
- **Label:** tidak ada label wajib. Bila demo service memantau lebih dari satu
  pool, tambahkan label `pool` dan dokumentasikan di sini sebelum dipakai.
- **Pengambilan sampel:** satu point per interval scrape.
- **Dipakai untuk:** rule `db_pool_exhaustion` (blueprint: utilisasi > 90%).
  Detection T3 menghitung rasio window sebagai
  `max(db_pool_used) / max(db_pool_max)` atas sampel mentah di window, bukan
  rasio rata-rata.

## 4. `db_pool_max`

- **Definisi:** kapasitas maksimum pool koneksi database.
- **Tipe:** gauge (umumnya konstan selama proses hidup).
- **Unit:** `connections`.
- **Label:** tidak ada label wajib (aturannya sama dengan `db_pool_used`).
- **Dipakai untuk:** penyebut rasio utilisasi:
  `db_pool_used / db_pool_max`. Jika `db_pool_max` 0 atau tidak ada, rule tidak
  boleh dievaluasi dan tidak boleh membuat incident.

## Aturan umum

- Window detection default 5 menit; nilai threshold adalah konfigurasi demo,
  bukan standar universal production.
- Service dan environment selalu menjadi scope query (bukan label metrik);
  evidence dari service/window lain tidak boleh dikaitkan.
- Metrik baru di luar tabel ini **tidak boleh** dipakai T3/T4 tanpa memperbarui
  dokumen ini dan test kontraknya.
- Counter dan gauge disimpan sebagai point bertimestamp; detection melakukan
  agregasi. Jangan menyimpan hasil agregasi sebagai pengganti data mentah.
