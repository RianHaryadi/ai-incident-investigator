"""CLI entry point for the held-out evaluation harness.

Usage (inside the API container, with PostgreSQL migrated)::

    python -m eval.run_eval

The command writes ``eval/results/latest.json`` and ``eval/results/latest.jsonl``
and prints a JSON summary to stdout. It requires no API key and refuses to run
with a non-mock provider.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Import order matters: ``eval.harness`` forces LLM_PROVIDER=mock before the
# backend settings module is imported.
from eval.harness import run_cases  # noqa: E402
from eval.dataset import CASE_DIR, load_cases, load_labels  # noqa: E402
from eval.scoring import aggregate, score_case  # noqa: E402

EVAL_ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = EVAL_ROOT / "results"
SCHEMA_VERSION = "1.0"


def _dataset_fingerprint(cases_dir: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(cases_dir.glob("*.json")):
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def _validate_labels(
    cases: list[Any], labels: dict[str, dict[str, Any]]
) -> None:
    case_ids = {case.id for case in cases}
    missing = sorted(case_ids - set(labels))
    extra = sorted(set(labels) - case_ids)
    if missing or extra:
        raise ValueError(
            f"label/case mismatch: missing={missing} extra={extra}"
        )
    for case in cases:
        label = labels[case.id]
        relevant = set(label.get("relevant_evidence_keys") or [])
        distractors = set(label.get("distractor_evidence_keys") or [])
        unknown = sorted((relevant | distractors) - case.evidence_keys)
        if unknown:
            raise ValueError(f"{case.id}: labels reference unknown evidence {unknown}")
        overlap = sorted(relevant & distractors)
        if overlap:
            raise ValueError(f"{case.id}: evidence cannot be both relevant and distractor: {overlap}")
        if not relevant:
            raise ValueError(f"{case.id}: no relevant evidence in labels")
        if not distractors:
            raise ValueError(f"{case.id}: no distractor evidence in labels")


def build_payload(
    cases: list[Any],
    results: list[dict[str, Any]],
    labels: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    by_id = {result["case_id"]: result for result in results}
    scored: list[dict[str, Any]] = []
    for case in cases:
        result = by_id[case.id]
        score = score_case(result, case, labels[case.id])
        scored.append({"case_id": case.id, "result": result, "score": score})

    from app.core.config import get_settings

    settings = get_settings()
    metrics = aggregate(scored)
    return {
        "schema_version": SCHEMA_VERSION,
        "dataset": {
            "name": "held-out-v1",
            "split": "held-out",
            "case_count": len(cases),
            "case_dir": "eval/cases",
            "label_dir": "eval/labels",
            "fingerprint": _dataset_fingerprint(CASE_DIR),
        },
        "provider": {
            "name": "mock",
            "model": settings.llm_model,
            "mode": "valid",
            "deterministic": True,
            "disclaimer": (
                "Mock provider is a deterministic regression baseline for the "
                "pipeline (prompt construction, validation, persistence). It is "
                "NOT a claim about production LLM quality. Held-out labels are "
                "loaded only after all investigations finish."
            ),
        },
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "metrics": metrics,
        "cases": scored,
    }


def _write_output(payload: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "latest.json"
    jsonl_path = output_dir / "latest.jsonl"
    json_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    lines = [
        json.dumps(item, sort_keys=True) for item in payload["cases"]
    ]
    jsonl_path.write_text("\n".join(lines) + "\n")
    return json_path, jsonl_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"directory for latest.json/latest.jsonl (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "--keep-data",
        action="store_true",
        help="keep eval-* database rows after the run (default: clean up)",
    )
    args = parser.parse_args(argv)

    try:
        cases = load_cases()
        if len(cases) < 15:
            raise ValueError(
                f"held-out dataset must contain at least 15 cases (found {len(cases)})"
            )
        results = run_cases(cases, keep_data=args.keep_data)

        # Labels are loaded only here, after every provider call and validation.
        labels = load_labels()
        _validate_labels(cases, labels)
        payload = build_payload(cases, results, labels)
        json_path, jsonl_path = _write_output(payload, args.output_dir)
    except Exception as exc:  # pragma: no cover - CLI boundary
        print(f"eval failed: {exc}", file=sys.stderr)
        return 1

    summary = {
        "metrics": payload["metrics"],
        "dataset": payload["dataset"],
        "provider": payload["provider"],
        "output": {"json": str(json_path), "jsonl": str(jsonl_path)},
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
