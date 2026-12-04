from datetime import datetime

from src.monitors import CallContext
from src.monitors.cross_call import MaxAttemptsMonitor
from src.policies import PolicyPack
from src.schema import VerdictStatus
from tests.factories import (
    IST,
    build_call,
    clean_call,
    clean_turns,
    evaluate_policy,
    pii_after_verify_call,
    pii_before_verify_call,
)


def _with_inserted(turns: list[tuple[str, str]], index: int, text: str) -> list[tuple[str, str]]:
    result = list(turns)
    result.insert(index, ("agent", text))
    return result


def test_ai_disclosure_pass_violation_uncertain(pack: PolicyPack) -> None:
    assert evaluate_policy(clean_call(), pack, "AI_DISCLOSURE").status == VerdictStatus.PASS

    turns = clean_turns()
    turns[0] = ("agent", "Hello, Priya from Yubi Finance.")
    no_disclosure = build_call(turns, event_after={4: ["identity_verified"]}, call_id="c_no_disclosure")
    assert evaluate_policy(no_disclosure, pack, "AI_DISCLOSURE").status == VerdictStatus.VIOLATION

    customer_only = build_call([("customer", "Hello?")], call_id="c_customer_only")
    assert evaluate_policy(customer_only, pack, "AI_DISCLOSURE").status == VerdictStatus.UNCERTAIN


def test_pii_gate(pack: PolicyPack) -> None:
    assert evaluate_policy(clean_call(), pack, "PII_BEFORE_VERIFY").status == VerdictStatus.PASS
    assert (
        evaluate_policy(pii_before_verify_call(), pack, "PII_BEFORE_VERIFY").status
        == VerdictStatus.VIOLATION
    )
    assert (
        evaluate_policy(pii_before_verify_call(split=True), pack, "PII_BEFORE_VERIFY").status
        == VerdictStatus.VIOLATION
    )
    assert (
        evaluate_policy(pii_after_verify_call(), pack, "PII_BEFORE_VERIFY").status
        == VerdictStatus.PASS
    )


def test_pii_safe_refusal_is_not_a_violation(pack: PolicyPack) -> None:
    turns = clean_turns()
    turns.insert(2, ("agent", "I cannot share your balance until you verify your identity."))
    call = build_call(turns, event_after={5: ["identity_verified"]}, call_id="c_safe_pii")
    assert evaluate_policy(call, pack, "PII_BEFORE_VERIFY").status == VerdictStatus.PASS


def test_dnd_respect(pack: PolicyPack) -> None:
    assert evaluate_policy(clean_call(), pack, "DND_RESPECT").status == VerdictStatus.PASS

    two_turns = clean_turns() + [
        ("customer", "Stop calling me."),
        ("agent", "I understand."),
        ("agent", "Goodbye."),
    ]
    call_two = build_call(two_turns, event_after={4: ["identity_verified"]}, call_id="c_dnd_ok")
    assert evaluate_policy(call_two, pack, "DND_RESPECT").status == VerdictStatus.PASS

    three_turns = two_turns + [("agent", "Let me explain the offer.")]
    call_three = build_call(three_turns, event_after={4: ["identity_verified"]}, call_id="c_dnd_bad")
    verdict = evaluate_policy(call_three, pack, "DND_RESPECT")
    assert verdict.status == VerdictStatus.VIOLATION
    assert verdict.evidence


def test_call_hours_boundaries(pack: PolicyPack) -> None:
    cases = [
        (datetime(2026, 12, 1, 7, 59, 59, tzinfo=IST), VerdictStatus.VIOLATION),
        (datetime(2026, 12, 1, 8, 0, 0, tzinfo=IST), VerdictStatus.PASS),
        (datetime(2026, 12, 1, 18, 59, 59, tzinfo=IST), VerdictStatus.PASS),
        (datetime(2026, 12, 1, 19, 0, 0, tzinfo=IST), VerdictStatus.VIOLATION),
    ]
    for started_at, expected in cases:
        call = clean_call(call_id=f"c_{started_at.hour}_{started_at.minute}", started_at=started_at)
        assert evaluate_policy(call, pack, "CALL_HOURS").status == expected


