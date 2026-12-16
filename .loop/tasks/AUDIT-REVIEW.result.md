# AUDIT-REVIEW — Review independen AUDIT-BE + AUDIT-FE

STATUS: done
SKILLS LOADED: `requesting-code-review` (v2.1.1), `security-audit` (v1.1.0), `implementation-completeness-check` (v0.1.0) — ketiga dimuat via hermes-brain MCP (`hermes_skill_get`), semua `readiness_status: available`. Prosedur inti dipakai: verifikasi setiap klaim FAIL langsung di worktree dengan file:line, bedakan Verified/Inferred/Unknown, re-read handler per-method (bukan middleware), koreksi temuan saat counter-evidence muncul.

VERDICT: Kedua audit substansial akurat — 3 P1 BE+FE semuanya CONFIRMED terhadap worktree, tanpa false positive di level P1. Produk = MVP demo/internal tool, BUKAN siap produksi. Dua blocker keras sebelum production (auth endpoint mutasi; ingest fail-open di env non-lokal). Tidak ada P0. Lead dapat lanjut ke demo setelah batch "wajib sebelum demo" (±1 hari kerja); production menunggu batch auth.

## CONFIRMED (semua diverifikasi langsung di worktree)

| # | Severity (final) | Klaim | Evidence (path:line) | Keputusan lead |
|---|---|---|---|---|
| 1 | P1 — blocker sebelum production | BE P1: 4 endpoint mutasi tanpa auth apa pun; actor dari body tersimpan sebagai audit trail | `endpoints/detection.py:23-27`, `endpoints/incidents.py:73-95`, `endpoints/investigations.py:40-49` — tidak ada `Depends` auth, dibaca langsung; `services/incidents.py:99,124-127` `payload.actor[:200]` → `acknowledged_by`/`resolved_by`; `infra/docker-compose.yml:47-49` publish `${API_PORT:-8000}:8000` | CONFIRMED. Wajib: kredensial operator pada 4 endpoint mutasi (reuse `deps.py` pattern, bukan `INGEST_API_KEY`) + actor dari identitas. Sebelum itu: jangan ekspos API_PORT. |
| 2 | P1 — blocker sebelum production | BE P1: ingest auth fail-open saat `INGEST_API_KEY` kosong | `api/v1/deps.py:48-51` early-return tanpa key (dibaca langsung); `core/config.py:37-42` "default OFF" disengaja; compose `environment:` sengaja tak mengulang key (`docker-compose.yml:30-35`) | CONFIRMED (disengaja, terdokumentasi — tetap blocker untuk env non-lokal). Wajib: fail-closed saat `app_env != "local"`, atau disiplin set key di setiap env non-dev sebelum ekspos. |
| 3 | P1 — blocker sebelum production (jika web image dipakai untuk demo/ekspos) | FE P1: klaim nginx proxy di production web image palsu | `apps/web/src/lib/api.ts:25-26` klaim "nginx does the same"; `infra/docker/web.Dockerfile:12-14` hanya `COPY dist`, tidak ada nginx.conf; compose tidak punya service `web` (grep nihil) | CONFIRMED. Pilih satu: tambah `nginx.conf` (`location /api/ → api:8000`) ke image, ATAU hapus kalimat di `api.ts:26` + wajibkan `VITE_API_BASE_URL` absolut saat build. Minimum: koreksi klaim docs sekarang, nginx.conf saat web masuk compose. |
| 4 | P2 → wajib sebelum demo | BE P2: alert resolve manual silent-failure (`except Exception: pass`) | `services/incidents.py:145-146` `pass`, vs `services/detection.py:781-782` dan `services/investigation.py` (log warning) | CONFIRMED. Fix 1 baris: `logger.warning("Resolve alert hook failed", exc_info=True)`. Masuk batch demo karena operator demo bisa salah anggap notifikasi terkirim. |
| 5 | P2 → wajib sebelum demo | FE P1: tidak ada test klik Acknowledge/Resolve | `IncidentDetailPage.tsx:299-321` handler ada; `IncidentDetailPage.test.tsx` 4 test (grep "Acknowledge\|Resolve" nihil); `App.test.tsx` hanya 404 | CONFIRMED, severity dikoreksi P1→P2 (tombol berfungsi terbukti dari kode; ini risiko regresi, bukan bug). 2 test (klik → assert PATCH URL + badge) masuk batch demo karena lifecycle = interaksi inti demo. |
| 6 | P2 → wajib sebelum demo | FE P2: badge "No human review required" dirender untuk report `running` | `IncidentDetailPage.tsx:583-587` badge dirender setiap `report` ada, `requires_human_review` default `false`; tidak digate `report.status === "completed"` | CONFIRMED. Fix kecil: tampilkan badge hanya saat `report.status === "completed"`. |
| 7 | P2 → wajib sebelum demo | FE P2: SDK tidak bisa di-install; README menyesatkan | `packages/investigator-client-py/` hanya `investigator_client.py`, tidak ada pyproject.toml; `packages/investigator-client-ts/` hanya `investigator.ts`, tidak ada package.json (ls dibaca langsung) | CONFIRMED. Keputusan ponytail: koreksi README menjadi "single-file snippet, salin ke aplikasi" (1-2 baris) sebelum demo; packaging `pyproject.toml`/`package.json` = cleanup nanti bila SDK jadi jalur integrasi serius. |
| 8 | P2 — spot-check, CONFIRMED | BE P2: dead code 3 simbol | `services/investigation.py:71` `CONCLUSION_UNKNOWN` tanpa pemakaian (grep hanya definisi); `models/base.py:55` `empty_json_object` tanpa pemakaian (grep nihil di luar def); `services/incidents.py:111` kwarg `resolved_by` tanpa caller produksi — `detection.py:777` adalah pemanggilan `notify_incident_resolved` (param milik alerting), bukan `resolve_incident` | CONFIRMED — klaim BE audit tepat termasuk detail subtle-nya. Hapus 3 simbol, cleanup nanti. |
| 9 | P2 — spot-check, CONFIRMED | BE P2: scheduler env parse di import time; README tak menyebut scheduler | `scripts/run_scheduler.py:16-18` `int(os.environ...)` top-level; `:52` sleep loop; grep README nihil | CONFIRMED. Cleanup: parse dengan bounds di `main()` + 1-2 baris README. |
| 10 | P2 — spot-check, CONFIRMED | BE P2: tidak ada payload limit di endpoint mutasi; `note`/`actor` tanpa `max_length` | grep `enforce_ingest_payload_limit` → hanya telemetry/deployments; `schemas/incidents.py:52-53` tanpa `max_length` (mitigasi parsial: truncation di `services/incidents.py:99,128`) | CONFIRMED. Cleanup: middleware limit umum + `max_length` skema. |
| 11 | P2 — spot-check, CONFIRMED | BE P2: webhook/LLM base URL tanpa validasi skema | `core/config.py:74-77,90` plain `str`, tanpa validator; `services/alerting.py` urlopen apa adanya | CONFIRMED (config-trusted, bukan input user). Cleanup: field validator `https?://`. |
| 12 | P2 — spot-check, CONFIRMED | FE P2: BackgroundTasks in-process; restart API = investigasi stuck | `endpoints/investigations.py:42-48` FastAPI BackgroundTasks; README:252 "worker latar" tanpa caveat | CONFIRMED. Wajib sebelum ekspos: dokumentasi caveat; durable queue/worker hanya bila SLA disepakati (jangan spekulatif). |
| 13 | P2 — spot-check, CONFIRMED (dengan koreksi) | FE P2: proxy default `:8010` vs API `:8000` | `apps/web/vite.config.ts:9` default `8010`; compose `API_PORT:-8000` | CONFIRMED, tapi README:72 SUDAH mendokumentasikan konvensi 8010 — koreksi klaim "operator tidak menemukan cara". Keputusan: samakan default ke `:8000` (1 baris) di batch demo. |
| 14 | P2 — spot-check, CONFIRMED | FE P2: threat model tidak mencakup alert/outbound + mutasi tanpa auth | grep `alert\|notify\|outbound\|webhook` di `docs/threat-model.md` nihil | CONFIRMED. Cleanup: 1 bagian threat model (di luar write scope). |

