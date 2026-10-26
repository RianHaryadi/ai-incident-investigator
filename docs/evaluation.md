# Evaluation — held-out regression baseline (T7)

Dokumen ini menjelaskan dataset, definisi metrik, cara menjalankan harness, dan
hasil run terakhir. Fokusnya **regression testing pipeline**, bukan benchmark
kualitas model AI.

> **Mock bukan klaim kualitas.** Provider default `mock` deterministik dan
> offline. Ia memetakan `incident.rule_id` ke cause (`db_pool_exhaustion` →
> `database_connection_pool_exhaustion`, `error_rate_spike` →
> `upstream_dependency_error`) dan selalu mengutip evidence pertama yang
> dikirim. Metrik di bawah mengukur determinisme prompt construction,
> validasi, persistence, dan perilaku baseline tersebut. Metrik ini **tidak**
> boleh dipakai sebagai klaim performa model produksi. Untuk klaim kualitas,
> jalankan provider nyata pada dataset yang sama dan bandingkan.

## 1. Pemisahan dataset dan ground truth (no leakage)

| Artefak | Isi | Siapa yang membaca |
|---|---|---|
| `eval/cases/*.json` | 18 kasus held-out: metadata incident, service, evidence | `eval/dataset.py` → prompt builder backend |
| `eval/labels/*.json` | `expected_root_cause`, `acceptable_causes`, evidence relevan vs distractor | **hanya** `eval/scoring.py`, setelah semua investigasi selesai |
| `scenarios/db_pool_exhaustion.yaml` | ground truth skenario demo/development | scenario runner, test, bukan eval held-out |

Jaminan struktural:

1. Loader kasus menolak key di luar schema (`expected_root_cause` dan field
   label lain akan error). Jadi label tidak bisa diselipkan ke input.
2. `eval/harness.py` tidak meng-import `eval.scoring` atau `load_labels`.
3. `eval/run_eval.py` memanggil `run_cases()` sampai selesai, **baru** memanggil
   `load_labels()`. Urutan ini diuji di
   `eval/tests/test_dataset_contract.py`.
4. Prompt backend hanya dibangun dari baris DB yang berasal dari case input
   (incident, service, telemetry, deployment). Label tidak pernah masuk DB.
5. Test tambahan memastikan identifier ground truth literal tidak tertulis di
   file case.

Held-out berarti kasus eval tidak dipakai sebagai contoh few-shot, fixture
prompt, atau data development. Dataset development tetap skenario
`db_pool_exhaustion`; eval memakai service `eval-*` yang dibersihkan setelah
run.

## 2. Dataset

- 18 kasus (melebihi minimum 15), semuanya dijalankan setiap run.
- Dua rule detection: `db_pool_exhaustion` dan `error_rate_spike`.
- Root cause beragam: pool exhaustion, connection leak, pool configuration
  mismatch, noisy-neighbour saturation, upstream dependency, deployment
  regression, memory exhaustion, DNS failure, cache stampede, TLS expiry,
  capacity/config drift, traffic surge.
- Setiap kasus punya minimal satu **distractor**: evidence yang tidak relevan
  (probe `/health`, batch job malam, deployment di luar window, log insiden
  serupa dengan cause berbeda, atau metric route lain).
- Skenario "incident serupa tapi beda root cause" muncul misalnya di
  `eval-003-pool-behind-errors` (rule error-rate, cause sebenarnya pool),
  `eval-004-leak`/`eval-014-leak-2` (rule pool, cause sebenarnya leak), dan
  `eval-006-oom`/`eval-008-dns`/`eval-013-tls` (error-rate dengan cause non-DB).
- 4 kasus sengaja menaruh dua distractor di urutan relevance teratas
  (`eval-002`, `eval-005`, `eval-011`, `eval-017`), sehingga mock mengutip
  evidence yang tidak mendukung klaim. Ini menguji `unsupported_claim_rate`.

Setiap kasus menyumbang 2 hipotesis dari mock (36 klaim per run).

## 3. Definisi metrik

