"""Contract tests for the W3–W4 read-only mock system APIs."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from andonpilot.simulation.generator import ANCHOR
from andonpilot.simulation.mock_api import create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app())


def _ok(response: Any) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    return response.json()


def test_service_is_explicitly_synthetic_and_read_only(client: TestClient) -> None:
    health = _ok(client.get("/health"))
    assert health["status"] == "ok"
    assert health["mode"] == "synthetic_read_only"
    assert health["content_sha256"]
    manifest = _ok(client.get("/mock/manifest"))
    assert manifest["write_endpoints_enabled"] is False
    assert manifest["synthetic"] is True
    methods = {
        method
        for route in client.app.routes
        if hasattr(route, "methods")
        for method in route.methods
    }
    assert methods <= {"GET", "HEAD"}
    response = client.post("/mock/wms/stock", json={"writes": "should be rejected"})
    assert response.status_code == 405
    assert response.json()["code"] == "HTTP_405"


def test_common_envelope_and_request_id_echo(client: TestClient) -> None:
    response = client.get(
        "/mock/mes/work-orders",
        params={"line_id": "L1"},
        headers={"X-Request-Id": "req-test-001"},
    )
    body = _ok(response)
    assert body["request_id"] == "req-test-001"
    assert body["source_system"] == "MES"
    assert body["served_at"] == ANCHOR.isoformat()
    assert body["schema_version"] == "sim-v0.1"
    assert len(body["data"]) == 120
    assert all(row["line_id"] == "L1" for row in body["data"])


def test_work_order_time_filter_is_half_open(client: TestClient) -> None:
    body = _ok(
        client.get(
            "/mock/mes/work-orders",
            params={
                "line_id": "L1",
                "from": "2026-12-18T08:00:00+08:00",
                "to": "2026-12-18T20:00:00+08:00",
            },
        )
    )
    assert len(body["data"]) == 4
    assert body["data"][0]["planned_start"] == "2026-12-18T08:00:00+08:00"
    assert body["data"][-1]["planned_start"] == "2026-12-18T17:00:00+08:00"


def test_stale_l2_line_status_is_visible_and_not_silently_freshened(
    client: TestClient,
) -> None:
    body = _ok(client.get("/mock/mes/line-status", params={"line_id": "L2"}))
    assert len(body["data"]) == 1
    assert body["data"][0]["source_updated_at"] == "2026-12-18T08:22:00+08:00"
    assert body["source_updated_at"] == "2026-12-18T08:22:00+08:00"
    assert body["served_at"] == "2026-12-18T08:30:00+08:00"


def test_consumption_is_bounded_and_reports_truncation(client: TestClient) -> None:
    full = _ok(
        client.get(
            "/mock/les/consumption",
            params={"line_id": "L1"},
        )
    )
    assert len(full["data"]) == 200
    assert full["truncated"] is True
    limited = _ok(client.get("/mock/les/consumption", params={"limit": 5}))
    assert len(limited["data"]) == 5
    assert limited["truncated"] is True
    timestamps = [row["occurred_at"] for row in limited["data"]]
    assert timestamps == sorted(timestamps)


def test_stock_queries_expose_both_sources_without_merging_them(
    client: TestClient,
) -> None:
    les = _ok(
        client.get(
            "/mock/les/line-stock",
            params={"line_id": "L1", "material_id": "SYN-MAT-0001"},
        )
    )
    assert len(les["data"]) == 1
    assert les["data"][0]["on_hand_qty"] == 40
    wms = _ok(client.get("/mock/wms/stock", params={"material_id": "SYN-MAT-0001"}))
    assert len(wms["data"]) == 5
    assert sum(row["on_hand_qty"] for row in wms["data"]) == 250
    assert sum(row["reserved_qty"] for row in wms["data"]) == 100
    assert sum(row["blocked_qty"] for row in wms["data"]) == 0
    assert les["data"][0]["quality_status"] != "unknown"


def test_bom_validity_and_material_master_queries(client: TestClient) -> None:
    bom = _ok(client.get("/mock/erp/bom-lines", params={"model_id": "M1"}))
    assert len(bom["data"]) == 60
    assert all(row["parent_model_id"] == "M1" for row in bom["data"])
    material = _ok(
        client.get(
            "/mock/erp/materials",
            params={"material_id": "SYN-MAT-0001"},
        )
    )
    assert len(material["data"]) == 1
    assert material["data"][0]["material_id"] == "SYN-MAT-0001"
    assert material["data"][0]["base_uom"] == "件"
    assert material["data"][0]["uom_conversions"][0]["factor"] == 12
    assert _ok(client.get("/mock/manifest"))["synthetic"] is True


def test_plm_documents_are_limited_to_approved_and_acl_scope(
    client: TestClient,
) -> None:
    doc = _ok(
        client.get(
            "/mock/plm/documents/search",
            params={"doc_id": "SYN-DOC-001", "actor_role": "line_leader"},
        )
    )
    assert len(doc["data"]) == 1
    assert doc["data"][0]["status"] == "approved"
    hidden = _ok(
        client.get(
            "/mock/plm/documents/search",
            params={"doc_id": "SYN-DOC-001", "actor_role": "not_a_role"},
        )
    )
    assert hidden["data"] == []
    inactive = _ok(
        client.get(
            "/mock/plm/documents/search",
            params={"include_inactive": "true", "limit": 100},
        )
    )
    assert len(inactive["data"]) == 30
    approved = _ok(
        client.get(
            "/mock/plm/documents/search",
            params={"limit": 100},
        )
    )
    assert len(approved["data"]) < 30
    assert all(row["status"] == "approved" for row in approved["data"])


def test_substitution_rules_can_be_filtered_by_material_model_and_time(
    client: TestClient,
) -> None:
    active = _ok(
        client.get(
            "/mock/plm/substitution-rules",
            params={
                "material_id": "SYN-MAT-0021",
                "model_id": "M1",
                "active_as_of": "true",
            },
        )
    )
    assert [row["rule_id"] for row in active["data"]] == ["SYN-SUB-0001"]
    wrong_model = _ok(
        client.get(
            "/mock/plm/substitution-rules",
            params={
                "material_id": "SYN-MAT-0021",
                "model_id": "M3",
                "active_as_of": "true",
            },
        )
    )
    assert wrong_model["data"] == []


def test_erp_asn_exposes_planned_inbound_quantity_separately_from_tms_eta(
    client: TestClient,
) -> None:
    shipment = _ok(client.get("/mock/tms/shipments", params={"material_id": "SYN-MAT-0010"}))
    asn = _ok(client.get("/mock/erp/asns", params={"shipment_id": shipment["data"][0]["shipment_id"]}))
    assert len(shipment["data"]) == 1
    assert len(asn["data"]) == 1
    assert asn["data"][0]["qty"] == 80
    assert shipment["data"][0]["eta_confidence"] == 0.6
    assert "qty" not in shipment["data"][0]


def test_errors_use_common_shape_and_timezone_is_required(client: TestClient) -> None:
    for value, code in (
        ("not-a-timestamp", "INVALID_DATETIME"),
        ("2026-12-18T08:00:00", "TIMEZONE_REQUIRED"),
    ):
        response = client.get("/mock/mes/work-orders", params={"from": value})
        assert response.status_code == 422
        body = response.json()
        assert body["code"] == code
        assert body["retryable"] is False
        assert body["request_id"]
        assert "message" in body
    missing = client.get("/mock/does-not-exist")
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"
