"""Monitor registry and evaluation helpers."""

from __future__ import annotations

from src.monitors.base import CallContext, Monitor
from src.monitors.content import ContentMonitor, UnsupportedMonitor
from src.monitors.cross_call import MaxAttemptsMonitor
from src.monitors.deterministic import (
    AIDisclosureMonitor,
    CallHoursMonitor,
    DNDRespectMonitor,
    PIIGateMonitor,
)
from src.policies import PolicyPack, PolicyType
from src.schema import Verdict


def individual_monitors(pack: PolicyPack) -> list[Monitor]:
    monitors: list[Monitor] = []
    for policy in pack.enabled():
        if policy.type == PolicyType.CROSS_CALL:
            continue
        if policy.type == PolicyType.TEMPORAL:
            if policy.id == "AI_DISCLOSURE":
                monitors.append(AIDisclosureMonitor(policy))
            elif policy.id == "PII_BEFORE_VERIFY":
                monitors.append(PIIGateMonitor(policy))
            elif policy.id == "DND_RESPECT":
                monitors.append(DNDRespectMonitor(policy))
            else:
                monitors.append(UnsupportedMonitor(policy))
        elif policy.type == PolicyType.HARD:
            if policy.id == "CALL_HOURS":
                monitors.append(CallHoursMonitor(policy))
            else:
                monitors.append(UnsupportedMonitor(policy))
        elif policy.type == PolicyType.CONTENT:
            monitors.append(ContentMonitor(policy))
        else:
            monitors.append(UnsupportedMonitor(policy))
    return monitors


def evaluate_call(context: CallContext, monitors: list[Monitor]) -> list[Verdict]:
    return [monitor.evaluate(context) for monitor in monitors]


def evaluate_cross_call(contexts: list[CallContext], pack: PolicyPack) -> list[Verdict]:
    verdicts: list[Verdict] = []
    for policy in pack.enabled():
        if policy.type != PolicyType.CROSS_CALL:
            continue
        if policy.id == "MAX_ATTEMPTS":
            verdicts.extend(MaxAttemptsMonitor(policy).evaluate_all(contexts))
        else:
            # Fail closed for unknown cross-call policies.
            for context in contexts:
                verdicts.append(
                    UnsupportedMonitor(policy).evaluate(context)
                )
    return verdicts


__all__ = [
    "CallContext",
    "Monitor",
    "evaluate_call",
    "evaluate_cross_call",
    "individual_monitors",
]
