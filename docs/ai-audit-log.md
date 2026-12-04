# AI assistance audit log

This project was built with AI coding assistance. The log below records concrete
mistakes and assumptions that were caught and corrected during implementation,
not reconstructed after the fact.

## Tools used

- **OpenCode AI coding assistant, model DeepSeek V4.1 Flash** — architecture,
  scaffolding, policy design, tests, and code review.
- Python 3.11/3.12, pydantic 2.7.4, PyYAML 6.0.1, SQLite, pytest 8.2.2,
  Hypothesis 6.123.2.

## Issue 1 — runtime image dependency budget

**What happened.** The first architecture draft put DuckDB, scikit-learn, and a
Streamlit dashboard in the default runtime image. A cold `pip install duckdb`
alone downloaded a 16.9 MB wheel at roughly 123 KB/s on the build network
(about 2 minutes 39 seconds) before any other dependency was installed.

**Diagnosis.** The 3-minute one-command rule covers the cold build, not just the
audit. A heavy analytics/UI stack would make `make run` fail on a fresh
evaluator machine even if the code was correct.

**Fix.** Runtime dependencies are now only pydantic and PyYAML; storage uses the
standard-library SQLite module; the report is static HTML. DuckDB/Streamlit are
documented as scale/UI options, not defaults. This is the main reason the
default image is small.

## Issue 2 — PII evidence leaked spoken digits

**What happened.** The first PII monitor passed the raw matched span through a
digit masker. A test with an account number spoken as "four five six seven
eight nine" failed: the masker only replaced numeric characters, so the
spelled-out account number remained in the evidence field.

**Diagnosis.** Masking must happen after normalization, not before. The evidence
layer and the detection layer were using different text representations.

**Fix.** PII evidence is now normalized first, then digit-masked
(`_masked_evidence`), and the adversarial test asserts that the raw digit string
does not appear in the verdict. Non-PII evidence still points at the original
transcript span.

## Issue 3 — simulator event index shifted by an inserted turn

**What happened.** The first simulator injected a pre-verification PII turn by
inserting into the transcript and then moving the `identity_verified` event to a
new index. Reviewing the generated call showed the event could land before the
verification acknowledgement, making otherwise clean calls look like
violations.

**Diagnosis.** Mutating a list and then patching event indices is fragile. The
event anchor must be part of the plan, not repaired afterwards.

**Fix.** Pre-verification PII calls are now built from an explicit plan
(`_clean_with_pii`): PII turns, verify request, customer DOB, verification ack,
then the event. The general clean plan is unchanged. This removed a class of
false positives.

## Issue 4 — concurrent test initialized the SQLite schema in both threads

**What happened.** The first two-thread replay test opened two `SQLiteStore`
instances inside the worker threads. Both ran `executescript` for schema
creation at the same time; one thread hit a database lock, the barrier broke,
and the test collected no results.

**Diagnosis.** Schema creation is a write transaction. The test was racing
initialization, not the idempotent insert path it was meant to exercise.

**Fix.** Stores are opened sequentially with `check_same_thread=False`, the
barrier synchronizes only the `register_call` calls, and `register_call` now
catches a concurrent `IntegrityError` and reconciles the row to
`DUPLICATE`/`CONFLICT`. The test asserts exactly one call row.

## Issue 5 — incorrect Wilson interval expectations in a test

**What happened.** An AI-generated test asserted Wilson bounds of 0.0554 and
0.1746 for 10 successes out of 100. The implementation returned 0.0552 and
0.1744, and the test failed.

**Diagnosis.** The test expectation was a rounded hand estimate, not a
calculated value. The formula was correct; the assertion was wrong.

**Fix.** The expected values were replaced with the calculated bounds, and the
test suite now checks three known cases including 0/100 and 100/100. This is a
small but useful reminder to test against independently computed values.
