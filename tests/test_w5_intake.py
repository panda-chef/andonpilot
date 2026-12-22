from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from andonpilot.domain.intake import (
    LOCAL_TZ,
    build_clarification_question,
    material_candidates,
    missing_slots,
    normalize_text,
    shift_bounds,
)
from andonpilot.domain.models import ClarifyRequest, IncidentCreate
from andonpilot.simulation.generator import load_dataset


def _incident(**overrides):
    payload = {
        "source_event_id": "event-001",
        "channel": "verbal_relay",
        "report_text": "门板卡扣不够了，快停线了，赶紧处理！",
        "line_id": None,
        "station_id": None,
        "material_text": "门板卡扣不够了，快停线了，赶紧处理！",
    }
    payload.update(overrides)
    return IncidentCreate(**payload)


def test_normalize_text_and_candidate_are_suggestions_only():
    dataset = load_dataset()
    text = "门板卡扣不够了，快停线了，赶紧处理！"
    assert normalize_text("ＡＢＣ　１２") == "abc 12"
    assert material_candidates(dataset, text) == ["SYN-MAT-0002"]
    assert material_candidates(dataset, "没有任何可识别的物料名称") == []

    payload = _incident()
    assert payload.material_id is None
    assert payload.line_id is None and payload.station_id is None
    missing = missing_slots(
        line_id=payload.line_id, station_id=payload.station_id, material_id=payload.material_id
    )
    assert missing == ["line_id", "station_id", "material_id"]
    candidates = material_candidates(dataset, payload.material_text, payload.report_text)
    question = build_clarification_question(dataset, missing, candidates)
    assert question is not None
    assert "SYN-MAT-0002" in question
    assert "物料" in question and "线别" in question and "工位" in question
    assert "剩余数量" in question or "开始缺料的时间" in question


def test_missing_slots_only_accepts_complete_catalog_ids():
    dataset = load_dataset()
    assert missing_slots(line_id="L1", station_id="S04", material_id="SYN-MAT-0001") == []
    assert missing_slots(line_id="", station_id=None, material_id=" ") == [
        "line_id",
        "station_id",
        "material_id",
    ]
    question = build_clarification_question(dataset, ["material_id"], ["SYN-MAT-0002"])
    assert question is not None and "SYN-MAT-0002" in question and "线别" not in question
    assert build_clarification_question(dataset, [], []) is None


def test_shift_boundaries_include_overnight_and_non_local_input():
    def aware(value):
        return datetime.fromisoformat(value)

    day = shift_bounds(aware("2026-12-18T08:00:00+08:00"))
    assert day == {
        "shift_id": "day",
        "start": "2026-12-18T08:00:00+08:00",
        "end": "2026-12-18T20:00:00+08:00",
    }
    night = shift_bounds(aware("2026-12-18T20:00:00+08:00"))
    assert night == {
        "shift_id": "night",
        "start": "2026-12-18T20:00:00+08:00",
        "end": "2026-12-19T08:00:00+08:00",
    }
    early = shift_bounds(aware("2026-12-18T07:59:59+08:00"))
    assert early["shift_id"] == "night"
    assert early["start"] == "2026-12-17T20:00:00+08:00"
    assert early["end"] == "2026-12-18T08:00:00+08:00"
    # 2026-12-18T00:00Z is 08:00 in Asia/Shanghai.
    utc_midnight = shift_bounds(datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc))
    assert utc_midnight["shift_id"] == "day"
    assert utc_midnight["start"] == "2026-12-18T08:00:00+08:00"
    assert LOCAL_TZ.utcoffset(datetime(2026, 12, 18)).total_seconds() == 8 * 3600


def test_incident_contract_rejects_extra_fields_and_partial_uom_or_naive_time():
    payload = _incident(line_id="L1", station_id="S04", material_id="SYN-MAT-0001")
    assert payload.reported_at is None

    with pytest.raises(ValidationError):
        _incident(is_admin=True)  # extra fields are never trusted as authority
    with pytest.raises(ValidationError):
        _incident(reported_qty=Decimal("2"))
    with pytest.raises(ValidationError):
        _incident(reported_uom="箱")
    with pytest.raises(ValidationError):
        _incident(reported_qty=Decimal("-1"), reported_uom="件")
    with pytest.raises(ValidationError):
        _incident(reported_qty=Decimal("NaN"), reported_uom="件")
    with pytest.raises(ValidationError):
        _incident(reported_at=datetime(2026, 12, 18, 8, 30))

    ok = _incident(reported_qty=Decimal("2"), reported_uom="箱")
    assert ok.reported_qty == Decimal("2") and ok.reported_uom == "箱"
    assert ok.reported_at is None
    assert ClarifyRequest(line_id="L1").line_id == "L1"
    with pytest.raises(ValidationError):
        ClarifyRequest()
    with pytest.raises(ValidationError):
        ClarifyRequest(roles=["admin"])
