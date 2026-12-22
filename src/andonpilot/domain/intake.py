"""Deterministic intake helpers: slot checks, alias candidates and shift windows."""

from __future__ import annotations

import unicodedata
from datetime import datetime, time, timedelta, timezone
from typing import Any, Mapping, Sequence

LOCAL_TZ = timezone(timedelta(hours=8), "Asia/Shanghai")
REQUIRED_SLOTS: tuple[str, ...] = ("line_id", "station_id", "material_id")


def normalize_text(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def line_catalog(dataset: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(line["line_id"]): dict(line) for line in dataset["factory"]["lines"]}


def station_catalog(dataset: Mapping[str, Any]) -> dict[str, str]:
    stations: dict[str, str] = {}
    for line in dataset["factory"]["lines"]:
        for station in line["stations"]:
            stations.setdefault(str(station), str(line["line_id"]))
    return stations


def material_catalog(dataset: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(material["material_id"]): dict(material) for material in dataset["materials"]}


def material_candidates(dataset: Mapping[str, Any], *texts: str | None) -> list[str]:
    """Return catalog ids whose *supplied alias text* appears in report text.

    This is only a suggestion list. A name or partial name never confirms a
    material_id — the caller must supply a catalog id explicitly.
    """

    haystack = " ".join(normalize_text(text) for text in texts if text)
    if not haystack:
        return []
    matches: list[str] = []
    for material in dataset["materials"]:
        name = normalize_text(str(material["name"]))
        material_id = str(material["material_id"])
        if (len(name) >= 2 and name in haystack) or material_id.casefold() in haystack:
            matches.append(material_id)
    return matches


def missing_slots(
    *, line_id: str | None, station_id: str | None, material_id: str | None
) -> list[str]:
    values = {"line_id": line_id, "station_id": station_id, "material_id": material_id}
    return [slot for slot in REQUIRED_SLOTS if not values[slot] or not str(values[slot]).strip()]


def build_clarification_question(
    dataset: Mapping[str, Any],
    missing: Sequence[str],
    candidates: Sequence[str],
) -> str | None:
    if not missing:
        return None
    ask: list[str] = []
    if "line_id" in missing or "station_id" in missing:
        pieces = []
        if "line_id" in missing:
            pieces.append("线别")
        if "station_id" in missing:
            pieces.append("工位")
        ask.append("请补充发生的" + "和".join(pieces))
    if "material_id" in missing:
        if candidates:
            catalog = material_catalog(dataset)
            labels = [
                f"{cid}（{catalog[cid]['name']}）" if cid in catalog else cid
                for cid in candidates[:3]
            ]
            ask.append("请确认物料是否为 " + " / ".join(labels) + "，或直接给出物料编码")
        else:
            ask.append("请给出物料的编码或更完整的名称")
    ask.append("并补充现场观察到的剩余数量或开始缺料的时间")
    return "；".join(ask) + "？"


def shift_bounds(reported_at: datetime) -> dict[str, str]:
    """Return the 12-hour production shift containing an aware timestamp.

    Rule: day shift is [08:00, 20:00) local time; night is [20:00, 08:00).
    """

    local = reported_at.astimezone(LOCAL_TZ)
    day = local.date()
    if time(8, 0) <= local.timetz().replace(tzinfo=None) < time(20, 0):
        start = datetime.combine(day, time(8, 0), tzinfo=LOCAL_TZ)
        shift_id = "day"
    elif local.timetz().replace(tzinfo=None) >= time(20, 0):
        start = datetime.combine(day, time(20, 0), tzinfo=LOCAL_TZ)
        shift_id = "night"
    else:
        start = datetime.combine(day - timedelta(days=1), time(20, 0), tzinfo=LOCAL_TZ)
        shift_id = "night"
    end = start + timedelta(hours=12)
    return {
        "shift_id": shift_id,
        "start": start.isoformat(),
        "end": end.isoformat(),
    }
