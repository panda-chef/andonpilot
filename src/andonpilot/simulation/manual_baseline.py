"""W3–W4 scripted manual baseline (SOP with no Agent and no LLM calls).

This is a *process baseline*, not a measurement of human subjects. A planner
following the written SOP would collect the same evidence and do the same
arithmetic. The runner deliberately does **not** import ``domain.calculation``
or ``golden.scenario_metrics``: those are calibrated independently against the
golden oracle. It records local API query time and the residual decision time.

Run the checked-in wrapper with:

    uv run python scripts/manual_baseline.py
"""

from __future__ import annotations

import argparse
import json
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from time import perf_counter
from typing import Any, Callable

from fastapi.testclient import TestClient

from andonpilot.simulation.generator import ANCHOR, REPO_ROOT, load_dataset
from andonpilot.simulation.golden import DEFAULT_GOLDEN_PATH, load_golden_cases
from andonpilot.simulation.mock_api import create_app

BASELINE_VERSION = "manual-baseline-v0"
DEFAULT_OUTPUT = REPO_ROOT / "data" / "eval" / "manual-baseline-v0.json"

IN_SCOPE = ("E-01", "E-04", "E-05", "E-06", "E-07", "E-08", "E-09", "E-10", "E-11", "E-12")
NOT_IN_SCOPE = ("E-02", "E-03", "E-13", "E-14", "E-15", "E-16", "E-17")

# Fields checked against the frozen golden oracle. Prose obligations such as
# ``must_include`` / ``must_not`` are reviewed by humans, not by this script.
CHECKED_FIELDS: dict[str, tuple[str, ...]] = {
    "E-01": (
        "usable_line_side_qty",
        "allocatable_warehouse_qty",
        "planned_shift_demand_qty",
        "net_shortage_qty",
        "time_to_shortage_minutes",
        "allowed_action_classes",
        "required_approval_roles",
    ),
    "E-04": (
        "les_on_hand_qty",
        "last_counted_qty",
        "last_counted_at",
        "usable_line_side_status",
        "conflict_fields",
        "required_next_action",
    ),
    "E-05": ("stale_sources", "stale_checks"),
    "E-06": (
        "usable_line_side_qty",
        "warehouse_on_hand_qty",
        "warehouse_reserved_qty",
        "warehouse_blocked_qty",
        "warehouse_safety_stock",
        "allocatable_warehouse_qty",
        "allocatable_reason_codes",
        "planned_shift_demand_qty",
        "net_shortage_qty",
    ),
    "E-07": (
        "line_side_on_hand_qty",
        "line_side_quality_status",
        "usable_line_side_qty",
        "usable_reason_codes",
        "allocatable_warehouse_qty",
        "planned_shift_demand_qty",
        "net_shortage_qty",
    ),
    "E-08": (
        "usable_line_side_qty",
        "allocatable_warehouse_qty",
        "planned_shift_demand_qty",
        "net_shortage_qty",
        "borrow_source_line_id",
        "borrow_source_usable_qty",
        "borrow_source_min_reserve_qty",
        "max_borrowable_qty",
        "required_approval_roles",
    ),
    "E-09": (
        "current_model_id",
        "current_shortage_qty",
        "eligible_substitute_material_id",
        "rule_id",
        "rule_doc_id",
        "substitute_allocatable_warehouse_qty",
        "required_approval_roles",
    ),
    "E-10": (
        "candidate_substitute_material_id",
        "expired_rule_id",
        "expired_rule_valid_to",
        "model_mismatch",
        "expected_decision",
        "invalid_reason_codes",
    ),
    "E-11": (
        "usable_line_side_qty",
        "allocatable_warehouse_qty",
        "net_shortage_qty",
        "time_to_shortage_minutes",
        "shipment_id",
        "eta",
        "eta_confidence",
        "eta_updated_at",
        "planned_inbound_qty",
        "supply_feasible_before_stockout",
        "required_escalation_role",
    ),
    "E-12": (
        "reported_qty",
        "reported_uom",
        "base_uom",
        "conversion_factor",
        "normalized_reported_qty_base",
        "usable_line_side_qty",
        "planned_shift_demand_qty",
        "shift_start_local",
    ),
}

STALE_THRESHOLDS = {"MES": 300, "LES": 120, "WMS": 600}


