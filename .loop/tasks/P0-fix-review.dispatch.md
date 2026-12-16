TAHAP 0 — Fix hasil review P0A/P0B

Mode: implementasi sempit. Baca `.loop/tasks/P0A-prod-config-readiness.review.md` dan `.loop/tasks/P0B-prod-compose-images.review.md`. Muat skill test-driven-development + security-audit. Jangan commit/push/deploy/baca .env/secret/stash/reset.

Keputusan lead; kerjakan hanya ini:
1. Web prod image: install `openssl` eksplisit dan build-time assert command tersedia. Tambah web healthcheck `/healthz` di prod compose dan static checker.
2. Alert production: karena target sudah Telegram grup IT, jadikan `ALERT_TELEGRAM_BOT_TOKEN` dan `ALERT_TELEGRAM_CHAT_ID` wajib `${VAR:?}` pada migrate+api; webhook tetap opsional. Perbaiki comment env. Jangan print nilai.
3. DATABASE_URL validation: parse host dengan `sqlalchemy.engine.make_url`, tolak host localhost, host.docker.internal, 0.0.0.0, IPv4/IPv6 loopback. Jangan substring-match hostname. Tambah RED/GREEN tests.
4. Migration readiness path: tambah Settings env `ALEMBIC_SCRIPT_LOCATION` default yang tetap cocok local; production compose set `/app/migrations`; health memakai settings path, bukan relatif `app.__file__`. Tambah test.
5. Sinkronkan kontrak HealthReady: regenerate `packages/contracts/openapi/openapi.json`, `apps/web/src/types/api.ts`, update exact health response di `docs/api.md`.
6. Static checker: cek web healthcheck dan explicit hashing tool; ubah assertion collector/mock agar parsed/targeted, bukan substring raw.
7. Makefile: dev stage sudah diperbaiki; pastikan target test memakai `python -m pytest` agar console PATH tidak rapuh. Hanya ubah baris pytest terkait.

Owned files:
- apps/api/app/core/config.py
- apps/api/app/api/v1/endpoints/health.py
- apps/api/tests/test_production_config.py
- apps/api/tests/test_readiness.py
- infra/docker-compose.prod.yml
- infra/docker/web.Dockerfile
- scripts/check_prod_config.py
- packages/contracts/openapi/openapi.json
- apps/web/src/types/api.ts
- docs/api.md
- Makefile

Terlarang: file lain, Growvia, .env*, history.

Acceptance:
- RED tests untuk host guard/path; GREEN narrow.
- `python scripts/check_prod_config.py` hijau.
- Prod compose config sukses dengan placeholder, gagal bila Telegram var hilang.
- Build web prod sukses dan `command -v openssl` ada.
- Backend full 156+ lulus pada DB disposable; eval 16; web 14 + build.
- Jangan start/deploy stack.
- Tulis `.loop/tasks/P0-fix-review.result.md` first line STATUS: done|blocked, lalu FILES CHANGED/SUMMARY/RED/GREEN/NOTES. Print REPORT_READY dan selesai.
