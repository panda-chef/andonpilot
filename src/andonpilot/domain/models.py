"""Strict request models for the W5 incident API."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictRequest(BaseModel):
    """Reject unknown keys: roles, approval decisions and numbers are server-owned."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class IncidentCreate(StrictRequest):
    source_event_id: str = Field(min_length=3, max_length=128)
    reported_at: datetime | None = None
    channel: Literal["andon_button", "verbal_relay", "web_form"] = "web_form"
    line_id: str | None = Field(default=None, min_length=1, max_length=32)
    station_id: str | None = Field(default=None, min_length=1, max_length=32)
    material_id: str | None = Field(default=None, min_length=1, max_length=64)
    material_text: str | None = Field(default=None, min_length=1, max_length=500)
    report_text: str = Field(min_length=1, max_length=2000)
    reported_qty: Decimal | None = None
    reported_uom: str | None = Field(default=None, min_length=1, max_length=32)

    @field_validator("reported_at")
    @classmethod
    def reported_at_must_be_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("reported_at must include a timezone offset")
        return value

    @field_validator("reported_qty")
    @classmethod
    def reported_qty_must_be_positive(cls, value: Decimal | None) -> Decimal | None:
        if value is not None:
            if not value.is_finite() or value <= 0:
                raise ValueError("reported_qty must be a finite positive number")
        return value

    @model_validator(mode="after")
    def quantity_and_unit_travel_together(self) -> "IncidentCreate":
        if (self.reported_qty is None) != (self.reported_uom is None):
            raise ValueError("reported_qty and reported_uom must be provided together")
        return self


class ClarifyRequest(StrictRequest):
    line_id: str | None = Field(default=None, min_length=1, max_length=32)
    station_id: str | None = Field(default=None, min_length=1, max_length=32)
    material_id: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def at_least_one_slot(self) -> "ClarifyRequest":
        if self.line_id is None and self.station_id is None and self.material_id is None:
            raise ValueError("at least one missing slot must be supplied")
        return self
