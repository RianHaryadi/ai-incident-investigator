TAHAP 0 — Fix dashboard production mutation auth seam

Problem terverifikasi lead: backend mutation wajib X-Operator-Key, tetapi browser dashboard tidak mengirim header (`apps/web/src/lib/api.ts`), dan secret dilarang masuk bundle/browser. Basic Auth saja membuat dashboard render tetapi acknowledge/resolve/investigate akan 401.

Muat skill security-audit + test-driven-development. Jangan commit/push/deploy/baca .env/secret/stash/reset. Jangan ubah frontend atau expose key ke browser/log.

Keputusan:
- Trusted nginx web container inject `X-Operator-Key` ke semua `/api/` requests dari runtime env `OPERATOR_API_KEY`.
- Prod web service wajib menerima `${OPERATOR_API_KEY:?}`.
- Entrypoint fail closed bila kosong, validate key URL-safe `[A-Za-z0-9._~-]` dengan panjang minimum 32 agar aman ditulis ke nginx config, lalu tulis dedicated snippet mode 0600/0700 dalam `/tmp/nginx-auth`; jangan print key.
- nginx `location /api/` include dedicated proxy snippet. Local stage harus tetap jalan tanpa snippet/key; gunakan wildcard include terpisah yang aman saat file tidak ada.
- Basic Auth tetap melindungi semua `/api/`; `/healthz` saja public.

Owned files:
- infra/docker-compose.prod.yml
- infra/docker/nginx.conf
- infra/docker/web-entrypoint.sh
- scripts/check_prod_config.py
Terlarang: semua lainnya.

TDD/static RED lalu GREEN. Acceptance:
- checker menolak compose/web config lama.
- compose prod requires OPERATOR_API_KEY pada web.
- entrypoint missing/short/unsafe key exit nonzero tanpa echo nilai.
- runtime probe dengan dummy internal `api` server membuktikan: unauthenticated /api = 401; Basic Auth /api diteruskan dengan exact placeholder X-Operator-Key; browser response tidak memuat key; /healthz 200. Pakai placeholder test saja.
- `python scripts/check_prod_config.py` hijau; prod compose config lengkap hijau, missing OPERATOR gagal.
- Tulis `.loop/tasks/P0-dashboard-operator-proxy.result.md`, first line STATUS, FILES CHANGED/SUMMARY/RED/GREEN/NOTES. Cleanup semua probe container buatan task. Print REPORT_READY dan selesai.