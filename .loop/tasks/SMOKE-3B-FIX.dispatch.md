# SMOKE-3B follow-up — ship runner in runtime image

No discovery. Edit only:
- `infra/docker/api.Dockerfile`
- `scripts/check_prod_config.py`
- existing prod config tests only if exact assertion needs regression coverage
- `.loop/tasks/SMOKE-3B-FIX.result.md`

Exact fix:
1. Runtime stage must COPY `scripts/run_smoke.py` alongside `run_scheduler.py` and `scripts/__init__.py`; update comment.
2. Update prod config checker allowlist/expectation: runtime may ship exactly `run_scheduler.py`, `run_smoke.py`, `scripts/__init__.py`; still reject any other scripts and dev assets.
3. Run `python scripts/check_prod_config.py` with safe environment/placeholders as required by existing harness, build runtime image, and prove `python -c "import scripts.run_smoke"` inside runtime target. No live service, no deploy.
4. Do not touch compose/scheduler again. No git action.

Artifact first line `STATUS: done|blocked`, then files/evidence. Print REPORT_READY and end.