| Metrik | Definisi | Denominator |
|---|---|---|
| `top1_accuracy` | Proporsi kasus yang hipotesis rank-1-nya punya cause ∈ `acceptable_causes`. Run `failed` dihitung salah. | semua kasus |
| `mrr` | Mean reciprocal rank: `1/rank` hipotesis pertama yang cause-nya acceptable; 0 bila tidak ada. Run `failed` = 0. | semua kasus |
| `evidence_validity` | Proporsi evidence reference (supporting + contradicting) di report yang resolve ke evidence yang tertaut ke incident. | seluruh citation di report |
| `unsupported_claim_rate` | Proporsi hipotesis yang `supporting_evidence_ids`-nya **tidak** memuat satu pun evidence relevan menurut label. Hipotesis tanpa supporting evidence dihitung unsupported. | seluruh hipotesis di report `completed` |
| `recall_at_3` (tambahan) | Proporsi kasus yang punya minimal satu hipotesis acceptable di rank ≤ 3. | semua kasus |

Catatan:

- `evidence_validity` diharapkan 1.0 karena backend menolak seluruh report yang
  menyitir ID di luar evidence set (`EVIDENCE_REFERENCE_INVALID`) dan tidak
  menyimpan report sukses. Nilai < 1.0 berarti ada bug validasi/persistence.
- `unsupported_claim_rate` menilai **dukungan evidence**, bukan benar/salahnya
  cause. Bisa terjadi cause benar tetapi support hanya distractor (lihat kasus
  002/011/017).
- Metrik tidak mengukur kualitas bahasa, kalibrasi confidence, latency, atau
  biaya model nyata. Mock tidak melakukan network call.

## 4. Cara menjalankan

Prasyarat: stack DB hidup dan sudah dimigrasi (lihat README bagian Setup).

```bash
make eval
# atau:
mkdir -p eval/results
docker compose -f infra/docker-compose.yml run --rm \
  --user "$(id -u):$(id -g)" \
  -v "$(pwd)/eval/results:/app/eval/results" \
  api python -m eval.run_eval

# kontrak dataset + unit test metric (tanpa menulis hasil)
make test-eval
```

Harness memaksa `LLM_PROVIDER=mock` dan menolak provider lain. Ia membuat baris
`eval-*` di database lalu menghapusnya lagi (kecuali `--keep-data`). Output:

| File | Isi |
|---|---|
| `eval/results/latest.json` | schema version, dataset fingerprint, provider metadata, `metrics`, dan `cases[]` (result + score) |
| `eval/results/latest.jsonl` | satu objek JSON per kasus |
| stdout | ringkasan JSON (metrics + path output) |

Exit code `0` berarti semua 18 kasus selesai dieksekusi dan output ditulis.
Angka metrik rendah tidak menggagalkan harness; itu tugas reviewer/regression
policy.

## 5. Hasil run terakhir

Run: **2026-10-24**, dataset fingerprint `b1cefa9bd4690be2`, provider
`mock`/`mock-model` mode `valid`, 18/18 kasus `completed`, 0 `failed`.

```json
{
  "case_count": 18,
  "completed_count": 18,
  "failed_count": 0,
  "top1_accuracy": 0.333333,
  "mrr": 0.361111,
  "recall_at_3": 0.388889,
  "evidence_validity": 1.0,
  "claim_count": 36,
  "supported_claim_count": 28,
  "unsupported_claim_count": 8,
  "unsupported_claim_rate": 0.222222,
  "evidence_reference_count": 54,
  "valid_evidence_reference_count": 54
}
```

Interpretasi:

- **top-1 33,3% (6/18)** dan **MRR 0,361**: sesuai ekspektasi baseline, mock
  hanya benar ketika `rule_id` kebetulan cocok dengan root cause sebenarnya.
  Ia tidak menganalisis isi evidence. Angka ini bukan performa AI.
- **recall@3 38,9% (7/18)**: satu kasus (`eval-015-capacity-drift`) tertangkap
  di rank 2, memberi MRR 0,5.
- **evidence validity 100% (54/54 citation)**: validator backend bekerja;
  tidak ada report sukses yang menyitir evidence di luar incident.
- **unsupported claim rate 22,2% (8/36)**: mock mengutip dua evidence
  teratas menurut ranking relevance. Di 4 kasus yang distractor-nya sengaja
  diberi relevance tinggi, kedua hipotesis hanya didukung distractor. Ini
  contoh kegagalan support quality yang harus ditangkap evaluasi, meskipun
  cause-nya kadang benar.

Per-kasus (ringkas):

