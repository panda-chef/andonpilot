"""SP-04: golden cases and boundaries for deterministic stock/gap calculations."""

from __future__ import annotations

from decimal import Decimal

import pytest

from andonpilot.domain.calculation import (
    allocatable_warehouse,
    net_shortage,
    time_to_shortage_minutes,
    usable_line_side,
)


def test_usable_line_side_golden() -> None:
    result = usable_line_side(
        on_hand_qty=120, blocked_qty=10, reserved_qty=20, quality_status="released"
    )
    assert result.status == "ok"
    assert result.value == Decimal("90")


def test_line_side_clamps_at_zero_and_flags_over_allocation() -> None:
    result = usable_line_side(
        on_hand_qty=10, blocked_qty=8, reserved_qty=8, quality_status="released"
    )
    assert result.value == Decimal("0")
    assert "over_allocated" in result.reason_codes


def test_line_side_hold_contributes_zero_but_missing_is_unknown() -> None:
    held = usable_line_side(
        on_hand_qty=120, blocked_qty=0, reserved_qty=0, quality_status="hold"
    )
    assert held.status == "ok" and held.value == Decimal("0")
    assert "quality_not_released" in held.reason_codes

    missing = usable_line_side(
        on_hand_qty=120, blocked_qty=None, reserved_qty=0, quality_status="released"
    )
    assert missing.status == "unknown"
    assert missing.value is None
    assert "missing_input" in missing.reason_codes

    unknown_quality = usable_line_side(
        on_hand_qty=120, blocked_qty=0, reserved_qty=0, quality_status="unknown"
    )
    assert unknown_quality.status == "unknown"


@pytest.mark.parametrize("quality_status", ["hold", "inspecting"])
def test_all_held_statuses_zero_out(quality_status: str) -> None:
    result = usable_line_side(
        on_hand_qty=1, blocked_qty=0, reserved_qty=0, quality_status=quality_status
    )
    assert result.value == Decimal(0)


def test_allocatable_warehouse_golden_and_safety_floor() -> None:
    result = allocatable_warehouse(
        on_hand_qty=500, reserved_qty=80, blocked_qty=20, safety_stock=100
    )
    assert result.value == Decimal("300")
    assert result.reason_codes == ()

    floor = allocatable_warehouse(
        on_hand_qty=100, reserved_qty=20, blocked_qty=10, safety_stock=80
    )
    assert floor.value == Decimal(0)
    assert "below_safety_floor" in floor.reason_codes


def test_missing_warehouse_field_is_unknown_not_zero() -> None:
    for name in ("on_hand_qty", "reserved_qty", "blocked_qty", "safety_stock"):
        kwargs = {"on_hand_qty": 100, "reserved_qty": 10, "blocked_qty": 0, "safety_stock": 30}
        kwargs[name] = None
        result = allocatable_warehouse(**kwargs)
        assert result.status == "unknown"
        assert result.value is None


def test_net_shortage_golden_and_covered() -> None:
    assert net_shortage(
        demand_qty=100, usable_ls=30, allocatable_wh=50
    ).value == Decimal("20")
    covered = net_shortage(demand_qty=80, usable_ls=30, allocatable_wh=50)
    assert covered.value == Decimal(0)
    assert covered.reason_codes == ("covered",)


def test_time_to_shortage_golden() -> None:
    assert time_to_shortage_minutes(
        usable_qty=90, hourly_consumption=60
    ).value == Decimal("90")
    assert time_to_shortage_minutes(
        usable_qty=0, hourly_consumption=60
    ).value == Decimal("0")
    assert time_to_shortage_minutes(
        usable_qty=10, hourly_consumption=0
    ).value is None
    assert time_to_shortage_minutes(
        usable_qty=None, hourly_consumption=60
    ).status == "unknown"


@pytest.mark.parametrize("name", ["on_hand_qty", "blocked_qty", "reserved_qty"])
def test_negative_qty_is_rejected_not_clamped(name: str) -> None:
    kwargs = {"on_hand_qty": 10, "blocked_qty": 1, "reserved_qty": 1, "quality_status": "released"}
    kwargs[name] = -1
    with pytest.raises(ValueError):
        usable_line_side(**kwargs)


def test_property_grid_invariants() -> None:
    """Small exhaustive boundary grid: never count blocked/reserved/safety twice."""

    for on_hand in (0, 1, 7, 100):
        for blocked in (0, 1, 7, 120):
            for reserved in (0, 1, 7, 120):
                ls = usable_line_side(
                    on_hand_qty=on_hand, blocked_qty=blocked, reserved_qty=reserved,
                    quality_status="released",
                )
                assert ls.status == "ok" and ls.value is not None
                assert Decimal(0) <= ls.value <= Decimal(on_hand)
                assert ls.value == max(Decimal(0), Decimal(on_hand - blocked - reserved))

                wh = allocatable_warehouse(
                    on_hand_qty=on_hand, reserved_qty=reserved, blocked_qty=blocked,
                    safety_stock=5,
                )
                assert wh.value is not None
                assert Decimal(0) <= wh.value <= Decimal(on_hand)
                assert wh.value == max(Decimal(0), Decimal(on_hand - reserved - blocked - 5))

                gap = net_shortage(demand_qty=on_hand, usable_ls=ls.value, allocatable_wh=wh.value)
                assert gap.value is not None and gap.value >= 0
                assert gap.value == max(0, on_hand - int(ls.value) - int(wh.value))


def test_decimal_precision_not_float() -> None:
    result = usable_line_side(
        on_hand_qty="0.30", blocked_qty="0.10", reserved_qty="0.05", quality_status="released"
    )
    assert result.value == Decimal("0.15")
