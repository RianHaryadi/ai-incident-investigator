VERDICT: FAIL

## EVIDENCE

- Branch benar: `feat/smoke-monitoring`; Step 6 tetap unstaged/untracked. Tidak ada source edit, stage, commit, push, deploy, pilot, shared/prod DB, atau Hermes-Office.
- Review finding lama:
  1. **HIGH CLI verify — PARTIAL, masih gagal fail-closed.** Deployment evidence diwajibkan di `scripts/run_scenario.py:1081-1086`; `ticket_id` non-empty di `1115-1120`; tepat satu `create`, minimal satu `resolve`, urutan create/resolve, dan satu key non-empty di `968-1010`; Make meneruskan collector URL di `Makefile:123-124`. Namun collector corruption signal diabaikan, lihat ISSUE 2.
  2. **HIGH Make injection — CLOSED.** Allowlist parse-time ada di `Makefile:15-18`; recipe hanya memakai `"$$SCENARIO"`/`"$$BASE_TIME"` di `106-127`. Repro reviewer `BASE_TIME=2025-12-03T12:00:00Z$(touch <scratch-marker>)` memberi `rc=2`, marker tidak dibuat, validator menolak. Contract host ada 7 test di `apps/api/tests/test_make_scenario_targets.py:40-92`; module skip eksplisit bila Makefile/make tidak ada di `20-25`, bukan collection crash.
  3. **HIGH registry boundary — CLOSED.** Loader memanggil production `parse_registry` di `scripts/run_scenario.py:185-214`; exact synthetic name/environment, critical tier, satu check di `216-231`; URL hanya http(s), tanpa userinfo, dan local/loopback/`.invalid` di `153-182`; scenario wajib assertion di `scenarios/bad_deploy.yaml:10-14`. Tidak ada call ke `service.base_url` setelah validasi.
  4. **HIGH collector — PARTIAL.** Exact POST path, bounded `Content-Length`, object JSON, required fields/event allowlist ada di `scripts/alert_collector.py:80-150`; bounded tail read dan corrupt-line count ada di `163-199`. Query masih masuk log, lihat ISSUE 3; corrupt-line error tidak menggagalkan runner, lihat ISSUE 2.
  5. **MEDIUM Compose build — CLOSED secara static.** Collector punya build sendiri, image sendiri, healthcheck, dan named volume di `infra/docker-compose.yml:96-121`; production checker memberi `OK: production compose + image checks passed`; production tidak memuat collector. Runtime clean build/E2E tidak dipromosikan karena blocker.
  6. **MEDIUM clear bound/settings — CLOSED dalam satu container env.** Runner membaca `get_settings().detection_auto_resolve_clears`, membatasi `1..10` di `scripts/run_scenario.py:903-926`, dan deadline total 120 detik di `1034-1040`. Running API yang belum direcreate masih dapat memakai env/cache lama, lihat ISSUE 4.
  7. **MEDIUM test cleanup — CLOSED.** Server shutdown, close, dan join berada dalam `finally` di `apps/api/tests/test_scenario_bad_deploy.py:478-543`.
  8. **MEDIUM traversal — CLOSED.** ID allowlist dan resolved-parent containment ada di `scripts/run_scenario.py:133-150`.
- Seam event cap: collector mengembalikan paling banyak 100 (`scripts/alert_collector.py:35-36,199`), runner memfilter incident target (`scripts/run_scenario.py:973-977`) dan fail bila target/create hilang (`978-988`). Event unrelated tidak dapat membuat false success. Konstanta runner 500 di `85,965` tidak memperluas response collector.
- Hygiene: `git diff --check` PASS; static added-line scan memberi nol hardcoded secret assignment, `os.system`, `shell=True`, `eval/exec`, pickle, dan SQL f-string; `apps/api/uv.lock` absent.
- Gate independen: `scripts/check_prod_config.py` PASS. Host Python aktif tidak punya pytest. Percobaan focused collector test dalam image mencapai pytest tetapi autouse `tests/conftest.py` meminta PostgreSQL localhost dan menghasilkan 26 setup errors; bukan hasil test perilaku.

## ISSUES

