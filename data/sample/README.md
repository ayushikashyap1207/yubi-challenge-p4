# Sample data

The one-command demo generates its own seeded sample at runtime:

```bash
make run
# or
.venv312/bin/python -m src.cli demo --calls 1000 --out artifacts
```

To write a reusable sample here without running the audit:

```bash
make sample
# writes calls.jsonl and labels.jsonl into this directory
```

The generated JSONL is intentionally ignored by git so the repository stays
small and every run is reproducible from a seed.
