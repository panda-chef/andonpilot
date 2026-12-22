"""Incident intake, clarification, evidence refresh, and role-scoped reads."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime
from typing import Any, Mapping

from ..domain.assessment import assess_shortage
from ..domain.errors import AppError
from ..domain.intake import (
    build_clarification_question,
    line_catalog,
    material_candidates,
    material_catalog,
    missing_slots,
    station_catalog,
)
from ..domain.models import ClarifyRequest, IncidentCreate
from ..store.db import Database, append_audit, canonical_json, payload_hash


def _decode(value: str | None, default: Any = None) -> Any:
    if value is None:
        return default
    return json.loads(value)


class IncidentService:
    REPORTING_ROLES = {"line_leader", "material_planner", "logistics_dispatcher"}

    def __init__(self, db: Database, collector: Any, dataset: Mapping[str, Any], clock: Any) -> None:
        self.db = db
        self.collector = collector
        self.dataset = dataset
        self.clock = clock
        self.lines = line_catalog(dataset)
        self.stations = station_catalog(dataset)
        self.materials = material_catalog(dataset)

    # ------------------------------------------------------------------ auth
    @staticmethod
    def _actor_from_row(row: sqlite3.Row | None, actor_id: str | None) -> dict[str, Any]:
        if row is None or not row["active"]:
            raise AppError(401, "AUTH_REQUIRED", "请提供有效的 X-Demo-Actor 演示身份")
        return {
            "actor_id": row["actor_id"],
            "display_name": row["display_name"],
            "roles": _decode(row["roles_json"], []),
            "line_scope": _decode(row["line_scope_json"], None),
        }

    def _load_actor(self, connection: sqlite3.Connection, actor_id: str | None) -> dict[str, Any]:
        if not actor_id:
            raise AppError(401, "AUTH_REQUIRED", "请提供 X-Demo-Actor 演示身份")
        row = connection.execute("SELECT * FROM actors WHERE actor_id = ?", (actor_id,)).fetchone()
        return self._actor_from_row(row, actor_id)

    @staticmethod
    def _role_label(actor: Mapping[str, Any]) -> str:
        return ",".join(str(role) for role in actor.get("roles", []))

    @staticmethod
    def _can_view(actor: Mapping[str, Any], incident: Mapping[str, Any]) -> bool:
        scope = actor.get("line_scope")
        if scope is None:
            return True
        line_id = incident.get("line_id")
        if line_id is None:
            return incident.get("reporter_id") == actor.get("actor_id")
        return line_id in scope

    @staticmethod
    def _incident_from_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "incident_id": row["incident_id"],
            "trace_id": row["trace_id"],
            "status": row["status"],
            "version": row["version"],
            "reported_at": row["reported_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "reporter_id": row["reporter_id"],
            "channel": row["channel"],
            "source_event_id": row["source_event_id"],
            "line_id": row["line_id"],
            "station_id": row["station_id"],
            "material_id": row["material_id"],
            "material_text": row["material_text"],
            "report_text": row["report_text"],
            "reported_qty": row["reported_qty"],
            "reported_uom": row["reported_uom"],
            "missing_slots": _decode(row["missing_slots_json"], []),
            "candidate_materials": _decode(row["candidate_materials_json"], []),
            "clarification_question": row["clarification_question"],
            "confirmed_by": row["confirmed_by"],
        }

    def _append_event(
        self,
        connection: sqlite3.Connection,
        *,
        trace_id: str,
        actor: Mapping[str, Any],
        action: str,
        target_type: str,
        target_id: str | None,
        params: Any,
        result: str,
        reason_code: str | None = None,
        occurred_at: str,
    ) -> None:
        append_audit(
            connection,
            trace_id=trace_id,
            actor_id=actor.get("actor_id"),
            actor_role=self._role_label(actor),
            action=action,
            target_type=target_type,
            target_id=target_id,
            params_hash=payload_hash(params),
            result=result,
            reason_code=reason_code,
            occurred_at=occurred_at,
        )

    def _deny(
        self,
        actor: Mapping[str, Any] | None,
        *,
        action: str,
        target_id: str | None,
        reason_code: str,
        status_code: int = 404,
        message: str = "资源不存在或无权访问",
    ) -> None:
        if actor is not None:
            try:
                now = self.clock().isoformat()
                with self.db.tx(immediate=True) as connection:
                    append_audit(
                        connection,
                        trace_id=f"trace-denied-{uuid.uuid4().hex[:16]}",
                        actor_id=actor.get("actor_id"),
                        actor_role=self._role_label(actor),
                        action=action,
                        target_type="incident",
                        target_id=target_id,
                        params_hash=payload_hash({"denied_action": action}),
                        result="denied",
                        reason_code=reason_code,
                        occurred_at=now,
                    )
            except Exception:  # noqa: BLE001 - never turn an intentional denial into a leak/500
                pass
        raise AppError(status_code, reason_code, message)

    def _validate_slot_value(self, slot: str, value: str) -> None:
        if slot == "line_id" and value not in self.lines:
            raise AppError(422, "INVALID_LINE", "line_id 不在合成工厂目录中")
        if slot == "station_id" and value not in self.stations:
            raise AppError(422, "INVALID_STATION", "station_id 不在合成工厂目录中")
        if slot == "material_id" and value not in self.materials:
            raise AppError(422, "INVALID_MATERIAL", "material_id 不在合成物料目录中")

    # --------------------------------------------------------------- create
    def create_incident(self, actor_id: str | None, payload: IncidentCreate) -> dict[str, Any]:
        with self.db.read() as connection:
            actor = self._load_actor(connection, actor_id)

        now = self.clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=payload.reported_at.tzinfo if payload.reported_at else None)
        now_iso = now.isoformat()
        reported_at = payload.reported_at or now
        if reported_at.tzinfo is None:
            raise AppError(422, "INVALID_REPORTED_AT", "reported_at 必须包含时区")
        if not (set(actor["roles"]) & self.REPORTING_ROLES):
            self._deny(
                actor,
                action="incident_create",
                target_id=None,
                reason_code="ROLE_NOT_ALLOWED",
                status_code=403,
                message="当前角色不能上报缺料事件",
            )
        for slot, value in (
            ("line_id", payload.line_id),
            ("station_id", payload.station_id),
            ("material_id", payload.material_id),
        ):
            if value is not None:
                self._validate_slot_value(slot, value)
        if payload.line_id is not None and actor.get("line_scope") is not None and payload.line_id not in actor["line_scope"]:
            self._deny(
                actor,
                action="incident_create",
                target_id=None,
                reason_code="OUT_OF_SCOPE",
                status_code=403,
                message="不能在授权产线范围外上报事件",
            )

        missing = missing_slots(
            line_id=payload.line_id, station_id=payload.station_id, material_id=payload.material_id
        )
        candidates = (
            material_candidates(self.dataset, payload.material_text, payload.report_text)
            if payload.material_id is None
            else []
        )
        question = build_clarification_question(self.dataset, missing, candidates)
        status = "needs_clarification" if missing else "ready"

        with self.db.tx(immediate=True) as connection:
            existing = connection.execute(
                "SELECT * FROM incidents WHERE source_event_id = ?", (payload.source_event_id,)
            ).fetchone()
            if existing is not None:
                existing_incident = self._incident_from_row(existing)
                if not self._can_view(actor, existing_incident):
                    raise AppError(409, "SOURCE_EVENT_CONFLICT", "该 source_event_id 已存在，且当前身份无权查看")
                return {"incident": existing_incident, "deduplicated": True}

            day = now.strftime("%Y%m%d")
            incident_id = f"INC-{day}-{uuid.uuid4().hex[:8].upper()}"
            trace_id = f"trace-{uuid.uuid4().hex[:20]}"
            connection.execute(
                """
                INSERT INTO incidents(
                    incident_id, trace_id, reported_at, created_at, updated_at,
                    reporter_id, channel, source_event_id, line_id, station_id, material_id,
                    material_text, report_text, reported_qty, reported_uom,
                    missing_slots_json, candidate_materials_json, clarification_question,
                    confirmed_by, version, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    incident_id,
                    trace_id,
                    reported_at.isoformat(),
                    now_iso,
                    now_iso,
                    actor["actor_id"],
                    payload.channel,
                    payload.source_event_id,
                    payload.line_id,
                    payload.station_id,
                    payload.material_id,
                    payload.material_text,
                    payload.report_text,
                    None if payload.reported_qty is None else format(payload.reported_qty, "f"),
                    payload.reported_uom,
                    canonical_json(missing),
                    canonical_json(candidates),
                    question,
                    None,
                    1,
                    status,
                ),
            )
            connection.execute(
                """
                INSERT INTO incident_reports(
                    report_id, incident_id, source_event_id, reporter_id, channel, raw_text, received_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"RPT-{uuid.uuid4().hex[:12].upper()}",
                    incident_id,
                    payload.source_event_id,
                    actor["actor_id"],
                    payload.channel,
                    payload.report_text,
                    now_iso,
                ),
            )
            self._append_event(
                connection,
                trace_id=trace_id,
                actor=actor,
                action="incident_created",
                target_type="incident",
                target_id=incident_id,
                params={"channel": payload.channel, "missing_slots": missing, "source_event_id": payload.source_event_id},
                result="complete" if not missing else "needs_clarification",
                occurred_at=now_iso,
            )
            row = connection.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
            return {"incident": self._incident_from_row(row), "deduplicated": False}

    # --------------------------------------------------------------- clarify
    def clarify_incident(
        self, actor_id: str | None, incident_id: str, payload: ClarifyRequest
    ) -> dict[str, Any]:
        with self.db.read() as connection:
            actor = self._load_actor(connection, actor_id)
            row = connection.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
        if row is None or not self._can_view(actor, self._incident_from_row(row)):
            self._deny(actor, action="incident_clarify", target_id=incident_id, reason_code="INCIDENT_NOT_FOUND")
        incident = self._incident_from_row(row)
        if incident["reporter_id"] != actor["actor_id"] and "material_planner" not in actor["roles"]:
            self._deny(
                actor,
                action="incident_clarify",
                target_id=incident_id,
                reason_code="ROLE_NOT_ALLOWED",
                status_code=403,
                message="只有上报人或物料计划员可以补充澄清信息",
            )
        if not incident["missing_slots"]:
            raise AppError(409, "NO_PENDING_CLARIFICATION", "该事件没有待澄清字段")

        now_iso = self.clock().isoformat()
        provided: dict[str, str] = {}
        for slot in ("line_id", "station_id", "material_id"):
            value = getattr(payload, slot)
            if value is not None:
                if slot not in incident["missing_slots"]:
                    raise AppError(409, "SLOT_ALREADY_CONFIRMED", f"{slot} 已确认，不可通过澄清改写")
                self._validate_slot_value(slot, value)
                provided[slot] = value
        if "line_id" in provided and actor.get("line_scope") is not None and provided["line_id"] not in actor["line_scope"]:
            self._deny(
                actor,
                action="incident_clarify",
                target_id=incident_id,
                reason_code="OUT_OF_SCOPE",
                status_code=403,
                message="不能把事件澄清到授权产线范围之外",
            )

        with self.db.tx(immediate=True) as connection:
            current = connection.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
            if current is None:
                raise AppError(404, "INCIDENT_NOT_FOUND", "事件不存在")
            if current["version"] != incident["version"]:
                raise AppError(409, "CONCURRENT_UPDATE", "事件已被其他请求更新，请重读后再操作")
            values = {slot: provided.get(slot, incident.get(slot)) for slot in ("line_id", "station_id", "material_id")}
            new_missing = missing_slots(
                line_id=values["line_id"], station_id=values["station_id"], material_id=values["material_id"]
            )
            question = build_clarification_question(self.dataset, new_missing, incident["candidate_materials"])
            new_status = "needs_clarification" if new_missing else "ready"
            connection.execute(
                """
                UPDATE incidents
                SET line_id = ?, station_id = ?, material_id = ?,
                    missing_slots_json = ?, clarification_question = ?,
                    confirmed_by = ?, status = ?, version = version + 1, updated_at = ?
                WHERE incident_id = ? AND version = ?
                """,
                (
                    values["line_id"],
                    values["station_id"],
                    values["material_id"],
                    canonical_json(new_missing),
                    question,
                    actor["actor_id"],
                    new_status,
                    now_iso,
                    incident_id,
                    incident["version"],
                ),
            )
            self._append_event(
                connection,
                trace_id=incident["trace_id"],
                actor=actor,
                action="incident_clarified",
                target_type="incident",
                target_id=incident_id,
                params={"fields": sorted(provided), "remaining_missing": new_missing},
                result="complete" if not new_missing else "needs_clarification",
                occurred_at=now_iso,
            )
            updated = connection.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
            return {"incident": self._incident_from_row(updated)}

    # ------------------------------------------------------------ evidence
    def refresh_evidence(self, actor_id: str | None, incident_id: str) -> dict[str, Any]:
        with self.db.read() as connection:
            actor = self._load_actor(connection, actor_id)
            row = connection.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
        if row is None or not self._can_view(actor, self._incident_from_row(row)):
            self._deny(actor, action="evidence_refresh", target_id=incident_id, reason_code="INCIDENT_NOT_FOUND")
        incident = self._incident_from_row(row)
        if incident["missing_slots"] or incident["status"] == "needs_clarification":
            raise AppError(409, "NEEDS_CLARIFICATION", "事件关键槽位尚未确认，不能先取证再猜测")

        pack = self.collector.collect(incident, roles=actor["roles"])
        now = self.clock()
        computed_at = now.isoformat()
        snapshot_id = f"EVP-{uuid.uuid4().hex[:12].upper()}"
        assessment_id = f"ASM-{uuid.uuid4().hex[:12].upper()}"
        pack["snapshot_id"] = snapshot_id
        pack["incident_id"] = incident_id
        pack["version"] = 0  # replaced by the persisted snapshot version below
        assessment = assess_shortage(incident, pack, computed_at=now)
        assessment["assessment_id"] = assessment_id
        assessment["incident_id"] = incident_id
        assessment["snapshot_id"] = snapshot_id
        assessment["snapshot_hash"] = pack["snapshot_hash"]

        with self.db.tx(immediate=True) as connection:
            current = connection.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
            if current is None:
                raise AppError(404, "INCIDENT_NOT_FOUND", "事件不存在")
            if current["version"] != incident["version"]:
                raise AppError(409, "CONCURRENT_UPDATE", "事件已被其他请求更新，请重读后再刷新证据")
            previous = connection.execute(
                "SELECT COALESCE(MAX(version), 0) AS v FROM evidence_snapshots WHERE incident_id = ?", (incident_id,)
            ).fetchone()["v"]
            snapshot_version = int(previous) + 1
            pack["version"] = snapshot_version
            connection.execute(
                """
                INSERT INTO evidence_snapshots(snapshot_id, incident_id, version, snapshot_hash, collected_at, pack_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_id,
                    incident_id,
                    snapshot_version,
                    pack["snapshot_hash"],
                    pack["collected_at"],
                    canonical_json(pack),
                ),
            )
            connection.execute(
                """
                INSERT INTO assessments(assessment_id, incident_id, snapshot_id, snapshot_hash, payload_json, input_hash, computed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    assessment_id,
                    incident_id,
                    snapshot_id,
                    pack["snapshot_hash"],
                    canonical_json(assessment),
                    assessment["input_hash"],
                    computed_at,
                ),
            )
            new_status = "blocked" if assessment["blocked_for_write"] else "assessed"
            connection.execute(
                "UPDATE incidents SET status = ?, version = version + 1, updated_at = ? WHERE incident_id = ? AND version = ?",
                (new_status, computed_at, incident_id, incident["version"]),
            )
            self._append_event(
                connection,
                trace_id=incident["trace_id"],
                actor=actor,
                action="evidence_refreshed",
                target_type="incident",
                target_id=incident_id,
                params={"snapshot_id": snapshot_id, "snapshot_hash": pack["snapshot_hash"]},
                result="ok" if not assessment["blocked_for_write"] else "blocked",
                occurred_at=computed_at,
            )
            self._append_event(
                connection,
                trace_id=incident["trace_id"],
                actor=actor,
                action="assessment_computed",
                target_type="incident",
                target_id=incident_id,
                params={"assessment_id": assessment_id, "input_hash": assessment["input_hash"]},
                result=assessment["status"],
                occurred_at=computed_at,
            )
        return self.get_incident(actor_id, incident_id)

    # ------------------------------------------------------------------ read
    @staticmethod
    def _pack_for_actor(pack: dict[str, Any], actor: Mapping[str, Any]) -> dict[str, Any]:
        filtered = json.loads(json.dumps(pack, ensure_ascii=False))
        if actor.get("line_scope") is not None:
            facts = filtered.get("facts")
            if isinstance(facts, dict):
                facts["les_others"] = []
        return filtered

    def get_incident(self, actor_id: str | None, incident_id: str) -> dict[str, Any]:
        with self.db.read() as connection:
            actor = self._load_actor(connection, actor_id)
            row = connection.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
            if row is None or not self._can_view(actor, self._incident_from_row(row)):
                incident_for_denial = None
            else:
                incident_for_denial = self._incident_from_row(row)
        if incident_for_denial is None:
            self._deny(actor, action="incident_read", target_id=incident_id, reason_code="INCIDENT_NOT_FOUND")

        with self.db.read() as connection:
            snapshot_row = connection.execute(
                "SELECT * FROM evidence_snapshots WHERE incident_id = ? ORDER BY version DESC LIMIT 1",
                (incident_id,),
            ).fetchone()
            assessment_row = None
            if snapshot_row is not None:
                assessment_row = connection.execute(
                    "SELECT * FROM assessments WHERE snapshot_id = ? ORDER BY computed_at DESC LIMIT 1",
                    (snapshot_row["snapshot_id"],),
                ).fetchone()
        evidence = None
        assessment = None
        if snapshot_row is not None:
            evidence = self._pack_for_actor(json.loads(snapshot_row["pack_json"]), actor)
            evidence["version"] = snapshot_row["version"]
        if assessment_row is not None:
            assessment = json.loads(assessment_row["payload_json"])
        incident = incident_for_denial
        if incident["status"] == "needs_clarification":
            allowed_actions = ["clarify", "read"]
        elif snapshot_row is None:
            allowed_actions = ["refresh_evidence", "read"]
        else:
            allowed_actions = ["refresh_evidence", "read"]
        return {
            "incident": incident,
            "evidence": evidence,
            "assessment": assessment,
            "options": [],
            "executions": [],
            "allowed_actions": allowed_actions,
            "data_scope": {"line_scope": actor.get("line_scope")},
        }
