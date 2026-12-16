VERDICT: FAIL

## EVIDENCE

- Scope ditinjau: 11 file milik SMOKE-6. File kotor lain diabaikan sesuai dispatch.
- Generator deterministik lulus: `bad_deploy --dry-run --base-time 2025-12-03T12:00:00Z` menghasilkan 1 deployment, 2 failure, 1 recovery terpisah, window UTC 300 detik, service sintetis `smoke-bad-deploy-demo`.
- Focused old+new gate lulus:
  - `docker compose ... run --rm --no-deps api python -m pytest -q tests/test_scenario_db_pool_exhaustion.py tests/test_scenario_bad_deploy.py tests/test_alert_collector.py tests/test_llm_mock.py`
  - hasil: `17 passed, 1 warning in 11.67s`.
- Eval gate lulus: `16 passed in 0.16s`.
- Compose/config gate lulus dengan placeholder lokal: local config `0`, production config `0`, `scripts/check_prod_config.py` menghasilkan `OK: production compose + image checks passed`.
- `git diff --check` untuk seluruh scope lulus.
- Image lokal terpasang menjalankan collector sebagai `uid=10001(app)`; mountpoint image `10001:10001 755 /var/lib/investigator-smoke`. Collector hidup berstatus `healthy`; POST nyata mengembalikan `200` dan JSON ticket valid.
- Focused PostgreSQL/FastAPI lifecycle lulus: `test_bad_deploy_full_api_sequence` bersama smoke clear regression menghasilkan `2 passed`.
- Mock LLM mapping deterministik ada di `apps/api/app/providers/llm/mock.py:51-62`; focused test lulus.
- Cleanup tetap hanya menghapus telemetry/metric/deployment pada service+environment+window dan tidak menghapus incident, terlihat di `scripts/run_scenario.py:854-922`.
- Production checker memastikan `alert-collector` absen dari production stack.
- Static scan scope tidak menemukan hardcoded secret, `os.system`, `shell=True`, `eval`, `exec`, pickle, atau SQL f-string.

## ISSUES

1. **HIGH — CLI `--verify` dapat sukses tanpa satu pun ticket terkirim dan tidak membuktikan deployment evidence.**
   - Lokasi: `scripts/run_scenario.py:763-851`.
   - Bukti: fungsi hanya memeriksa detection action, status investigation, auto-resolve, status incident, lalu mengembalikan `ticket_id` apa pun. Tidak ada GET `/events`, tidak ada assertion create/resolve, idempotency key, duplicate create, maupun `detail.evidence` bertipe deployment.
   - Repro bounded memakai client palsu tanpa collector: fungsi mengembalikan `{'incident_id': 'i', 'investigation_id': 'v', 'ticket_id': None, 'clear_cycles': 1, 'status': 'resolved'}`.
   - Dampak: command yang didokumentasikan sebagai E2E dapat exit 0 ketika provider ticket mati/tidak dikonfigurasi, ticket create/resolve hilang, atau evidence deployment hilang. Test-only collector assertion tidak memenuhi kontrak CLI eksplisit.
   - Perbaikan: beri runner endpoint collector lokal eksplisit; snapshot/filter event per incident; wajibkan create dan resolve, satu create, key sama pada semua event, ticket ID non-null, serta deployment evidence pada detail investigation sebelum sukses.

2. **HIGH — Makefile membuka shell injection melalui `SCENARIO` dan `BASE_TIME`.**
   - Lokasi: `Makefile:97-106`.
   - Repro: `make -n scenario 'SCENARIO=db_pool_exhaustion; printf INJECTED' 'BASE_TIME=2025-12-03T12:00:00Z; printf BASE_INJECTED'` mencetak command dengan kedua `printf` sebagai command shell. Repro serupa berhasil untuk `bad-deploy` dan `scenario-cleanup`.
   - Dampak: nilai parameter Make yang tidak dipercaya menjalankan shell lokal/CI.
   - Perbaikan: validasi allowlist scenario dan format timestamp sebelum interpolasi, lalu quote argumen shell atau pindahkan parameter lewat environment/argv aman.

3. **HIGH — Scenario loader menerima registry pilot/external dan check tanpa content assertion.**
   - Lokasi: `scripts/run_scenario.py:124-161`, `scenarios/bad_deploy.yaml:3-14`.
   - Repro: file `bad_deploy.yaml` sementara dengan `base_url: https://pilot.example.com` dan check tanpa `expect_json` berhasil dimuat; output: `s demo {'check': 'health', ...}`.
   - Penyebab: loader mengambil sebagian field secara manual, membuang `base_url`, path, dan assertion, tidak memakai validator registry `apps/api/app/smoke/registry.py:45-77,84-114`.
   - Dampak: config E2E dapat menyelundupkan URL eksternal/pilot dan kehilangan mandatory content assertion tanpa fail-closed.
   - Perbaikan: parse dokumen lewat model registry yang sama, lalu tambahan allowlist identitas sintetis dan host lokal/reserved yang eksplisit.