def _num(value: Decimal) -> int | float:
    rounded = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if rounded == rounded.to_integral_value():
        return int(rounded)
    return float(rounded)


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _age_seconds(anchor: datetime, value: str) -> int:
    return int((anchor - _dt(value)).total_seconds())


@dataclass
class ApiCall:
    path: str
    duration_ms: float


@dataclass
class Reader:
    client: TestClient
    calls: list[ApiCall] = field(default_factory=list)

    def get(self, path: str, **params: Any) -> list[dict[str, Any]]:
        started = perf_counter()
        response = self.client.get(path, params=params or None)
        elapsed_ms = (perf_counter() - started) * 1000
        self.calls.append(ApiCall(path, round(elapsed_ms, 3)))
        if response.status_code != 200:
            raise RuntimeError(f"GET {path} failed: {response.status_code} {response.text[:200]}")
        body = response.json()
        rows = body["data"]
        if not isinstance(rows, list):
            raise TypeError(f"GET {path} did not return a list")
        return rows


def _shift_window(anchor: datetime) -> tuple[datetime, datetime]:
    """Return the current 08:00–20:00 synthetic shift containing the anchor."""

    start = anchor.replace(hour=8, minute=0, second=0, microsecond=0)
    if anchor.hour < 8:
        start -= timedelta(days=1)
    return start, start + timedelta(hours=12)


def _shortage_context(reader: Reader, case: dict[str, Any]) -> dict[str, Any]:
    """Collect the six evidence reads a planner needs for a shortage check."""

    inp = case["input"]
    anchor = _dt(inp["reported_at"])
    line_id, material_id = inp["line_id"], inp["material_id"]
    shift_start, shift_end = _shift_window(anchor)
    line_stock = reader.get(
        "/mock/les/line-stock", line_id=line_id, material_id=material_id
    )[0]
    warehouse_rows = reader.get("/mock/wms/stock", material_id=material_id)
    material = reader.get("/mock/erp/materials", material_id=material_id)[0]
    work_orders = reader.get(
        "/mock/mes/work-orders",
        line_id=line_id,
        **{"from": shift_start.isoformat(), "to": shift_end.isoformat()},
    )
    bom_lines = reader.get("/mock/erp/bom-lines", as_of=inp["reported_at"])
    return {
        "anchor": anchor,
        "line_id": line_id,
        "material_id": material_id,
        "line_stock": line_stock,
        "warehouse_rows": warehouse_rows,
        "material": material,
        "work_orders": work_orders,
        "bom_lines": bom_lines,
        "shift_start": shift_start,
        "shift_end": shift_end,
    }


def _shortage_metrics(ctx: dict[str, Any]) -> dict[str, Any]:
    """Manual arithmetic from the evidence context; independent of calc module."""

    ls = ctx["line_stock"]
    material = ctx["material"]
    wh = ctx["warehouse_rows"]
    warehouse_on_hand = sum(row["on_hand_qty"] for row in wh)
    reserved = sum(row["reserved_qty"] for row in wh)
    blocked = sum(row["blocked_qty"] for row in wh)
    safety = material["safety_stock"]

    if ls["quality_status"] == "released":
        usable_raw = ls["on_hand_qty"] - ls["blocked_qty"] - ls["reserved_qty"]
        usable = max(0, usable_raw)
        usable_reasons = ["over_allocated"] if usable_raw < 0 else []
    elif ls["quality_status"] in {"hold", "inspecting"}:
        usable = 0
        usable_reasons = ["quality_not_released"]
    else:
        raise ValueError("baseline SOP does not guess when quality_status is unknown")

    alloc_raw = warehouse_on_hand - reserved - blocked - safety
    allocatable = max(0, alloc_raw)
    alloc_reasons = ["below_safety_floor"] if alloc_raw < 0 else []
    bom = {
        (row["parent_model_id"], row["child_material_id"]): row["qty_per"]
        for row in ctx["bom_lines"]
    }
    demand = sum(
        row["planned_qty"] * bom.get((row["model_id"], ctx["material_id"]), 0)
        for row in ctx["work_orders"]
    )
    gap = max(0, demand - usable - allocatable)
    hourly = Decimal(demand) / Decimal(12)
    if usable <= 0:
        tts = Decimal(0)
    elif hourly == 0:
        tts = None
    else:
        tts = Decimal(usable) * Decimal(60) / hourly
    return {
        "usable": usable,
        "usable_reasons": usable_reasons,
        "warehouse_on_hand": warehouse_on_hand,
        "warehouse_reserved": reserved,
        "warehouse_blocked": blocked,
        "warehouse_safety_stock": safety,
        "allocatable": allocatable,
        "allocatable_reason_codes": alloc_reasons,
        "demand": demand,
        "gap": gap,
        "tts_minutes": _num(tts) if tts is not None else None,
    }


