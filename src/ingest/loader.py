"""JSONL input/output helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Iterator

from src.schema import Call, canonical_json


def read_jsonl(path: str | Path) -> Iterator[tuple[int, str]]:
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            raw = line.strip()
            if not raw:
                continue
            yield line_number, raw


def read_labels(path: str | Path) -> list[dict[str, str]]:
    labels: list[dict[str, str]] = []
    for _line_number, raw in read_jsonl(path):
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and "call_id" in value and "policy_id" in value:
            labels.append(
                {"call_id": str(value["call_id"]), "policy_id": str(value["policy_id"])}
            )
    return labels


def write_jsonl(path: str | Path, items: Iterable[Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        for item in items:
            if isinstance(item, Call):
                payload = item.model_dump(mode="json")
            elif hasattr(item, "model_dump"):
                payload = item.model_dump(mode="json")
            else:
                payload = item
            handle.write(canonical_json(payload))
            handle.write("\n")
