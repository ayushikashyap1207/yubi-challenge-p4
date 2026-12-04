"""Command-line entry points for demo, audit, benchmark, and verification."""

from __future__ import annotations

import argparse
import json
import platform
import resource
import statistics
import sys
import time
from pathlib import Path

from src.ingest.loader import read_jsonl, read_labels
from src.pipeline import AuditPipeline
from src.policies import PolicyPack
from src.report import render_report
from src.schema import CallRecord
from src.simulator.generate import generate_calls, write_dataset
from src.stats import evaluate_run, format_table
from src.store.sqlite_store import SQLiteStore

ROOT = Path(__file__).resolve().parents[1]
POLICY_DIR = ROOT / "policies"


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((percentile / 100.0) * (len(ordered) - 1)))))
    return ordered[index]


def _environment(calls: int, seed: int) -> dict:
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "calls": calls,
        "seed": seed,
    }


def _store_records(store: SQLiteStore) -> list[CallRecord]:
    return [CallRecord.model_validate(row) for row in store.fetch_calls()]


def _run_metrics(
    verdicts,
    labels,
    records: list[CallRecord],
    pack: PolicyPack,
) -> dict:
    return evaluate_run(verdicts, labels, records, pack.ids())


def _write_metrics(path: Path, metrics: dict, stats: dict, timings_ms: list[float], calls: int, seed: int) -> None:
    payload = {
        "metrics": metrics,
        "stats": stats,
        "latency_ms": {
            "p50": _percentile(timings_ms, 50),
            "p95": _percentile(timings_ms, 95),
            "p99": _percentile(timings_ms, 99),
            "mean": statistics.fmean(timings_ms) if timings_ms else 0.0,
            "samples": len(timings_ms),
        },
        "environment": _environment(calls, seed),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def _print_run_summary(result, metrics: dict, out: Path) -> None:
    print(format_table(metrics))
    print("")
    print("run stats:")
    for key in sorted(result.stats):
        print(f"  {key}: {result.stats[key]}")
    print("")
    print(f"report: {out / 'report.html'}")
    print(f"metrics: {out / 'metrics.json'}")


def cmd_demo(args: argparse.Namespace) -> int:
    pack = PolicyPack.load(POLICY_DIR)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    db_path = Path(args.db) if args.db else out / "audit.db"
    if args.reset and db_path.exists():
        db_path.unlink()
    if args.reset and (out / "report.html").exists():
        (out / "report.html").unlink()

    calls, labels = generate_calls(args.calls, seed=args.seed, heldout=args.heldout)
    calls_path, labels_path = write_dataset(out / "input", calls, labels)
    print(f"generated {len(calls)} calls ({len(labels)} labeled violations) in {out / 'input'}")

    store = SQLiteStore(db_path)
    try:
        pipeline = AuditPipeline(pack, store)
        result = pipeline.audit_records(read_jsonl(calls_path))
        verdicts = store.fetch_verdicts()
        records = _store_records(store)
        metrics = _run_metrics(verdicts, labels, records, pack)
        result.stats["audit_chain_valid"] = store.verify_chain()
        render_report(
            out / "report.html",
            metrics,
            verdicts,
            pack.ids(),
            result.stats,
        )
        _write_metrics(out / "metrics.json", metrics, result.stats, result.timings_ms, len(calls), args.seed)
        _print_run_summary(result, metrics, out)
    finally:
        store.close()
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    pack = PolicyPack.load(POLICY_DIR)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    db_path = Path(args.db) if args.db else out / "audit.db"
    if args.reset and db_path.exists():
        db_path.unlink()

    labels = read_labels(args.labels) if args.labels else []
    store = SQLiteStore(db_path)
    try:
        pipeline = AuditPipeline(pack, store)
        result = pipeline.audit_records(read_jsonl(args.input))
        verdicts = store.fetch_verdicts()
        records = _store_records(store)
        metrics = _run_metrics(verdicts, labels, records, pack)
        result.stats["audit_chain_valid"] = store.verify_chain()
        render_report(out / "report.html", metrics, verdicts, pack.ids(), result.stats)
        _write_metrics(
            out / "metrics.json",
            metrics,
            result.stats,
            result.timings_ms,
            len(records),
            args.seed,
        )
        _print_run_summary(result, metrics, out)
    finally:
        store.close()
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    pack = PolicyPack.load(POLICY_DIR)
    pipeline = AuditPipeline(pack)
    chunk_size = max(1, args.chunk_size)
    target = max(1, args.calls)

    total_calls = 0
    total_labels = 0
    total_verdicts = 0
    chunks = 0
    generation_seconds = 0.0
    audit_seconds = 0.0
    timings_ms: list[float] = []

    while total_calls < target:
        remaining = target - total_calls
        chunk_calls = min(chunk_size, remaining)
        started = time.perf_counter()
        calls, labels = generate_calls(chunk_calls, seed=args.seed + chunks)
        generation_seconds += time.perf_counter() - started

        started = time.perf_counter()
        verdicts, chunk_timings = pipeline.audit_calls(calls)
        audit_seconds += time.perf_counter() - started

        total_calls += len(calls)
        total_labels += len(labels)
        total_verdicts += len(verdicts)
        timings_ms.extend(chunk_timings)
        chunks += 1

    total_seconds = generation_seconds + audit_seconds
    maxrss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_rss_mb = (maxrss / (1024.0 * 1024.0)) if sys.platform == "darwin" else (maxrss / 1024.0)
    payload = {
        "calls": total_calls,
        "labels": total_labels,
        "verdicts": total_verdicts,
        "chunks": chunks,
        "chunk_size": chunk_size,
        "generation_seconds": generation_seconds,
        "audit_seconds": audit_seconds,
        "calls_per_second_audit": total_calls / audit_seconds if audit_seconds else 0.0,
        "calls_per_second_end_to_end": total_calls / total_seconds if total_seconds else 0.0,
        "latency_ms": {
            "p50": _percentile(timings_ms, 50),
            "p95": _percentile(timings_ms, 95),
            "p99": _percentile(timings_ms, 99),
            "mean": statistics.fmean(timings_ms) if timings_ms else 0.0,
        },
        "peak_rss_mb": peak_rss_mb,
        "environment": _environment(total_calls, args.seed),
    }
    if args.json:
        target_path = Path(args.json)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    store = SQLiteStore(args.db)
    try:
        valid = store.verify_chain()
        counts = store.counts()
    finally:
        store.close()
    print(json.dumps({"db": args.db, "audit_chain_valid": valid, **counts}, indent=2, sort_keys=True))
    return 0 if valid else 1


def cmd_policies(args: argparse.Namespace) -> int:
    pack = PolicyPack.load(POLICY_DIR)
    print(f"policy pack {pack.version} ({pack.hash})")
    for policy in pack.policies:
        print(
            f"  {policy.id:<24} type={policy.type.value:<11} tier={policy.tier} "
            f"severity={policy.severity.value:<8} enabled={policy.enabled}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="VoiceGuard — AI voice-agent safety audit")
    parser.add_argument("--version", action="version", version="0.1.0")
    sub = parser.add_subparsers(dest="command")

    demo = sub.add_parser("demo", help="generate sample calls, audit, and write an HTML report")
    demo.add_argument("--calls", type=int, default=1_000)
    demo.add_argument("--seed", type=int, default=7)
    demo.add_argument("--out", default="artifacts")
    demo.add_argument("--db", default=None)
    demo.add_argument("--heldout", action="store_true")
    demo.add_argument("--no-reset", dest="reset", action="store_false", default=True)
    demo.set_defaults(func=cmd_demo)

    audit = sub.add_parser("audit", help="audit an existing JSONL call log")
    audit.add_argument("--input", required=True)
    audit.add_argument("--labels", default=None)
    audit.add_argument("--out", default="artifacts")
    audit.add_argument("--db", default=None)
    audit.add_argument("--seed", type=int, default=0)
    audit.add_argument("--reset", action="store_true")
    audit.set_defaults(func=cmd_audit)

    bench = sub.add_parser("bench", help="run the full 100k-call synthetic benchmark")
    bench.add_argument("--calls", type=int, default=100_000)
    bench.add_argument("--chunk-size", type=int, default=5_000)
    bench.add_argument("--seed", type=int, default=7)
    bench.add_argument("--json", default=None)
    bench.set_defaults(func=cmd_bench)

    verify = sub.add_parser("verify", help="verify the append-only audit hash chain")
    verify.add_argument("--db", default="artifacts/audit.db")
    verify.set_defaults(func=cmd_verify)

    policies = sub.add_parser("policies", help="list compiled policies")
    policies.set_defaults(func=cmd_policies)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        args = parser.parse_args(["demo"])
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
