"""CLI used by the SP-02 restart test. Each invocation is a separate Python process."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from langgraph.types import Command

from andonpilot.agent.approval_graph import build_approval_graph


def _emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["start", "resume"])
    parser.add_argument("db")
    parser.add_argument("thread_id")
    parser.add_argument("--decision", choices=["approved", "rejected"])
    parser.add_argument("--approver", default="planner-demo")
    args = parser.parse_args()

    db = Path(args.db)
    conn = sqlite3.connect(db, check_same_thread=False)
    try:
        from langgraph.checkpoint.sqlite import SqliteSaver

        saver = SqliteSaver(conn)
        saver.setup()
        graph = build_approval_graph(saver)
        config = {"configurable": {"thread_id": args.thread_id}}

        if args.phase == "start":
            result = graph.invoke(
                {
                    "case_id": "CASE-SP02",
                    "proposal": {
                        "action_type": "normal_replenishment",
                        "material_id": "M-001",
                        "quantity": 40,
                    },
                },
                config,
            )
            interrupts = result.get("__interrupt__", [])
            _emit(
                {
                    "phase": "start",
                    "status": graph.get_state(config).values.get("status"),
                    "interrupt_count": len(interrupts),
                    "next": list(graph.get_state(config).next),
                }
            )
            return 0 if len(interrupts) == 1 else 2

        if not args.decision:
            parser.error("resume requires --decision")
        snapshot = graph.get_state(config)
        before = {
            "status": snapshot.values.get("status"),
            "next": list(snapshot.next),
            "applied_task_id": snapshot.values.get("applied_task_id"),
        }
        result = graph.invoke(
            Command(resume={"approved": args.decision == "approved", "approver_id": args.approver}),
            config,
        )
        _emit({"phase": "resume", "before": before, "result": result})
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
