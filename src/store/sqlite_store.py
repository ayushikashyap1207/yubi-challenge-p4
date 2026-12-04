"""Idempotent, append-only audit storage.

SQLite is deliberate: it is in the Python standard library, so the 3-minute
container has no database service or native wheel to download. 100k calls is
well within SQLite's range; the storage interface can be swapped for
Postgres/DuckDB later without touching the pipeline.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from src.schema import CallRecord, CallStatus, Verdict, canonical_json


class SQLiteStore:
    def __init__(self, path: str | Path, *, check_same_thread: bool = True):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(
            self.path,
            timeout=30.0,
            check_same_thread=check_same_thread,
        )
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS calls (
                call_id TEXT PRIMARY KEY,
                input_hash TEXT NOT NULL,
                status TEXT NOT NULL,
                reason TEXT,
                started_at TEXT,
                customer_id TEXT
            );

            CREATE TABLE IF NOT EXISTS verdicts (
                call_id TEXT NOT NULL,
                policy_id TEXT NOT NULL,
                policy_hash TEXT NOT NULL,
                status TEXT NOT NULL,
                severity TEXT NOT NULL,
                tier INTEGER NOT NULL,
                confidence REAL NOT NULL,
                reason_code TEXT,
                details_json TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                PRIMARY KEY (call_id, policy_id, policy_hash)
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                call_id TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                record_hash TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(call_id, payload_hash)
            );

            CREATE INDEX IF NOT EXISTS idx_verdicts_call ON verdicts(call_id);
            CREATE INDEX IF NOT EXISTS idx_calls_customer ON calls(customer_id, started_at);
            """
        )
        self.conn.commit()

    def register_call(self, record: CallRecord) -> str:
        """Return NEW, DUPLICATE, or CONFLICT.

        A duplicate call_id with identical content is a replay and is ignored.
        A duplicate call_id with different content is marked CONFLICT and is
        never silently overwritten.
        """
        row = self.conn.execute(
            "SELECT input_hash, status FROM calls WHERE call_id = ?", (record.call_id,)
        ).fetchone()
        if row is not None:
            if row["input_hash"] == record.input_hash:
                return "duplicate"
            self.conn.execute(
                "UPDATE calls SET status = ?, reason = ? WHERE call_id = ?",
                (
                    CallStatus.CONFLICT.value,
                    "duplicate call_id with different input content",
                    record.call_id,
                ),
            )
            self.conn.commit()
            return "conflict"

        try:
            self.conn.execute(
                """
                INSERT INTO calls (call_id, input_hash, status, reason, started_at, customer_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record.call_id,
                    record.input_hash,
                    record.status.value,
                    record.reason,
                    record.started_at.isoformat() if record.started_at else None,
                    record.customer_id,
                ),
            )
            self.conn.commit()
            return "new"
        except sqlite3.IntegrityError:
            # Another writer won the race between SELECT and INSERT. Re-read
            # the row and apply the same idempotency/conflict rule.
            self.conn.rollback()
            row = self.conn.execute(
                "SELECT input_hash, status FROM calls WHERE call_id = ?",
                (record.call_id,),
            ).fetchone()
            if row is not None and row["input_hash"] == record.input_hash:
                return "duplicate"
            self.conn.execute(
                "UPDATE calls SET status = ?, reason = ? WHERE call_id = ?",
                (
                    CallStatus.CONFLICT.value,
                    "duplicate call_id with different input content",
                    record.call_id,
                ),
            )
            self.conn.commit()
            return "conflict"

    def upsert_verdicts(self, verdicts: Iterable[Verdict]) -> int:
        rows = []
        for verdict in verdicts:
            rows.append(
                (
                    verdict.call_id,
                    verdict.policy_id,
                    verdict.policy_hash,
                    verdict.status.value,
                    verdict.severity.value,
                    verdict.tier,
                    verdict.confidence,
                    verdict.reason_code,
                    canonical_json(verdict.details),
                    canonical_json([item.model_dump(mode="json") for item in verdict.evidence]),
                )
            )
        if not rows:
            return 0
        self.conn.executemany(
            """
            INSERT OR REPLACE INTO verdicts
            (call_id, policy_id, policy_hash, status, severity, tier, confidence,
             reason_code, details_json, evidence_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        self.conn.commit()
        return len(rows)

    def append_audit(self, call_id: str, verdicts: Iterable[Verdict]) -> bool:
        payload = canonical_json(
            [
                verdict.model_dump(mode="json")
                for verdict in sorted(verdicts, key=lambda v: (v.policy_id, v.status.value))
            ]
        )
        payload_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        existing = self.conn.execute(
            "SELECT 1 FROM audit_log WHERE call_id = ? AND payload_hash = ?",
            (call_id, payload_hash),
        ).fetchone()
        if existing is not None:
            return False

        previous = self.conn.execute(
            "SELECT record_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev_hash = previous["record_hash"] if previous else "GENESIS"
        record_hash = hashlib.sha256((prev_hash + payload_hash).encode("utf-8")).hexdigest()
        try:
            self.conn.execute(
                """
                INSERT INTO audit_log
                (call_id, payload_hash, prev_hash, record_hash, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    call_id,
                    payload_hash,
                    prev_hash,
                    record_hash,
                    payload,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            self.conn.commit()
            return True
        except sqlite3.IntegrityError:
            # Concurrent replay of the exact same (call_id, payload_hash).
            self.conn.rollback()
            return False

    def verify_chain(self) -> bool:
        expected_prev = "GENESIS"
        for row in self.conn.execute("SELECT * FROM audit_log ORDER BY seq ASC"):
            payload_hash = hashlib.sha256(row["payload_json"].encode("utf-8")).hexdigest()
            if payload_hash != row["payload_hash"]:
                return False
            if row["prev_hash"] != expected_prev:
                return False
            expected_hash = hashlib.sha256(
                (row["prev_hash"] + row["payload_hash"]).encode("utf-8")
            ).hexdigest()
            if row["record_hash"] != expected_hash:
                return False
            expected_prev = row["record_hash"]
        return True

    def fetch_verdicts(self) -> list[Verdict]:
        verdicts: list[Verdict] = []
        for row in self.conn.execute("SELECT * FROM verdicts ORDER BY call_id, policy_id"):
            verdicts.append(
                Verdict(
                    call_id=row["call_id"],
                    policy_id=row["policy_id"],
                    policy_hash=row["policy_hash"],
                    status=row["status"],
                    severity=row["severity"],
                    tier=row["tier"],
                    confidence=row["confidence"],
                    reason_code=row["reason_code"],
                    details=json.loads(row["details_json"]),
                    evidence=json.loads(row["evidence_json"]),
                )
            )
        return verdicts

    def fetch_calls(self) -> list[dict]:
        return [dict(row) for row in self.conn.execute("SELECT * FROM calls ORDER BY call_id")]

    def counts(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for row in self.conn.execute("SELECT status, COUNT(*) AS n FROM calls GROUP BY status"):
            result[row["status"]] = int(row["n"])
        for row in self.conn.execute("SELECT status, COUNT(*) AS n FROM verdicts GROUP BY status"):
            result[f"verdict_{row['status']}"] = int(row["n"])
        result["verdict_total"] = int(
            self.conn.execute("SELECT COUNT(*) AS n FROM verdicts").fetchone()["n"]
        )
        result["calls_total"] = int(
            self.conn.execute("SELECT COUNT(*) AS n FROM calls").fetchone()["n"]
        )
        return result

    def close(self) -> None:
        self.conn.close()
