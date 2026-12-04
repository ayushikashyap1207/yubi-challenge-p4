"""Customer-aware chunking.

Cross-call policies (MAX_ATTEMPTS) must never split one customer's calls across
chunks. The benchmark uses these chunks; the correctness test compares the whole
batch against the chunked execution for byte-identical verdicts.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from src.schema import Call


def chunk_by_customer(calls: Iterable[Call], max_calls: int) -> list[list[Call]]:
    if max_calls < 1:
        raise ValueError("max_calls must be >= 1")

    groups: dict[str, list[Call]] = defaultdict(list)
    for call in calls:
        groups[call.customer_id].append(call)

    chunks: list[list[Call]] = []
    current: list[Call] = []
    for customer_id in sorted(groups):
        group = sorted(groups[customer_id], key=lambda call: (call.started_at, call.call_id))
        if current and len(current) + len(group) > max_calls:
            chunks.append(current)
            current = []
        current.extend(group)
    if current:
        chunks.append(current)
    return chunks
