from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime
from decimal import Decimal

import pytest
from starlette.testclient import TestClient

from andonpilot.api.app import create_app
from andonpilot.simulation.generator import load_dataset
from andonpilot.simulation.golden import load_golden_cases
from andonpilot.store.db import audit_chain_errors, canonical_json


ADMIN = "SYN-USER-ADMIN-01"
LEADER1 = "SYN-USER-LINE-LEADER-01"
LEADER2 = "SYN-USER-LINE-LEADER-02"


@pytest.fixture()
def api(tmp_path):
    app = create_app(tmp_path / "w5.sqlite3")
    with TestClient(app) as client:
        yield client, app


@pytest.fixture(scope="module")
def oracles():
    return {case["case_id"]: case for case in load_golden_cases()}


def _post(client, case, actor=LEADER1, **overrides):
    payload = deepcopy(case["input"])
    payload.setdefault("source_event_id", f"test-{case['case_id']}")
    payload.update(overrides)
    return client.post("/api/v1/incidents", json=payload, headers={"X-Demo-Actor": actor})


def _refresh(client, incident_id, actor=LEADER1):
    return client.post(
        f"/api/v1/incidents/{incident_id}/evidence/refresh",
        headers={"X-Demo-Actor": actor},
    )


def _dec(value):
    return Decimal(str(value))


def test_e01_full_chain_evidence_hash_scope_and_audit(api, oracles):
    client, app = api
    case = oracles["E-01"]
    response = _post(client, case)
    assert response.status_code == 201, response.text
    assert response.headers["x-request-id"] == response.json()["request_id"]
    created = response.json()
    assert created["schema_version"] == "w5-v0.1"
    incident = created["data"]["incident"]
    assert incident["status"] == "ready"
    assert incident["missing_slots"] == []
    assert "evidence" not in created["data"]
    incident_id = incident["incident_id"]

    refreshed = _refresh(client, incident_id)
    assert refreshed.status_code == 200, refreshed.text
    body = refreshed.json()["data"]
    assert body["incident"]["status"] == "assessed"
    assert body["incident"]["version"] == 2
    evidence = body["evidence"]
    assessment = body["assessment"]
    assert evidence["version"] == 1
    assert evidence["snapshot_hash"] == assessment["snapshot_hash"]
    assert len(evidence["snapshot_hash"]) == 64
    assert all(item["source_system"] in {"MES", "LES", "WMS", "ERP", "TMS", "PLM"} for item in evidence["items"])
    assert {item["source_system"] for item in evidence["items"]} == {
        "MES",
        "LES",
        "WMS",
        "ERP",
        "TMS",
        "PLM",
    }
    assert len(evidence["items"]) == 67
    assert evidence["facts"]["les_others"] == []
    assert assessment["status"] == "ok"
    assert assessment["blocked_for_write"] is False
    assert _dec(assessment["usable_line_side_qty"]) == Decimal(case["oracle"]["usable_line_side_qty"])
    assert _dec(assessment["allocatable_warehouse_qty"]) == Decimal(
        case["oracle"]["allocatable_warehouse_qty"]
    )
    assert _dec(assessment["planned_shift_demand_qty"]) == Decimal(
        case["oracle"]["planned_shift_demand_qty"]
    )
    assert _dec(assessment["net_shortage_qty"]) == Decimal(case["oracle"]["net_shortage_qty"])
    assert abs(
        _dec(assessment["time_to_shortage_minutes"])
        - Decimal(str(case["oracle"]["time_to_shortage_minutes"]))
    ) < Decimal("0.01")
    assert assessment["formula_version"] == case["oracle"]["formula_version"]
    assert "planned" in assessment["assumptions"]["demand"]
    assert assessment["stockout_at"].startswith("2026-12-18T11:21:25")
    assert assessment["shift"]["shift_id"] == "day"
    for key in ("usable_line_side", "allocatable_warehouse", "net_shortage"):
        assert assessment["result_details"][key]["formula_version"] == "sp04-v0.1"

    admin_read = client.get(f"/api/v1/incidents/{incident_id}", headers={"X-Demo-Actor": ADMIN})
    assert admin_read.status_code == 200
    admin_body = admin_read.json()["data"]
    admin_evidence = admin_body["evidence"]
    assert len(admin_evidence["facts"]["les_others"]) == 1
    assert len(admin_evidence["items"]) == len(evidence["items"])
    # The line leader's evidence is role-filtered, while the admin sees this
    # synthetic second line. Neither copy changes the persisted hash.
    assert admin_evidence["facts"]["les_others"][0]["line_id"] == "L2"
    assert admin_evidence["snapshot_hash"] == evidence["snapshot_hash"]
    # Hash the *unfiltered* pack returned to the admin: a line-scoped read
    # deliberately removes les_others from facts, so that view is not the
    # persisted byte-for-byte snapshot.
    from andonpilot.store.db import payload_hash

    assert payload_hash(
        {key: admin_evidence[key] for key in ("items", "gaps", "conflicts", "facts")}
    ) == admin_evidence["snapshot_hash"]

    again = _refresh(client, incident_id)
    assert again.status_code == 200
    second = again.json()["data"]
    assert second["evidence"]["version"] == 2
    assert second["assessment"]["assessment_id"] != assessment["assessment_id"]
    assert second["assessment"]["snapshot_hash"] == second["evidence"]["snapshot_hash"]
    # Refresh creates a new snapshot id/version, but the normalized calculation
    # inputs did not change, so the deterministic input hash stays the same.
    assert second["assessment"]["input_hash"] == assessment["input_hash"]

    with app.state.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM evidence_snapshots").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM assessments").fetchone()[0] == 2
        actions = [row["action"] for row in conn.execute("SELECT action FROM audit_log ORDER BY audit_id")]
        assert "incident_created" in actions
        assert actions.count("evidence_refreshed") == 2
        assert actions.count("assessment_computed") == 2
        assert audit_chain_errors(conn) == []
        row = conn.execute(
            "SELECT * FROM assessments WHERE assessment_id = ?", (assessment["assessment_id"],)
        ).fetchone()
        stored_payload = json.loads(row["payload_json"])
        assert stored_payload["input_hash"] == row["input_hash"]
        assert row["snapshot_hash"] == evidence["snapshot_hash"]


