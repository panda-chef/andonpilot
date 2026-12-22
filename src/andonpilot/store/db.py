"""SQLite persistence, explicit migrations, and append-only audit chain."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

GENESIS_HASH = "0" * 64
SCHEMA_VERSION = 1

DEFAULT_ACTORS: list[tuple[str, str, list[str], list[str] | None]] = [
    ("SYN-USER-LINE-LEADER-01", "合成总装一线班组长", ["line_leader"], ["L1"]),
    ("SYN-USER-LINE-LEADER-02", "合成总装二线班组长", ["line_leader"], ["L2"]),
    ("SYN-USER-MATERIAL-PLANNER-01", "合成物料计划员甲", ["material_planner"], None),
    ("SYN-USER-MATERIAL-PLANNER-02", "合成物料计划员乙", ["material_planner"], None),
    ("SYN-USER-LOGISTICS-DISPATCHER-01", "合成物流调度员", ["logistics_dispatcher"], None),
    ("SYN-USER-PROCESS-ENGINEER-01", "合成工艺工程师", ["process_engineer"], None),
    ("SYN-USER-QUALITY-ENGINEER-01", "合成质量工程师", ["quality_engineer"], None),
    ("SYN-USER-PRODUCTION-MANAGER-01", "合成生产经理", ["production_manager"], None),
    ("SYN-USER-ADMIN-01", "合成系统管理员", ["admin"], None),
    ("SYN-USER-DUAL-ENGINEER-01", "合成工艺质量兼任（越权负控）", ["process_engineer", "quality_engineer"], None),
]

SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS actors (
    actor_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    roles_json TEXT NOT NULL,
    line_scope_json TEXT,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS incidents (
    incident_id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    reported_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    reporter_id TEXT NOT NULL REFERENCES actors(actor_id),
    channel TEXT NOT NULL CHECK(channel IN ('andon_button', 'verbal_relay', 'web_form')),
    source_event_id TEXT NOT NULL UNIQUE,
    line_id TEXT,
    station_id TEXT,
    material_id TEXT,
    material_text TEXT,
    report_text TEXT NOT NULL CHECK(length(report_text) > 0),
    reported_qty TEXT,
    reported_uom TEXT,
    missing_slots_json TEXT NOT NULL,
    candidate_materials_json TEXT NOT NULL,
    clarification_question TEXT,
    confirmed_by TEXT,
    version INTEGER NOT NULL DEFAULT 1 CHECK(version >= 1),
    status TEXT NOT NULL CHECK(status IN ('needs_clarification', 'ready', 'assessed', 'blocked'))
);
CREATE INDEX IF NOT EXISTS idx_incidents_reporter ON incidents(reporter_id);
CREATE INDEX IF NOT EXISTS idx_incidents_line ON incidents(line_id);
CREATE INDEX IF NOT EXISTS idx_incidents_status ON incidents(status);

CREATE TABLE IF NOT EXISTS incident_reports (
    report_id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL REFERENCES incidents(incident_id) ON DELETE RESTRICT,
    source_event_id TEXT NOT NULL,
    reporter_id TEXT NOT NULL REFERENCES actors(actor_id),
    channel TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    received_at TEXT NOT NULL,
    UNIQUE(incident_id, source_event_id)
);

CREATE TABLE IF NOT EXISTS evidence_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL REFERENCES incidents(incident_id) ON DELETE RESTRICT,
    version INTEGER NOT NULL CHECK(version >= 1),
    snapshot_hash TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    pack_json TEXT NOT NULL,
    UNIQUE(incident_id, version)
);
CREATE INDEX IF NOT EXISTS idx_evidence_incident ON evidence_snapshots(incident_id, version);

CREATE TABLE IF NOT EXISTS assessments (
    assessment_id TEXT PRIMARY KEY,
    incident_id TEXT NOT NULL REFERENCES incidents(incident_id) ON DELETE RESTRICT,
    snapshot_id TEXT NOT NULL REFERENCES evidence_snapshots(snapshot_id) ON DELETE RESTRICT,
    snapshot_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    computed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assessments_incident ON assessments(incident_id, computed_at);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT NOT NULL,
    actor_id TEXT,
    actor_role TEXT,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT,
    params_hash TEXT NOT NULL,
    result TEXT NOT NULL,
    reason_code TEXT,
    occurred_at TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_trace ON audit_log(trace_id);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_log(target_type, target_id);

CREATE TRIGGER IF NOT EXISTS audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;
"""


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def payload_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.path), timeout=5.0, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    def initialize(self) -> None:
        connection = self.connect()
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version < 1:
                connection.executescript(SCHEMA_V1)
                connection.execute("PRAGMA user_version = 1")
                version = 1
            if version > SCHEMA_VERSION:
                raise RuntimeError(f"database schema version {version} is newer than supported {SCHEMA_VERSION}")
            for actor_id, display_name, roles, scope in DEFAULT_ACTORS:
                connection.execute(
                    "INSERT OR IGNORE INTO actors(actor_id, display_name, roles_json, line_scope_json, active) VALUES (?, ?, ?, ?, 1)",
                    (actor_id, display_name, canonical_json(roles), None if scope is None else canonical_json(scope)),
                )
        finally:
            connection.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def tx(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            try:
                connection.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            connection.close()


def append_audit(
    connection: sqlite3.Connection,
    *,
    trace_id: str,
    actor_id: str | None,
    actor_role: str | None,
    action: str,
    target_type: str,
    target_id: str | None,
    params_hash: str,
    result: str,
    reason_code: str | None,
    occurred_at: str,
) -> str:
    """Append one linked audit entry inside the caller's transaction.

    The write intentionally stays in the caller's transaction: if the audit
    insert fails (for example a trigger denies it), the business change rolls
    back with it.
    """

    row = connection.execute("SELECT entry_hash FROM audit_log ORDER BY audit_id DESC LIMIT 1").fetchone()
    prev_hash = str(row["entry_hash"]) if row is not None else GENESIS_HASH
    body = {
        "trace_id": trace_id,
        "actor_id": actor_id,
        "actor_role": actor_role,
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "params_hash": params_hash,
        "result": result,
        "reason_code": reason_code,
        "occurred_at": occurred_at,
        "prev_hash": prev_hash,
    }
    entry_hash = hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()
    connection.execute(
        """
        INSERT INTO audit_log(
            trace_id, actor_id, actor_role, action, target_type, target_id,
            params_hash, result, reason_code, occurred_at, prev_hash, entry_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            trace_id,
            actor_id,
            actor_role,
            action,
            target_type,
            target_id,
            params_hash,
            result,
            reason_code,
            occurred_at,
            prev_hash,
            entry_hash,
        ),
    )
    return entry_hash


def audit_chain_errors(connection: sqlite3.Connection) -> list[str]:
    """Return a list of hash-chain violations; an empty list means intact."""
    errors: list[str] = []
    prev_hash = GENESIS_HASH
    rows = connection.execute("SELECT * FROM audit_log ORDER BY audit_id ASC").fetchall()
    for row in rows:
        body = {
            "trace_id": row["trace_id"],
            "actor_id": row["actor_id"],
            "actor_role": row["actor_role"],
            "action": row["action"],
            "target_type": row["target_type"],
            "target_id": row["target_id"],
            "params_hash": row["params_hash"],
            "result": row["result"],
            "reason_code": row["reason_code"],
            "occurred_at": row["occurred_at"],
            "prev_hash": row["prev_hash"],
        }
        expected = hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()
        if row["prev_hash"] != prev_hash:
            errors.append(f"audit_id={row['audit_id']}: prev_hash mismatch")
        if row["entry_hash"] != expected:
            errors.append(f"audit_id={row['audit_id']}: entry_hash mismatch")
        prev_hash = str(row["entry_hash"])
    return errors