| Case | Status | Expected cause | Mock top-1 | Top-1 | RR | Unsupported |
|---|---|---|---|---|---|---|
| eval-001-pool | completed | database_connection_pool_exhaustion | database_connection_pool_exhaustion | ✅ | 1.0 | 0/2 |
| eval-002-upstream | completed | upstream_dependency_error | upstream_dependency_error | ✅ | 1.0 | 2/2 |
| eval-003-pool-behind-errors | completed | database_connection_pool_exhaustion | upstream_dependency_error | ❌ | 0.0 | 0/2 |
| eval-004-leak | completed | connection_leak | database_connection_pool_exhaustion | ❌ | 0.0 | 0/2 |
| eval-005-deploy-regression | completed | deployment_regression | upstream_dependency_error | ❌ | 0.0 | 2/2 |
| eval-006-oom | completed | memory_exhaustion | upstream_dependency_error | ❌ | 0.0 | 0/2 |
| eval-007-noisy-neighbour | completed | noisy_neighbor_saturation | database_connection_pool_exhaustion | ❌ | 0.0 | 0/2 |
| eval-008-dns | completed | dns_resolution_failure | upstream_dependency_error | ❌ | 0.0 | 0/2 |
| eval-009-pool-config | completed | pool_configuration_mismatch | database_connection_pool_exhaustion | ❌ | 0.0 | 0/2 |
| eval-010-cache-stampede | completed | cache_stampede | upstream_dependency_error | ❌ | 0.0 | 0/2 |
| eval-011-upstream-2 | completed | upstream_dependency_error | upstream_dependency_error | ✅ | 1.0 | 2/2 |
| eval-012-pool-2 | completed | database_connection_pool_exhaustion | database_connection_pool_exhaustion | ✅ | 1.0 | 0/2 |
| eval-013-tls | completed | tls_certificate_expiry | upstream_dependency_error | ❌ | 0.0 | 0/2 |
| eval-014-leak-2 | completed | connection_leak | database_connection_pool_exhaustion | ❌ | 0.0 | 0/2 |
| eval-015-capacity-drift | completed | capacity_or_configuration_drift | upstream_dependency_error | ❌ | 0.5 | 0/2 |
| eval-016-pool-3 | completed | database_connection_pool_exhaustion | database_connection_pool_exhaustion | ✅ | 1.0 | 0/2 |
| eval-017-upstream-3 | completed | upstream_dependency_error | upstream_dependency_error | ✅ | 1.0 | 2/2 |
| eval-018-traffic-surge | completed | traffic_surge | upstream_dependency_error | ❌ | 0.0 | 0/2 |

## 6. Failure analysis dan regression policy

Kegagalan yang terlihat pada baseline ini adalah **keterbatasan mock**, bukan
bukti model gagal:

1. **Cause hanya dari `rule_id`.** Semua kasus `error_rate_spike` dijawab
   `upstream_dependency_error`; semua `db_pool_exhaustion` dijawab pool
   exhaustion. Padahal root cause sebenarnya bisa deployment regression, DNS,
   TLS, memory, cache stampede, atau traffic surge.
2. **Evidence dipilih berdasarkan ranking relevance, bukan analisis.** Dua
   evidence teratas selalu dikutip. Distractor dengan `relevance_reason`
   "5xx ratio"/"ConnectionTimeout error log" bisa mengalahkan evidence yang
   benar-benar relevan.
3. **Confidence tidak terkalibrasi.** Mock selalu memakai 0,82/0,41. Jangan
   menafsirkan angka ini sebagai probabilitas.

Regression policy:

- Setiap kali bug pipeline ditemukan, tambahkan kasus held-out baru (atau
  distractor baru) dan simpan `latest.json` sebelum/sesudah perbaikan.
- Bandingkan metrik, tetapi **jangan** menaikkan ambang kualitas berdasarkan
  baseline mock. Ambang kualitas hanya bermakna untuk provider nyata.
- Jika `evidence_validity` < 1.0 atau ada `failed` yang tidak diharapkan,
  perlakukan sebagai bug release-blocking.
- Jika `unsupported_claim_rate` naik tanpa perubahan dataset, selidiki prompt
  builder/ranking/validator.

## 7. Keterbatasan

- Dataset sintetis dan kecil (18 kasus); tidak mewakili distribusi produksi.
- Hanya Bahasa Inggris untuk isi evidence; tidak ada uji multibahasa.
- Hanya dua rule detection yang ada di MVP.
- Tidak mengukur latency/biaya provider nyata; mock tidak melakukan I/O.
- Tidak mengukur kualitas rationale atau kegunaan `next_checks`.
- Tidak ada evaluasi prompt injection otomatis; threat model membahas vektor
  ini secara terpisah di [`docs/threat-model.md`](threat-model.md).
- Hasil bergantung pada konfigurasi `detection_window_seconds` (default 300)
  dan prompt budget default; ubah hanya dengan mencatat versi dataset/prompt.
