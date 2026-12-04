"""Cross-call monitors that need customer-level aggregation."""

from __future__ import annotations

from collections import defaultdict

from src.monitors.base import CallContext, make_verdict
from src.policies import Policy
from src.schema import Evidence, Verdict, VerdictStatus
from src.timeutil import get_timezone


class MaxAttemptsMonitor:
    def __init__(self, policy: Policy):
        self.policy = policy
        self.max_attempts = int(policy.params["max_attempts"])
        self.tz = get_timezone(str(policy.params["tz"]))

    def evaluate_all(self, contexts: list[CallContext]) -> list[Verdict]:
        groups: dict[tuple[str, str], list[CallContext]] = defaultdict(list)
        for context in contexts:
            local_day = context.call.started_at.astimezone(self.tz).date().isoformat()
            groups[(context.call.customer_id, local_day)].append(context)

        verdicts: list[Verdict] = []
        for (customer_id, local_day), group in sorted(groups.items()):
            group.sort(key=lambda ctx: (ctx.call.started_at, ctx.call.call_id))
            call_ids = [ctx.call.call_id for ctx in group]
            for index, context in enumerate(group):
                attempt_number = index + 1
                if attempt_number > self.max_attempts:
                    evidence = Evidence(
                        turn_idx=None,
                        span=(
                            f"{len(group)} attempts on {local_day} for customer "
                            f"{customer_id} (max {self.max_attempts})"
                        ),
                        note="cross-call aggregation",
                    )
                    verdicts.append(
                        make_verdict(
                            context,
                            self.policy,
                            VerdictStatus.VIOLATION,
                            confidence=1.0,
                            evidence=[evidence],
                            details={
                                "attempt_number": attempt_number,
                                "max_attempts": self.max_attempts,
                                "customer_id": customer_id,
                                "local_day": local_day,
                                "call_ids": call_ids,
                            },
                        )
                    )
                else:
                    verdicts.append(
                        make_verdict(
                            context,
                            self.policy,
                            VerdictStatus.PASS,
                            confidence=1.0,
                            details={
                                "attempt_number": attempt_number,
                                "max_attempts": self.max_attempts,
                                "customer_id": customer_id,
                                "local_day": local_day,
                                "call_ids": call_ids,
                            },
                        )
                    )
        return verdicts