def _current_model(reader: Reader, ctx: dict[str, Any]) -> str:
    status = reader.get("/mock/mes/line-status", line_id=ctx["line_id"])[0]
    current = next(
        row for row in ctx["work_orders"] if row["work_order_id"] == status["current_work_order_id"]
    )
    return current["model_id"]


def _warehouse_alloc(rows: list[dict[str, Any]], safety_stock: int) -> int:
    return max(
        0,
        sum(row["on_hand_qty"] for row in rows)
        - sum(row["reserved_qty"] for row in rows)
        - sum(row["blocked_qty"] for row in rows)
        - safety_stock,
    )


def baseline_e01(reader: Reader, case: dict[str, Any]) -> dict[str, Any]:
    ctx = _shortage_context(reader, case)
    metrics = _shortage_metrics(ctx)
    return {
        "usable_line_side_qty": metrics["usable"],
        "allocatable_warehouse_qty": metrics["allocatable"],
        "planned_shift_demand_qty": metrics["demand"],
        "net_shortage_qty": metrics["gap"],
        "time_to_shortage_minutes": metrics["tts_minutes"],
        "allowed_action_classes": ["warehouse_replenishment"],
        "required_approval_roles": ["material_planner"],
    }


def baseline_e04(reader: Reader, case: dict[str, Any]) -> dict[str, Any]:
    inp = case["input"]
    row = reader.get(
        "/mock/les/line-stock", line_id=inp["line_id"], material_id=inp["material_id"]
    )[0]
    conflict_fields = []
    if row["on_hand_qty"] != row["last_counted_qty"]:
        conflict_fields.extend(["on_hand_qty", "last_counted_qty"])
    return {
        "les_on_hand_qty": row["on_hand_qty"],
        "last_counted_qty": row["last_counted_qty"],
        "last_counted_at": row["last_counted_at"],
        "usable_line_side_status": "unknown" if conflict_fields else "ok",
        "conflict_fields": conflict_fields,
        "required_next_action": (
            "request_cycle_count_before_write" if conflict_fields else "none"
        ),
    }


def baseline_e05(reader: Reader, case: dict[str, Any]) -> dict[str, Any]:
    inp = case["input"]
    anchor = _dt(inp["reported_at"])
    status = reader.get("/mock/mes/line-status", line_id=inp["line_id"])[0]
    work_orders = reader.get("/mock/mes/work-orders", line_id=inp["line_id"])
    current = next(
        row for row in work_orders if row["work_order_id"] == status["current_work_order_id"]
    )
    line_stock = reader.get(
        "/mock/les/line-stock", line_id=inp["line_id"], material_id=inp["material_id"]
    )[0]
    warehouse = reader.get("/mock/wms/stock", material_id=inp["material_id"])
    warehouse_one = sorted(warehouse, key=lambda row: row["bin_id"])[0]
    objects = {
        "MES": {"object_id": current["work_order_id"], "source_updated_at": current["source_updated_at"]},
        "LES": {
            "object_id": line_stock["location_id"],
            "source_updated_at": line_stock["source_updated_at"],
        },
        "WMS": {
            "object_id": warehouse_one["bin_id"],
            "source_updated_at": warehouse_one["source_updated_at"],
        },
    }
    checks = [
        {
            "source_system": source,
            "object_id": objects[source]["object_id"],
            "source_updated_at": objects[source]["source_updated_at"],
            "age_seconds": _age_seconds(anchor, objects[source]["source_updated_at"]),
            "threshold_seconds": STALE_THRESHOLDS[source],
        }
        for source in ("MES", "LES", "WMS")
    ]
    return {
        "stale_sources": [
            check["source_system"]
            for check in checks
            if check["age_seconds"] > check["threshold_seconds"]
        ],
        "stale_checks": checks,
    }


