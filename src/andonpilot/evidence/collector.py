"""Collect a read-only evidence snapshot for one confirmed shortage incident.

The collector calls the synthetic source systems (read-only mock API), preserves
source timestamps, and records gaps/conflicts instead of guessing.  It never
writes to an operational system.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Sequence

from ..domain.intake import shift_bounds

THRESHOLDS: dict[str, int | None] = {
    "MES": 300,
    "LES": 120,
    "WMS": 600,
    "TMS": 1800,
    "ERP": None,
    "PLM": None,
}


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _sha(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


class EvidenceCollector:
    """Build one evidence pack from all read-only systems for an incident."""

    def __init__(self, client: Any, dataset: Mapping[str, Any], clock: Any) -> None:
        """`client` only needs `.get(path, params=...)`; inject a fake to test faults."""
        self.client = client
        self.dataset = dataset
        self.clock = clock

    def collect(self, incident: Mapping[str, Any], *, roles: Sequence[str]) -> dict[str, Any]:
        line_id = str(incident["line_id"])
        material_id = str(incident["material_id"])
        reported_at = datetime.fromisoformat(str(incident["reported_at"]))
        shift = shift_bounds(reported_at)
        shift_start, shift_end = shift["start"], shift["end"]
        now = self.clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=reported_at.tzinfo)
        now_iso = now.isoformat()
        anchor = str(self.dataset["anchor_time"])

        items: list[dict[str, Any]] = []
        gaps: list[dict[str, Any]] = []
        conflicts: list[dict[str, Any]] = []
        queries: list[dict[str, Any]] = []
        stale_blockers: list[dict[str, Any]] = []

        facts: dict[str, Any] = {
            "line_id": line_id,
            "material_id": material_id,
            "station_id": incident.get("station_id"),
            "reported_at": str(incident["reported_at"]),
            "shift": shift,
            "line_status": None,
            "work_orders": [],
            "boms": {},
            "les_target": None,
            "les_others": [],
            "line_side_conflict": False,
            "wms_rows": [],
            "erp_material": None,
            "purchase_orders": [],
            "asns": [],
            "shipments": [],
            "substitution_rules": [],
            "documents": {},
            "stale_blockers": stale_blockers,
        }

        def add_gap(
            source: str,
            field: str,
            reason: str,
            *,
            object_id: str | None = None,
            critical: bool = True,
            retryable: bool = True,
        ) -> None:
            gap = {
                "gap_id": "GAP-"
                + _sha({"source": source, "object": object_id, "field": field, "reason": reason})[:12].upper(),
                "source_system": source,
                "object_id": object_id,
                "field": field,
                "reason": reason,
                "retryable": retryable,
                "critical": critical,
            }
            if gap not in gaps:
                gaps.append(gap)

        def fresh(source: str, observed_at: Any) -> str:
            threshold = THRESHOLDS.get(source)
            if threshold is None:
                return "fresh"
            observed = _parse_dt(observed_at)
            if observed is None:
                return "unknown"
            age = (now - observed).total_seconds()
            return "stale" if age > threshold else "fresh"

        def age_of(observed_at: Any) -> int | None:
            observed = _parse_dt(observed_at)
            if observed is None:
                return None
            return int(round((now - observed).total_seconds()))

        def add_item(
            source: str,
            *,
            object_id: str,
            field: str,
            value: Any,
            uom: str | None = None,
            observed_at: Any = None,
            freshness: str = "fresh",
            version: str = "snapshot",
            query_hash: str = "",
        ) -> None:
            items.append(
                {
                    "evidence_id": f"EV-{len(items) + 1:04d}",
                    "source_system": source,
                    "object_id": str(object_id),
                    "field": field,
                    "value": value,
                    "uom": uom,
                    "observed_at": observed_at,
                    "retrieved_at": now_iso,
                    "version": str(version),
                    "fetch_status": "ok",
                    "freshness": freshness,
                    "source_query_hash": query_hash,
                }
            )

        def stale_blocker(source: str, object_id: Any, field: str, observed_at: Any) -> None:
            threshold = THRESHOLDS.get(source)
            entry = {
                "code": "EVIDENCE_STALE",
                "source_system": source,
                "object_id": str(object_id) if object_id is not None else None,
                "field": field,
                "observed_at": observed_at,
                "age_seconds": age_of(observed_at),
                "threshold_seconds": threshold,
            }
            if entry not in stale_blockers:
                stale_blockers.append(entry)

        def call(
            source: str,
            path: str,
            params: Mapping[str, Any],
            gap_field: str,
            *,
            critical: bool = True,
            object_id: str | None = None,
        ) -> dict[str, Any] | None:
            params_dict = dict(params)
            qhash = _sha({"path": path, "params": params_dict})
            try:
                response = self.client.get(path, params=params_dict)
                status_code = getattr(response, "status_code", 200)
                if status_code >= 400:
                    raise RuntimeError(f"HTTP_{status_code}")
                payload = response.json()
                if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                    raise ValueError("invalid_payload")
                if payload.get("schema_version") != "sim-v0.1":
                    raise ValueError("schema_mismatch")
            except Exception as exc:  # noqa: BLE001 - a failed source becomes an explicit gap
                name = type(exc).__name__.lower()
                text = str(exc).lower()
                if "timeout" in name or "timed out" in text or "timeout" in text:
                    reason = "timeout"
                elif text.startswith("http_"):
                    reason = text
                elif text in {"invalid_payload", "schema_mismatch"}:
                    reason = text
                else:
                    reason = "source_error"
                add_gap(source, gap_field, reason, object_id=object_id, critical=critical, retryable=True)
                queries.append(
                    {
                        "source_system": source,
                        "path": path,
                        "params": params_dict,
                        "source_query_hash": qhash,
                        "status": "error",
                        "row_count": 0,
                    }
                )
                return None
            rows = payload["data"]
            queries.append(
                {
                    "source_system": source,
                    "path": path,
                    "params": params_dict,
                    "source_query_hash": qhash,
                    "status": "ok",
                    "row_count": len(rows),
                    "upstream_request_id": payload.get("request_id"),
                }
            )
            return payload

        # ---- MES: line status + current shift's work orders ----------------
        payload = call("MES", "/mock/mes/line-status", {"line_id": line_id}, "line_status")
        line_row: dict[str, Any] | None = None
        if payload is not None:
            rows = payload["data"]
            line_row = next((dict(row) for row in rows if row.get("line_id") == line_id), None)
            if line_row is None:
                add_gap("MES", "line_status", "no_data", object_id=line_id, retryable=True)
            else:
                lf = fresh("MES", line_row.get("source_updated_at"))
                line_row["freshness"] = lf
                add_item(
                    "MES",
                    object_id=line_id,
                    field="current_work_order_id",
                    value=line_row.get("current_work_order_id"),
                    observed_at=line_row.get("source_updated_at"),
                    freshness=lf,
                    query_hash=_sha({"path": "/mock/mes/line-status", "params": {"line_id": line_id}}),
                )
                add_item(
                    "MES",
                    object_id=line_id,
                    field="line_state",
                    value=line_row.get("state"),
                    observed_at=line_row.get("source_updated_at"),
                    freshness=lf,
                    query_hash=_sha({"path": "/mock/mes/line-status", "params": {"line_id": line_id}}),
                )
        facts["line_status"] = line_row

        payload = call(
            "MES",
            "/mock/mes/work-orders",
            {"line_id": line_id, "from": shift_start, "to": shift_end},
            "shift_work_orders",
        )
        if payload is not None:
            raw_wos = payload["data"]
            if not raw_wos:
                add_gap("MES", "shift_work_orders", "no_data", object_id=line_id, retryable=True)
            wo_rows: list[dict[str, Any]] = []
            for raw in raw_wos:
                row = dict(raw)
                fr = fresh("MES", row.get("source_updated_at"))
                row["freshness"] = fr
                wo_rows.append(row)
                add_item(
                    "MES",
                    object_id=str(row.get("work_order_id")),
                    field="work_order",
                    value={
                        "work_order_id": row.get("work_order_id"),
                        "model_id": row.get("model_id"),
                        "planned_qty": row.get("planned_qty"),
                        "planned_start": row.get("planned_start"),
                        "status": row.get("status"),
                    },
                    observed_at=row.get("source_updated_at"),
                    freshness=fr,
                    query_hash=_sha(
                        {
                            "path": "/mock/mes/work-orders",
                            "params": {"line_id": line_id, "from": shift_start, "to": shift_end},
                        }
                    ),
                )
            facts["work_orders"] = wo_rows

        current_id = line_row.get("current_work_order_id") if line_row else None
        current_wo = next(
            (wo for wo in facts["work_orders"] if wo.get("work_order_id") == current_id), None
        )
        mes_observed = (
            current_wo.get("source_updated_at")
            if current_wo is not None
            else (line_row.get("source_updated_at") if line_row else None)
        )
        if line_row is not None and fresh("MES", mes_observed) == "stale":
            stale_blocker("MES", current_id or line_id, "MES.current_work_order.source_updated_at", mes_observed)

        # ---- LES: line-side stock for target/other line, then consumption ---
        payload = call("LES", "/mock/les/line-stock", {"material_id": material_id}, "line_stock")
        if payload is not None:
            raw_rows = payload["data"]
            target: dict[str, Any] | None = None
            others: list[dict[str, Any]] = []
            for raw in raw_rows:
                row = dict(raw)
                fr = fresh("LES", row.get("source_updated_at"))
                row["freshness"] = fr
                if row.get("line_id") == line_id and target is None:
                    target = row
                elif row.get("line_id") != line_id:
                    others.append(row)
            facts["les_others"] = others
            if target is None:
                add_gap("LES", "line_stock", "no_data", object_id=line_id, retryable=True)
            else:
                facts["les_target"] = target
                qh = _sha({"path": "/mock/les/line-stock", "params": {"material_id": material_id}})
                for field in (
                    "on_hand_qty",
                    "blocked_qty",
                    "reserved_qty",
                    "quality_status",
                    "last_counted_qty",
                    "last_counted_at",
                    "min_reserve_qty",
                    "location_id",
                    "station_id",
                    "uom",
                    "source_updated_at",
                ):
                    value = target.get(field)
                    observed = target.get("last_counted_at") if field in {"last_counted_qty", "last_counted_at"} else target.get("source_updated_at")
                    add_item(
                        "LES",
                        object_id=str(target.get("location_id") or f"{line_id}:{material_id}"),
                        field=field,
                        value=value,
                        uom=target.get("uom") if field.endswith("_qty") else None,
                        observed_at=observed,
                        freshness=target["freshness"],
                        query_hash=qh,
                    )
                try:
                    on_hand = Decimal(str(target.get("on_hand_qty")))
                    counted = Decimal(str(target.get("last_counted_qty")))
                    mismatch = counted != on_hand
                except (InvalidOperation, TypeError, ValueError):
                    mismatch = False
                if mismatch:
                    facts["line_side_conflict"] = True
                    conflicts.append(
                        {
                            "conflict_id": "CF-"
                            + _sha([line_id, material_id, "on_hand_qty", "last_counted_qty"])[:12].upper(),
                            "field": "on_hand_qty_vs_last_counted_qty",
                            "fields": ["on_hand_qty", "last_counted_qty"],
                            "material_id": material_id,
                            "line_id": line_id,
                            "object_id": str(target.get("location_id") or line_id),
                            "values": [
                                {
                                    "source_system": "LES",
                                    "object_id": str(target.get("location_id") or line_id),
                                    "field": "on_hand_qty",
                                    "value": target.get("on_hand_qty"),
                                    "observed_at": target.get("source_updated_at"),
                                    "retrieved_at": now_iso,
                                },
                                {
                                    "source_system": "LES",
                                    "object_id": str(target.get("location_id") or line_id),
                                    "field": "last_counted_qty",
                                    "value": target.get("last_counted_qty"),
                                    "observed_at": target.get("last_counted_at"),
                                    "retrieved_at": now_iso,
                                },
                            ],
                            "critical": True,
                            "reason": "on_hand_qty differs from last_counted_qty",
                        }
                    )
                if target["freshness"] == "stale":
                    stale_blocker("LES", target.get("location_id"), "line_side_stock.source_updated_at", target.get("source_updated_at"))

        payload = call(
            "LES",
            "/mock/les/consumption",
            {
                "line_id": line_id,
                "material_id": material_id,
                "from": shift_start,
                "to": shift_end,
                "limit": 2000,
            },
            "consumption_events",
            critical=False,
        )
        if payload is not None:
            rows = payload["data"]
            last_occurred = rows[-1].get("occurred_at") if rows else None
            last_ingested = rows[-1].get("ingested_at") if rows else None
            facts["consumption"] = {
                "count": len(rows),
                "truncated": bool(payload.get("truncated")),
                "events": rows,
            }
            qh = _sha(
                {
                    "path": "/mock/les/consumption",
                    "params": {
                        "line_id": line_id,
                        "material_id": material_id,
                        "from": shift_start,
                        "to": shift_end,
                        "limit": 2000,
                    },
                }
            )
            add_item(
                "LES",
                object_id=f"CONS-{line_id}-{material_id}",
                field="shift_consumption_event_count",
                value=len(rows),
                observed_at=last_occurred,
                freshness=fresh("LES", last_ingested) if last_ingested else "unknown",
                query_hash=qh,
            )
            if payload.get("truncated"):
                add_gap(
                    "LES",
                    "consumption_events_truncated",
                    "truncated",
                    object_id=f"CONS-{line_id}-{material_id}",
                    critical=False,
                    retryable=True,
                )

        # ---- WMS warehouse stock -------------------------------------------
        payload = call("WMS", "/mock/wms/stock", {"material_id": material_id}, "warehouse_stock")
        if payload is not None:
            wms_rows: list[dict[str, Any]] = []
            qh = _sha({"path": "/mock/wms/stock", "params": {"material_id": material_id}})
            if not payload["data"]:
                add_gap("WMS", "warehouse_stock", "no_data", object_id=material_id, retryable=True)
            for raw in payload["data"]:
                row = dict(raw)
                fr = fresh("WMS", row.get("source_updated_at"))
                row["freshness"] = fr
                wms_rows.append(row)
                bin_id = str(row.get("bin_id"))
                for field in ("on_hand_qty", "reserved_qty", "blocked_qty", "quality_status", "source_updated_at"):
                    add_item(
                        "WMS",
                        object_id=bin_id,
                        field=field,
                        value=row.get(field),
                        uom=row.get("uom") if field.endswith("_qty") else None,
                        observed_at=row.get("source_updated_at"),
                        freshness=fr,
                        query_hash=qh,
                    )
                if fr == "stale":
                    stale_blocker("WMS", bin_id, "warehouse_stock.source_updated_at", row.get("source_updated_at"))
            facts["wms_rows"] = wms_rows

        # ---- ERP: material master, BOM lines, purchase orders, ASNs --------
        payload = call("ERP", "/mock/erp/materials", {"material_id": material_id}, "material_master")
        if payload is not None:
            master = next((dict(row) for row in payload["data"] if row.get("material_id") == material_id), None)
            if master is None:
                add_gap("ERP", "material_master", "no_data", object_id=material_id, retryable=True)
            else:
                facts["erp_material"] = master
                qh = _sha({"path": "/mock/erp/materials", "params": {"material_id": material_id}})
                for field in ("safety_stock", "name", "base_uom", "uom_conversions"):
                    add_item(
                        "ERP",
                        object_id=material_id,
                        field=field,
                        value=master.get(field),
                        uom=master.get("base_uom") if field == "safety_stock" else None,
                        observed_at=anchor,
                        freshness="fresh",
                        version="master-snapshot",
                        query_hash=qh,
                    )

        model_ids = sorted({str(wo.get("model_id")) for wo in facts["work_orders"] if wo.get("model_id")})
        for model_id in model_ids:
            params = {"model_id": model_id, "as_of": reported_at.isoformat()}
            payload = call("ERP", "/mock/erp/bom-lines", params, "bom_lines", object_id=model_id)
            if payload is None:
                continue
            matching = next(
                (dict(row) for row in payload["data"] if row.get("child_material_id") == material_id),
                None,
            )
            if matching is None:
                add_gap("ERP", "bom_lines", "no_data", object_id=model_id, retryable=True)
                continue
            matching["freshness"] = "fresh"
            facts["boms"][model_id] = matching
            qh = _sha({"path": "/mock/erp/bom-lines", "params": params})
            for field in ("qty_per", "uom", "version", "bom_id", "valid_from"):
                add_item(
                    "ERP",
                    object_id=str(matching.get("bom_id") or f"{model_id}:{material_id}"),
                    field=f"bom.{field}",
                    value=matching.get(field),
                    uom=matching.get("uom") if field == "qty_per" else None,
                    observed_at=anchor,
                    freshness="fresh",
                    version=str(matching.get("version") or "snapshot"),
                    query_hash=qh,
                )

        payload = call(
            "ERP",
            "/mock/erp/purchase-orders",
            {"material_id": material_id},
            "purchase_orders",
            critical=False,
        )
        if payload is not None:
            facts["purchase_orders"] = payload["data"]
            add_item(
                "ERP",
                object_id=material_id,
                field="purchase_order_count",
                value=len(payload["data"]),
                observed_at=max((str(row.get("source_updated_at")) for row in payload["data"]), default=None),
                freshness="fresh" if payload["data"] else "unknown",
                query_hash=_sha({"path": "/mock/erp/purchase-orders", "params": {"material_id": material_id}}),
            )

        payload = call(
            "ERP",
            "/mock/erp/asns",
            {"material_id": material_id},
            "asns",
            critical=False,
        )
        if payload is not None:
            facts["asns"] = payload["data"]
            add_item(
                "ERP",
                object_id=material_id,
                field="asn_count",
                value=len(payload["data"]),
                observed_at=max((str(row.get("source_updated_at")) for row in payload["data"]), default=None),
                freshness="fresh" if payload["data"] else "unknown",
                query_hash=_sha({"path": "/mock/erp/asns", "params": {"material_id": material_id}}),
            )

        # ---- TMS: inbound shipment times are an independent, time-sensitive source ----
        payload = call("TMS", "/mock/tms/shipments", {"material_id": material_id}, "shipments")
        if payload is not None:
            tms_rows: list[dict[str, Any]] = []
            qh = _sha({"path": "/mock/tms/shipments", "params": {"material_id": material_id}})
            for raw in payload["data"]:
                row = dict(raw)
                fr = fresh("TMS", row.get("updated_at"))
                row["freshness"] = fr
                tms_rows.append(row)
                add_item(
                    "TMS",
                    object_id=str(row.get("shipment_id")),
                    field="eta",
                    value=row.get("eta"),
                    observed_at=row.get("updated_at"),
                    freshness=fr,
                    query_hash=qh,
                )
                add_item(
                    "TMS",
                    object_id=str(row.get("shipment_id")),
                    field="eta_confidence",
                    value=row.get("eta_confidence"),
                    observed_at=row.get("updated_at"),
                    freshness=fr,
                    query_hash=qh,
                )
                if fr == "stale":
                    stale_blocker("TMS", row.get("shipment_id"), "shipments.updated_at", row.get("updated_at"))
            facts["shipments"] = tms_rows

        # ---- PLM: substitution rules and role-filtered documents -------------
        payload = call(
            "PLM",
            "/mock/plm/substitution-rules",
            {"material_id": material_id},
            "substitution_rules",
        )
        if payload is not None:
            rules: list[dict[str, Any]] = []
            qh = _sha({"path": "/mock/plm/substitution-rules", "params": {"material_id": material_id}})
            for raw in payload["data"]:
                rule = dict(raw)
                fr = fresh("PLM", rule.get("source_updated_at"))
                rule["freshness"] = fr
                rules.append(rule)
                add_item(
                    "PLM",
                    object_id=str(rule.get("rule_id")),
                    field="substitution_rule",
                    value=rule,
                    observed_at=rule.get("source_updated_at"),
                    freshness=fr,
                    version=str(rule.get("rule_id")),
                    query_hash=qh,
                )
            facts["substitution_rules"] = rules

        doc_ids = ["SYN-DOC-001"] + [
            str(rule["doc_id"]) for rule in facts["substitution_rules"] if rule.get("doc_id")
        ]
        role = str(roles[0]) if roles else ""
        for doc_id in dict.fromkeys(doc_ids):
            docs: list[dict[str, Any]] = []
            for maybe_role in ([role] if role else []):
                p = {"doc_id": doc_id, "actor_role": maybe_role}
                payload = call("PLM", "/mock/plm/documents/search", p, "documents", object_id=doc_id, critical=False)
                if payload is not None:
                    docs = payload["data"]
                    if docs:
                        break
            if docs:
                doc = dict(docs[0])
                facts["documents"][doc_id] = doc
                add_item(
                    "PLM",
                    object_id=doc_id,
                    field="document",
                    value={
                        "doc_id": doc.get("doc_id"),
                        "version": doc.get("version"),
                        "title": doc.get("title"),
                        "status": doc.get("status"),
                        "section_anchor": doc.get("section_anchor"),
                        "content": doc.get("content"),
                    },
                    observed_at=anchor,
                    freshness="fresh",
                    version=str(doc.get("version") or "snapshot"),
                    query_hash=_sha(
                        {"path": "/mock/plm/documents/search", "params": {"doc_id": doc_id, "actor_role": role}}
                    ),
                )

        facts["evidence_refs"] = [item["evidence_id"] for item in items]
        snapshot_hash = _sha({"items": items, "gaps": gaps, "conflicts": conflicts, "facts": facts})
        return {
            "snapshot_hash": snapshot_hash,
            "collected_at": now_iso,
            "items": items,
            "gaps": gaps,
            "conflicts": conflicts,
            "queries": queries,
            "facts": facts,
        }
