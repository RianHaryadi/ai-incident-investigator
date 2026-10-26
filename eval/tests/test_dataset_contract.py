"""Contract tests for the held-out dataset. No database is required."""

from __future__ import annotations

import json
import re
from pathlib import Path

from eval.dataset import (
    CASE_DIR,
    LABEL_DIR,
    load_cases,
    load_labels,
    parse_case,
)

EVAL_ROOT = Path(__file__).resolve().parents[1]


def test_dataset_has_at_least_15_heldout_cases() -> None:
    cases = load_cases()
    assert len(cases) >= 15
    assert len({case.id for case in cases}) == len(cases)


def test_every_case_has_a_complete_label() -> None:
    cases = load_cases()
    labels = load_labels()
    assert {case.id for case in cases} == set(labels)

    for case in cases:
        label = labels[case.id]
        relevant = set(label["relevant_evidence_keys"])
        distractors = set(label["distractor_evidence_keys"])
        assert relevant, f"{case.id}: no relevant evidence"
        assert distractors, f"{case.id}: no distractor evidence"
        assert not relevant & distractors, f"{case.id}: overlapping roles"
        assert relevant | distractors == case.evidence_keys, (
            f"{case.id}: labels must cover every evidence key"
        )
        assert label["expected_root_cause"]
        assert label["acceptable_causes"]


def test_case_input_cannot_carry_label_fields() -> None:
    """The strict loader rejects any label-like field in a case file."""

    raw = json.loads(next(iter(sorted(CASE_DIR.glob("*.json")))).read_text())
    raw["expected_root_cause"] = "leaked_label"
    try:
        parse_case(raw, path=Path("synthetic.json"))
    except ValueError as exc:
        assert "unknown key" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("loader accepted a label field in case input")


def test_expected_cause_identifier_is_not_in_model_visible_input() -> None:
    """Defence in depth: the exact label identifier must not be pre-written."""

    labels = load_labels()
    for path in sorted(CASE_DIR.glob("*.json")):
        text = path.read_text()
        expected = labels[path.stem]["expected_root_cause"]
        assert expected not in text, (
            f"{path.name}: ground-truth identifier {expected!r} appears in input"
        )


def test_labels_are_loaded_after_all_investigations() -> None:
    source = (EVAL_ROOT / "run_eval.py").read_text()
    run_index = source.index("results = run_cases(cases")
    label_index = source.index("labels = load_labels()")
    assert run_index < label_index


def test_harness_does_not_import_the_scorer_or_label_loader() -> None:
    import ast

    tree = ast.parse((EVAL_ROOT / "harness.py").read_text())
    imported_modules: set[str] = set()
    imported_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported_modules.add(node.module or "")
            imported_names.update(alias.name for alias in node.names)

    assert "eval.scoring" not in imported_modules
    assert "eval.labels" not in imported_modules
    assert "load_labels" not in imported_names


def test_generated_results_do_not_contain_secrets() -> None:
    results = EVAL_ROOT / "results" / "latest.json"
    if not results.exists():  # pragma: no cover - first checkout
        return
    text = results.read_text()
    assert "LLM_API_KEY" not in text
    assert "Authorization" not in text
    assert not re.search(r"sk-[A-Za-z0-9]{10,}", text)
    assert "devpassword" not in text