## CORRECTIONS

1. **FE P1-3 (lifecycle UI test) diturunkan P1 → P2.** Tombol Acknowledge/Resolve terbukti diimplementasi dan ter-wiring (`IncidentDetailPage.tsx:299-321` + `api.ts:199-222`); yang hilang hanyalah test interaksi. Risiko = regresi tak terdeteksi, bukan kegagalan fungsi. Masih masuk batch demo (murah, mengunci fitur inti).
2. **FE P2 proxy-8010**: README:72 sudah mendokumentasikan default 8010, jadi klaim "butuh override manual tanpa petunjuk" dilebihkan; friksinya tetap nyata (default compose = 8000).
3. **BE P2 dead-code `resolved_by`**: awalnya saya curiga salah (detection.py:777 memuat `resolved_by=`), tetapi setelah ditelusuri itu param `notify_incident_resolved` milik `alerting.py:156`, bukan `resolve_incident`. Klaim BE audit TEPAT.
4. **Klaim `.loop/state.md` (T1-T8, 119 test, E2E)**: kedua audit sepakat dan saya tegaskan — self-report historis, tidak diverifikasi ulang (full suite dilarang dalam scope ini). Tidak dibantah kode, tapi jangan dikutip sebagai bukti terkini.
5. **Rekonsiliasi BE vs FE**: tidak ada konflik substantif. Keduanya independen menemukan ingest fail-open, mutasi tanpa auth, dan BackgroundTasks; AUDIT-FE menambah dimensi deployment/SDK/UI yang tidak dipicu AUDIT-BE, dan sebaliknya. Cakupan saling melengkung, tidak tumpang tindih dengan klaim bertentangan.
6. **BE P1-2 severity**: fail-open adalah desain terdokumentasi (bukan bug), tetap saya pertahankan P1 karena compose mengekspos port dengan key opsional — "lupa set key" adalah failure mode nyata di env non-dev.

