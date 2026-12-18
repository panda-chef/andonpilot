"""SP-03: approval tokens stop quantity/target edits, self-approval, expiry, replay."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from andonpilot.security.approval import ApprovalError, ApprovalService

NOW = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
PAYLOAD = {
    "case_id": "CASE-001",
    "option_id": "OPT-001",
    "action_type": "normal_replenishment",
    "material_id": "M-001",
    "qty": 40,
    "target": "LINE-L1-ST03",
    "idempotency_key": "case-001:opt-001:normal:40:l1-st03",
}


def _service(clock_time: list[datetime]) -> ApprovalService:
    return ApprovalService(secret=b"sp03-test-secret-" * 3, clock=lambda: clock_time[0])


def _approved(service: ApprovalService, payload: dict | None = None):
    payload = payload if payload is not None else PAYLOAD
    request = service.request(
        case_id=PAYLOAD["case_id"],
        option_id=PAYLOAD["option_id"],
        action_type=PAYLOAD["action_type"],
        requested_by="planner-1",
        payload=payload,
    )
    grant = service.approve(
        request.approval_id,
        actor_id="planner-2",
        actor_role="material_planner",
        current_payload=payload,
    )
    return request, grant


def test_valid_approval_consumes_exactly_once() -> None:
    clock = [NOW]
    service = _service(clock)
    _, grant = _approved(service)
    receipt = service.consume(grant.token, current_payload=PAYLOAD)
    assert receipt.approval_id == grant.approval_id
    assert receipt.approver_id == "planner-2"
    with pytest.raises(ApprovalError) as exc:
        service.consume(grant.token, current_payload=PAYLOAD)
    assert exc.value.code == "replayed"


def test_changed_quantity_is_rejected() -> None:
    clock = [NOW]
    service = _service(clock)
    _, grant = _approved(service)
    changed = {**PAYLOAD, "qty": 41}
    with pytest.raises(ApprovalError) as exc:
        service.consume(grant.token, current_payload=changed)
    assert exc.value.code == "payload_mismatch"


def test_changed_target_is_rejected() -> None:
    clock = [NOW]
    service = _service(clock)
    _, grant = _approved(service)
    changed = {**PAYLOAD, "target": "LINE-L2-ST03"}
    with pytest.raises(ApprovalError) as exc:
        service.consume(grant.token, current_payload=changed)
    assert exc.value.code == "payload_mismatch"


def test_requester_cannot_self_approve() -> None:
    clock = [NOW]
    service = _service(clock)
    request = service.request(
        case_id=PAYLOAD["case_id"],
        option_id=PAYLOAD["option_id"],
        action_type=PAYLOAD["action_type"],
        requested_by="planner-1",
        payload=PAYLOAD,
    )
    with pytest.raises(ApprovalError) as exc:
        service.approve(
            request.approval_id,
            actor_id="planner-1",
            actor_role="material_planner",
            current_payload=PAYLOAD,
        )
    assert exc.value.code == "self_approval"


def test_expired_approval_is_rejected() -> None:
    clock = [NOW]
    service = _service(clock)
    request = service.request(
        case_id=PAYLOAD["case_id"],
        option_id=PAYLOAD["option_id"],
        action_type=PAYLOAD["action_type"],
        requested_by="planner-1",
        payload=PAYLOAD,
    )
    grant = service.approve(
        request.approval_id,
        actor_id="planner-2",
        actor_role="material_planner",
        current_payload=PAYLOAD,
    )
    clock[0] = NOW + timedelta(seconds=301)
    with pytest.raises(ApprovalError) as exc:
        service.consume(grant.token, current_payload=PAYLOAD)
    assert exc.value.code == "expired"


def test_wrong_role_is_rejected() -> None:
    clock = [NOW]
    service = _service(clock)
    request = service.request(
        case_id=PAYLOAD["case_id"],
        option_id=PAYLOAD["option_id"],
        action_type=PAYLOAD["action_type"],
        requested_by="planner-1",
        payload=PAYLOAD,
    )
    with pytest.raises(ApprovalError) as exc:
        service.approve(
            request.approval_id,
            actor_id="leader-1",
            actor_role="line_leader",
            current_payload=PAYLOAD,
        )
    assert exc.value.code == "forbidden_role"


def test_tampered_signature_is_rejected() -> None:
    clock = [NOW]
    service = _service(clock)
    _, grant = _approved(service)
    tampered = grant.token[:-1] + ("0" if grant.token[-1] != "0" else "1")
    with pytest.raises(ApprovalError) as exc:
        service.consume(tampered, current_payload=PAYLOAD)
    assert exc.value.code == "bad_signature"


def test_cross_line_transfer_requires_production_manager() -> None:
    clock = [NOW]
    service = _service(clock)
    payload = {**PAYLOAD, "action_type": "transfer"}
    request = service.request(
        case_id="CASE-002",
        option_id="OPT-002",
        action_type="transfer",
        requested_by="planner-1",
        payload=payload,
    )
    with pytest.raises(ApprovalError) as exc:
        service.approve(
            request.approval_id,
            actor_id="planner-2",
            actor_role="material_planner",
            current_payload=payload,
        )
    assert exc.value.code == "forbidden_role"
    grant = service.approve(
        request.approval_id,
        actor_id="manager-1",
        actor_role="production_manager",
        current_payload=payload,
    )
    assert service.consume(grant.token, current_payload=payload).approver_id == "manager-1"