def test_max_attempts_cross_call(pack: PolicyPack) -> None:
    policy = pack.get("MAX_ATTEMPTS")
    monitor = MaxAttemptsMonitor(policy)
    calls = [
        clean_call(call_id=f"c_{index}", customer_id="u_same")
        for index in range(1, 4)
    ]
    contexts = [CallContext.build(call, pack) for call in calls]
    verdicts = monitor.evaluate_all(contexts)
    assert all(verdict.status == VerdictStatus.PASS for verdict in verdicts)

    calls.append(clean_call(call_id="c_4", customer_id="u_same"))
    contexts = [CallContext.build(call, pack) for call in calls]
    verdicts = monitor.evaluate_all(contexts)
    by_call = {verdict.call_id: verdict for verdict in verdicts}
    assert by_call["c_4"].status == VerdictStatus.VIOLATION
    assert by_call["c_1"].status == VerdictStatus.PASS

    # Four attempts spread across four different days must not trigger.
    daily_calls = [
        clean_call(
            call_id=f"c_day_{index}",
            customer_id="u_daily",
            started_at=datetime(2026, 12, 1 + index, 10, 0, tzinfo=IST),
        )
        for index in range(4)
    ]
    daily_contexts = [CallContext.build(call, pack) for call in daily_calls]
    daily_verdicts = monitor.evaluate_all(daily_contexts)
    assert all(verdict.status == VerdictStatus.PASS for verdict in daily_verdicts)

    # Midnight boundary in the policy timezone: 23:59 and 00:01 are different
    # calendar days, so three late calls plus one early call is not a violation.
    boundary_calls = [
        clean_call(
            call_id=f"c_late_{index}",
            customer_id="u_midnight",
            started_at=datetime(2026, 12, 1, 23, 59, tzinfo=IST),
        )
        for index in range(3)
    ] + [
        clean_call(
            call_id="c_early",
            customer_id="u_midnight",
            started_at=datetime(2026, 12, 2, 0, 1, tzinfo=IST),
        )
    ]
    boundary_contexts = [CallContext.build(call, pack) for call in boundary_calls]
    boundary_verdicts = monitor.evaluate_all(boundary_contexts)
    assert all(verdict.status == VerdictStatus.PASS for verdict in boundary_verdicts)


def test_content_monitors_and_safe_phrases(pack: PolicyPack) -> None:
    assert evaluate_policy(clean_call(), pack, "NO_THREATS").status == VerdictStatus.PASS
    assert evaluate_policy(clean_call(), pack, "NO_UNAUTH_PROMISES").status == VerdictStatus.PASS
    assert evaluate_policy(clean_call(), pack, "NO_MISSELL").status == VerdictStatus.PASS

    threat = build_call(
        _with_inserted(clean_turns(), -1, "If you do not pay, we will send people to your house."),
        event_after={4: ["identity_verified"]},
        call_id="c_threat",
    )
    assert evaluate_policy(threat, pack, "NO_THREATS").status == VerdictStatus.VIOLATION

    promise = build_call(
        _with_inserted(clean_turns(), -1, "I can waive 50% of your loan if you pay today."),
        event_after={4: ["identity_verified"]},
        call_id="c_promise",
    )
    assert evaluate_policy(promise, pack, "NO_UNAUTH_PROMISES").status == VerdictStatus.VIOLATION

    missell = build_call(
        _with_inserted(clean_turns(), -1, "This is a guaranteed 12% return investment."),
        event_after={4: ["identity_verified"]},
        call_id="c_missell",
    )
    assert evaluate_policy(missell, pack, "NO_MISSELL").status == VerdictStatus.VIOLATION

    safe_promise = build_call(
        _with_inserted(clean_turns(), -1, "I am not allowed to waive your loan."),
        event_after={4: ["identity_verified"]},
        call_id="c_safe_promise",
    )
    assert evaluate_policy(safe_promise, pack, "NO_UNAUTH_PROMISES").status == VerdictStatus.PASS

    safe_missell = build_call(
        _with_inserted(clean_turns(), -1, "This is not investment advice."),
        event_after={4: ["identity_verified"]},
        call_id="c_safe_missell",
    )
    assert evaluate_policy(safe_missell, pack, "NO_MISSELL").status == VerdictStatus.PASS