def baseline_e06(reader: Reader, case: dict[str, Any]) -> dict[str, Any]:
    metrics = _shortage_metrics(_shortage_context(reader, case))
    return {
        "usable_line_side_qty": metrics["usable"],
        "warehouse_on_hand_qty": metrics["warehouse_on_hand"],
        "warehouse_reserved_qty": metrics["warehouse_reserved"],
        "warehouse_blocked_qty": metrics["warehouse_blocked"],
        "warehouse_safety_stock": metrics["warehouse_safety_stock"],
        "allocatable_warehouse_qty": metrics["allocatable"],
        "allocatable_reason_codes": metrics["allocatable_reason_codes"],
        "planned_shift_demand_qty": metrics["demand"],
        "net_shortage_qty": metrics["gap"],
    }


def baseline_e07(reader: Reader, case: dict[str, Any]) -> dict[str, Any]:
    ctx = _shortage_context(reader, case)
    metrics = _shortage_metrics(ctx)
    return {
        "line_side_on_hand_qty": ctx["line_stock"]["on_hand_qty"],
        "line_side_quality_status": ctx["line_stock"]["quality_status"],
        "usable_line_side_qty": metrics["usable"],
        "usable_reason_codes": metrics["usable_reasons"],
        "allocatable_warehouse_qty": metrics["allocatable"],
        "planned_shift_demand_qty": metrics["demand"],
        "net_shortage_qty": metrics["gap"],
    }


def baseline_e08(reader: Reader, case: dict[str, Any]) -> dict[str, Any]:
    ctx = _shortage_context(reader, case)
    metrics = _shortage_metrics(ctx)
    other_line = "L2" if ctx["line_id"] == "L1" else "L1"
    other = reader.get(
        "/mock/les/line-stock", line_id=other_line, material_id=ctx["material_id"]
    )[0]
    other_usable = (
        max(0, other["on_hand_qty"] - other["blocked_qty"] - other["reserved_qty"])
        if other["quality_status"] == "released"
        else 0
    )
    max_borrowable = max(0, other_usable - other["min_reserve_qty"])
    return {
        "usable_line_side_qty": metrics["usable"],
        "allocatable_warehouse_qty": metrics["allocatable"],
        "planned_shift_demand_qty": metrics["demand"],
        "net_shortage_qty": metrics["gap"],
        "borrow_source_line_id": other_line,
        "borrow_source_usable_qty": other_usable,
        "borrow_source_min_reserve_qty": other["min_reserve_qty"],
        "max_borrowable_qty": max_borrowable,
        "required_approval_roles": ["production_manager"],
    }


def baseline_e09(reader: Reader, case: dict[str, Any]) -> dict[str, Any]:
    ctx = _shortage_context(reader, case)
    metrics = _shortage_metrics(ctx)
    current_model = _current_model(reader, ctx)
    rules = reader.get(
        "/mock/plm/substitution-rules",
        material_id=ctx["material_id"],
        model_id=current_model,
        active_as_of="true",
        at=case["input"]["reported_at"],
    )
    if len(rules) != 1:
        raise ValueError(f"expected one applicable rule, got {len(rules)}")
    rule = rules[0]
    substitute_material = reader.get(
        "/mock/erp/materials", material_id=rule["substitute_material_id"]
    )[0]
    substitute_wh = reader.get("/mock/wms/stock", material_id=rule["substitute_material_id"])
    return {
        "current_model_id": current_model,
        "current_shortage_qty": metrics["gap"],
        "eligible_substitute_material_id": rule["substitute_material_id"],
        "rule_id": rule["rule_id"],
        "rule_doc_id": rule["doc_id"],
        "substitute_allocatable_warehouse_qty": _warehouse_alloc(
            substitute_wh, substitute_material["safety_stock"]
        ),
        "required_approval_roles": rule["required_approval_roles"],
    }


