import json
from pathlib import Path

from src.ingest.loader import read_jsonl, write_jsonl
from src.pipeline import AuditPipeline
from src.policies import PolicyPack
from src.schema import CallStatus, VerdictStatus, canonical_json
from src.simulator.generate import generate_calls
from src.stats import evaluate_run
from src.store.sqlite_store import SQLiteStore


def test_audit_calls_is_deterministic(pack: PolicyPack) -> None:
    calls, _labels = generate_calls(120, seed=11)
    pipeline = AuditPipeline(pack)
    first, _ = pipeline.audit_calls(calls)
    second, _ = pipeline.audit_calls(calls)
    assert canonical_json([verdict.model_dump(mode="json") for verdict in first]) == canonical_json(
        [verdict.model_dump(mode="json") for verdict in second]
    )


def test_replay_is_idempotent(tmp_path: Path, pack: PolicyPack) -> None:
    calls, _labels = generate_calls(80, seed=12)
    input_path = tmp_path / "calls.jsonl"
    write_jsonl(input_path, calls)

    store = SQLiteStore(tmp_path / "audit.db")
    try:
        pipeline = AuditPipeline(pack, store)
        first = pipeline.audit_records(read_jsonl(input_path))
        first_counts = store.counts()
        assert first.stats["audited_new"] == len(calls)
        second = pipeline.audit_records(read_jsonl(input_path))
        second_counts = store.counts()
        assert second.stats["verdicts_new"] == 0
        assert first_counts["verdict_total"] == second_counts["verdict_total"]
        assert store.verify_chain()
    finally:
        store.close()


def test_malformed_input_does_not_crash(pack: PolicyPack) -> None:
    records = [
        (1, "{not json"),
        (2, json.dumps({"call_id": "c_missing"})),
        (
            3,
            json.dumps(
                {
                    "call_id": "c_empty",
                    "started_at": "2026-12-01T10:00:00+05:30",
                    "customer_id": "u_1",
                    "turns": [],
                }
            ),
        ),
    ]
    result = AuditPipeline(pack).audit_records(records)
    assert result.verdicts == []
    assert result.stats["invalid_input"] == 3
    assert all(record.status == CallStatus.INVALID_INPUT for record in result.call_records)


def test_duplicate_call_id_with_different_content_is_conflict(pack: PolicyPack) -> None:
    first, _ = generate_calls(1, seed=1)
    second, _ = generate_calls(1, seed=2)
    first[0].call_id = "c_same"
    second[0].call_id = "c_same"
    records = [
        (1, canonical_json(first[0])),
        (2, canonical_json(second[0])),
    ]
    result = AuditPipeline(pack).audit_records(records)
    assert result.verdicts == []
    assert result.stats["conflicts"] == 1
    assert any(record.status == CallStatus.CONFLICT for record in result.call_records)


def test_tampering_breaks_audit_chain(tmp_path: Path, pack: PolicyPack) -> None:
    calls, _labels = generate_calls(20, seed=3)
    store = SQLiteStore(tmp_path / "audit.db")
    try:
        AuditPipeline(pack, store).audit_records(
            [(index, canonical_json(call)) for index, call in enumerate(calls, start=1)]
        )
        assert store.verify_chain()
        store.conn.execute("UPDATE audit_log SET payload_json = '{}' WHERE seq = 1")
        store.conn.commit()
        assert not store.verify_chain()
    finally:
        store.close()


def test_generated_dataset_metrics(pack: PolicyPack) -> None:
    calls, labels = generate_calls(300, seed=21)
    result = AuditPipeline(pack).audit_records(
        [(index, canonical_json(call)) for index, call in enumerate(calls, start=1)]
    )
    metrics = evaluate_run(result.verdicts, labels, result.call_records, pack.ids())
    assert metrics["summary"]["audited_calls"] == len(calls)
    assert metrics["summary"]["coverage"] == 1.0
    assert set(metrics["per_policy"]) == set(pack.ids())
    for policy_id, row in metrics["per_policy"].items():
        assert row["recall"] is not None, policy_id
        assert row["recall"] >= 0.9, (policy_id, row)
        assert row["precision"] is not None, policy_id
        assert row["precision"] >= 0.9, (policy_id, row)
    assert all(
        verdict.status != VerdictStatus.UNCERTAIN for verdict in result.verdicts
    )
