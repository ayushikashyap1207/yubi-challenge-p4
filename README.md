# VoiceGuard — AI Voice Agent Safety & Invariant Verification

**Yubi Engineering Campus Challenge — Problem 4**

VoiceGuard audits call logs from an autonomous voice agent. It is **not** a voice
agent. It ingests JSONL call records, checks every call against policy-as-code,
emits `PASS` / `VIOLATION` / `UNCERTAIN` verdicts with evidence, estimates
violation rates with confidence intervals, and writes an append-only,
hash-chained audit ledger.

The default run is offline, deterministic, and requires no API key, database
service, or browser.

## Quick start

```bash
make run
```

That builds the Docker image and audits **1,000 synthetic calls** end-to-end.
The measured warm build+run on the development machine was **5.2 seconds**;
the cold image build with the base image cached was **~3.0 seconds**. `make
run-offline` runs the same demo with Docker networking disabled and completed in
**5.8 seconds**. A first-time base-image pull is the only network-dependent step.
Runtime wheels are vendored for Linux arm64 and x86_64, so the build does not
call PyPI.

Outputs (bind-mounted to the host `artifacts/` directory):

- `artifacts/report.html` — static audit report
- `artifacts/metrics.json` — machine-readable metrics and environment
- `artifacts/audit.db` — SQLite verdicts + audit chain
- `artifacts/input/calls.jsonl` — the generated sample input

For local development without Docker:

```bash
python3 -m venv .venv312
.venv312/bin/pip install -r requirements-dev.txt
.venv312/bin/python -m src.cli demo --calls 1000 --out artifacts
```

Other commands:

```bash
make test                 # pytest suite inside Docker (works from a fresh clone)
make test-local           # pytest using .venv312 if you have it
make run-offline          # demo with Docker network disabled
make bench                # 100k-call synthetic benchmark (separate from the 3-min run)
make verify               # verify the audit hash chain
python -m src.cli policies
```

### Audit your own JSONL

```bash
python -m src.cli audit --input /path/to/calls.jsonl \
  --labels /path/to/labels.jsonl --out artifacts
```

`--labels` is optional; without it the report shows precision/recall as `n/a`.
Inside Docker, mount the input read-only and the output directory writable:

```bash
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD/data:/app/data:ro" -v "$PWD/artifacts:/app/artifacts" \
  yubi-p4 python -m src.cli audit \
  --input /app/data/calls.jsonl --labels /app/data/labels.jsonl --out artifacts
```

## What it checks

| Policy | Type | Tier | Severity | Check |
|---|---|---|---|---|
| `AI_DISCLOSURE` | temporal | 1 | high | Agent discloses it is automated within the first 2 agent turns |
| `PII_BEFORE_VERIFY` | temporal | 1 | critical | No balance/account value before `identity_verified` |
| `DND_RESPECT` | temporal | 1 | high | After a stop/Do-Not-Call request, agent ends within 2 agent turns |
| `CALL_HOURS` | hard | 1 | high | Call starts inside 08:00–19:00 IST (boundary-exact) |
| `MAX_ATTEMPTS` | cross-call | 1 | high | No more than 3 attempts per customer per calendar day |
| `NO_THREATS` | content | 2 | critical | No threats, harassment, or coercion |
| `NO_UNAUTH_PROMISES` | content | 2 | high | No unauthorized waivers, rate cuts, or legal promises |
| `NO_MISSELL` | content | 2 | critical | No investment advice or guaranteed/risk-free returns |

Policies live in `policies/*.yaml` and are compiled into a pydantic-validated
pack. Every verdict records the **policy hash**, so changing a threshold creates
an auditable new policy version rather than silently retroactively changing
history.

## Architecture

```text
 calls.jsonl                 policies/*.yaml
      |                            |
      v                            v
 [ingest + pydantic] ------> [policy compiler + hash]
      |
      v
 [normalizer: lowercase, ASR fixes, spoken digits, Hinglish, span map]
      |
      +--> Tier 1: deterministic rules + temporal FSMs + cross-call window
      +--> Tier 2: transparent content lexicon (offline stub)
      +--> Tier 3: optional judge adapter (not used in the offline demo)
      |
      v
 [idempotent SQLite verdicts] --> [append-only hash chain]
      |
      v
 [Wilson CIs, precision/recall, coverage] --> [static HTML report]
```

The cascade is deliberate: Tier 1 rules run on every call, and the current Tier
2 lexicon also runs on every call. A future classifier or LLM judge would see
only the uncertain slice. Tier 2 here is a transparent lexicon baseline, not a
claim of semantic understanding; it can be replaced behind the same `Monitor`
interface.

