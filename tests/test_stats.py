import pytest

from src.schema import (
    CallRecord,
    CallStatus,
    Evidence,
    Severity,
    Verdict,
    VerdictStatus,
)
from src.stats import evaluate_run, format_table, rule_of_three, wilson_interval


def _verdict(call_id: str, policy_id: str, status: VerdictStatus) -> Verdict:
    return Verdict(
        call_id=call_id,
        policy_id=policy_id,
        policy_hash="hash",
        status=status,
        severity=Severity.HIGH,
        tier=1,
        confidence=1.0,
        evidence=[Evidence(span="evidence")] if status == VerdictStatus.VIOLATION else [],
    )


def test_wilson_interval_known_values() -> None:
    low, high = wilson_interval(10, 100)
    assert low == pytest.approx(0.0552, abs=1e-4)
    assert high == pytest.approx(0.1744, abs=1e-4)

    low, high = wilson_interval(0, 100)
    assert low == 0.0
    assert high == pytest.approx(0.0370, abs=1e-3)

    low, high = wilson_interval(100, 100)
    assert low == pytest.approx(0.9630, abs=1e-3)
    assert high == pytest.approx(1.0)


def test_rule_of_three() -> None:
    assert rule_of_three(100) == pytest.approx(0.03)
    assert rule_of_three(0) == 1.0


def test_precision_recall_and_coverage() -> None:
    records = [
        CallRecord(call_id="c1", input_hash="h1", status=CallStatus.AUDITED),
        CallRecord(call_id="c2", input_hash="h2", status=CallStatus.AUDITED),
        CallRecord(
            call_id="bad",
            input_hash="h3",
            status=CallStatus.INVALID_INPUT,
            reason="bad",
        ),
    ]
    verdicts = [
        _verdict("c1", "P1", VerdictStatus.VIOLATION),
        _verdict("c2", "P1", VerdictStatus.PASS),
        _verdict("c1", "P2", VerdictStatus.PASS),
        _verdict("c2", "P2", VerdictStatus.PASS),
    ]
    labels = [{"call_id": "c1", "policy_id": "P1"}]
    metrics = evaluate_run(verdicts, labels, records, ["P1", "P2"])
    assert metrics["summary"]["audited_calls"] == 2
    assert metrics["summary"]["invalid_input"] == 1
    assert metrics["summary"]["coverage"] == pytest.approx(2 / 3)
    assert metrics["per_policy"]["P1"]["precision"] == 1.0
    assert metrics["per_policy"]["P1"]["recall"] == 1.0
    assert metrics["per_policy"]["P2"]["precision"] is None or metrics["per_policy"]["P2"]["precision"] == 0.0
    text = format_table(metrics)
    assert "P1" in text
    assert "coverage=66.7%" in text
