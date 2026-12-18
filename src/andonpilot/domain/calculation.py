"""SP-04 spike: deterministic availability, gap, and time-to-shortage calculations.

All finance-sensitive-like boundaries here are explicit: missing inputs yield
``unknown`` (never zero), held/blocked quality yields zero usable stock, and
negative/invalid quantities raise instead of being silently clamped.

The production implementation will additionally expand MES plan segments and
version every formula; the constant-rate helper is only a validated starting
point from the discovery dictionary.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

FORMULA_VERSION = "sp04-v0.1"


@dataclass(frozen=True)
class CalcResult:
    status: Literal["ok", "unknown"]
    value: Decimal | None
    reason_codes: tuple[str, ...] = ()
    formula_version: str = FORMULA_VERSION

    @property
    def is_known(self) -> bool:
        return self.status == "ok"


def _dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("boolean is not a quantity")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"not a finite decimal quantity: {value!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"not a finite decimal quantity: {value!r}")
    return dec


def _require_nonnegative(values: dict[str, Decimal | None]) -> dict[str, Decimal]:
    for name, value in values.items():
        if value is not None and value < 0:
            raise ValueError(f"{name} must be >= 0, got {value}")
    return {name: value for name, value in values.items() if value is not None}


def usable_line_side(
    *,
    on_hand_qty: Any,
    blocked_qty: Any,
    reserved_qty: Any,
    quality_status: str | None,
) -> CalcResult:
    """usable_ls = max(0, on_hand - blocked - reserved), if released.

    ``quality_status`` must be known. A known hold/inspecting status contributes
    zero usable stock; an unknown/missing status cannot be trusted and returns
    unknown. Any missing numeric field returns unknown, never zero.
    """

    fields = {
        "on_hand_qty": _dec(on_hand_qty),
        "blocked_qty": _dec(blocked_qty),
        "reserved_qty": _dec(reserved_qty),
    }
    if any(value is None for value in fields.values()):
        return CalcResult("unknown", None, ("missing_input",))
    if quality_status is None or quality_status == "unknown":
        return CalcResult("unknown", None, ("quality_unknown",))
    if quality_status not in {"released", "hold", "inspecting"}:
        return CalcResult("unknown", None, ("quality_status_unrecognized",))

    values = _require_nonnegative(fields)  # type: ignore[arg-type]
    if quality_status != "released":
        return CalcResult("ok", Decimal(0), ("quality_not_released",))

    diff = values["on_hand_qty"] - values["blocked_qty"] - values["reserved_qty"]
    reasons = ("over_allocated",) if diff < 0 else ()
    return CalcResult("ok", max(Decimal(0), diff), reasons)


def allocatable_warehouse(
    *,
    on_hand_qty: Any,
    reserved_qty: Any,
    blocked_qty: Any,
    safety_stock: Any,
) -> CalcResult:
    """allocatable_wh = max(0, on_hand - reserved - blocked - safety_stock)."""

    fields = {
        "on_hand_qty": _dec(on_hand_qty),
        "reserved_qty": _dec(reserved_qty),
        "blocked_qty": _dec(blocked_qty),
        "safety_stock": _dec(safety_stock),
    }
    if any(value is None for value in fields.values()):
        return CalcResult("unknown", None, ("missing_input",))
    values = _require_nonnegative(fields)  # type: ignore[arg-type]
    diff = (
        values["on_hand_qty"]
        - values["reserved_qty"]
        - values["blocked_qty"]
        - values["safety_stock"]
    )
    reasons = ("below_safety_floor",) if diff < 0 else ()
    return CalcResult("ok", max(Decimal(0), diff), reasons)


def net_shortage(
    *, demand_qty: Any, usable_ls: Any, allocatable_wh: Any
) -> CalcResult:
    """gap = max(0, demand - usable_ls - allocatable_wh)."""

    fields = {
        "demand_qty": _dec(demand_qty),
        "usable_ls": _dec(usable_ls),
        "allocatable_wh": _dec(allocatable_wh),
    }
    if any(value is None for value in fields.values()):
        return CalcResult("unknown", None, ("missing_input",))
    values = _require_nonnegative(fields)  # type: ignore[arg-type]
    gap = values["demand_qty"] - values["usable_ls"] - values["allocatable_wh"]
    return CalcResult("ok", max(Decimal(0), gap), ("covered",) if gap <= 0 else ("shortage",))


def time_to_shortage_minutes(
    *, usable_qty: Any, hourly_consumption: Any
) -> CalcResult:
    """Time until stock reaches zero at an explicitly supplied constant rate.

    ``value is None`` with status ok means no shortage is projected at a zero
    rate while usable stock is positive. This helper must not be used with a
    historical average when MES plan/sequence evidence is required.
    """

    fields = {
        "usable_qty": _dec(usable_qty),
        "hourly_consumption": _dec(hourly_consumption),
    }
    if any(value is None for value in fields.values()):
        return CalcResult("unknown", None, ("missing_input",))
    values = _require_nonnegative(fields)  # type: ignore[arg-type]
    usable = values["usable_qty"]
    rate = values["hourly_consumption"]
    if usable <= 0:
        return CalcResult("ok", Decimal(0), ("already_stockout",))
    if rate == 0:
        return CalcResult("ok", None, ("no_consumption_observed",))
    return CalcResult("ok", usable * Decimal(60) / rate, ())
