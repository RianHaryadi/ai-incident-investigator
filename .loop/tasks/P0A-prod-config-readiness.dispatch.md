TAHAP 0 — WP0A production config + migration readiness

Mode: implementasi. Muat skill `test-driven-development`, `security-audit`, dan `database-backed-feature-development` melalui Hermes skill MCP sebelum kerja; sebutkan status load di result.

Aturan:
- Jangan commit, push, deploy, mengubah secret, membaca `.env`, atau mencetak nilai credential.
- Jangan stash/reset/revert perubahan existing. Tree kotor dan perubahan existing milik owner.
- Scope hanya Tahap 0. Jangan kerjakan deploy hook, synthetic endpoint, per-service ingest key, atau Growvia.
- TDD wajib: tambah test gagal, simpan output RED, implement minimum, jalankan GREEN.
- Test DB hanya disposable/local Investigator. Jangan sentuh DB shared/prod.

File milik paket ini saja:
- apps/api/app/core/config.py
- apps/api/app/api/v1/endpoints/health.py
- apps/api/app/schemas/health.py
- apps/api/tests/test_readiness.py
- boleh buat apps/api/tests/test_production_config.py

File terlarang: semua file lain, khususnya infra/*, Growvia, .env*, migration, README/docs.

Kontrak yang diputuskan lead:
1. Dev/local tetap kompatibel.
2. Saat APP_ENV=production, Settings harus fail-fast saat konfigurasi aman belum lengkap. Wajib:
   - DATABASE_URL eksplisit dan bukan default development/localhost placeholder.
   - INGEST_API_KEY non-empty.
   - OPERATOR_API_KEY non-empty.
   - LLM_PROVIDER bukan mock dan hanya provider nyata yang didukung kode.
   - LLM_MODEL bukan mock-model/non-empty.
   - LLM_API_KEY non-empty untuk provider yang membutuhkannya.
   - minimal satu kanal alert lengkap: webhook URL, atau pasangan Telegram bot token + chat ID. Telegram setengah konfigurasi ditolak.
   Jangan log/echo nilai secret dalam validation error; hanya nama env.
3. Readiness harus cek DB SELECT 1 DAN revision Alembic current sama dengan seluruh head migration. Schema stale/empty => 503 NOT_READY dengan pesan aman generik. Live tetap tidak menyentuh DB.
4. HealthReady response tambahkan migration status yang jelas bila ready, tanpa bocor detail internal.
5. Jangan mewajibkan INVESTIGATION_AUTO_TRIGGER di validator; compose production yang mengaturnya.

Acceptance:
- Test production missing tiap requirement fail dengan pesan nama env, tanpa nilai.
- Test production valid settings lolos memakai placeholder test, bukan real secret.
- Test local defaults tetap lolos.
- Test readiness 200 bila DB+head cocok; 503 bila DB mati; 503 bila migration stale.
- Narrow tests hijau.
- Result ditulis ke `.loop/tasks/P0A-prod-config-readiness.result.md` dengan baris pertama `STATUS: done` atau `STATUS: blocked`, lalu SKILLS LOADED / FILES CHANGED / SUMMARY / RED EVIDENCE / GREEN EVIDENCE / NOTES.
- Setelah result, print `REPORT_READY: .loop/tasks/P0A-prod-config-readiness.result.md` lalu akhiri turn.