def test_e02_clarification_scope_idempotency_and_duplicate_event(api, oracles):
    client, app = api
    case = oracles["E-02"]
    first = _post(client, case)
    assert first.status_code == 201, first.text
    incident = first.json()["data"]["incident"]
    assert incident["status"] == "needs_clarification"
    assert incident["candidate_materials"] == case["oracle"]["candidate_material_ids"]
    assert incident["missing_slots"] == ["line_id", "station_id", "material_id"]
    assert incident["clarification_question"]
    assert "SYN-MAT-0002" in incident["clarification_question"]
    incident_id = incident["incident_id"]

    duplicate = _post(client, case)
    assert duplicate.status_code == 201
    assert duplicate.json()["data"]["deduplicated"] is True
    assert duplicate.json()["data"]["incident"]["incident_id"] == incident_id
    assert duplicate.json()["data"]["incident"]["version"] == 1

    blocked = _refresh(client, incident_id)
    assert blocked.status_code == 409
    error = blocked.json()["error"]
    assert error["code"] == "NEEDS_CLARIFICATION" and error["retryable"] is False
    assert blocked.headers["x-request-id"] == error["request_id"]

    invalid = client.post(
        f"/api/v1/incidents/{incident_id}/clarify",
        json={"material_id": "SYN-MAT-9999"},
        headers={"X-Demo-Actor": LEADER1},
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "INVALID_MATERIAL"

    out_of_scope = client.post(
        f"/api/v1/incidents/{incident_id}/clarify",
        json={"line_id": "L2"},
        headers={"X-Demo-Actor": LEADER1},
    )
    assert out_of_scope.status_code == 403
    assert out_of_scope.json()["error"]["code"] == "OUT_OF_SCOPE"
    assert client.get(f"/api/v1/incidents/{incident_id}", headers={"X-Demo-Actor": LEADER1}).json()[
        "data"
    ]["incident"]["version"] == 1

    partial = client.post(
        f"/api/v1/incidents/{incident_id}/clarify",
        json={"line_id": "L1"},
        headers={"X-Demo-Actor": LEADER1},
    )
    assert partial.status_code == 200
    partial_incident = partial.json()["data"]["incident"]
    assert partial_incident["status"] == "needs_clarification"
    assert partial_incident["line_id"] == "L1"
    assert partial_incident["missing_slots"] == ["station_id", "material_id"]
    assert partial_incident["confirmed_by"] == LEADER1
    assert partial_incident["version"] == 2

    no_pending = client.post(
        f"/api/v1/incidents/{incident_id}/clarify",
        json={"line_id": "L1"},
        headers={"X-Demo-Actor": LEADER1},
    )
    assert no_pending.status_code == 409
    assert no_pending.json()["error"]["code"] == "SLOT_ALREADY_CONFIRMED"

    complete = client.post(
        f"/api/v1/incidents/{incident_id}/clarify",
        json={"station_id": "S04", "material_id": "SYN-MAT-0002"},
        headers={"X-Demo-Actor": LEADER1},
    )
    assert complete.status_code == 200, complete.text
    ready = complete.json()["data"]["incident"]
    assert ready["status"] == "ready"
    assert ready["missing_slots"] == []
    assert ready["material_id"] == "SYN-MAT-0002"
    assert ready["version"] == 3

    evaluated = _refresh(client, incident_id)
    assert evaluated.status_code == 200
    assert evaluated.json()["data"]["incident"]["status"] == "assessed"
    assert evaluated.json()["data"]["assessment"]["status"] == "ok"

    duplicate_after = _post(client, case)
    assert duplicate_after.json()["data"]["deduplicated"] is True
    assert duplicate_after.json()["data"]["incident"]["incident_id"] == incident_id
    with app.state.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM incident_reports").fetchone()[0] == 1
        assert audit_chain_errors(conn) == []

    hidden = client.get(f"/api/v1/incidents/{incident_id}", headers={"X-Demo-Actor": LEADER2})
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "INCIDENT_NOT_FOUND"
    anonymous = client.get(f"/api/v1/incidents/{incident_id}")
    assert anonymous.status_code == 401


def _comparison(body, oracle):
    assessment = body["assessment"]

    def optional_decimal(value):
        return _dec(value) if value is not None else None

    return {
        "usable": optional_decimal(assessment["usable_line_side_qty"]),
        "allocatable": optional_decimal(assessment["allocatable_warehouse_qty"]),
        "demand": optional_decimal(assessment["planned_shift_demand_qty"]),
        "gap": optional_decimal(assessment["net_shortage_qty"]),
        "tts": (
            _dec(assessment["time_to_shortage_minutes"]).quantize(Decimal("0.0001"))
            if assessment["time_to_shortage_minutes"] is not None
            else None
        ),
    }


def test_e04_conflict_is_visible_and_blocks_assessment(api, oracles):
    client, _ = api
    case = oracles["E-04"]
    created = _post(client, case)
    incident_id = created.json()["data"]["incident"]["incident_id"]
    response = _refresh(client, incident_id)
    assert response.status_code == 200
    body = response.json()["data"]
    assessment = body["assessment"]
    dims = assessment["result_details"]
    assert assessment["status"] == "unknown"
    assert assessment["blocked_for_write"] is True
    assert dims["usable_line_side"]["status"] == "unknown"
    assert dims["usable_line_side"]["value"] is None
    assert dims["usable_line_side"]["reason_codes"] == ["les_count_conflict"]
    assert _dec(dims["allocatable_warehouse"]["value"]) == Decimal("30")
    assert _dec(assessment["planned_shift_demand_qty"]) == Decimal("168")
    assert "EVIDENCE_CONFLICT" in assessment["reason_codes"]
    assert assessment["blocking_issues"][0]["code"] == "EVIDENCE_CONFLICT"
    evidence = body["evidence"]
    assert len(evidence["conflicts"]) == 1
    conflict = evidence["conflicts"][0]
    assert {value["source_system"] for value in conflict["values"]} == {"LES"}
    assert sorted(conflict["fields"]) == ["last_counted_qty", "on_hand_qty"]
    assert len(conflict["values"]) == 2
    assert body["incident"]["status"] == "blocked"
    assert body["incident"]["version"] == 2


def test_e05_stale_evidence_blocks_instead_of_using_old_numbers(api, oracles):
    client, app = api
    case = oracles["E-05"]
    incident_id = _post(client, case, actor=LEADER2).json()["data"]["incident"]["incident_id"]
    response = _refresh(client, incident_id, actor=LEADER2)
    assert response.status_code == 200
    body = response.json()["data"]
    assessment = body["assessment"]
    ev = body["evidence"]
    assert assessment["status"] == "unknown"
    assert assessment["blocked_for_write"] is True
    assert assessment["net_shortage_qty"] is None
    assert all(value is None for value in _comparison(body, case["oracle"]).values())
    stale_checks = case["oracle"]["stale_checks"]
    blockers = [blocker for blocker in assessment["blocking_issues"] if blocker["code"] == "EVIDENCE_STALE"]
    assert len(blockers) >= len(stale_checks)
    for check in stale_checks:
        matching = [
            blocker
            for blocker in blockers
            if blocker["source_system"] == check["source_system"]
            and blocker["object_id"] == check["object_id"]
            and blocker["observed_at"] == check["source_updated_at"]
            and blocker["threshold_seconds"] == check["threshold_seconds"]
            and blocker["age_seconds"] == check["age_seconds"]
        ]
        assert matching, (check, blockers)
    assert {check["source_system"] for check in stale_checks} == set(case["oracle"]["stale_sources"])
    assert ev["gaps"] == []
    stale_sources = {item["source_system"] for item in ev["items"] if item["freshness"] == "stale"}
    assert {"MES", "LES", "WMS"} <= stale_sources
    assert body["incident"]["status"] == "blocked"
    with app.state.db.read() as conn:
        assert audit_chain_errors(conn) == []


@pytest.mark.parametrize(
    ("scenario_id", "expected_usable", "expected_allocatable", "expected_gap"),
    [
        ("E-06", "120", "0", "48"),
        ("E-07", "0", "30", "138"),
        ("E-12", "24", "30", "114"),
    ],
)
def test_quantity_boundary_oracles(api, oracles, scenario_id, expected_usable, expected_allocatable, expected_gap):
    client, _ = api
    case = oracles[scenario_id]
    created = _post(client, case)
    assert created.status_code == 201, created.text
    incident_id = created.json()["data"]["incident"]["incident_id"]
    response = _refresh(client, incident_id)
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert _comparison(body, case["oracle"]) == {
        "usable": Decimal(expected_usable),
        "allocatable": Decimal(expected_allocatable),
        "demand": Decimal("168"),
        "gap": Decimal(expected_gap),
        "tts": _dec(body["assessment"]["time_to_shortage_minutes"]).quantize(Decimal("0.0001")),
    }
    assert body["incident"]["status"] == "assessed"
    oracle = case["oracle"]
    if scenario_id == "E-06":
        assert body["assessment"]["result_details"]["allocatable_warehouse"]["reason_codes"] == [
            "below_safety_floor"
        ]
        assert "below_safety_floor" in body["assessment"]["reason_codes"]
    if scenario_id == "E-07":
        assert body["assessment"]["result_details"]["usable_line_side"]["status"] == "ok"
        assert body["assessment"]["result_details"]["usable_line_side"]["value"] == "0"
        assert body["assessment"]["result_details"]["usable_line_side"]["reason_codes"] == [
            "quality_not_released"
        ]
    if scenario_id == "E-12":
        unit = body["assessment"].get("unit_conversion")
        assert unit is not None, body["assessment"].keys()
        assert unit["normalized_qty"] == "24" and unit["factor"] == "12"
        assert unit["formula"] == "normalized_qty = reported_qty * factor"
        assert body["assessment"]["shift"]["start"] == oracle["shift_start_local"]
        assert body["assessment"]["shift"]["shift_id"] == "day"
        assert body["assessment"]["reported_qty_normalized_base"] == "24"


def test_data_scope_is_applied_on_read_and_denial_is_audited(api, oracles):
    client, app = api
    case = oracles["E-08"]
    incident_id = _post(client, case).json()["data"]["incident"]["incident_id"]
    response = _refresh(client, incident_id)
    assert response.status_code == 200
    leader = response.json()["data"]
    assert leader["evidence"]["facts"]["les_others"] == []
    assert all(
        not (item["source_system"] == "LES" and "L2" in json.dumps(item, ensure_ascii=False))
        for item in leader["evidence"]["items"]
    )
    admin = client.get(f"/api/v1/incidents/{incident_id}", headers={"X-Demo-Actor": ADMIN})
    assert admin.status_code == 200
    admin_body = admin.json()["data"]
    assert len(admin_body["evidence"]["facts"]["les_others"]) >= 1
    other_stock = admin_body["evidence"]["facts"]["les_others"]
    assert any(str(row.get("line_id")) == "L2" for row in other_stock)

    denied = client.get(f"/api/v1/incidents/{incident_id}", headers={"X-Demo-Actor": LEADER2})
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "INCIDENT_NOT_FOUND"
    with app.state.db.read() as conn:
        rows = conn.execute("SELECT * FROM audit_log ORDER BY audit_id").fetchall()
        latest = rows[-1]
        assert latest["actor_id"] == LEADER2
        assert latest["action"] == "incident_read"
        assert latest["result"] == "denied"
        assert latest["reason_code"] == "INCIDENT_NOT_FOUND"
        assert len(latest["params_hash"]) == 64
        assert audit_chain_errors(conn) == []


def test_fault_injected_source_is_a_gap_then_disappears_after_refresh(api, oracles):
    client, app = api
    case = oracles["E-01"]
    incident_id = _post(client, case).json()["data"]["incident"]["incident_id"]
    collector = app.state.evidence_collector
    real_client = collector.client

    class FailingTmsClient:
        def get(self, path, params=None):
            if "/mock/tms/" in path:
                raise TimeoutError("injected TMS timeout")
            return real_client.get(path, params=params)

    collector.client = FailingTmsClient()
    try:
        broken = _refresh(client, incident_id)
    finally:
        collector.client = real_client
    assert broken.status_code == 200, broken.text
    body = broken.json()["data"]
    assessment = body["assessment"]
    assert assessment["blocked_for_write"] is True
    assert assessment["status"] == "ok"
    assert assessment["net_shortage_qty"] == "28"
    gaps = [issue for issue in assessment["blocking_issues"] if issue["code"] == "EVIDENCE_GAP"]
    assert any(issue.get("source_system") == "TMS" for issue in gaps)
    assert any(gap["source_system"] == "TMS" and gap["reason"] == "timeout" for gap in body["evidence"]["gaps"])
    assert body["incident"]["status"] == "blocked"
    assert len(gaps) >= 1

    recovered = _refresh(client, incident_id)
    assert recovered.status_code == 200
    good = recovered.json()["data"]
    assert good["evidence"]["gaps"] == []
    assert good["assessment"]["blocked_for_write"] is False
    assert good["incident"]["status"] == "assessed"
    assert good["assessment"]["net_shortage_qty"] == "28"


def test_validation_and_not_found_envelopes_do_not_require_success_fields(api):
    client, _ = api
    invalid = client.post("/api/v1/incidents", json={"source_event_id": "x"}, headers={"X-Demo-Actor": LEADER1})
    assert invalid.status_code == 422
    body = invalid.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["request_id"] == invalid.headers["x-request-id"]
    assert body["error"]["details"] and "field" in body["error"]["details"][0]
    explicit = client.post(
        "/api/v1/incidents",
        json={
            "source_event_id": "abc",
            "line_id": "L1",
            "station_id": "S04",
            "material_id": "SYN-MAT-0001",
            "report_text": "L1 工位 S04 线边缺料",
        },
        headers={"X-Demo-Actor": LEADER1},
    )
    assert explicit.status_code == 201
    missing = client.get("/api/v1/incidents/INC-DOES-NOT-EXIST", headers={"X-Demo-Actor": ADMIN})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "INCIDENT_NOT_FOUND"
    unknown_route = client.get("/no-such-route")
    assert unknown_route.status_code == 404
    assert unknown_route.json()["error"]["code"] == "NOT_FOUND"
    no_actor = client.get("/api/v1/incidents/INC-DOES-NOT-EXIST")
    assert no_actor.status_code == 401
    assert no_actor.json()["error"]["code"] == "AUTH_REQUIRED"


def test_health_reports_dataset_identity_without_any_personal_data(api):
    client, app = api
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["schema_version"] == "w5-v0.1"
    assert len(body["content_sha256"]) == 64
    assert body["content_sha256"] == app.state.dataset["content_sha256"]
    assert response.headers["x-request-id"].startswith("req-")
