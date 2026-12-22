"""FastAPI application for the W5 incident-intake vertical slice."""

from __future__ import annotations

import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..application.incidents import IncidentService
from ..domain.errors import AppError
from ..domain.models import ClarifyRequest, IncidentCreate
from ..evidence.collector import EvidenceCollector
from ..simulation.generator import DEFAULT_DATASET_PATH, REPO_ROOT, load_dataset
from ..simulation.mock_api import create_app as create_mock_app
from ..store.db import Database

API_SCHEMA_VERSION = "w5-v0.1"
LOGGER = logging.getLogger("andonpilot.api")


def _error_body(request: Request, code: str, message: str, *, retryable: bool = False, details: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "retryable": retryable,
        "request_id": getattr(request.state, "request_id", None),
    }
    if details is not None:
        error["details"] = details
    return {"error": error}


def _envelope(request: Request, data: Any, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "request_id": getattr(request.state, "request_id", None),
        "schema_version": API_SCHEMA_VERSION,
        **extra,
        "data": data,
    }
    return body


def _clock_from(now: datetime | Callable[[], datetime] | None, dataset: Mapping[str, Any]) -> Callable[[], datetime]:
    if now is None:
        anchor = datetime.fromisoformat(dataset["anchor_time"])
        return lambda: anchor
    if callable(now):
        return now
    return lambda: now


def create_app(
    database_path: str | Path | None = None,
    *,
    dataset: Mapping[str, Any] | None = None,
    now: datetime | Callable[[], datetime] | None = None,
) -> FastAPI:
    """Build the API. The default clock is the synthetic dataset anchor."""
    ds: dict[str, Any] = dict(dataset) if dataset is not None else load_dataset()
    clock = _clock_from(now, ds)
    db_path = Path(database_path) if database_path is not None else Path(
        os.environ.get(
            "ANDONPILOT_DB_PATH",
            str(REPO_ROOT / "data" / "runtime" / "andonpilot.db"),
        )
    )
    db = Database(db_path)
    db.initialize()

    # The W5 slice reads mock systems in-process through their ASGI app. No
    # network port must be open for tests or for a single-process demo. Starlette's
    # TestClient gives the otherwise-sync collector a portal into the ASGI app.
    mock_app = create_mock_app(dataset=ds, now=clock())
    mock_client = TestClient(mock_app)
    collector = EvidenceCollector(mock_client, ds, clock)
    service = IncidentService(db, collector, ds, clock)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            mock_client.close()

    app = FastAPI(
        title="AndonPilot API",
        version="0.1.0-w5",
        description="线边缺料异常响应：W5 intake → clarification → evidence → deterministic assessment",
        lifespan=lifespan,
    )
    app.state.db = db
    app.state.dataset = ds
    app.state.clock = clock
    app.state.mock_app = mock_app
    app.state.mock_client = mock_client
    app.state.evidence_collector = collector
    app.state.incident_service = service

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request.state.request_id = f"req-{uuid.uuid4().hex[:16]}"
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(request, exc.code, exc.message, retryable=exc.retryable),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        details = []
        for error in exc.errors():
            location = [str(part) for part in error.get("loc", []) if part != "body"]
            details.append(
                {
                    "field": ".".join(location) or "request",
                    "type": error.get("type", "value_error"),
                    "message": error.get("msg", "invalid value"),
                }
            )
        message = "请求字段不合法"
        if details:
            message = f"请求字段不合法：{details[0]['field']} {details[0]['message']}"
        return JSONResponse(
            status_code=422,
            content=_error_body(request, "VALIDATION_ERROR", message, details=details),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        message = "接口不存在" if exc.status_code == 404 else str(exc.detail)
        return JSONResponse(status_code=exc.status_code, content=_error_body(request, code, message))

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception):
        LOGGER.exception("Unhandled API error request_id=%s", getattr(request.state, "request_id", None))
        return JSONResponse(
            status_code=500,
            content=_error_body(request, "INTERNAL_ERROR", "服务内部错误，请稍后重试或联系管理员", retryable=True),
        )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "andonpilot-api",
            "schema_version": API_SCHEMA_VERSION,
            "dataset_id": ds["dataset_id"],
            "content_sha256": ds["content_sha256"],
        }

    @app.post("/api/v1/incidents", status_code=201)
    def create_incident(
        payload: IncidentCreate,
        request: Request,
        x_demo_actor: str | None = Header(default=None, alias="X-Demo-Actor"),
    ):
        result = service.create_incident(x_demo_actor, payload)
        return JSONResponse(status_code=201, content=_envelope(request, result))

    @app.get("/api/v1/incidents/{incident_id}")
    def get_incident(
        incident_id: str,
        request: Request,
        x_demo_actor: str | None = Header(default=None, alias="X-Demo-Actor"),
    ):
        return _envelope(request, service.get_incident(x_demo_actor, incident_id))

    @app.post("/api/v1/incidents/{incident_id}/clarify")
    def clarify_incident(
        incident_id: str,
        payload: ClarifyRequest,
        request: Request,
        x_demo_actor: str | None = Header(default=None, alias="X-Demo-Actor"),
    ):
        return _envelope(request, service.clarify_incident(x_demo_actor, incident_id, payload))

    @app.post("/api/v1/incidents/{incident_id}/evidence/refresh")
    def refresh_evidence(
        incident_id: str,
        request: Request,
        x_demo_actor: str | None = Header(default=None, alias="X-Demo-Actor"),
    ):
        return _envelope(request, service.refresh_evidence(x_demo_actor, incident_id))

    return app
