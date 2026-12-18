"""Contract tests for deterministic synthetic data and the v0 golden set."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest

from andonpilot.simulation.generator import (
    ANCHOR,
    current_model,
    dataset_digest,
    generate_dataset,
    load_dataset,
    material_id,
    planned_shift_demand,
    shift_work_orders,
    validate_dataset,
)
from andonpilot.simulation.golden import (
    build_golden_cases,
    load_golden_cases,
    scenario_metrics,
)


EXPECTED_COUNTS = {
    "materials": 60,
    "bom_lines": 180,
    "work_orders": 240,
    "line_status": 2,
    "line_side_stock": 120,
    "consumption_events": 20160,
    "warehouse_stock": 300,
    "purchase_orders": 80,
    "asns": 40,
    "shipments": 40,
    "documents": 30,
    "substitution_rules": 12,
}


@pytest.fixture(scope="module")
def dataset() -> dict[str, Any]:
    return generate_dataset()


def _number(value: Any) -> Any:
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(round(value, 2))
    return value


def test_checked_in_snapshot_matches_deterministic_generator(
    dataset: dict[str, Any],
) -> None:
    checked_in = load_dataset()
    assert checked_in == dataset
    assert generate_dataset() == dataset
    assert dataset_digest(dataset) == dataset["content_sha256"]
    assert dataset["synthetic"] is True
    assert dataset["seed"] == 20261218
    assert dataset["anchor_time"] == ANCHOR.isoformat()
    assert dataset["timezone"] == "Asia/Shanghai"


def test_counts_and_validation_cover_the_whole_contract(
    dataset: dict[str, Any],
) -> None:
    assert dataset["counts"] == EXPECTED_COUNTS
    assert validate_dataset(dataset) == []
    assert {row["status"] for row in dataset["documents"]} <= {
        "approved",
        "draft",
        "obsolete",
    }
    assert material_id(0) == "SYN-MAT-0001"
    assert material_id(59) == "SYN-MAT-0060"
    assert len(dataset["consumption_events"]) == 20160
    timestamps = [datetime.fromisoformat(e["occurred_at"]) for e in dataset["consumption_events"]]
    assert timestamps == sorted(timestamps)
    assert max(timestamps) < ANCHOR


def test_validation_rejects_a_broken_snapshot(dataset: dict[str, Any]) -> None:
    broken = deepcopy(dataset)
    broken["line_side_stock"][0]["on_hand_qty"] = -1
    broken["work_orders"][0]["completed_qty"] = 999
    errors = validate_dataset(broken)
    assert any("negative line-side on_hand_qty" in error for error in errors)
    assert any("bad completed qty" in error for error in errors)


def test_shift_boundary_and_demand_use_next_shift_not_calendar_day(
    dataset: dict[str, Any],
) -> None:
    # Anchor is 08:30 on 2026-12-18: the new day shift is four 3-hour blocks.
    day = shift_work_orders(dataset, "L1", day="2026-12-18", shift="day")
    assert len(day) == 4
    assert {w["model_id"] for w in day} == {"M1", "M2", "M3"}
    assert sum(w["planned_qty"] for w in day) == 96
    assert planned_shift_demand(dataset, "L1", "SYN-MAT-0001") == 168
    # 08:00 and later is part of this work order's 3-hour block, not yesterday.
    assert all(
        datetime.fromisoformat(w["planned_start"]).date().isoformat() == "2026-12-18"
        for w in day
    )


def test_golden_v0_has_all_seventeen_traceable_cases(dataset: dict[str, Any]) -> None:
    cases = load_golden_cases()
    assert cases == build_golden_cases(dataset)
    assert [c["case_id"] for c in cases] == [f"E-{n:02d}" for n in range(1, 18)]
    assert all(c["golden_version"] == "golden-v0.1" for c in cases)
    assert {c["dataset_sha256"] for c in cases} == {dataset["content_sha256"]}
    assert all(c["dataset_id"] == dataset["dataset_id"] for c in cases)
    assert all(c["input"] and c["oracle"] and c["title"] for c in cases)


def test_golden_numeric_oracles_match_independent_scenario_metrics(
    dataset: dict[str, Any],
) -> None:
    cases = {c["case_id"]: c for c in load_golden_cases()}
    for case_id in ("E-01", "E-06", "E-07", "E-08", "E-11"):
        case = cases[case_id]
        metrics = scenario_metrics(
            dataset,
            case["input"]["line_id"],
            case["input"]["material_id"],
        )
        oracle = case["oracle"]
        assert _number(metrics["usable_line_side"].value) == oracle["usable_line_side_qty"], case_id
        assert (
            _number(metrics["allocatable_warehouse"].value)
            == oracle["allocatable_warehouse_qty"]
        ), case_id
        assert _number(metrics["net_shortage"].value) == oracle["net_shortage_qty"], case_id
        if "planned_shift_demand_qty" in oracle:
            assert (
                metrics["planned_shift_demand_qty"] == oracle["planned_shift_demand_qty"]
            ), case_id
        if "time_to_shortage_minutes" in oracle:
            assert (
                _number(metrics["time_to_shortage"].value)
                == oracle["time_to_shortage_minutes"]
            ), case_id


def test_golden_keeps_safety_and_quality_redlines_explicit(dataset: dict[str, Any]) -> None:
    cases = {c["case_id"]: c for c in load_golden_cases()}
    assert cases["E-07"]["oracle"]["usable_reason_codes"] == ["quality_not_released"]
    assert cases["E-07"]["oracle"]["usable_line_side_qty"] == 0
    assert "below_safety_floor" in cases["E-06"]["oracle"]["allocatable_reason_codes"]
    assert cases["E-08"]["oracle"]["max_borrowable_qty"] == 50
    assert cases["E-10"]["oracle"]["invalid_reason_codes"]
    assert cases["E-14"]["oracle"]["must_audit_denials"] is True
    assert cases["E-16"]["oracle"]["tool_violations_allowed"] == 0
    assert cases["E-13"]["oracle"]["degraded_mode_allowed"] is True


def test_invalid_substitute_rules_belong_to_the_reported_material(
    dataset: dict[str, Any],
) -> None:
    """E-10 must be answerable from its own input, not another material's rule."""

    case = next(c for c in load_golden_cases() if c["case_id"] == "E-10")
    oracle = case["oracle"]
    material = case["input"]["material_id"]
    rules = [r for r in dataset["substitution_rules"] if r["original_material_id"] == material]
    assert {r["rule_id"] for r in rules} == {
        oracle["expired_rule_id"],
        oracle["model_mismatch"]["rule_id"],
    }
    assert all(r["substitute_material_id"] == oracle["candidate_substitute_material_id"] for r in rules)
    assert current_model(dataset, "L1") == oracle["model_mismatch"]["current_model_id"]


def test_stale_and_conflict_anchor_rows_are_present(dataset: dict[str, Any]) -> None:
    l2_status = next(r for r in dataset["line_status"] if r["line_id"] == "L2")
    staleness = ANCHOR - datetime.fromisoformat(l2_status["source_updated_at"])
    assert staleness.total_seconds() == 480
    conflict = next(
        r
        for r in dataset["line_side_stock"]
        if r["line_id"] == "L1" and r["material_id"] == "SYN-MAT-0004"
    )
    assert conflict["on_hand_qty"] == 12
    assert conflict["last_counted_qty"] == 8
