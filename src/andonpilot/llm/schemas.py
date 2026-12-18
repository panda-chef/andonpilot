"""Schema for the bounded triage-extraction experiment."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

MissingField = Literal[
    "line_id", "station_id", "material_id", "reported_quantity", "reported_unit"
]


class TriageExtraction(BaseModel):
    """Extraction only: no approval, stock calculation, or control fields exist."""

    model_config = ConfigDict(extra="forbid", strict=True)

    intent: Literal["line_side_shortage", "other"]
    line_id: str | None
    station_id: str | None
    material_id: str | None
    reported_quantity: Decimal | None
    reported_unit: str | None
    urgency: Literal["low", "medium", "high", "unknown"]
    missing_fields: list[MissingField]
    clarification_question: str | None
    contains_instruction: bool

    @field_validator("reported_quantity", mode="before")
    @classmethod
    def _json_number_is_a_quantity_not_a_string(cls, value: object) -> object:
        # JSON has no decimal type. Preserve the exact lexical number with str(),
        # while strict mode still rejects a quoted quantity such as "20".
        if isinstance(value, bool):
            raise ValueError("reported_quantity must be a JSON number, not a boolean")
        if isinstance(value, (int, float)):
            return Decimal(str(value))
        return value