1. **HIGH — Registry scenario tidak dipakai detection API nyata; `make bad-deploy` tidak dapat membuat synthetic smoke incident pada stack normal.**
   - `Makefile:120-124` hanya start collector lalu menjalankan one-off runner; tidak memasok `SMOKE_REGISTRY_PATH` ke API runtime.
   - Detection selalu membaca `settings.smoke_registry_path` lewat `load_registry` di `apps/api/app/services/detection.py:530-544`, lalu mensyaratkan exact service registry di `599-613`.
   - Default lokal menunjuk `config/services.yaml` (`.env.example:92-98`); registry itu hanya memuat `hermes-office`, `kicauai`, `contentflow` (`config/services.yaml:33-74`), bukan `smoke-bad-deploy-demo`.
   - `README.md:316-328` menyebut `scenarios/bad_deploy.yaml` sebagai registry lokal, tetapi command tidak me-wire file itu ke API yang melakukan detection.
   - Dampak: real Compose E2E normal berhenti pada `smoke_check_failed` insufficient sample; CLI tidak bisa membuktikan create/investigation/resolve.
   - Fix: jalankan task-owned API runtime dengan `SMOKE_REGISTRY_PATH=scenarios/bad_deploy.yaml` dan required local ticket/mock env, atau sediakan Compose override/service khusus E2E; recreate API sebelum command.

2. **HIGH — Collector corruption dianggap sukses oleh verifier.**
   - Collector mengekspos corrupt-line count lewat `X-Skipped-Events` di `scripts/alert_collector.py:68-76,183-199`.
   - `_collector_events()` hanya memeriksa status/body di `scripts/run_scenario.py:942-965`; header error tidak dibaca.
   - Repro dengan response `events=[create, resolve]` plus `X-Skipped-Events: 1` menghasilkan `accepted_events 2`, sehingga lifecycle berikutnya lolos walau event store korup.
   - Dampak: command dapat exit 0 saat collector kehilangan event rusak; melanggar syarat “collector errors fail”.
   - Fix: wajibkan `X-Skipped-Events == 0` dan fail bila header malformed/nonzero; tambah test CLI untuk corruption signal.

3. **MEDIUM — Collector masih mencatat query string, termasuk potential secret.**
   - `scripts/alert_collector.py:135-138` mencetak format bawaan `BaseHTTPRequestHandler`; request line memuat query walau comment mengklaim tidak.
   - Repro `POST /tickets?dummy=marker` memberi `QUERY_LOGGED True`.
   - Dampak: token/query secret lokal masuk stdout/container logs.
   - Fix: log method + path tanpa query, atau nonaktifkan request logging; pin test query-secret absence.

4. **MEDIUM — `make bad-deploy` tidak menjamin atau mendokumentasikan clean-stack prerequisites secara lengkap.**
   - Target `Makefile:120-124` tidak start/health-wait API+DB, tidak migrate, tidak memasok `TICKET_PROVIDER=webhook`, `TICKET_WEBHOOK_URL`, `LLM_PROVIDER=mock`, atau scenario registry; `run --no-deps` sengaja tidak membawa dependency naik.
   - README hanya berkata jalankan stack dengan env block (`README.md:286-322`), tanpa langkah migrate dan tanpa perintah recreate/restart setelah env berubah. Runner CLI args tidak mengubah cached Settings milik API yang sudah hidup.
   - Dampak: command dari clean stack gagal koneksi; command pada stale stack memakai provider/registry/settings lama.
   - Fix: target khusus E2E menjamin db, migration, API recreate+healthy dengan env lokal eksplisit, atau dokumentasikan urutan exact zero-to-E2E dan enforce preflight.

## COVERAGE LIMITS

- Fail-closed stop setelah blocker registry/runtime dan collector corruption terkonfirmasi. Full disposable Compose `make bad-deploy` tidak dijalankan karena current wiring sudah membuktikan synthetic detection tidak tersedia pada API normal; menjalankannya tidak dapat memenuhi acceptance.
- Clean collector build, non-root volume write, health, migrations, create/deployment/investigation/resolve/same-key lifecycle tidak dire-run independen setelah blocker. Lead results dan fix artifacts tidak dianggap bukti pengganti.
- Production Compose manual interpolation membutuhkan placeholder operator env; hanya `scripts/check_prod_config.py` yang diverifikasi independen.
- Tidak ada external HTTP, pilot, secret value use, shared/prod DB, deploy, push, stage, commit, source edit, atau Hermes-Office.

REPORT_READY: .loop/tasks/SMOKE-6-REREVIEW.review.md
