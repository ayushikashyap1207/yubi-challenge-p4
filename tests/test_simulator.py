from src.pipeline import AuditPipeline
from src.policies import PolicyPack
from src.schema import canonical_json
from src.simulator.generate import POLICY_IDS, generate_calls, write_dataset
from src.stats import evaluate_run


def test_generator_covers_every_policy_and_is_deterministic() -> None:
    first_calls, first_labels = generate_calls(200, seed=5)
    second_calls, second_labels = generate_calls(200, seed=5)
    assert canonical_json([call.model_dump(mode="json") for call in first_calls]) == canonical_json(
        [call.model_dump(mode="json") for call in second_calls]
    )
    assert first_labels == second_labels
    assert {label["policy_id"] for label in first_labels} == set(POLICY_IDS)
    assert len(first_calls) >= 200


def test_labels_reference_generated_calls_without_duplicates() -> None:
    calls, labels = generate_calls(80, seed=6)
    call_ids = {call.call_id for call in calls}
    label_pairs = {(label["call_id"], label["policy_id"]) for label in labels}
    assert len(label_pairs) == len(labels)
    assert {label["call_id"] for label in labels}.issubset(call_ids)
    assert all(call.metadata.get("generator") in {"dev", "heldout"} for call in calls)


def test_heldout_generator_recall(pack: PolicyPack) -> None:
    calls, labels = generate_calls(250, seed=31, heldout=True)
    result = AuditPipeline(pack).audit_records(
        [(index, canonical_json(call)) for index, call in enumerate(calls, start=1)]
    )
    metrics = evaluate_run(result.verdicts, labels, result.call_records, pack.ids())
    for policy_id, row in metrics["per_policy"].items():
        assert row["recall"] is not None, policy_id
        assert row["recall"] >= 0.8, (policy_id, row)


def test_write_dataset(tmp_path) -> None:
    calls, labels = generate_calls(20, seed=8)
    calls_path, labels_path = write_dataset(tmp_path / "sample", calls, labels)
    assert calls_path.exists()
    assert labels_path.exists()
    assert sum(1 for _ in calls_path.open()) == len(calls)
