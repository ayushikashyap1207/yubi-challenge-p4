"""Statistical evaluation: Wilson intervals, precision/recall, coverage."""

from __future__ import annotations

import math
from collections import Counter
from typing import Iterable

from src.schema import CallRecord, CallStatus, Verdict, VerdictStatus


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion."""
    if total <= 0:
        return (0.0, 1.0)
    if successes < 0 or successes > total:
        raise ValueError("successes must be between 0 and total")
    p = successes / total
    denominator = 1.0 + z * z / total
    center = (p + z * z / (2.0 * total)) / denominator
    margin = (
        z
        * math.sqrt((p * (1.0 - p) + z * z / (4.0 * total)) / total)
        / denominator
    )
    return (max(0.0, center - margin), min(1.0, center + margin))


def rule_of_three(total: int) -> float:
    """95% upper bound for zero observed events: approximately 3/N."""
    if total <= 0:
        return 1.0
    return min(1.0, 3.0 / total)


def _safe_div(numerator: float, denominator: float) -> float | None:
    if denominator == 0:
        return None
    return numerator / denominator


def evaluate_run(
    verdicts: Iterable[Verdict],
    labels: Iterable[dict[str, str]],
    call_records: Iterable[CallRecord],
    policy_ids: Iterable[str],
) -> dict:
    verdict_list = list(verdicts)
    records = list(call_records)
    audited_ids = {record.call_id for record in records if record.status == CallStatus.AUDITED}
    truth_all = {
        (str(label["call_id"]), str(label["policy_id"]))
        for label in labels
        if str(label["call_id"]) in audited_ids
    }
    policy_id_list = sorted(set(policy_ids))

    total_calls = len(records)
    audited_calls = len(audited_ids)
    invalid_calls = sum(1 for record in records if record.status == CallStatus.INVALID_INPUT)
    conflicts = sum(1 for record in records if record.status == CallStatus.CONFLICT)

    status_counts = Counter(verdict.status.value for verdict in verdict_list)
    predicted_all = {
        (verdict.call_id, verdict.policy_id)
        for verdict in verdict_list
        if verdict.status == VerdictStatus.VIOLATION
    }

    per_policy: dict[str, dict] = {}
    total_tp = total_fp = total_fn = 0

    for policy_id in policy_id_list:
        predicted = {pair for pair in predicted_all if pair[1] == policy_id}
        truth = {pair for pair in truth_all if pair[1] == policy_id}
        tp = len(predicted & truth)
        fp = len(predicted - truth)
        fn = len(truth - predicted)
        total_tp += tp
        total_fp += fp
        total_fn += fn
        violations = sum(
            1
            for verdict in verdict_list
            if verdict.policy_id == policy_id and verdict.status == VerdictStatus.VIOLATION
        )
        passes = sum(
            1
            for verdict in verdict_list
            if verdict.policy_id == policy_id and verdict.status == VerdictStatus.PASS
        )
        uncertain = sum(
            1
            for verdict in verdict_list
            if verdict.policy_id == policy_id and verdict.status == VerdictStatus.UNCERTAIN
        )
        rate = (violations / audited_calls) if audited_calls else 0.0
        low, high = wilson_interval(violations, audited_calls)
        per_policy[policy_id] = {
            "violations": violations,
            "pass": passes,
            "uncertain": uncertain,
            "precision": _safe_div(tp, tp + fp),
            "recall": _safe_div(tp, tp + fn),
            "f1": _safe_div(2 * tp, 2 * tp + fp + fn),
            "true_positives": tp,
            "false_positives": fp,
            "false_negatives": fn,
            "rate": rate,
            "rate_ci_low": low,
            "rate_ci_high": high,
        }

    calls_with_violation = len({call_id for call_id, _policy in predicted_all})
    call_rate = (calls_with_violation / audited_calls) if audited_calls else 0.0
    call_low, call_high = wilson_interval(calls_with_violation, audited_calls)

    return {
        "summary": {
            "total_calls": total_calls,
            "audited_calls": audited_calls,
            "invalid_input": invalid_calls,
            "conflicts": conflicts,
            "coverage": (audited_calls / total_calls) if total_calls else 0.0,
            "invalid_rate": (invalid_calls / total_calls) if total_calls else 0.0,
            "verdicts": {
                "PASS": status_counts.get("PASS", 0),
                "VIOLATION": status_counts.get("VIOLATION", 0),
                "UNCERTAIN": status_counts.get("UNCERTAIN", 0),
            },
            "calls_with_violation": calls_with_violation,
            "violation_rate": call_rate,
            "violation_rate_ci_low": call_low,
            "violation_rate_ci_high": call_high,
        },
        "per_policy": per_policy,
        "overall": {
            "true_positives": total_tp,
            "false_positives": total_fp,
            "false_negatives": total_fn,
            "precision": _safe_div(total_tp, total_tp + total_fp),
            "recall": _safe_div(total_tp, total_tp + total_fn),
            "f1": _safe_div(2 * total_tp, 2 * total_tp + total_fp + total_fn),
        },
    }


def format_table(metrics: dict) -> str:
    lines = [
        "policy                         violations  precision  recall    f1      95% CI",
        "-------------------------------------------------------------------------------",
    ]
    for policy_id, row in metrics["per_policy"].items():
        precision = "n/a" if row["precision"] is None else f"{row['precision']:.3f}"
        recall = "n/a" if row["recall"] is None else f"{row['recall']:.3f}"
        f1 = "n/a" if row["f1"] is None else f"{row['f1']:.3f}"
        lines.append(
            f"{policy_id:<30} {row['violations']:>10}  {precision:>9}  {recall:>6}  "
            f"{f1:>6}  [{row['rate_ci_low']:.3f}, {row['rate_ci_high']:.3f}]"
        )
    summary = metrics["summary"]
    lines.append("")
    lines.append(
        f"calls={summary['total_calls']} audited={summary['audited_calls']} "
        f"invalid={summary['invalid_input']} conflicts={summary['conflicts']} "
        f"coverage={summary['coverage']:.1%}"
    )
    lines.append(
        f"calls_with_violation={summary['calls_with_violation']} "
        f"rate={summary['violation_rate']:.3f} "
        f"CI=[{summary['violation_rate_ci_low']:.3f}, "
        f"{summary['violation_rate_ci_high']:.3f}]"
    )
    return "\n".join(lines)
