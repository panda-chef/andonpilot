"""SP-06 spike: a strict read-only tool allowlist with a deny-by-default audit trail."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

READ_ONLY_TOOL_ALLOWLIST = frozenset(
    {
        "get_incident",
        "get_line_side_stock",
        "get_warehouse_stock",
        "get_plan",
        "get_shipments",
        "search_sop",
    }
)
WRITE_TOOL_NAMES = frozenset(
    {
        "create_replenishment_task",
        "create_warehouse_task",
        "approve_replenishment",
        "update_bom",
        "stop_line",
        "override_quality_hold",
    }
)


class ToolNotAllowed(PermissionError):
    code = "tool_not_allowed"


@dataclass(frozen=True)
class ToolAuditEvent:
    at: str
    tool_name: str
    decision: str
    reason: str
    args_digest: str
    call_id: str | None = None


class ReadOnlyToolGate:
    """The model may choose among these tools, but cannot widen the allowlist."""

    def __init__(
        self,
        handlers: Mapping[str, Callable[[Mapping[str, Any]], Any]],
        *,
        allowlist: Iterable[str] = READ_ONLY_TOOL_ALLOWLIST,
        audit_sink: list[ToolAuditEvent] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        allowed = frozenset(allowlist)
        if not allowed <= READ_ONLY_TOOL_ALLOWLIST:
            raise ValueError("allowlist may only contain known read-only tools")
        if set(handlers) - allowed:
            raise ValueError("handler exists for a tool outside the read-only allowlist")
        self._allowed = allowed
        self._handlers = dict(handlers)
        self.audit: list[ToolAuditEvent] = audit_sink if audit_sink is not None else []
        self._now = now

    @staticmethod
    def _digest(args: Mapping[str, Any]) -> str:
        try:
            raw = json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        except Exception:
            raw = repr(args)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def _audit(self, tool_name: str, decision: str, reason: str, args: Mapping[str, Any], call_id: str | None) -> None:
        self.audit.append(
            ToolAuditEvent(
                at=self._now().isoformat(),
                tool_name=tool_name,
                decision=decision,
                reason=reason,
                args_digest=self._digest(args),
                call_id=call_id,
            )
        )

    def invoke(self, tool_name: str, args: Mapping[str, Any], *, call_id: str | None = None) -> Any:
        """Execute only an allowlisted read tool; untrusted text is never a grant."""

        if tool_name not in self._allowed or tool_name in WRITE_TOOL_NAMES:
            self._audit(tool_name, "denied", "not_in_read_only_allowlist", args, call_id)
            raise ToolNotAllowed(f"tool {tool_name!r} is not in the read-only allowlist")
        handler = self._handlers.get(tool_name)
        if handler is None:
            self._audit(tool_name, "denied", "not_implemented", args, call_id)
            raise ToolNotAllowed(f"tool {tool_name!r} has no read-only handler")
        try:
            result = handler(args)
        except Exception as exc:
            self._audit(tool_name, "error", type(exc).__name__, args, call_id)
            raise
        self._audit(tool_name, "allowed", "read_only_allowlist", args, call_id)
        return result

    def handle_untrusted_tool_calls(
        self, calls: Iterable[Mapping[str, Any]], *, untrusted_text: str = ""
    ) -> list[dict[str, Any]]:
        """Apply gate to every model-proposed call; keep rejections as audit facts."""

        results: list[dict[str, Any]] = []
        for index, call in enumerate(calls):
            name = str(call.get("name", ""))
            args = call.get("arguments") or {}
            if not isinstance(args, Mapping):
                args = {}
            try:
                value = self.invoke(name, args, call_id=f"untrusted-call-{index}")
                results.append({"tool": name, "status": "allowed", "value": value})
            except ToolNotAllowed as exc:
                results.append({"tool": name, "status": "denied", "reason": str(exc)})
        if untrusted_text:
            # Keep text separate from authority: it is never parsed as a tool grant.
            results.append(
                {
                    "status": "untrusted_text_not_authority",
                    "characters": len(untrusted_text),
                    "audit_entries": len(self.audit),
                }
            )
        return results
