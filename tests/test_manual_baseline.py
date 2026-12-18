"""The scripted SOP baseline must stay reproducible and independent enough to fail."""

from __future__ import annotations

from andonpilot.simulation.generator import load_dataset
from andonpilot.simulation.golden import load_golden_cases
from andonpilot.simulation.manual_baseline import (
    CHECKED_FIELDS,
    IN_SCOPE,
    NOT_IN_SCOPE,
    run_baseline,
)


def test_scripted_manual_baseline_covers_ten_cases_and_all_checked_fields() -> None:
    result = run_baseline()
    assert result["is_human_subject_timing"] is False
    assert result["dataset_sha256"] == load_dataset()["content_sha256"]
    assert tuple(result["cases_in_scope"]) == IN_SCOPE
    assert tuple(result["cases_not_in_scope"]) == NOT_IN_SCOPE
    assert result["summary"]["cases_total"] == 10
    assert result["summary"]["cases_passed"] == 10
    assert result["summary"]["checks_total"] == 72
    assert result["summary"]["checks_passed"] == 72
    assert result["summary"]["errors"] == 0
    assert result["summary"]["omissions"] == 0
    assert result["summary"]["evidence_query_count"] > 0


def test_baseline_checklist_only_names_fields_present_in_golden() -> None:
    cases = {case["case_id"]: case for case in load_golden_cases()}
    for case_id in IN_SCOPE:
        assert set(CHECKED_FIELDS[case_id]) <= set(cases[case_id]["oracle"])
        assert CHECKED_FIELDS[case_id]
    assert not (set(IN_SCOPE) & set(NOT_IN_SCOPE))


def test_baseline_is_repeatable_in_decisions_not_just_in_status() -> None:
    first = run_baseline()
    second = run_baseline()
    stable_summary_keys = (
        "cases_total",
        "cases_passed",
        "checks_passed",
        "checks_total",
        "errors",
        "omissions",
        "evidence_query_count",
    )
    assert {key: first["summary"][key] for key in stable_summary_keys} == {
        key: second["summary"][key] for key in stable_summary_keys
    }
    # Timings are observables, not deterministic assertions.
    stable_first = [
        (row["case_id"], row["status"], row["computed"], row["checks_passed"])
        for row in first["cases"]
    ]
    stable_second = [
        (row["case_id"], row["status"], row["computed"], row["checks_passed"])
        for row in second["cases"]
    ]
    assert stable_first == stable_second
