"""SP-03 spike: bind an approval to one exact action and let it be consumed once.

The in-memory service is intentionally small and is not yet wired to the real
case store. It demonstrates the server-side checks required by AC-06:
role, separation of duties, payload binding, expiry, signature, replay.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


class ApprovalError(ValueError):
    """A rejected approval operation with a stable, testable reason code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def canonical_json(value: Mapping[str, Any]) -> str:
    """JSON with stable key order/spacing; NaN and Infinity are rejected."""

    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def payload_hash(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@dataclass(frozen=True)
class ApprovalRequest:
    approval_id: str
    case_id: str
    option_id: str
    action_type: str
    requested_by: str
    required_role: str
    payload_hash: str
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class ApprovalGrant:
    token: str
    approval_id: str
    approver_id: str
    expires_at: datetime


@dataclass(frozen=True)
class ApprovalReceipt:
    approval_id: str
    case_id: str
    option_id: str
    action_type: str
    approver_id: str
    payload_hash: str
    consumed_at: datetime


DEFAULT_REQUIRED_ROLES: dict[str, set[str]] = {
    "normal_replenishment": {"material_planner"},
    "transfer": {"production_manager"},
    "emergency_replenishment": {"production_manager"},
    "safety_stock_use": {"production_manager"},
}


class ApprovalService:
    """Issue requests, sign grants after human approval, and consume them once."""

    def __init__(
        self,
        secret: bytes,
        *,
        required_roles: Mapping[str, set[str]] | None = None,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        if len(secret) < 32:
            raise ValueError("HMAC secret must be at least 32 bytes")
        self._secret = secret
        self._required_roles = {
            key: set(roles) for key, roles in (required_roles or DEFAULT_REQUIRED_ROLES).items()
        }
        self._clock = clock
        self._requests: dict[str, ApprovalRequest] = {}
        self._issued: set[str] = set()
        self._used: set[str] = set()

    def _now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None:
            raise ValueError("clock must return a timezone-aware datetime")
        return now.astimezone(timezone.utc)

    def request(
        self,
        *,
        case_id: str,
        option_id: str,
        action_type: str,
        requested_by: str,
        payload: Mapping[str, Any],
        ttl_seconds: int = 300,
    ) -> ApprovalRequest:
        if action_type not in self._required_roles:
            raise ApprovalError("unknown_action_type", action_type)
        if not requested_by or not case_id or not option_id:
            raise ApprovalError("missing_identity", "case_id, option_id and requested_by are required")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        now = self._now()
        request = ApprovalRequest(
            approval_id=f"APR-{secrets.token_hex(6)}",
            case_id=case_id,
            option_id=option_id,
            action_type=action_type,
            requested_by=requested_by,
            required_role=sorted(self._required_roles[action_type])[0],
            payload_hash=payload_hash(payload),
            issued_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
        self._requests[request.approval_id] = request
        return request

    def _sign(self, encoded_claims: str) -> str:
        return hmac.new(
            self._secret, encoded_claims.encode("ascii"), hashlib.sha256
        ).hexdigest()

    def approve(
        self,
        request_id: str,
        *,
        actor_id: str,
        actor_role: str,
        current_payload: Mapping[str, Any],
    ) -> ApprovalGrant:
        request = self._requests.get(request_id)
        if request is None:
            raise ApprovalError("unknown_request", request_id)
        if request.approval_id in self._issued:
            raise ApprovalError("already_decided", request_id)
        if self._now() >= request.expires_at:
            raise ApprovalError("expired", request_id)
        if payload_hash(current_payload) != request.payload_hash:
            raise ApprovalError("payload_mismatch", "current payload differs from the request")
        if actor_id == request.requested_by:
            raise ApprovalError("self_approval", "requester cannot approve own request")
        if actor_role not in self._required_roles[request.action_type]:
            raise ApprovalError("forbidden_role", f"role {actor_role} cannot approve {request.action_type}")

        claims = {
            "approval_id": request.approval_id,
            "case_id": request.case_id,
            "option_id": request.option_id,
            "action_type": request.action_type,
            "payload_hash": request.payload_hash,
            "approver_id": actor_id,
            "approver_role": actor_role,
            "issued_at": request.issued_at.isoformat(),
            "expires_at": request.expires_at.isoformat(),
            "nonce": secrets.token_urlsafe(12),
        }
        encoded = _b64e(canonical_json(claims).encode("utf-8"))
        self._issued.add(request.approval_id)
        return ApprovalGrant(
            token=f"{encoded}.{self._sign(encoded)}",
            approval_id=request.approval_id,
            approver_id=actor_id,
            expires_at=request.expires_at,
        )

    def consume(
        self, token: str, *, current_payload: Mapping[str, Any]
    ) -> ApprovalReceipt:
        try:
            encoded, signature = token.split(".", 1)
            expected = self._sign(encoded)
            if not hmac.compare_digest(signature, expected):
                raise ApprovalError("bad_signature", "token signature does not match")
            claims = json.loads(_b64d(encoded).decode("utf-8"))
            if not isinstance(claims, dict):
                raise ApprovalError("malformed_token", "claims must be an object")
            approval_id = claims["approval_id"]
            expires_at = datetime.fromisoformat(claims["expires_at"])
            if expires_at.tzinfo is None:
                raise ApprovalError("malformed_token", "expires_at must be timezone-aware")
            request = self._requests[approval_id]
        except ApprovalError:
            raise
        except Exception as exc:  # malformed token is an expected failed-auth branch
            raise ApprovalError("malformed_token", "cannot parse token") from exc

        if self._now() >= expires_at:
            raise ApprovalError("expired", approval_id)
        if approval_id in self._used:
            raise ApprovalError("replayed", approval_id)
        if payload_hash(current_payload) != claims["payload_hash"]:
            raise ApprovalError("payload_mismatch", "current payload differs from approved payload")
        if claims["payload_hash"] != request.payload_hash:
            raise ApprovalError("payload_mismatch", "token does not match original request")

        self._used.add(approval_id)
        return ApprovalReceipt(
            approval_id=approval_id,
            case_id=claims["case_id"],
            option_id=claims["option_id"],
            action_type=claims["action_type"],
            approver_id=claims["approver_id"],
            payload_hash=claims["payload_hash"],
            consumed_at=self._now(),
        )
