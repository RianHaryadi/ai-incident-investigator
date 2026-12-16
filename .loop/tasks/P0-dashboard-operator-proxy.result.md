STATUS: DONE

# Tahap 0 — Fix dashboard production mutation auth seam

## FILES CHANGED (4 file milik paket ini; tidak ada file lain disentuh)
- `infra/docker-compose.prod.yml` — service `web` sekarang wajib menerima
  `OPERATOR_API_KEY: ${OPERATOR_API_KEY:?OPERATOR_API_KEY is required}`.
- `infra/docker/nginx.conf` — `location /api/` meng-include
  `include /tmp/nginx-auth/*.snippet;` (wildcard, aman saat file tidak ada).
  Header `X-Operator-Key` sendiri **tidak** ada di file ini — nilainya datang
  dari snippet runtime.
- `infra/docker/web-entrypoint.sh` — fail closed bila `OPERATOR_API_KEY` kosong /
  < 32 karakter / di luar `[A-Za-z0-9._~-]`; menulis snippet operator key mode
  0600 di direktori mode 0700; tidak pernah mencetak key.
- `scripts/check_prod_config.py` — 7 check baru untuk seam ini (statis).

Tidak ada perubahan pada frontend, `.env`, atau file terlarang.

## SUMMARY
- Browser tidak pernah memegang `OPERATOR_API_KEY`: nginx tepercaya (container
  web) menyuntikkan header itu ke setiap request `/api/` yang di-proxy, dari
  env runtime. Key tidak masuk bundle SPA, tidak masuk memory browser, tidak
  masuk log.
- Basic Auth tetap melindungi seluruh dashboard **termasuk** `/api/`;
  `/healthz` satu-satunya endpoint publik.
- Local stage (`target: local`, tanpa entrypoint) tetap jalan: wildcard
  `*.snippet` tidak match file yang tidak ada, nginx start normal dan
  dashboard terbuka seperti sebelumnya.
- Key divalidasi ketat sebelum ditulis ke konfigurasi nginx: panjang minimal
  32 dan hanya karakter URL-safe — jadi tidak mungkin keluar dari nilai
  direktif (`;`, `#`, `"`, whitespace, `$`) dan aman di header HTTP.

## RED EVIDENCE
Checker baru dijalankan terhadap state **sebelum** seam (salinan praseam
dibuat di `/tmp/wp0-red`, tanpa menyentuh repo):

```
$ cd /tmp/wp0-red && python3 scripts/check_prod_config.py
FAIL: 7 production-config check(s) failed
  - service web: OPERATOR_API_KEY must use ${VAR:?message} (got None)
  - the entrypoint must read OPERATOR_API_KEY from the environment
  - the entrypoint must measure the operator key length
  - the entrypoint must reject an operator key shorter than 32 characters
  - the entrypoint must reject an operator key outside [A-Za-z0-9._~-]
  - the entrypoint must write the operator snippet with mode 0600
  - the /api/ location must include the operator proxy snippet (wildcard, so a missing file stays safe)
RED exit=1
```

Entry point runtime fail-closed (image `wp0b-web-prod:test`, built dari
`infra/docker/web.Dockerfile --target prod`):

| input | exit | pesan (tanpa nilai key) |
|---|---|---|
| `OPERATOR_API_KEY` kosong | 1 | `operator credential is not configured: set OPERATOR_API_KEY` |
| key `tooshort` (<32) | 1 | `operator credential is rejected: it must be at least 32 characters long` |
| key `has space and;semicolon0123456789abcdefgh` | 1 | `operator credential is rejected: it must only contain URL-safe characters (A-Z a-z 0-9 . _ ~ -)` |

`grep -c "tooshort\|space and;semicolon"` pada output container = **0** →
nilai key tidak pernah di-echo.

## GREEN EVIDENCE

### Checker statis
```
$ python3 scripts/check_prod_config.py
OK: production compose + image checks passed      (exit 0)
```

### Compose prod
```
$ docker compose --env-file /tmp/wp0-prod.env -f infra/docker-compose.prod.yml config -q
exit=0                                        # env lengkap (semua placeholder)

$ docker compose --env-file /tmp/wp0-prod-noop.env -f infra/docker-compose.prod.yml config -q
error while interpolating services.api.environment.OPERATOR_API_KEY: required variable OPERATOR_API_KEY is missing a value
error while interpolating services.migrate.environment.OPERATOR_API_KEY: ...
error while interpolating services.scheduler.environment.OPERATOR_API_KEY: ...
error while interpolating services.web.environment.OPERATOR_API_KEY: ...
exit=1                                        # tanpa OPERATOR_API_KEY → gagal
```

