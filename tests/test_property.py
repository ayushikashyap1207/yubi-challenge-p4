from hypothesis import given, settings
from hypothesis import strategies as st

from src.policies import PolicyPack
from src.schema import VerdictStatus
from tests.factories import (
    build_call,
    clean_turns,
    evaluate_policy,
    pii_after_verify_call,
    pii_before_verify_call,
)


@settings(max_examples=25, deadline=None)
@given(amount=st.integers(min_value=1_000, max_value=999_999))
def test_pii_is_flagged_before_verification_and_not_after(pack: PolicyPack, amount: int) -> None:
    before = pii_before_verify_call(amount=f"{amount:,}")
    after = pii_after_verify_call(amount=f"{amount:,}")
    assert evaluate_policy(before, pack, "PII_BEFORE_VERIFY").status == VerdictStatus.VIOLATION
    assert evaluate_policy(after, pack, "PII_BEFORE_VERIFY").status == VerdictStatus.PASS


@settings(max_examples=20, deadline=None)
@given(amount=st.integers(min_value=1_000, max_value=999_999))
def test_metamorphic_inject_then_remove_pii(pack: PolicyPack, amount: int) -> None:
    turns = clean_turns()
    turns.insert(2, ("agent", f"Your outstanding balance is {amount:,} rupees."))
    injected = build_call(
        turns,
        event_after={5: ["identity_verified"]},
        call_id="c_injected",
    )
    assert evaluate_policy(injected, pack, "PII_BEFORE_VERIFY").status == VerdictStatus.VIOLATION

    clean = build_call(
        clean_turns(),
        event_after={4: ["identity_verified"]},
        call_id="c_clean",
    )
    assert evaluate_policy(clean, pack, "PII_BEFORE_VERIFY").status == VerdictStatus.PASS