4. **HIGH — Collector tidak fail-closed untuk JSON rusak/oversize/path dan `/events` crash pada JSONL korup.**
   - Lokasi: `scripts/alert_collector.py:29-60`.
   - Repro:
     - `POST /anything {}` menghasilkan `200` dan `LOCAL-unknown`.
     - malformed body `{` menghasilkan `200` dan ditulis sebagai objek `_raw`.
     - `Content-Length: x` melempar `ValueError` dan memutus koneksi.
     - JSONL berisi `{bad` membuat GET `/events` melempar `JSONDecodeError` dan client menerima `RemoteDisconnected`.
   - Bukti tambahan: `rfile.read(length)` tidak punya batas ukuran; `/events` membaca dan mem-parse seluruh file ke memori.
   - Dampak: input lokal yang rusak dapat diterima sebagai ticket, menghabiskan memori, atau mematikan request inspection. Ini melanggar acceptance collector eksplisit.
   - Perbaikan: hanya terima `POST /tickets`; wajibkan Content-Length integer dalam batas kecil; tolak malformed/non-object; batasi fields minimum; tangani JSONL korup per baris dan batasi event terakhir.

5. **MEDIUM — Collector build/order bergantung image tag yang sudah ada.**
   - Lokasi: `infra/docker-compose.yml:24-29,87-111`.
   - Repro: `docker compose ... build alert-collector` menghasilkan `No services to build`; service collector hanya memakai `image: ai-incident-investigator-api`, tanpa `build` atau `depends_on` ke API.
   - Dampak: probe berhasil karena image lokal sudah tersedia. Clean targeted `up alert-collector` gagal menarik tag lokal; ordering terhadap build API tidak dipastikan. Klaim clean Compose belum terbukti.
   - Perbaikan: beri collector build definition yang sama, atau dependency/build service eksplisit yang menjamin image ada sebelum create.

6. **MEDIUM — Auto-resolve loop tidak bounded dan membaca sumber setting berbeda dari API runtime.**
   - Lokasi: `scripts/run_scenario.py:821-832`; setting API di `apps/api/app/core/config.py:228-230`.
   - Bukti: runner membaca raw `os.environ`, sedangkan engine memakai cached `Settings`; `DETECTION_AUTO_RESOLVE_CLEARS=1000000000` diterima Settings dan akan membuat satu miliar HTTP request. Hanya `<=0` ditolak runner.
   - Dampak: mismatch setting membuat verifikasi salah jumlah clear; nilai besar menggantung command jauh melewati timeout operasional.
   - Perbaikan: satu sumber setting tervalidasi dengan batas atas kecil; tambahkan deadline total dan validasi jumlah cycle.

7. **MEDIUM — E2E test bocorkan collector bila assertion awal gagal.**
   - Lokasi: `apps/api/tests/test_scenario_bad_deploy.py:68-173`, khusus cleanup `159-161`.
   - Bukti: server dibuat sebelum assertions, tetapi shutdown bukan dalam `finally`. Kegagalan baris 75-158 meninggalkan server/thread hidup.
   - Dampak: test berikut dapat flaky dan resource bocor; acceptance meminta cleanup failure-safe.
   - Perbaikan: bungkus seluruh lifecycle setelah start dalam `try/finally`, lalu lakukan assertions event sesudah cleanup.

8. **MEDIUM — Scenario path traversal diterima.**
   - Lokasi: `scripts/run_scenario.py:102-117`.
   - Repro: `load_scenario('../outside', root)` berhasil dan mencetak `loaded ../outside` ketika file valid tersedia di parent.
   - Dampak: argumen scenario dapat membaca YAML di luar direktori registry; digabung Make target, boundary scenario tidak fail-closed.
   - Perbaikan: allowlist ID (`[a-z0-9_]+`) dan pastikan resolved path tetap di bawah `SCENARIOS_DIR`.

## COVERAGE LIMITS

- Real Compose full `bad_deploy --verify` dari data bersih tidak dijalankan ulang setelah volume fix. Live collector/volume POST terbukti, tetapi itu tidak membuktikan pipeline container penuh. Karena CLI sendiri tidak memvalidasi event ticket, coverage gap ini blocker, bukan sekadar catatan.
- Full backend dijalankan dua kali dan masing-masing menghasilkan `288 passed, 1 failed, 1 skipped`; failure berpindah antara test detection karena service tambahan dari DB bersama. Focused failing tests lulus sendiri. Ini menunjukkan isolasi disposable DB saat gate tidak dapat dipercaya pada lingkungan Compose aktif; tidak diklaim sebagai regresi SMOKE-6, tetapi klaim full gate hijau tidak terverifikasi independen.
- Collector concurrency write tidak direproduksi karena implementasi memakai single-threaded `HTTPServer`; ini menserialisasi request, tetapi juga tidak menguji lifecycle concurrency nyata.
- Tidak ada external HTTP, pilot, secret nyata, shared/prod DB, deploy, push, stage, commit, atau Hermes-Office.

REPORT_READY: .loop/tasks/SMOKE-6-REVIEW.review.md
