"""SP-02: LangGraph interrupt/resume works across real process boundaries."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from andonpilot.agent.approval_graph import build_approval_graph

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "spikes" / "sp02_langgraph_interrupt.py"


def _run(*args: str) -> dict:
    completed = subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_interrupt_approve_after_real_process_restart(tmp_path: Path) -> None:
    db = str(tmp_path / "sp02.sqlite")
    started = _run("start", db, "thread-approve")
    assert started == {
        "phase": "start",
        "status": "awaiting_approval",
        "interrupt_count": 1,
        "next": ["approval"],
    }
    resumed = _run("resume", db, "thread-approve", "--decision", "approved")
    assert resumed["before"] == {
        "status": "awaiting_approval",
        "next": ["approval"],
        "applied_task_id": None,
    }
    assert resumed["result"]["status"] == "applied"
    assert resumed["result"]["applied_task_id"] == "SYNTHETIC-CASE-SP02"
    assert resumed["result"]["decision"]["approved"] is True


def test_interrupt_reject_path_never_applies(tmp_path: Path) -> None:
    db = str(tmp_path / "sp02.sqlite")
    _run("start", db, "thread-reject")
    resumed = _run("resume", db, "thread-reject", "--decision", "rejected")
    assert resumed["result"]["status"] == "rejected"
    assert resumed["result"].get("applied_task_id") is None


def test_in_process_approval_stops_before_apply(tmp_path: Path) -> None:
    import sqlite3

    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.types import Command

    conn = sqlite3.connect(tmp_path / "inproc.sqlite", check_same_thread=False)
    try:
        saver = SqliteSaver(conn)
        saver.setup()
        graph = build_approval_graph(saver)
        config = {"configurable": {"thread_id": "t-inproc"}}
        out = graph.invoke(
            {"case_id": "C1", "proposal": {"action_type": "normal_replenishment"}}, config
        )
        assert out.get("__interrupt__")
        snapshot = graph.get_state(config)
        assert snapshot.values["status"] == "awaiting_approval"
        assert snapshot.values.get("applied_task_id") is None
        out = graph.invoke(Command(resume={"approved": True, "approver_id": "u1"}), config)
        assert out["status"] == "applied"
        assert out["applied_task_id"] == "SYNTHETIC-C1"
    finally:
        conn.close()
