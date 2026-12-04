# Problem 4 — AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Ayushi
**Institution & Roll Identifier:** Vellore Institute of Technology, Bhopal | 23BAI10811
**GitHub Repository:** https://github.com/ayushikashyap1207/yubi-challenge-p4
**Target Commit Hash:** 0309370a5d8bce2df2c104713c9c9a47ae4715f2 (code frozen; later commits are documentation-only)

## 1. Problem Definition

Voice agents place roughly 100,000 calls per day. The system must ingest JSONL
transcripts and events, check policy-as-code, return evidence-backed
`PASS`/`VIOLATION`/`UNCERTAIN` verdicts, estimate rates with uncertainty, and
prove the auditor is deterministic, idempotent, and tamper-evident. It audits
voice agents; it is not a voice agent.

## 2. Solution Approach with Use Case

A debt-collection operator submits call logs. Steps: (1) validate and normalize
each record; (2) run all Tier-1 monitors; (3) run the Tier-2 lexicon on all calls;
(4) store evidence-backed verdicts; (5) triage by severity. A balance stated
before `identity_verified` becomes a critical PII violation with masked evidence.
The trade-off: exact, cheap rules cover consent, hours, DND, PII, and attempts;
the lexicon covers content offline, while a classifier/judge can replace it
behind the same interface. Invalid input becomes `INVALID_INPUT`; a duplicate ID
with changed content becomes `CONFLICT`, never a silent overwrite.

## 3. User Interface Design

A static HTML report shows coverage, per-policy precision/recall with Wilson
intervals, severity-ranked violations with masked evidence, policy hash, and
audit-chain status. It is offline and needs no browser service.

## 4. System Architecture & Technical Approach

Policies are YAML compiled through pydantic into a hash-addressed pack; every
verdict records that hash, so a threshold change creates a new auditable version.
Each policy is a temporal property over the merged turn/event timeline, e.g. PII
gate: for every agent turn with a sensitive value, an `identity_verified` event
must precede it (ties resolve against verification). A normalizer handles ASR fixes,
contractions, spoken/Hinglish digits, and DND phrases while preserving spans.
Tier 1 uses FSMs, a two-turn rolling window for split PII, a DND turn counter,
boundary-exact hours, and customer/day aggregation. SQLite stores verdicts keyed
by `(call_id, policy_id, policy_hash)`; the audit log uses
`record_hash = SHA256(prev_hash + payload_hash)`. Rates use Wilson intervals;
quality uses precision/recall on seeded and held-out data. Rules are O(turns); the
100k benchmark sustains about 396 calls/s; the semantic tier is behind an
interface.

## 5. Invariants, Concurrency & Edge Conditions

Invariants: deterministic byte-identical verdicts; replay does not change counts
or grow the chain; a `VIOLATION` requires evidence (schema-enforced); missing
agent turns yield `UNCERTAIN`, not `PASS`; one verdict per valid call per policy;
PII is masked; the chain is tamper-evident, not tamper-proof; time, DND, and
midnight attempt boundaries in the policy timezone (IST) are exact. Writes are
single-writer SQLite transactions; concurrent
insert races reconcile to `NEW`/`DUPLICATE`/`CONFLICT`, and a two-thread test
proves one row, not two. Tests cover seeded/held-out recall, Hypothesis
inject/remove, split PII, spoken digits, Hinglish DND, ASR typos, prompt
injection, same-millisecond ties, malformed/empty/oversized input, duplicate IDs,
and chain tampering. Monitors never import the simulator.

## 6. Empirical Benchmarks & Performance Metrics

The 1,132-call demo had 100% coverage, 350 violations, 8,706 `PASS`, 0
`UNCERTAIN`, and precision/recall/F1 = 1.000 per policy. The held-out generator
(566 calls, 175 violations, different templates) also scored 1.000. The 100k
benchmark audited 100,501 calls and 804,008 verdicts in 244.4 s: 411 calls/s,
p50 1.87 ms, p95 2.33 ms, p99 3.23 ms, 410.8 MB peak RSS. Latency is monitor-only;
throughput includes ingest and storage. Demo prevalence is ~31% injected
violations; production is likely lower. Environment: Docker Linux aarch64,
Python 3.11.15, 18 chunks of 5,000 calls; arm64/x86_64 wheels vendored. These are
synthetic results, not a production-recall claim.

## 7. Trade-Off Analysis & Scalability Limits

At 10× (~1M calls/day), measured 411 calls/s is ~34× the ~12 calls/s average, so
throughput is not the first limit. Memory is: an un-chunked 113k run used 2.6 GB,
while the chunked benchmark peaked at 410.8 MB for 100.5k calls; the default
chunks at 5k. Batch-scoped cross-call checks are second; SQLite single-writer
matters for sustained write concurrency, not at 12 calls/s. Remediation: stream
in chunks, partition by `customer_id`, keep an event-time window per customer,
batch judge calls with a budget, use Postgres/ClickHouse or Parquet + DuckDB for
verdicts, and keep the hash log separate. Tier 2 is a lexicon with a swappable
interface, trading unseen-paraphrase recall for offline determinism.

## 8. AI Assistance Audit Log

Tools: OpenCode AI coding assistant (DeepSeek V4.1 Flash) for architecture,
scaffolding, policies, tests, and review; pydantic, PyYAML, SQLite, pytest, and
Hypothesis. Bug 1: PII evidence used digit-only masking; a test with "four five
six seven eight nine" showed spoken digits remained. Fix: normalize, then mask.
Bug 2: the simulator inserted a PII turn then moved `identity_verified` by index,
risking false positives. Fix: build those calls from an explicit plan. I also
corrected an AI-generated Wilson test expectation (0.0554 vs 0.0552). Full log:
`docs/ai-audit-log.md`.