### Runtime probe (stack disposable, `api` dummy internal + `web` image prod)
Stack: compose sementara di `/tmp/wp0-probe` (service `api` = dummy HTTP server
yang mengecho balik `X-Operator-Key` yang diterima), placeholder test saja.

| probe | hasil |
|---|---|
| `GET /api/v1/incidents` **tanpa** Basic Auth | `401` (body: `401 Authorization Required` dari nginx) |
| `GET /api/v1/incidents` **dengan** Basic Auth | `200`, body `X-Operator-Key=placeholder-operator-key-…` |
| Exact-match upstream | `EXACT-MATCH: upstream menerima exact placeholder key` |
| Key di response browser (`GET /`) | `NO-LEAK: key tidak ada di response SPA` |
| Key di log container web | `key occurrences in web logs: 0` |
| `GET /healthz` tanpa auth | `200` body `ok` |

Permission snippet di container yang berjalan:
```
drwx------  nginx nginx  /tmp/nginx-auth
-rw-------  nginx nginx  20-operator-key.snippet   (79 B)
-rw-------  nginx nginx  htpasswd
-rw-r--r--  nginx nginx  10-basic-auth.conf
```

### Local stage tanpa snippet/key
```
$ docker build -f infra/docker/web.Dockerfile --target local -t wp0b-web-local:test .
$ docker run -d --name wp0b-local-probe -p 18094:80 wp0b-web-local:test
local / http=200
local /healthz http=200      (nginx start normal, tanpa auth snippet)
```

### Cleanup
Semua artefak probe dihapus: container `wp0-probe-api-1`, `wp0-probe-web-1`,
`wp0b-local-probe`, `api`, `wp0b-review-pg`, `wp0b-web-test`, `wp0b-api-test`,
`wp0b-ready-stale`, `hardcore_poincare`, `awesome_haslett`, `wp0b-pg`, network
`wp0-probe_probe`, image `wp0b-web-prod:test`, `wp0b-web-local:test`,
`wp0b-api-runtime:test`, plus file sementara di `/tmp`. Verifikasi akhir:
`docker ps -a | grep -E "wp0b|wp0-probe"` → kosong; `docker images | grep wp0b`
→ kosong.

## NOTES
- **Mekanisme**: `proxy_set_header` di level `location /api/` menimpa header
  apa pun yang dikirim klien, jadi browser tak bisa menyamar atau menimpa
  credential. Snippet memakai ekstensi `.snippet` (bukan `.conf`) dengan
  sengaja: wildcard server-level `include /tmp/nginx-auth/*.conf;` tidak
  boleh mengambil snippet yang berisi key, karena file itu hanya boleh
  berlaku di `/api/`.
- **Batas**: key masih tersimpan di file `/tmp/nginx-auth/20-operator-key.snippet`
  (mode 0600, direktori 0700) di dalam container — itu konsekuensi tak
  wajar dari "nginx harus menyuntik header statis". Alternatif yang lebih
  ketat (auth_request ke sidecar yang mengambil key per-request) belum
  dikerjakan; tidak ada perubahan untuknya.
- `OPERATOR_API_KEY` yang sama dipakai oleh `api`, `migrate`, `scheduler`, dan
  `web`; nilainya harus identik di keempat service.
- Constraint[key minimal 32 karakter] imposed karena key ditulis ke konfigurasi
  nginx; key yang pendek masih sah secara kriptografi tapi ditolak agar
  tidak salah ketik / memakai default lemah.
- Tidak ada commit/push/deploy, tidak ada perubahan secret, `.env` tidak
  dibaca, tidak ada stash/reset, frontend tidak disentuh, Growvia tidak
  disentuh.
- `infra/docker-compose.yml`, `infra/docker/api.Dockerfile`,
  `infra/docker/web.Dockerfile`, `scripts/run_scenario.py`,
  `scripts/alert_collector.py`, `scripts/log_forwarder.py` sudah dirty sebelum
  task ini (pekerjaan WP0A/owner) dan tidak saya sentuh di task ini.
