"""Deterministic shortage assessment from a stored, normalized evidence pack.

No LLM call is involved here.  Unknown/stale/conflicting inputs yield unknown
quantities with explicit reasons; the numeric helpers are the reviewed SP-04
functions from ``calculation.py``.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from .calculation import (
    FORMULA_VERSION,
    CalcResult,
    allocatable_warehouse,
    net_shortage,
    time_to_shortage_minutes,
    usable_line_side,
)

SHIFT_HOURS = Decimal("12")


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _hash(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _quantity(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _fmt(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def _result(calc: CalcResult) -> dict[str, Any]:
    return {
        "status": calc.status,
        "value": _fmt(calc.value),
        "reason_codes": list(calc.reason_codes),
        "formula_version": calc.formula_version,
    }


def _unknown(*reasons: str) -> dict[str, Any]:
    return {
        "status": "unknown",
        "value": None,
        "reason_codes": list(dict.fromkeys(reason for reason in reasons if reason)),
        "formula_version": FORMULA_VERSION,
    }


def _known(value: Decimal, *reasons: str) -> dict[str, Any]:
    return {
        "status": "ok",
        "value": _fmt(value),
        "reason_codes": list(reasons),
        "formula_version": FORMULA_VERSION,
    }


def _value(result: Mapping[str, Any]) -> Decimal | None:
    if result.get("status") != "ok" or result.get("value") is None:
        return None
    return _quantity(result["value"])


def _unique_blockers(blockers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for blocker in blockers:
        key = _canonical({k: v for k, v in blocker.items() if k != "retrieved_at"})
        if key not in seen:
            seen.add(key)
            unique.append(blocker)
    return unique


def _unit_conversion(incident: Mapping[str, Any], master: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if incident.get("reported_qty") is None:
        return None
    raw_qty = _quantity(incident.get("reported_qty"))
    from_uom = incident.get("reported_uom")
    if raw_qty is None or not from_uom:
        return {"status": "unknown", "reason_codes": ["invalid_reported_quantity"]}
    if master is None:
        return {"status": "unknown", "reason_codes": ["missing_material_master"]}
    base = master.get("base_uom")
    if from_uom == base:
        factor = Decimal(1)
    else:
        factor = None
        for conversion in master.get("uom_conversions") or []:
            if conversion.get("from_uom") == from_uom and conversion.get("to_uom") == base:
                candidate = _quantity(conversion.get("factor"))
                if candidate is not None and candidate > 0:
                    factor = candidate
                    break
        if factor is None:
            return {
                "status": "unknown",
                "reason_codes": ["uom_conversion_missing"],
                "reported_qty": _fmt(raw_qty),
                "reported_uom": from_uom,
                "base_uom": base,
            }
    normalized = raw_qty * factor
    return {
        "status": "ok",
        "reason_codes": [],
        "reported_qty": _fmt(raw_qty),
        "reported_uom": from_uom,
        "base_uom": base,
        "factor": _fmt(factor),
        "normalized_qty": _fmt(normalized),
        "formula": "normalized_qty = reported_qty * factor",
    }


def assess_shortage(
    incident: Mapping[str, Any],
    evidence: Mapping[str, Any],
    *,
    computed_at: datetime,
) -> dict[str, Any]:
    facts = evidence.get("facts") or {}
    blockers: list[dict[str, Any]] = []
    for gap in evidence.get("gaps") or []:
        if gap.get("critical"):
            blockers.append(
                {
                    "code": "EVIDENCE_GAP",
                    "gap_id": gap.get("gap_id"),
                    "source_system": gap.get("source_system"),
                    "field": gap.get("field"),
                    "reason": gap.get("reason"),
                }
            )
    for conflict in evidence.get("conflicts") or []:
        if conflict.get("critical", True):
            blockers.append(
                {
                    "code": "EVIDENCE_CONFLICT",
                    "conflict_id": conflict.get("conflict_id"),
                    "field": conflict.get("field"),
                    "fields": conflict.get("fields", []),
                    "object_id": conflict.get("object_id"),
                }
            )
    blockers.extend(dict(item) for item in facts.get("stale_blockers") or [])
    blockers = _unique_blockers(blockers)

    shift = facts.get("shift") or {}
    reported_at = datetime.fromisoformat(str(incident["reported_at"]))

    # ---- line-side usable quantity ----------------------------------------
    les = facts.get("les_target")
    if les is None:
        usable = _unknown("missing_line_side_evidence")
    elif facts.get("line_side_conflict"):
        usable = _unknown("les_count_conflict")
    elif les.get("freshness") == "stale":
        usable = _unknown("les_snapshot_stale")
    elif les.get("freshness") != "fresh":
        usable = _unknown("line_side_freshness_unknown")
    else:
        try:
            usable = _result(
                usable_line_side(
                    on_hand_qty=les.get("on_hand_qty"),
                    blocked_qty=les.get("blocked_qty"),
                    reserved_qty=les.get("reserved_qty"),
                    quality_status=les.get("quality_status"),
                )
            )
        except ValueError:
            usable = _unknown("invalid_line_side_quantity")

    # ---- warehouse allocatable quantity -----------------------------------
    wms_rows = list(facts.get("wms_rows") or [])
    master = facts.get("erp_material")
    if not wms_rows:
        warehouse = _unknown("missing_wms_evidence")
    elif any(row.get("freshness") == "stale" for row in wms_rows):
        warehouse = _unknown("wms_snapshot_stale")
    elif any(row.get("freshness") != "fresh" for row in wms_rows):
        warehouse = _unknown("wms_freshness_unknown")
    elif any(row.get("quality_status") != "released" for row in wms_rows):
        warehouse = _unknown("wms_quality_not_released")
    elif master is None or master.get("safety_stock") is None:
        warehouse = _unknown("missing_safety_stock_evidence")
    else:
        totals: dict[str, Decimal] = {}
        invalid = False
        for field in ("on_hand_qty", "reserved_qty", "blocked_qty"):
            values = [_quantity(row.get(field)) for row in wms_rows]
            if any(value is None for value in values):
                invalid = True
                break
            totals[field] = sum((value for value in values if value is not None), Decimal(0))
        safety = _quantity(master.get("safety_stock"))
        if invalid or safety is None:
            warehouse = _unknown("invalid_wms_quantity")
        else:
            try:
                warehouse = _result(
                    allocatable_warehouse(
                        on_hand_qty=totals["on_hand_qty"],
                        reserved_qty=totals["reserved_qty"],
                        blocked_qty=totals["blocked_qty"],
                        safety_stock=safety,
                    )
                )
            except ValueError:
                warehouse = _unknown("invalid_wms_quantity")

    # ---- shift demand from MES work orders × ERP BOM ----------------------
    line_status = facts.get("line_status")
    work_orders = list(facts.get("work_orders") or [])
    boms = facts.get("boms") or {}
    if line_status is None:
        demand = _unknown("missing_mes_evidence")
    elif line_status.get("freshness") == "stale":
        demand = _unknown("mes_snapshot_stale")
    elif line_status.get("freshness") != "fresh":
        demand = _unknown("mes_freshness_unknown")
    elif not work_orders:
        demand = _unknown("missing_shift_work_orders")
    elif any(wo.get("freshness") == "stale" for wo in work_orders):
        demand = _unknown("mes_snapshot_stale")
    elif any(wo.get("freshness") != "fresh" for wo in work_orders):
        demand = _unknown("mes_freshness_unknown")
    else:
        demand_value = Decimal(0)
        demand_reasons: list[str] = []
        invalid = False
        for wo in work_orders:
            model_id = str(wo.get("model_id"))
            bom = boms.get(model_id)
            planned_qty = _quantity(wo.get("planned_qty"))
            if bom is None:
                demand = _unknown("missing_bom_evidence")
                invalid = None  # type: ignore[assignment]
                break
            qty_per = _quantity(bom.get("qty_per"))
            if planned_qty is None or qty_per is None or planned_qty < 0 or qty_per < 0:
                invalid = True
                break
            if qty_per == 0:
                demand_reasons.append("bom_zero_usage")
            demand_value += planned_qty * qty_per
        if invalid is None:
            pass
        elif invalid:
            demand = _unknown("invalid_mes_or_bom_quantity")
        else:
            demand = _known(demand_value, *sorted(set(demand_reasons)))

    # ---- shortage and a transparent plan-based constant-rate projection ----
    if "status" in demand and "value" in demand:
        demand_qty = _value(demand)
    else:
        demand_qty = None
    usable_qty = _value(usable)
    warehouse_qty = _value(warehouse)
    if usable_qty is None or warehouse_qty is None or demand_qty is None:
        upstream: list[str] = []
        for result in (usable, warehouse, demand):
            if result.get("status") != "ok":
                upstream.extend(result.get("reason_codes") or [])
        gap = _unknown(*(upstream or ["missing_input"]))
        projection = _unknown(*(upstream or ["missing_input"]))
    else:
        try:
            gap = _result(
                net_shortage(demand_qty=demand_qty, usable_ls=usable_qty, allocatable_wh=warehouse_qty)
            )
        except ValueError:
            gap = _unknown("invalid_shortage_input")
        if demand_qty is not None and demand_qty > 0:
            hourly = demand_qty / SHIFT_HOURS
            try:
                projection = _result(
                    time_to_shortage_minutes(usable_qty=usable_qty, hourly_consumption=hourly)
                )
            except ValueError:
                projection = _unknown("invalid_time_to_shortage_input")
        elif demand_qty == 0:
            projection = _known(Decimal(0), "no_planned_consumption")
        else:
            projection = _unknown("invalid_demand")

    stockout_at: str | None = None
    if projection.get("status") == "ok" and projection.get("value") is not None:
        minutes = _quantity(projection["value"])
        if minutes is not None:
            stockout_at = (reported_at + timedelta(minutes=float(minutes))).isoformat()

    conversion = _unit_conversion(incident, master)
    normalized_reported = conversion.get("normalized_qty") if conversion else None

    root_reasons: list[str] = []
    for result in (usable, warehouse, demand, gap, projection):
        for reason in result.get("reason_codes") or []:
            if reason not in root_reasons:
                root_reasons.append(reason)
    for blocker in blockers:
        code = str(blocker.get("code") or "blocked")
        if code not in root_reasons:
            root_reasons.append(code)

    core_status = "ok" if all(r.get("status") == "ok" for r in (usable, warehouse, demand, gap, projection)) else "unknown"
    blocked_for_write = bool(blockers) or core_status != "ok" or (
        conversion is not None and conversion.get("status") != "ok"
    )

    input_hash = _hash(
        {
            "line_id": incident.get("line_id"),
            "material_id": incident.get("material_id"),
            "reported_at": incident.get("reported_at"),
            "shift": shift,
            "les_target": les,
            "line_side_conflict": bool(facts.get("line_side_conflict")),
            "wms_rows": wms_rows,
            "erp_material": master,
            "work_orders": work_orders,
            "boms": boms,
            "blockers": blockers,
        }
    )

    evidence_refs = list(facts.get("evidence_refs") or [])

    return {
        "status": core_status,
        "blocked_for_write": bool(blocked_for_write),
        "usable_line_side_qty": usable.get("value"),
        "allocatable_warehouse_qty": warehouse.get("value"),
        "planned_shift_demand_qty": demand.get("value"),
        "net_shortage_qty": gap.get("value"),
        "time_to_shortage_minutes": projection.get("value"),
        "stockout_at": stockout_at,
        "formula_version": FORMULA_VERSION,
        "computed_at": computed_at.isoformat(),
        "reason_codes": root_reasons,
        "blocking_issues": blockers,
        "evidence_refs": evidence_refs,
        "input_hash": input_hash,
        "result_details": {
            "usable_line_side": usable,
            "allocatable_warehouse": warehouse,
            "planned_shift_demand": demand,
            "net_shortage": gap,
            "time_to_shortage": projection,
        },
        "unit_conversion": conversion,
        "reported_qty_normalized_base": normalized_reported,
        "shift": shift,
        "assumptions": {
            "time_to_shortage": "usable_line_side only; constant consumption = planned shift demand / 12h",
            "demand": "sum(planned_qty × qty_per) for reported shift's MES work orders",
        },
    }
