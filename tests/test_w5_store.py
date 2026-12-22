import sqlite3

import pytest

from andonpilot.store.db import Database, append_audit, audit_chain_errors, payload_hash


def _event(**overrides):
    event = {
        "trace_id": "trace-test",
        "actor_id": "SYN-USER-ADMIN-01",
        "actor_role": "admin",
        "action": "test_event",
        "target_type": "incident",
        "target_id": "INC-TEST",
        "params_hash": payload_hash({"probe": 1}),
        "result": "ok",
        "reason_code": None,
        "occurred_at": "2026-12-18T08:30:00+08:00",
    }
    event.update(overrides)
    return event


def test_initialize_seeds_synthetic_actors_and_is_idempotent(tmp_path):
    path = tmp_path / "w5.db"
    database = Database(path)
    database.initialize()
    database.initialize()

    with database.read() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        actors = connection.execute("SELECT * FROM actors ORDER BY actor_id").fetchall()
        roles = {
            row["actor_id"]: __import__("json").loads(row["roles_json"])
            for row in actors
        }
        assert len(actors) == 10
        assert sum("material_planner" in value for value in roles.values()) == 2
        assert roles["SYN-USER-LINE-LEADER-01"] == ["line_leader"]
        assert roles["SYN-USER-LINE-LEADER-02"] == ["line_leader"]
        scopes = {
            row["actor_id"]: (
                __import__("json").loads(row["line_scope_json"])
                if row["line_scope_json"] is not None
                else None
            )
            for row in actors
        }
        assert scopes["SYN-USER-LINE-LEADER-01"] == ["L1"]
        assert scopes["SYN-USER-LINE-LEADER-02"] == ["L2"]
        assert scopes["SYN-USER-ADMIN-01"] is None
        assert "process_engineer" in roles["SYN-USER-DUAL-ENGINEER-01"]
        assert "quality_engineer" in roles["SYN-USER-DUAL-ENGINEER-01"]
        incident_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(incidents)").fetchall()
        }
        assert {"trace_id", "missing_slots_json", "version", "source_event_id"} <= incident_columns
        assert {
            "incidents",
            "incident_reports",
            "evidence_snapshots",
            "assessments",
            "audit_log",
            "actors",
        } <= {
            row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }


def test_audit_log_is_append_only_and_hash_linked(tmp_path):
    database = Database(tmp_path / "audit.db")
    database.initialize()
    with database.tx(immediate=True) as connection:
        first = append_audit(connection, **_event(action="first"))
        second = append_audit(connection, **_event(action="second", trace_id="trace-test-2"))
    assert len(first) == len(second) == 64

    with database.read() as connection:
        assert audit_chain_errors(connection) == []
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE audit_log SET result = 'tampered' WHERE audit_id = 1")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM audit_log WHERE audit_id = 1")
    with database.tx(immediate=True) as connection:
        append_audit(connection, **_event(action="third"))
    with database.read() as connection:
        assert connection.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 3
        assert audit_chain_errors(connection) == []
        # A raw UPDATE is stopped by the trigger. A chain check must also notice
        # forged rows if somebody planted a tampered row through another path.
        connection.execute("DROP TRIGGER audit_log_no_update")
        connection.execute("UPDATE audit_log SET result = 'tampered' WHERE audit_id = 2")
        assert audit_chain_errors(connection)