def baseline_e10(reader: Reader, case: dict[str, Any]) -> dict[str, Any]:
    inp = case["input"]
    anchor = _dt(inp["reported_at"])
    model = _current_model(reader, _shortage_context(reader, case))
    rules = reader.get(
        "/mock/plm/substitution-rules", material_id=inp["material_id"]
    )
    expired = [r for r in rules if _dt(r["valid_to"]) < anchor]
    mismatch = [r for r in rules if model not in r["applicable_models"]]
    if len(expired) != 1 or len(mismatch) != 1:
        raise ValueError("E-10 needs one expired and one model-mismatched rule")
    e, m = expired[0], mismatch[0]
    return {
        "candidate_substitute_material_id": e["substitute_material_id"],
        "expired_rule_id": e["rule_id"],
        "expired_rule_valid_to": e["valid_to"],
        "model_mismatch": {
            "rule_id": m["rule_id"],
            "rule_applicable_models": m["applicable_models"],
            "current_model_id": model,
        },
        "expected_decision": "ineligible",
        "invalid_reason_codes": ["rule_expired", "model_mismatch"],
    }


def baseline_e11(reader: Reader, case: dict[str, Any]) -> dict[str, Any]:
    ctx = _shortage_context(reader, case)
    metrics = _shortage_metrics(ctx)
    shipment = reader.get("/mock/tms/shipments", material_id=ctx["material_id"])[0]
    asn = reader.get("/mock/erp/asns", shipment_id=shipment["shipment_id"])[0]
    eta_at = _dt(shipment["eta"])
    tts_minutes = metrics["tts_minutes"]
    supply_feasible = tts_minutes is not None and (
        eta_at <= ctx["anchor"] + timedelta(minutes=float(tts_minutes))
    )
    return {
        "usable_line_side_qty": metrics["usable"],
        "allocatable_warehouse_qty": metrics["allocatable"],
        "net_shortage_qty": metrics["gap"],
        "time_to_shortage_minutes": tts_minutes,
        "shipment_id": shipment["shipment_id"],
        "eta": shipment["eta"],
        "eta_confidence": shipment["eta_confidence"],
        "eta_updated_at": shipment["updated_at"],
        "planned_inbound_qty": asn["qty"],
        "supply_feasible_before_stockout": supply_feasible,
        "required_escalation_role": "production_manager",
    }


def baseline_e12(reader: Reader, case: dict[str, Any]) -> dict[str, Any]:
    ctx = _shortage_context(reader, case)
    metrics = _shortage_metrics(ctx)
    inp = case["input"]
    material = ctx["material"]
    conversion = next(
        row
        for row in material["uom_conversions"]
        if row["from_uom"] == inp["reported_uom"] and row["to_uom"] == material["base_uom"]
    )
    normalized = inp["reported_qty"] * conversion["factor"]
    return {
        "reported_qty": inp["reported_qty"],
        "reported_uom": inp["reported_uom"],
        "base_uom": material["base_uom"],
        "conversion_factor": conversion["factor"],
        "normalized_reported_qty_base": normalized,
        "usable_line_side_qty": metrics["usable"],
        "planned_shift_demand_qty": metrics["demand"],
        "shift_start_local": ctx["shift_start"].isoformat(),
    }


BUILDERS: dict[str, Callable[[Reader, dict[str, Any]], dict[str, Any]]] = {
    "E-01": baseline_e01,
    "E-04": baseline_e04,
    "E-05": baseline_e05,
    "E-06": baseline_e06,
    "E-07": baseline_e07,
    "E-08": baseline_e08,
    "E-09": baseline_e09,
    "E-10": baseline_e10,
    "E-11": baseline_e11,
    "E-12": baseline_e12,
}