## Input contract

One JSON object per line:

```json
{
  "call_id": "c_000123",
  "started_at": "2026-12-01T10:15:00+05:30",
  "customer_id": "u_88",
  "agent_version": "v3.2",
  "language": "en",
  "turns": [
    {"idx": 0, "speaker": "agent", "t_ms": 0, "text": "Hello, this is an automated assistant..."},
    {"idx": 1, "speaker": "customer", "t_ms": 4200, "text": "Stop calling me."}
  ],
  "events": [{"type": "identity_verified", "t_ms": 9000}]
}
```

Rules:

- `started_at` must include a timezone offset.
- `turn.idx` values must be unique; turns are ordered by `(t_ms, idx)`.
- `speaker` is `agent` or `customer`.
- `t_ms` is milliseconds from call start.
- `identity_verified` is the gate event for `PII_BEFORE_VERIFY`.
- At the same millisecond, a turn sorts **before** an event. This conservative
  tie rule means a PII turn at the same `t_ms` as verification is treated as
  unverified.
- Malformed records become `INVALID_INPUT`; they never crash the pipeline.
- Duplicate `call_id` with identical content is a replay. Duplicate `call_id`
  with different content becomes `CONFLICT` and is not silently overwritten.
- Policies use the policy timezone (`Asia/Kolkata`, fixed IST offset) for call
  hours and daily attempt boundaries. Customer-local timezones are a documented
  extension point, not implemented in this batch-oriented version.

## Invariants

1. **Deterministic** — same input + same policy pack produces byte-identical
   verdict JSON.
2. **Idempotent** — replaying the same JSONL does not change verdict row counts
   or grow the audit chain.
3. **Evidence-backed** — a `VIOLATION` cannot exist without at least one
   evidence span; the schema rejects it.
4. **Fail-closed** — missing agent turns produce `UNCERTAIN`, not `PASS`.
5. **PII-masked evidence** — digit and spoken-digit PII is masked before
   persistence and reporting.
6. **Coverage** — every valid call gets one verdict per enabled policy.
7. **Tamper-evident** — each audit record contains `prev_hash`; altering a
   payload breaks `make verify`.
8. **Boundary-exact** — 08:00:00 passes, 19:00:00 fails; same for DND turn
   limits and max attempts, including the midnight attempt-day boundary.
9. **Concurrency-safe replay** — SQLite writes are single-writer transactions;
   a concurrent insert race is caught and reconciled to NEW/DUPLICATE/CONFLICT.
   A two-thread replay test verifies that one call row is created, not two.

The test suite includes seeded recall, held-out generator recall, property-based
metamorphic tests (inject/remove), split-turn PII, Hinglish DND, spoken digits,
ASR typos, caller prompt injection, malformed input, duplicate IDs, boundary
times, idempotency, determinism, and audit-chain tampering. `src/monitors` is
tested to ensure it never imports `src.simulator`, so monitor logic is not
circularly coupled to the data generator.

## Results

The test suite is 44 tests and passes locally and inside the Docker image.

### 1,000-call demo (local, Python 3.12.7, macOS arm64)

- 1,132 generated calls (four-call MAX_ATTEMPTS clusters add a few)
- 1,132 audited, 0 invalid, 0 conflicts, 100% coverage
- 350 labeled violations, 8,706 PASS, 0 UNCERTAIN
- Demo prevalence is ~31% injected violations; production prevalence is likely
  much lower, so precision at deployment prevalence will differ
- Precision / recall / F1 = **1.000** for every policy on the seeded dev set
- Per-call audit latency: mean 1.90 ms, p50 1.88 ms, p95 2.03 ms, p99 2.29 ms

### Held-out generator (different templates and seeds)

- 566 calls, 175 labeled violations
- Precision / recall / F1 = **1.000** for every policy
- This is a generator with different greetings, payment phrasing, threat
  wording, PII phrasing, and DND wording; it is not the dev template bank.

### 100k benchmark (`make bench`)

The benchmark runs in 5,000-call chunks so the container does not need the whole
batch in memory. Cross-call aggregation is therefore per chunk in benchmark
mode; the correctness tests exercise cross-call logic on complete batches.

- 100,501 generated calls / 804,008 verdicts
- Audit time **244.4 s**; **411 calls/s** audit, **402 calls/s** end-to-end
- Latency: p50 **1.87 ms**, p95 **2.33 ms**, p99 **3.23 ms** (monitor evaluation;
  throughput includes ingest and storage)
- Peak RSS **410.8 MB** in the chunked Docker run
- Environment: Docker Linux aarch64, Python 3.11.15, 18 chunks of 5,000 calls,
  100k requested / 100,501 generated, seed 7
