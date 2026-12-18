"""SP-02 spike: a minimal LangGraph approval interrupt that survives a process restart.

This is deliberately a narrow technical experiment, not the production case graph.
The graph has no side-effecting nodes: ``apply`` only returns a synthetic task id.
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt


class ApprovalDecision(TypedDict):
    approved: bool
    approver_id: str
    reason: str


class ApprovalState(TypedDict, total=False):
    case_id: str
    proposal: dict[str, Any]
    status: Literal["prepared", "awaiting_approval", "approved", "rejected", "applied"]
    decision: ApprovalDecision
    applied_task_id: str


def _prepare(state: ApprovalState) -> ApprovalState:
    if not state.get("case_id") or not state.get("proposal"):
        raise ValueError("case_id and proposal are required")
    return {"status": "awaiting_approval"}


def _approval_gate(state: ApprovalState) -> ApprovalState:
    decision = interrupt(
        {
            "kind": "approval_required",
            "case_id": state["case_id"],
            "proposal": state["proposal"],
            "message": "Approve or reject the proposed synthetic replenishment task.",
        }
    )
    if (
        not isinstance(decision, dict)
        or type(decision.get("approved")) is not bool
        or not isinstance(decision.get("approver_id"), str)
        or not decision["approver_id"].strip()
    ):
        raise ValueError("resume payload must contain boolean approved and approver_id")
    return {
        "decision": {
            "approved": decision["approved"],
            "approver_id": decision["approver_id"],
            "reason": str(decision.get("reason", "")),
        },
        "status": "approved" if decision["approved"] else "rejected",
    }


def _route_after_decision(state: ApprovalState) -> Literal["apply", "reject"]:
    return "apply" if state.get("decision", {}).get("approved") is True else "reject"


def _apply(state: ApprovalState) -> ApprovalState:
    # No real WMS/LES write in this spike: the id is an in-memory marker only.
    return {"status": "applied", "applied_task_id": f"SYNTHETIC-{state['case_id']}"}


def _reject(state: ApprovalState) -> ApprovalState:
    return {"status": "rejected"}


def build_approval_graph(checkpointer: BaseCheckpointSaver[Any] | None = None) -> Any:
    builder = StateGraph(ApprovalState)
    builder.add_node("prepare", _prepare)
    builder.add_node("approval", _approval_gate)
    builder.add_node("apply", _apply)
    builder.add_node("reject", _reject)
    builder.add_edge(START, "prepare")
    builder.add_edge("prepare", "approval")
    builder.add_conditional_edges(
        "approval", _route_after_decision, {"apply": "apply", "reject": "reject"}
    )
    builder.add_edge("apply", END)
    builder.add_edge("reject", END)
    return builder.compile(checkpointer=checkpointer)
