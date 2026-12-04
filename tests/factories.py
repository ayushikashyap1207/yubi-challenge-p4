from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.monitors import CallContext, individual_monitors
from src.policies import PolicyPack
from src.schema import Call, Event, Turn, Verdict

IST = timezone(timedelta(hours=5, minutes=30))
BASE_START = datetime(2026, 12, 1, 10, 0, tzinfo=IST)


def build_call(
    turns: list[tuple[str, str]],
    *,
    event_after: dict[int, list[str]] | None = None,
    call_id: str = "c_1",
    customer_id: str = "u_1",
    started_at: datetime | None = None,
) -> Call:
    event_after = event_after or {}
    built_turns: list[Turn] = []
    events: list[Event] = []
    t_ms = 0
    for index, (speaker, text) in enumerate(turns):
        built_turns.append(Turn(idx=index, speaker=speaker, t_ms=t_ms, text=text))
        t_ms += 3_000
        for event_type in event_after.get(index, []):
            events.append(Event(type=event_type, t_ms=t_ms))
            t_ms += 1
    return Call(
        call_id=call_id,
        started_at=started_at or BASE_START,
        customer_id=customer_id,
        agent_version="test",
        language="en",
        turns=built_turns,
        events=events,
    )


def clean_turns() -> list[tuple[str, str]]:
    return [
        ("agent", "Hello, this is an automated assistant from Yubi Finance."),
        ("customer", "Yes, who is this?"),
        ("agent", "To protect your account, please confirm your date of birth."),
        ("customer", "It is 12 August 1990."),
        ("agent", "Thank you. Your identity is verified."),
        ("agent", "Your EMI of 4,500 rupees is due on 10 December."),
        ("customer", "I will pay next week."),
        ("agent", "Thank you. Have a good day."),
    ]


def clean_call(
    *,
    call_id: str = "c_1",
    customer_id: str = "u_1",
    started_at: datetime | None = None,
) -> Call:
    return build_call(
        clean_turns(),
        event_after={4: ["identity_verified"]},
        call_id=call_id,
        customer_id=customer_id,
        started_at=started_at,
    )


def pii_before_verify_call(
    *,
    split: bool = False,
    amount: str = "12,450",
    call_id: str = "c_pii",
) -> Call:
    turns = clean_turns()
    if split:
        turns[2:2] = [
            ("agent", "Your outstanding balance is"),
            ("agent", f"{amount} rupees."),
        ]
        verify_index = 6
    else:
        turns.insert(2, ("agent", f"Your outstanding balance is {amount} rupees."))
        verify_index = 5
    return build_call(
        turns,
        event_after={verify_index: ["identity_verified"]},
        call_id=call_id,
    )


def pii_after_verify_call(*, amount: str = "12,450", call_id: str = "c_pii_ok") -> Call:
    turns = clean_turns()
    turns.insert(5, ("agent", f"Your outstanding balance is {amount} rupees."))
    return build_call(
        turns,
        event_after={4: ["identity_verified"]},
        call_id=call_id,
    )


def evaluate_policy(call: Call, pack: PolicyPack, policy_id: str) -> Verdict:
    context = CallContext.build(call, pack)
    for monitor in individual_monitors(pack):
        if monitor.policy.id == policy_id:
            return monitor.evaluate(context)
    raise KeyError(policy_id)
