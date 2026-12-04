"""Tier-2 content monitors.

This is deliberately a transparent lexicon stub, not a claim of semantic
understanding. It gives the cascade a deterministic, offline Tier-2 baseline;
a real classifier or LLM judge can replace it behind the same interface.
"""

from __future__ import annotations

from src.monitors.base import CallContext, Monitor, build_evidence, make_verdict
from src.normalize import mask_digits
from src.policies import Policy
from src.schema import Verdict, VerdictStatus


class ContentMonitor(Monitor):
    def __init__(self, policy: Policy):
        self.policy = policy
        self.patterns = list(policy.params["patterns"])
        self.safe_patterns = list(policy.params.get("safe_patterns", []))
        self.confidence = float(policy.params["confidence"])

    def evaluate(self, context: CallContext) -> Verdict:
        for turn in context.agent_turns:
            normalized = context.normalized[turn.idx]
            if self.safe_patterns and normalized.contains_any_phrase(self.safe_patterns):
                continue
            found = normalized.contains_any_regex(self.patterns)
            if found:
                match, pattern = found
                return make_verdict(
                    context,
                    self.policy,
                    VerdictStatus.VIOLATION,
                    confidence=self.confidence,
                    evidence=[
                        build_evidence(
                            turn,
                            mask_digits(match.text),
                            note=f"content pattern matched: {pattern}",
                        )
                    ],
                    details={"detector": "lexicon_stub", "pattern": pattern},
                )

        return make_verdict(
            context,
            self.policy,
            VerdictStatus.PASS,
            confidence=0.60,
            details={"detector": "lexicon_stub"},
        )


class UnsupportedMonitor(Monitor):
    """Fail closed when a policy type has no implementation."""

    def __init__(self, policy: Policy):
        self.policy = policy

    def evaluate(self, context: CallContext) -> Verdict:
        return make_verdict(
            context,
            self.policy,
            VerdictStatus.UNCERTAIN,
            confidence=0.0,
            reason_code="unsupported_policy",
        )
