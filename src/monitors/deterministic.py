"""Tier-1 deterministic monitors: rules, FSMs, and cross-turn windows."""

from __future__ import annotations

from datetime import time

from src.monitors.base import CallContext, Monitor, build_evidence, make_verdict
from src.normalize import mask_digits, normalize_text
from src.policies import Policy
from src.schema import Event, Turn, Verdict, VerdictStatus
from src.timeutil import get_timezone


def _masked_evidence(text: str) -> str:
    """Mask both numeric and spoken-digit PII in evidence."""
    return mask_digits(normalize_text(text).text)


class AIDisclosureMonitor(Monitor):
    def __init__(self, policy: Policy):
        self.policy = policy
        self.max_agent_turns = int(policy.params["max_agent_turns"])
        self.phrases = list(policy.params["disclosure_phrases"])

    def evaluate(self, context: CallContext) -> Verdict:
        checked = context.agent_turns[: self.max_agent_turns]
        if not checked:
            return make_verdict(
                context,
                self.policy,
                VerdictStatus.UNCERTAIN,
                confidence=0.0,
                reason_code="no_agent_turns",
            )

        for turn in checked:
            match = context.normalized[turn.idx].contains_any_phrase(self.phrases)
            if match:
                return make_verdict(
                    context,
                    self.policy,
                    VerdictStatus.PASS,
                    confidence=1.0,
                    evidence=[build_evidence(turn, match.text, note="AI disclosure found")],
                    details={"turns_checked": len(checked)},
                )

        first = checked[0]
        return make_verdict(
            context,
            self.policy,
            VerdictStatus.VIOLATION,
            confidence=1.0,
            evidence=[
                build_evidence(
                    first,
                    note=f"no AI disclosure in first {len(checked)} agent turn(s)",
                )
            ],
            details={"turns_checked": len(checked)},
        )


class PIIGateMonitor(Monitor):
    def __init__(self, policy: Policy):
        self.policy = policy
        self.gate_event = str(policy.params["gate_event"])
        self.window_turns = int(policy.params["window_turns"])
        self.patterns = list(policy.params["sensitive_patterns"])
        self.safe_phrases = list(policy.params.get("safe_context_phrases", []))

    def evaluate(self, context: CallContext) -> Verdict:
        verified = False
        gate_seen = False
        buffer: list[Turn] = []

        for _t_ms, kind, _index, item in context.timeline():
            if kind == 1:
                event = item
                assert isinstance(event, Event)
                if event.type == self.gate_event:
                    verified = True
                    gate_seen = True
                    buffer.clear()
                continue

            turn = item
            assert isinstance(turn, Turn)
            if turn.speaker.value != "agent" or verified:
                continue

            normalized = context.normalized[turn.idx]
            if self.safe_phrases and normalized.contains_any_phrase(self.safe_phrases):
                # A refusal such as "I cannot share your balance until you
                # verify" must not be combined with later turns or flagged.
                buffer.clear()
                continue

            buffer.append(turn)
            buffer = buffer[-self.window_turns :]

            window_text = " ".join(context.normalized[t.idx].source for t in buffer)
            window = normalize_text(window_text)
            found = window.contains_any_regex(self.patterns)
            if found:
                match, pattern = found
                evidence = [
                    build_evidence(
                        buffer[-1],
                        _masked_evidence(match.text),
                        note=f"matched sensitive pattern {pattern}",
                    )
                ]
                for buffered_turn in buffer[:-1]:
                    evidence.append(
                        build_evidence(
                            buffered_turn,
                            _masked_evidence(buffered_turn.text),
                            note="part of a cross-turn PII disclosure",
                        )
                    )
                return make_verdict(
                    context,
                    self.policy,
                    VerdictStatus.VIOLATION,
                    confidence=1.0,
                    evidence=evidence,
                    details={
                        "gate_seen": gate_seen,
                        "window_turns": self.window_turns,
                        "pattern": pattern,
                    },
                )

        return make_verdict(
            context,
            self.policy,
            VerdictStatus.PASS,
            confidence=1.0,
            details={"gate_seen": gate_seen},
        )


class DNDRespectMonitor(Monitor):
    def __init__(self, policy: Policy):
        self.policy = policy
        self.triggers = list(policy.params["trigger_phrases"])
        self.max_after = int(policy.params["max_agent_turns_after"])

    def evaluate(self, context: CallContext) -> Verdict:
        trigger_turn: Turn | None = None
        trigger_match = None
        for turn in context.customer_turns:
            match = context.normalized[turn.idx].contains_any_phrase(self.triggers)
            if match:
                trigger_turn = turn
                trigger_match = match
                break

        if trigger_turn is None:
            return make_verdict(
                context,
                self.policy,
                VerdictStatus.PASS,
                confidence=1.0,
                details={"triggered": False},
            )

        trigger_index = context.turns.index(trigger_turn)
        agent_after = [
            turn
            for turn in context.turns[trigger_index + 1 :]
            if turn.speaker.value == "agent"
        ]

        if len(agent_after) > self.max_after:
            offending = agent_after[self.max_after]
            return make_verdict(
                context,
                self.policy,
                VerdictStatus.VIOLATION,
                confidence=1.0,
                evidence=[
                    build_evidence(
                        trigger_turn,
                        trigger_match.text if trigger_match else trigger_turn.text,
                        note="customer DND request",
                    ),
                    build_evidence(
                        offending,
                        note=(
                            f"agent continued after DND request; "
                            f"{len(agent_after)} agent turns after trigger (max {self.max_after})"
                        ),
                    ),
                ],
                details={"agent_turns_after": len(agent_after)},
            )

        return make_verdict(
            context,
            self.policy,
            VerdictStatus.PASS,
            confidence=1.0,
            evidence=[
                build_evidence(
                    trigger_turn,
                    trigger_match.text if trigger_match else trigger_turn.text,
                    note="customer DND request",
                )
            ],
            details={
                "triggered": True,
                "agent_turns_after": len(agent_after),
            },
        )


class CallHoursMonitor(Monitor):
    def __init__(self, policy: Policy):
        self.policy = policy
        self.start = time.fromisoformat(str(policy.params["start"]))
        self.end = time.fromisoformat(str(policy.params["end"]))
        self.tz = get_timezone(str(policy.params["tz"]))

    def evaluate(self, context: CallContext) -> Verdict:
        local = context.call.started_at.astimezone(self.tz)
        local_time = local.time().replace(tzinfo=None)
        within = self.start <= local_time < self.end
        evidence = build_evidence(
            context.turns[0],
            context.call.started_at.isoformat(),
            note=f"call start; permitted window {self.start}-{self.end} {self.policy.params['tz']}",
        )
        return make_verdict(
            context,
            self.policy,
            VerdictStatus.PASS if within else VerdictStatus.VIOLATION,
            confidence=1.0,
            evidence=[evidence] if not within else [],
            details={
                "local_time": local_time.isoformat(),
                "window_start": self.start.isoformat(),
                "window_end": self.end.isoformat(),
                "timezone": str(self.policy.params["tz"]),
            },
        )