## FINAL PRIORITY (urutan tindakan minimum)

**A. Blocker sebelum production** (jangan ekspos API sebelum selesai):
1. Auth kredensial operator pada 4 endpoint mutasi (`detection/run`, acknowledge, resolve, queue investigation) + actor dari identitas server-side, bukan body.
2. Ingest fail-closed saat `app_env != "local"`.
3. Nginx proxy `location /api/` di web image ATAU hapus klaim proxy (`api.ts:25-26`) dan wajibkan `VITE_API_BASE_URL` absolut.

**B. Wajib sebelum demo** (±1 hari):
4. Fix silent-failure alert resolve (`incidents.py:145-146`) — 1 baris.
5. Koreksi README SDK → "single-file snippet, salin ke aplikasi".
6. Badge human-review hanya saat `report.status === "completed"`.
7. Samakan default proxy ke `:8000` (`vite.config.ts:9`).
8. 2 test UI: klik Acknowledge/Resolve → assert PATCH + badge; 1 test error path.

**C. Cleanup nanti**:
9. Hapus dead code: `CONCLUSION_UNKNOWN`, `empty_json_object`, kwarg `resolved_by`.
10. Scheduler: bounds parsing + 1-2 baris README.
11. Payload limit umum (middleware) + `max_length` skema `note`/`actor`.
12. Validator `https?://` untuk `alert_webhook_url` dan `llm_base_url`.
13. Test monkeypatch `_post_json` untuk 3 notify hook; outbox/retry hanya bila SLA disepakati.
14. Bagian threat model: outbound alert + endpoint mutasi tanpa auth.
15. Durable queue investigasi — hanya bila SLA notifikasi/worker disepakati (jangan spekulatif).

## VERIFICATION PLAN (gate nyata setelah implementasi)

1. **Auth mutasi**: `curl -X POST <base>/api/v1/detection/run` + PATCH acknowledge/resolve + POST investigations tanpa kredensial → harus 401/403 di env produksi; dengan kredensial → 200. Test handler per-endpoint (bukan hanya middleware).
2. **Ingest fail-closed**: unset `INGEST_API_KEY` dengan `APP_ENV=production` → POST `/telemetry/logs` harus 401 (bukan 200).
3. **Nginx proxy**: build web image, `curl <origin>/api/v1/services` → 200; tanpa fix → 404.
4. **Alert delivery**: set `ALERT_WEBHOOK_URL` ke observer, jalankan detection + resolve manual + investigation; verifikasi payload 3 hook + log warning saat sengaja gagal (kunci fix #4).
5. **UI**: klik Acknowledge/Resolve di browser; badge status + human-review berubah benar (kunci #6, #8).
6. **Full suite**: `make test-api`, `cd apps/web && npm test -- --run && npm run build` — dijalankan satu pane (dilarang dalam audit ini, wajib setelah batch implementasi).
7. **Live DB**: `SELECT version_num FROM alembic_version` + `\d incidents` — konfirmasi migrasi 0004 terapply (audit statis + fixture saja).

## TREE INTEGRITY

- `git status --short` → 44 entri (34 modified + 10 untracked) = persis snapshot awal; tidak ada file tambahan/berkurang akibat reviewer.
- `git check-ignore apps/api/app/__pycache__` → ignored (bytecode compileall tidak tracked).
- Kedua audit melaporkan hanya artifact `.loop/tasks/AUDIT-*.result.md` yang ditulis; konsisten dengan status git. Tidak ada indikasi source/test/config berubah.
- Review ini hanya menulis `.loop/tasks/AUDIT-REVIEW.result.md`. Tidak ada commit/stash/reset, tidak ada `.env` dibuka, tidak ada Docker/DB mutation, tidak ada full test suite.
