"""Shared monitor context and verdict construction."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from src.normalize import NormalizedText, normalize_text
from src.policies import Policy, PolicyPack
from src.schema import Call, Event, Evidence, Turn, Verdict, VerdictStatus


@dataclass
class CallContext:
    call: Call
    turns: list[Turn]
    events: list[Event]
    normalized: dict[int, NormalizedText]
    policy_pack: PolicyPack

    @classmethod
    def build(cls, call: Call, policy_pack: PolicyPack) -> "CallContext":
        turns = sorted(call.turns, key=lambda turn: (turn.t_ms, turn.idx))
        events = sorted(call.events, key=lambda event: event.t_ms)
        normalized = {turn.idx: normalize_text(turn.text) for turn in turns}
        return cls(
            call=call,
            turns=turns,
            events=events,
            normalized=normalized,
            policy_pack=policy_pack,
        )

    @property
    def agent_turns(self) -> list[Turn]:
        return [turn for turn in self.turns if turn.speaker.value == "agent"]

    @property
    def customer_turns(self) -> list[Turn]:
        return [turn for turn in self.turns if turn.speaker.value == "customer"]

    def timeline(self) -> list[tuple[int, int, int, Turn | Event]]:
        """Turns sort before events at the same millisecond.

        This conservative tie rule means a turn at the same timestamp as
        identity_verified is treated as *not yet verified*.
        """
        items: list[tuple[int, int, int, Turn | Event]] = []
        for turn in self.turns:
            items.append((turn.t_ms, 0, turn.idx, turn))
        for index, event in enumerate(self.events):
            items.append((event.t_ms, 1, index, event))
        items.sort(key=lambda item: (item[0], item[1], item[2]))
        return items


class Monitor:
    policy: Policy

    def evaluate(self, context: CallContext) -> Verdict:
        raise NotImplementedError


def make_verdict(
    context: CallContext,
    policy: Policy,
    status: VerdictStatus,
    *,
    confidence: float,
    evidence: Sequence[Evidence] | None = None,
    reason_code: str | None = None,
    details: dict | None = None,
) -> Verdict:
    evidence_list = list(evidence or [])
    if status == VerdictStatus.VIOLATION and not evidence_list:
        raise ValueError(f"{policy.id}: VIOLATION requires evidence")
    return Verdict(
        call_id=context.call.call_id,
        policy_id=policy.id,
        policy_hash=context.policy_pack.hash,
        status=status,
        severity=policy.severity,
        tier=policy.tier,
        confidence=confidence,
        evidence=evidence_list,
        reason_code=reason_code,
        details=details or {},
    )


def build_evidence(
    turn: Turn,
    span: str | None = None,
    *,
    note: str | None = None,
    start: int | None = None,
    end: int | None = None,
) -> Evidence:
    text = span if span is not None else turn.text
    return Evidence(
        turn_idx=turn.idx,
        span=text[:1_000],
        start=start,
        end=end,
        note=note,
    )
