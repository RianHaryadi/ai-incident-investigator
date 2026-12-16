TAHAP 0 — WP0B production compose + hardened images + dashboard Basic Auth

Mode: implementasi. Muat skill `app-observability-telemetry`, `security-audit`, dan `test-driven-development` melalui Hermes skill MCP sebelum kerja; sebutkan status load di result.

Aturan:
- Jangan commit, push, deploy, mengubah secret, membaca `.env`, atau mencetak nilai credential.
- Jangan stash/reset/revert perubahan existing. Tree kotor dan perubahan existing milik owner.
- Scope hanya Tahap 0. Jangan ubah Growvia. Jangan deploy hook/synthetic/per-service key.
- Untuk konfigurasi, buat runnable static/self-check lebih dulu dan buktikan RED sebelum edit, lalu GREEN.

File milik paket ini saja:
- infra/docker/api.Dockerfile
- infra/docker/web.Dockerfile
- infra/docker/nginx.conf
- boleh buat infra/docker/web-entrypoint.sh
- wajib buat infra/docker-compose.prod.yml
- boleh buat test konfigurasi minimal di scripts/check_prod_config.py atau apps/api/tests/test_prod_infra.py, pilih paling kecil

File terlarang: apps/api/app/**, file test milik WP0A, Growvia, .env*, README/docs, compose local infra/docker-compose.yml.

Kontrak yang diputuskan lead:
1. Production Compose baru, tidak mengubah compose local.
2. Service: db, migrate one-shot, api, scheduler satu replica, web. Jangan sertakan alert-collector.
3. Tidak boleh ada default password/demo/mock credential. Gunakan `${VAR:?message}` untuk env wajib. `APP_ENV=production`; `INVESTIGATION_AUTO_TRIGGER=true` di production compose. LLM provider/model/key wajib dari env. Alert env diteruskan, validator backend menentukan kelengkapan.
4. DB tidak publish host port. API tidak publish host port; hanya expose internal 8000. Web expose 80 untuk Coolify proxy. API ikut external Docker network bernama dari `INVESTIGATOR_NETWORK_NAME` dengan default aman `investigator-internal`; jelaskan hanya lewat comment compose, jangan docs.
5. Migration service menjalankan `alembic upgrade head`; api depends on migrate successful + db healthy. API punya healthcheck `/health/ready`. Scheduler depends API healthy dan memakai OPERATOR_API_KEY.
6. Resource production diberi restart policy; db volume persistent; healthchecks; scheduler tidak expose port.
7. API image runtime-only: jangan install `[dev]`, jangan COPY tests/eval/scenarios/client packages. Copy app, Alembic migration assets, dan hanya scheduler script yang diperlukan. Run non-root. Pastikan api/migrate/scheduler tetap jalan.
8. Web image run non-root bila praktis dengan nginx unprivileged; dashboard wajib Basic Auth menggunakan DASHBOARD_BASIC_AUTH_USER dan DASHBOARD_BASIC_AUTH_PASSWORD dari runtime env. Startup harus fail jika kosong. Jangan menulis credential ke log. `/healthz` boleh tanpa auth; semua SPA dan `/api/` wajib auth. API proxy tetap runtime Docker DNS-safe dan missing hashed assets tetap 404.
9. Tidak ada domain hardcoded karena domain user masih placeholder; Coolify domain diatur UI.

Acceptance:
- Static check membuktikan: no host ports db/api, no local collector, required env syntax, migrate gate, non-root images, auth guard, unauthenticated healthz only.
- `docker compose -f infra/docker-compose.prod.yml config` dengan placeholder test env berhasil; missing env gagal.
- Images build.
- Start disposable stack bila aman; web tanpa auth 401, auth test placeholder 200, `/healthz` 200; API tidak punya published host port. Jangan tampilkan placeholder password di result.
- Result `.loop/tasks/P0B-prod-compose-images.result.md`: first line STATUS, lalu SKILLS LOADED / FILES CHANGED / SUMMARY / RED EVIDENCE / GREEN EVIDENCE / NOTES.
- Setelah result, print `REPORT_READY: .loop/tasks/P0B-prod-compose-images.result.md` lalu akhiri turn.
