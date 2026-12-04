from pathlib import Path

from src.schema import (
    CallRecord,
    CallStatus,
    Evidence,
    Severity,
    Verdict,
    VerdictStatus,
)
from src.store.sqlite_store import SQLiteStore


def _record(call_id: str = "c1", input_hash: str = "h1") -> CallRecord:
    return CallRecord(call_id=call_id, input_hash=input_hash, status=CallStatus.AUDITED)


def _verdict(call_id: str = "c1") -> Verdict:
    return Verdict(
        call_id=call_id,
        policy_id="P1",
        policy_hash="policyhash",
        status=VerdictStatus.VIOLATION,
        severity=Severity.HIGH,
        tier=1,
        confidence=1.0,
        evidence=[Evidence(span="span")],
    )


def test_register_call_new_duplicate_conflict(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "audit.db")
    try:
        assert store.register_call(_record()) == "new"
        assert store.register_call(_record()) == "duplicate"
        assert store.register_call(_record(input_hash="h2")) == "conflict"
        calls = store.fetch_calls()
        assert calls[0]["status"] == CallStatus.CONFLICT.value
    finally:
        store.close()


def test_verdict_upsert_and_audit_chain(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "audit.db")
    try:
        verdict = _verdict()
        store.upsert_verdicts([verdict])
        store.upsert_verdicts([verdict])
        assert store.counts()["verdict_total"] == 1
        assert store.append_audit("c1", [verdict]) is True
        assert store.append_audit("c1", [verdict]) is False
        assert store.verify_chain()
        store.conn.execute("UPDATE audit_log SET record_hash = 'tampered' WHERE seq = 1")
        store.conn.commit()
        assert not store.verify_chain()
    finally:
        store.close()
