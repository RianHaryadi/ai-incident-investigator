STATUS: done

FILES:
- `apps/api/app/services/detection.py`: meneruskan `RuleEvaluation.evidence_metric_ids` ke korelasi; perubahan parsial validasi, lookback, clear semantics dipertahankan.
- `apps/api/app/services/correlation.py`: tambah parameter opsional `metric_point_ids`; evidence metric smoke difilter ketat ke ID tail yang memicu.
- `apps/api/tests/test_smoke_detection.py`: test parsial dipertahankan; sudah mencakup unknown/missing check, wrong unit, nilai 7/0.5, sibling evidence, silent failing check, wide stale window.
- `.loop/tasks/SMOKE-4-FIX.result.md`: artifact hasil.

RED:
- `docker compose --env-file .env -f infra/docker-compose.yml run --rm api python -m pytest tests/test_smoke_detection.py::test_a_sibling_failure_without_a_streak_is_not_attached_as_evidence -q`
- Hasil: `1 failed`; sibling `api-page` salah terpasang sebagai evidence.

GREEN:
- Build image API: sukses.
- Focused Step 4: `27 passed, 1 warning`.
- Affected suites: `72 passed, 1 warning`.
- Full backend: `255 passed, 1 skipped, 1 warning`.
- Eval: `16 passed`.
- `git diff --check`: sukses.

NOTES:
- Tidak commit, stage, push, deploy, akses pilot URL, atau sentuh file di luar ownership.
- Alert env dikosongkan saat test agar tidak ada outbound alert.
- Warning tersisa: deprecation `fastapi.testclient`/`httpx2`, tidak terkait fix.

REPORT_READY
