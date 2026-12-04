"""Ingest -> validate -> cascade -> verdict store -> audit chain."""

from __future__ import annotations

import hashlib
import json
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable

from src.monitors import (
    CallContext,
    evaluate_call,
    evaluate_cross_call,
    individual_monitors,
)
from src.policies import PolicyPack
from src.schema import Call, CallRecord, CallStatus, Verdict, stable_hash
from src.store.sqlite_store import SQLiteStore


@dataclass
class RunResult:
    policy_pack: PolicyPack
    verdicts: list[Verdict] = field(default_factory=list)
    call_records: list[CallRecord] = field(default_factory=list)
    stats: dict[str, int | str] = field(default_factory=dict)
    timings_ms: list[float] = field(default_factory=list)


class AuditPipeline:
    def __init__(self, policy_pack: PolicyPack, store: SQLiteStore | None = None):
        self.policy_pack = policy_pack
        self.store = store
        self.monitors = individual_monitors(policy_pack)

    def audit_calls(self, calls: Iterable[Call]) -> tuple[list[Verdict], list[float]]:
        ordered = sorted(calls, key=lambda call: call.call_id)
        contexts = [CallContext.build(call, self.policy_pack) for call in ordered]
        verdicts: list[Verdict] = []
        timings_ms: list[float] = []

        for context in contexts:
            started = time.perf_counter()
            verdicts.extend(evaluate_call(context, self.monitors))
            timings_ms.append((time.perf_counter() - started) * 1000.0)

        verdicts.extend(evaluate_cross_call(contexts, self.policy_pack))
        verdicts.sort(key=lambda verdict: (verdict.call_id, verdict.policy_id))
        return verdicts, timings_ms

    def audit_records(self, raw_records: Iterable[tuple[int, str]]) -> RunResult:
        valid: dict[str, Call] = {}
        hashes: dict[str, str] = {}
        conflicts: set[str] = set()
        invalid_records: list[CallRecord] = []
        duplicate_lines = 0
        total_lines = 0

        for line_number, raw in raw_records:
            total_lines += 1
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                invalid_records.append(
                    CallRecord(
                        call_id=f"invalid_line_{line_number}",
                        input_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                        status=CallStatus.INVALID_INPUT,
                        reason=f"invalid JSON on line {line_number}: {exc}",
                    )
                )
                continue

            if not isinstance(payload, dict):
                invalid_records.append(
                    CallRecord(
                        call_id=f"invalid_line_{line_number}",
                        input_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                        status=CallStatus.INVALID_INPUT,
                        reason=f"line {line_number} is not a JSON object",
                    )
                )
                continue

            hinted_id = payload.get("call_id")
            try:
                call = Call.model_validate(payload)
            except Exception as exc:  # pydantic ValidationError and related
                call_id = (
                    str(hinted_id)
                    if isinstance(hinted_id, str) and hinted_id.strip()
                    else f"invalid_line_{line_number}"
                )
                if call_id in valid:
                    conflicts.add(call_id)
                else:
                    invalid_records.append(
                        CallRecord(
                            call_id=call_id,
                            input_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                            status=CallStatus.INVALID_INPUT,
                            reason=str(exc)[:900],
                        )
                    )
                continue

            input_hash = stable_hash(call)
            if call.call_id in valid:
                if hashes[call.call_id] != input_hash:
                    conflicts.add(call.call_id)
                else:
                    duplicate_lines += 1
                continue
            if call.call_id in conflicts:
                continue
            valid[call.call_id] = call
            hashes[call.call_id] = input_hash

        conflict_records: list[CallRecord] = []
        for call_id in sorted(conflicts):
            if call_id in valid:
                call = valid.pop(call_id)
                conflict_records.append(
                    CallRecord(
                        call_id=call_id,
                        input_hash=hashes[call_id],
                        status=CallStatus.CONFLICT,
                        reason="duplicate call_id with different input content",
                        started_at=call.started_at,
                        customer_id=call.customer_id,
                    )
                )

        valid_records = [
            CallRecord(
                call_id=call.call_id,
                input_hash=hashes[call.call_id],
                status=CallStatus.AUDITED,
                started_at=call.started_at,
                customer_id=call.customer_id,
            )
            for call in sorted(valid.values(), key=lambda item: item.call_id)
        ]

        # Deduplicate invalid lines by (call_id, hash) for deterministic counts.
        deduped_invalid: list[CallRecord] = []
        seen_invalid: set[tuple[str, str]] = set()
        for record in invalid_records:
            key = (record.call_id, record.input_hash)
            if key in seen_invalid:
                continue
            seen_invalid.add(key)
            deduped_invalid.append(record)

        all_records = valid_records + conflict_records + deduped_invalid
        all_records.sort(key=lambda record: (record.status.value, record.call_id))

        to_audit: list[Call] = []
        new_count = 0
        duplicate_count = duplicate_lines
        conflict_count = len(conflict_records)
        invalid_count = len(deduped_invalid)

        if self.store is not None:
            for record in all_records:
                status = self.store.register_call(record)
                if record.status == CallStatus.AUDITED:
                    if status == "new":
                        to_audit.append(valid[record.call_id])
                        new_count += 1
                    elif status == "duplicate":
                        duplicate_count += 1
                    else:
                        conflict_count += 1
                elif record.status == CallStatus.INVALID_INPUT:
                    if status == "conflict":
                        conflict_count += 1
        else:
            to_audit = list(valid.values())
            new_count = len(to_audit)

        verdicts, timings_ms = self.audit_calls(to_audit)

        if self.store is not None:
            grouped: dict[str, list[Verdict]] = defaultdict(list)
            for verdict in verdicts:
                grouped[verdict.call_id].append(verdict)
            for call_id, call_verdicts in sorted(grouped.items()):
                ordered_verdicts = sorted(call_verdicts, key=lambda item: item.policy_id)
                self.store.upsert_verdicts(ordered_verdicts)
                self.store.append_audit(call_id, ordered_verdicts)

        stats: dict[str, int | str] = {
            "total_input_lines": total_lines,
            "unique_calls": len(valid_records) + len(conflict_records),
            "valid_calls": len(valid_records),
            "audited_new": new_count,
            "duplicate_lines": duplicate_count,
            "conflicts": conflict_count,
            "invalid_input": invalid_count,
            "policy_hash": self.policy_pack.hash,
            "policy_version": self.policy_pack.version,
            "verdicts_new": len(verdicts),
        }
        if self.store is not None:
            stats.update(self.store.counts())
            stats["audit_chain_valid"] = self.store.verify_chain()

        return RunResult(
            policy_pack=self.policy_pack,
            verdicts=verdicts,
            call_records=all_records,
            stats=stats,
            timings_ms=timings_ms,
        )