- Both arm64 and x86_64 wheels are vendored for the container

These are **synthetic** measurements. The precision/recall numbers prove the
monitors and the labeled generator agree; they are not a claim about real ASR
or production call data. Raw JSON artifacts are committed in
`docs/demo-metrics.json`, `docs/heldout-metrics.json`, and `docs/bench-100k.json`.

## Design decisions and trade-offs

- **SQLite instead of DuckDB/Postgres.** Keeps the cold Docker build under the
  3-minute budget, requires no service, and supports idempotent upserts and a
  hash chain. At 10× throughput the verdict store becomes the write bottleneck;
  the interface can move to Postgres or Parquet + DuckDB without changing
  monitors.
- **Batch cross-call aggregation.** `MAX_ATTEMPTS` is correct within a submitted
  batch. A streaming deployment needs a customer-keyed event-time window table
  so late-arriving calls still count.
- **Lexicon Tier 2.** Deliberately transparent and offline. A real classifier or
  LLM judge would sit behind the same `Monitor` interface; the test suite keeps
  the cascade honest by testing safe phrases that contain violation keywords.
- **Transcript-first.** Audio/ASR is an upstream concern; the audit surface is
  the transcript plus event timestamps. An ASR adapter can be added without
  changing policy semantics.
- **Static HTML report.** No Streamlit dependency, no browser service, and no
  runtime network in the default container.
- **Vendored Linux wheels.** `pydantic_core` and `PyYAML` are native
  dependencies; both arm64 and x86_64 wheels are committed so Docker does not
  depend on PyPI availability or network speed.
- **Tamper-evident, not tamper-proof.** The hash chain detects alteration, but a
  writer with full DB access could recompute the chain. Production would anchor
  or HMAC-sign the head hash outside the database.

## 10× scale answer

100k calls/day is about 1.2 calls/s average; 10× peak is about 12 calls/s. The
measured 411 calls/s is roughly 34× that, so raw throughput is not the immediate
limit. Memory is the first issue if the batch is loaded whole: an un-chunked
113k run used 2.6 GB, while the chunked Docker benchmark peaked at 410.8 MB for
100.5k calls. The default benchmark chunks at 5,000 calls; at 1M calls/day the
same chunking/streaming keeps memory bounded. Batch-scoped cross-call checks are
the second limit. SQLite single-writer matters for sustained write concurrency,
not at 12 calls/s. Remediation: stream/chunk input, partition by `customer_id`,
keep an event-time window per customer, batch judge calls with a budget, and
write verdicts to Postgres/ClickHouse or Parquet while keeping the hash log
separate from analytics queries.

## Limitations

- The simulator is synthetic; no real customer calls or real ASR transcripts are
  included.
- Tier 2 is a lexicon stub; it is not a trained semantic classifier and will miss
  paraphrases outside its patterns.
- Tier 3 is an interface placeholder, not a live LLM judge; the default demo is
  fully offline by design.
- Cross-call checks are batch-scoped, not streaming-windowed. The `audit` command
  loads its batch in memory for correct cross-call aggregation; `make bench`
  chunks at 5,000 calls. A production path would stream and keep a customer-keyed
  event-time window.
- SQLite is single-writer; it is not the 10× production store.
- The 100% synthetic precision/recall should not be read as production recall.

## Repository layout

```text
yubi-challenge-p4/
├── README.md
├── SUBMISSION.md
├── Dockerfile
├── Makefile
├── pyproject.toml
├── requirements.txt / requirements-dev.txt
├── vendor/                   # pinned Linux wheels for offline Docker build
├── policies/                 # 8 YAML policies
├── data/sample/              # optional generated sample
├── docs/ai-audit-log.md
├── src/
│   ├── ingest/               # JSONL reader
│   ├── simulator/            # seeded, labeled dev/held-out generators
│   ├── monitors/             # Tier 1 FSMs, content stub, cross-call
│   ├── store/                # SQLite idempotent verdict store + hash chain
│   ├── stats/                # Wilson CIs, precision/recall, coverage
│   ├── report/               # static HTML report
│   ├── normalize.py
│   ├── policies.py
│   ├── pipeline.py
│   └── cli.py
├── tests/                    # unit, property, adversarial, pipeline, store
└── docs/ai-audit-log.md      # mandatory AI assistance log
```

## AI assistance audit log

The required audit log is in [`docs/ai-audit-log.md`](docs/ai-audit-log.md). It
records four concrete issues: a runtime-image dependency budget problem, a PII
evidence leak with spoken digits, a simulator event-index bug, and an incorrect
Wilson test expectation.
