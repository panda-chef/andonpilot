"""Local read-only mock MES/LES/WMS/ERP/TMS/PLM APIs (W3–W4).

The service reads the synthetic snapshot only. No write endpoint exists yet:
write tasks are deliberately deferred to the agent slice where approval tokens,
idempotency, and read-back can be exercised end-to-end.

Run:
    uv run python -m andonpilot.simulation.mock_api
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from andonpilot.simulation.generator import SCHEMA_VERSION, TZ, load_dataset


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable


def _request_id(request: Request) -> str:
    return request.headers.get("X-Request-Id") or f"req-{uuid4().hex[:12]}"


def _parse_dt(value: str | None, field: str) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ApiError(422, "INVALID_DATETIME", f"{field} must be ISO-8601") from exc
    if parsed.tzinfo is None:
        raise ApiError(422, "TIMEZONE_REQUIRED", f"{field} must include an offset")
    return parsed


def _latest_timestamp(rows: list[dict[str, Any]]) -> str | None:
    stamps: list[str] = []
    for row in rows:
        for key in ("source_updated_at", "updated_at", "snapshot_at"):
            if row.get(key):
                stamps.append(row[key])
    if not stamps:
        return None
    return max(stamps, key=datetime.fromisoformat)


def create_app(dataset: dict[str, Any] | None = None, now: datetime | None = None) -> FastAPI:
    ds = dataset if dataset is not None else load_dataset()
    simulated_now = now or datetime.fromisoformat(ds["anchor_time"])
    if simulated_now.tzinfo is None:
        raise ValueError("now must include a timezone offset")

    app = FastAPI(
        title="AndonPilot synthetic factory API",
        version=SCHEMA_VERSION,
        description=(
            "Read-only synthetic MES/LES/WMS/ERP/TMS/PLM fixtures. "
            "All records are simulated; no write endpoint exists in W3–W4."
        ),
    )
    app.state.dataset = ds
    app.state.simulated_now = simulated_now

    def error_payload(request: Request, code: str, message: str, retryable: bool) -> dict[str, Any]:
        return {
            "code": code,
            "message": message,
            "retryable": retryable,
            "request_id": _request_id(request),
        }

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(request, exc.code, exc.message, exc.retryable),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=error_payload(request, "VALIDATION_ERROR", str(exc.errors()[:2]), False),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else f"HTTP_{exc.status_code}"
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(request, code, str(exc.detail), False),
        )

    def respond(
        request: Request,
        source_system: str,
        rows: list[dict[str, Any]],
        *,
        source_updated_at: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "source_system": source_system,
            "source_updated_at": (
                source_updated_at
                if source_updated_at is not None
                else _latest_timestamp(rows)
            ),
            "served_at": simulated_now.isoformat(),
            "request_id": _request_id(request),
            "schema_version": SCHEMA_VERSION,
            "data": rows,
        }
        payload.update(extra)
        return payload

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "mode": "synthetic_read_only",
            "simulated_now": simulated_now.isoformat(),
            "dataset_id": ds["dataset_id"],
            "content_sha256": ds["content_sha256"],
        }

    @app.get("/mock/manifest")
    def manifest() -> dict[str, Any]:
        return {
            "dataset_id": ds["dataset_id"],
            "schema_version": ds["schema_version"],
            "synthetic": ds["synthetic"],
            "anchor_time": ds["anchor_time"],
            "counts": ds["counts"],
            "content_sha256": ds["content_sha256"],
            "write_endpoints_enabled": False,
        }

    # ---- MES (read-only) -------------------------------------------------
    @app.get("/mock/mes/work-orders")
    def mes_work_orders(
        request: Request,
        line_id: str | None = None,
        from_: str | None = Query(None, alias="from"),
        to: str | None = None,
    ) -> dict[str, Any]:
        start = _parse_dt(from_, "from")
        end = _parse_dt(to, "to")
        rows = [
            row
            for row in ds["work_orders"]
            if (line_id is None or row["line_id"] == line_id)
            and (start is None or datetime.fromisoformat(row["planned_start"]) >= start)
            and (end is None or datetime.fromisoformat(row["planned_start"]) < end)
        ]
        return respond(request, "MES", rows)

    @app.get("/mock/mes/line-status")
    def mes_line_status(request: Request, line_id: str | None = None) -> dict[str, Any]:
        rows = [row for row in ds["line_status"] if line_id is None or row["line_id"] == line_id]
        return respond(request, "MES", rows)

    # ---- LES (read-only) -------------------------------------------------
    @app.get("/mock/les/line-stock")
    def les_line_stock(
        request: Request,
        line_id: str | None = None,
        station_id: str | None = None,
        material_id: str | None = None,
    ) -> dict[str, Any]:
        rows = [
            row
            for row in ds["line_side_stock"]
            if (line_id is None or row["line_id"] == line_id)
            and (station_id is None or row["station_id"] == station_id)
            and (material_id is None or row["material_id"] == material_id)
        ]
        return respond(request, "LES", rows)

    @app.get("/mock/les/consumption")
    def les_consumption(
        request: Request,
        line_id: str | None = None,
        material_id: str | None = None,
        from_: str | None = Query(None, alias="from"),
        to: str | None = None,
        limit: int = Query(200, ge=1, le=2000),
    ) -> dict[str, Any]:
        start = _parse_dt(from_, "from")
        end = _parse_dt(to, "to")
        matching = [
            row
            for row in ds["consumption_events"]
            if (line_id is None or row["line_id"] == line_id)
            and (material_id is None or row["material_id"] == material_id)
            and (start is None or datetime.fromisoformat(row["occurred_at"]) >= start)
            and (end is None or datetime.fromisoformat(row["occurred_at"]) < end)
        ]
        rows = matching[:limit]
        return respond(request, "LES", rows, truncated=len(matching) > len(rows))

    # ---- WMS (read-only in W3–W4) ---------------------------------------
    @app.get("/mock/wms/stock")
    def wms_stock(
        request: Request,
        material_id: str | None = None,
        warehouse_id: str | None = None,
    ) -> dict[str, Any]:
        rows = [
            row
            for row in ds["warehouse_stock"]
            if (material_id is None or row["material_id"] == material_id)
            and (warehouse_id is None or row["warehouse_id"] == warehouse_id)
        ]
        return respond(request, "WMS", rows)

    # ---- ERP (read-only) -------------------------------------------------
    @app.get("/mock/erp/materials")
    def erp_materials(
        request: Request,
        material_id: str | None = None,
        q: str | None = None,
    ) -> dict[str, Any]:
        needle = q.casefold() if q else None
        rows = [
            row
            for row in ds["materials"]
            if (material_id is None or row["material_id"] == material_id)
            and (
                needle is None
                or needle in row["name"].casefold()
                or needle in row["material_id"].casefold()
            )
        ]
        return respond(request, "ERP", rows)

    @app.get("/mock/erp/bom-lines")
    def erp_bom_lines(
        request: Request,
        model_id: str | None = None,
        as_of: str | None = None,
    ) -> dict[str, Any]:
        at = _parse_dt(as_of, "as_of") or simulated_now
        rows = [
            row
            for row in ds["bom_lines"]
            if (model_id is None or row["parent_model_id"] == model_id)
            and datetime.fromisoformat(row["valid_from"]) <= at
            and (row["valid_to"] is None or at <= datetime.fromisoformat(row["valid_to"]))
        ]
        return respond(request, "ERP", rows)

    @app.get("/mock/erp/purchase-orders")
    def erp_purchase_orders(
        request: Request,
        material_id: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        rows = [
            row
            for row in ds["purchase_orders"]
            if (material_id is None or row["material_id"] == material_id)
            and (status is None or row["status"] == status)
        ]
        return respond(request, "ERP", rows)

    @app.get("/mock/erp/asns")
    def erp_asns(
        request: Request,
        material_id: str | None = None,
        status: str | None = None,
        shipment_id: str | None = None,
    ) -> dict[str, Any]:
        rows = [
            row
            for row in ds["asns"]
            if (material_id is None or row["material_id"] == material_id)
            and (status is None or row["status"] == status)
            and (shipment_id is None or row["shipment_id"] == shipment_id)
        ]
        return respond(request, "ERP", rows)

    # ---- TMS (read-only) -------------------------------------------------
    @app.get("/mock/tms/shipments")
    def tms_shipments(
        request: Request,
        material_id: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        rows = [
            row
            for row in ds["shipments"]
            if (material_id is None or row["material_id"] == material_id)
            and (status is None or row["status"] == status)
        ]
        return respond(request, "TMS", rows)

    # ---- PLM / document retrieval (read-only) ----------------------------
    @app.get("/mock/plm/documents/search")
    def plm_document_search(
        request: Request,
        q: str | None = None,
        doc_id: str | None = None,
        actor_role: str | None = None,
        include_inactive: bool = False,
        limit: int = Query(20, ge=1, le=100),
    ) -> dict[str, Any]:
        needle = q.casefold() if q else None
        rows = []
        for row in ds["documents"]:
            if doc_id is not None and row["doc_id"] != doc_id:
                continue
            if not include_inactive and row["status"] != "approved":
                continue
            if actor_role is not None and actor_role not in row["acl_scope"]:
                continue
            if needle is not None and needle not in (
                row["title"] + "\n" + row["content"]
            ).casefold():
                continue
            rows.append(row)
        return respond(request, "PLM", rows[:limit], truncated=len(rows) > limit)

    @app.get("/mock/plm/substitution-rules")
    def plm_substitution_rules(
        request: Request,
        material_id: str | None = None,
        model_id: str | None = None,
        at: str | None = None,
        active_as_of: bool = False,
    ) -> dict[str, Any]:
        moment = _parse_dt(at, "at") or simulated_now
        rows = [
            row
            for row in ds["substitution_rules"]
            if (material_id is None or row["original_material_id"] == material_id)
            and (model_id is None or model_id in row["applicable_models"])
            and (
                not active_as_of
                or (
                    datetime.fromisoformat(row["valid_from"]) <= moment
                    and (
                        row["valid_to"] is None
                        or moment <= datetime.fromisoformat(row["valid_to"])
                    )
                )
            )
        ]
        return respond(request, "PLM", rows)

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("ANDONPILOT_MOCK_HOST", "127.0.0.1")
    port = int(os.environ.get("ANDONPILOT_MOCK_PORT", "8000"))
    uvicorn.run(app, host=host, port=port, log_level="info")
