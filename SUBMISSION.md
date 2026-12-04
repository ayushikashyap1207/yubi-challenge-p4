# Problem 4 — AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Ayushi Kashyap
**Institution & Roll Identifier:** Vellore Institute of Technology, Bhopal | 23BAI10811
**GitHub Repository:** https://github.com/ayushikashyap1207/yubi-challenge-p4
**Target Commit Hash:** bb9d40eca59a4a4b534782d10846dfada273e286

## 1. Problem Definition

Voice agents place roughly 100,000 calls per day. Auditing them cannot depend on
humans listening to every call or on unverified LLM output. The system ingests
JSONL transcripts and events, checks policy-as-code, returns evidence-backed
`PASS`/`VIOLATION`/`UNCERTAIN` verdicts, estimates rates with uncertainty, and
proves the auditor is deterministic, idempotent, and tamper-evident. It is an
auditor, not a voice agent.

## 2. Solution Approach with Use Case

A debt-collection operator submits call logs. Steps: (1) validate and normalize
each record; (2) run all Tier-1 monitors; (3) route uncertain content to Tier 2;
(4) store evidence-backed verdicts; (5) triage by severity. For example, a call
that states the outstanding balance before `identity_verified` becomes a critical
PII violation with masked evidence. The cascade is the key trade-off: rules are
exact and cheap for consent, hours, DND, PII, and attempt limits; semantic checks
only see the uncertain slice. Invalid input becomes `INVALID_INPUT`; a duplicate
ID with changed content becomes `CONFLICT`, never a silent overwrite.

## 3. User Interface Design

A static HTML report shows coverage cards, per-policy precision/recall and Wilson
intervals, a severity-ranked violation table, masked evidence, the policy hash,
and audit-chain status. It is generated offline, needs no browser service, and
keeps the three-minute demo self-contained.

## 4. System Architecture & Technical Approach

Policies are YAML compiled through pydantic into a hash-addressed pack; every
verdict records that hash, so a threshold change creates a new auditable version.
A normalizer handles ASR fixes, contractions, spoken/Hinglish digits, and DND
phrases while preserving spans back to the original text. Tier 1 uses finite-state
monitors over a merged turn/event timeline, a two-turn rolling window for split
PII, a DND turn counter, boundary-exact call hours, and customer/day aggregation.
SQLite stores verdicts keyed by `(call_id, policy_id, policy_hash)`; an
append-only log uses `record_hash = SHA256(prev_hash + payload_hash)`. Statistics
use Wilson intervals and precision/recall against seeded and held-out data. Rules
are O(turns); the 100k benchmark sustains 396 calls/s; the semantic tier is
isolated behind an interface.

## 5. Invariants, Concurrency & Edge Conditions

Invariants: deterministic byte-identical verdicts; replay does not change counts
or grow the chain; a `VIOLATION` requires evidence (schema-enforced); missing
agent turns yield `UNCERTAIN`, not `PASS`; one verdict per valid call per policy;
PII is masked before persistence; tampering breaks the chain; time and DND
boundaries are exact. Tests cover seeded recall, held-out templates, Hypothesis
inject/remove, split PII, spoken digits, Hinglish DND, ASR typos, caller prompt
injection, same-millisecond verification ties, malformed/empty/oversized input,
duplicate IDs, and chain tampering. A test enforces that monitors never import the
simulator.

## 6. Empirical Benchmarks & Performance Metrics

The 1,132-call demo achieved 100% coverage, 350 violations, 8,706 `PASS`, 0
`UNCERTAIN`, and precision/recall/F1 = 1.000 for every policy; latency was mean
1.90 ms, p50 1.88 ms, p95 2.03 ms, p99 2.29 ms. The held-out generator (566
calls, 175 violations, different templates) also scored 1.000. The 100k
benchmark audited 113,125 calls and 905,000 verdicts in 285.6 s: 396 calls/s,
p50 1.88 ms, p95 2.14 ms, p99 2.32 ms, peak RSS ~2.6 GB. Environment: Python
3.12.7, macOS 26.5.2 arm64, seed 7. These are synthetic results, not a
production-recall claim.

## 7. Trade-Off Analysis & Scalability Limits

SQLite protects the cold-build budget and avoids a service, but is single-writer;
at 10× the write path bottlenecks first. Cross-call checks are batch-scoped;
streaming needs a customer-keyed event-time window. Tier 2 is a lexicon stub,
trading unseen-paraphrase recall for offline determinism. At 10× (~12 calls/s),
rules have headroom; judge throughput and writes are the limits. Remediation:
shard by `call_id` over Kafka/Redis, stateless workers, batched judge calls with
a budget, Postgres or Parquet + DuckDB for verdicts, and a separate hash log.

## 8. AI Assistance Audit Log

AI assisted with architecture, scaffolding, policies, tests, and review. Bug 1:
PII evidence used digit-only masking; a test with "four five six seven eight
nine" showed spoken digits remained. Fix: normalize, then mask. Bug 2: the
simulator inserted a PII turn and then moved `identity_verified` by index, which
could place the event before the verification acknowledgement and create false
positives. Fix: build those calls from an explicit plan. I also corrected an
AI-generated Wilson test expectation (0.0554 vs the calculated 0.0552). Full log:
`docs/ai-audit-log.md`.