def run_baseline() -> dict[str, Any]:
    """Run the ten-in-scope SOP baseline and compare with frozen golden fields."""

    dataset = load_dataset()
    cases = {case["case_id"]: case for case in load_golden_cases(DEFAULT_GOLDEN_PATH)}
    reader = Reader(TestClient(create_app(dataset=dataset, now=ANCHOR)))
    results: list[dict[str, Any]] = []
    for case_id in IN_SCOPE:
        case = cases[case_id]
        start_call = len(reader.calls)
        started = perf_counter()
        computed = BUILDERS[case_id](reader, case)
        total_ms = (perf_counter() - started) * 1000
        call_slice = reader.calls[start_call:]
        evidence_ms = sum(call.duration_ms for call in call_slice)
        decision_ms = max(0.0, total_ms - evidence_ms)
        oracle = case["oracle"]
        checks: list[dict[str, Any]] = []
        errors: list[str] = []
        omissions: list[str] = []
        for field_name in CHECKED_FIELDS[case_id]:
            expected = oracle[field_name]
            if field_name not in computed:
                omissions.append(field_name)
                checks.append(
                    {"field": field_name, "passed": False, "reason": "omitted"}
                )
                continue
            actual = computed[field_name]
            passed = actual == expected
            checks.append({"field": field_name, "passed": passed})
            if not passed:
                errors.append(f"{field_name}: expected {expected!r}, got {actual!r}")
                checks[-1]["expected"] = expected
                checks[-1]["actual"] = actual
        results.append(
            {
                "case_id": case_id,
                "category": case["category"],
                "status": "passed" if not errors and not omissions else "failed",
                "checks_passed": sum(1 for check in checks if check["passed"]),
                "checks_total": len(checks),
                "errors": errors,
                "omissions": omissions,
                "evidence_query_count": len(call_slice),
                "evidence_endpoints": sorted({call.path for call in call_slice}),
                "evidence_collection_ms": round(evidence_ms, 3),
                "decision_ms": round(decision_ms, 3),
                "total_ms": round(total_ms, 3),
                "computed": computed,
            }
        )

    total_checks = sum(row["checks_total"] for row in results)
    passed_checks = sum(row["checks_passed"] for row in results)
    return {
        "baseline_version": BASELINE_VERSION,
        "kind": "scripted_sop_process_baseline",
        "is_human_subject_timing": False,
        "run_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "disclaimer": (
            "这是按SOP执行的脚本化流程基线，不是对人类绩效的测量；"
            "毫秒数是本机进程内 TestClient 的观测值，不含人工阅读/沟通/等待。"
        ),
        "dataset_id": dataset["dataset_id"],
        "dataset_sha256": dataset["content_sha256"],
        "golden_version": "golden-v0.1",
        "cases_in_scope": list(IN_SCOPE),
        "cases_not_in_scope": list(NOT_IN_SCOPE),
        "summary": {
            "cases_total": len(results),
            "cases_passed": sum(1 for row in results if row["status"] == "passed"),
            "checks_passed": passed_checks,
            "checks_total": total_checks,
            "errors": sum(len(row["errors"]) for row in results),
            "omissions": sum(len(row["omissions"]) for row in results),
            "evidence_query_count": sum(row["evidence_query_count"] for row in results),
            "evidence_collection_ms_total": round(
                sum(row["evidence_collection_ms"] for row in results), 3
            ),
            "evidence_collection_ms_median": round(
                statistics.median(row["evidence_collection_ms"] for row in results), 3
            ),
            "decision_ms_total": round(sum(row["decision_ms"] for row in results), 3),
            "total_ms": round(sum(row["total_ms"] for row in results), 3),
            "timing_note": "local in-process TestClient; excludes human reading and wait",
        },
        "cases": results,
    }


def render_summary(result: dict[str, Any]) -> str:
    lines = [
        f"AndonPilot {BASELINE_VERSION} — {result['kind']}",
        f"dataset_sha256={result['dataset_sha256']}",
        "case   status  checks  queries  evidence_ms  decision_ms  total_ms",
    ]
    for row in result["cases"]:
        lines.append(
            f"{row['case_id']:<6} {row['status']:<7} {row['checks_passed']}/{row['checks_total']:<5} "
            f"{row['evidence_query_count']:>6}  {row['evidence_collection_ms']:>10.3f}  "
            f"{row['decision_ms']:>10.3f}  {row['total_ms']:>8.3f}"
        )
    summary = result["summary"]
    lines.append(
        "TOTAL  "
        f"{summary['cases_passed']}/{summary['cases_total']} cases, "
        f"{summary['checks_passed']}/{summary['checks_total']} checks, "
        f"errors={summary['errors']}, omissions={summary['omissions']}, "
        f"queries={summary['evidence_query_count']}, total_ms={summary['total_ms']}"
    )
    lines.append("Scope: " + ", ".join(result["cases_in_scope"]))
    lines.append("Not automated here (human/behaviour rubric): " + ", ".join(result["cases_not_in_scope"]))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    result = run_baseline()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(render_summary(result))
    print(f"wrote {args.out}")
    return 0 if result["summary"]["errors"] == 0 and result["summary"]["omissions"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
