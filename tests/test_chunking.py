from src.chunking import chunk_by_customer
from src.pipeline import AuditPipeline
from src.policies import PolicyPack
from src.schema import canonical_json
from src.simulator.generate import generate_calls


def test_chunking_keeps_customers_together() -> None:
    calls, _ = generate_calls(200, seed=13)
    chunks = chunk_by_customer(calls, 40)
    assert chunks
    for chunk in chunks:
        customer_ids = {call.customer_id for call in chunk}
        for customer_id in customer_ids:
            expected = {call.call_id for call in calls if call.customer_id == customer_id}
            actual = {call.call_id for call in chunk if call.customer_id == customer_id}
            assert actual == expected


def test_whole_and_chunked_audit_are_identical(pack: PolicyPack) -> None:
    calls, _ = generate_calls(240, seed=14)
    pipeline = AuditPipeline(pack)
    whole, _ = pipeline.audit_calls(calls)

    chunked = []
    for chunk in chunk_by_customer(calls, 30):
        verdicts, _ = pipeline.audit_calls(chunk)
        chunked.extend(verdicts)

    whole_payload = canonical_json(
        [verdict.model_dump(mode="json") for verdict in sorted(
            whole, key=lambda verdict: (verdict.call_id, verdict.policy_id)
        )]
    )
    chunked_payload = canonical_json(
        [verdict.model_dump(mode="json") for verdict in sorted(
            chunked, key=lambda verdict: (verdict.call_id, verdict.policy_id)
        )]
    )
    assert whole_payload == chunked_payload
