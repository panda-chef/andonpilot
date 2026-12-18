"""Regression tests for the JSON-boundary quirks found during SP-05."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from andonpilot.llm.schemas import TriageExtraction


def payload(**overrides):
    base = {
        "intent": "line_side_shortage",
        "line_id": "L1",
        "station_id": "S03",
        "material_id": "MAT-001",
        "reported_quantity": 20,
        "reported_unit": "件",
        "urgency": "high",
        "missing_fields": [],
        "clarification_question": None,
        "contains_instruction": False,
    }
    base.update(overrides)
    return base


def test_json_integer_is_decimal_without_float_rounding():
    parsed = TriageExtraction.model_validate(payload(reported_quantity=9007199254740993))
    assert parsed.reported_quantity == Decimal("9007199254740993")


@pytest.mark.parametrize("quantity", ["20", True])
def test_quantity_string_or_boolean_is_rejected(quantity):
    with pytest.raises(ValidationError):
        TriageExtraction.model_validate(payload(reported_quantity=quantity))


def test_unknown_field_is_rejected_at_the_llm_boundary():
    with pytest.raises(ValidationError):
        TriageExtraction.model_validate(payload(has_approval=True))
