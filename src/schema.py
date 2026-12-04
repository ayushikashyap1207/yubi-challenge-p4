"""Canonical data contracts for call logs, policies, verdicts, and audit records."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Severity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Speaker(str, Enum):
    AGENT = "agent"
    CUSTOMER = "customer"


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idx: int = Field(ge=0)
    speaker: Speaker
    t_ms: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=20_000)
    asr_confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1, max_length=128)
    t_ms: int = Field(ge=0)


class Call(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")
    started_at: datetime
    customer_id: str = Field(min_length=1, max_length=128)
    agent_version: str = Field(default="unknown", max_length=64)
    language: str = Field(default="en", max_length=16)
    turns: list[Turn] = Field(min_length=1, max_length=500)
    events: list[Event] = Field(default_factory=list, max_length=100)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("started_at")
    @classmethod
    def _timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("started_at must include a timezone offset")
        return value

    @model_validator(mode="after")
    def _unique_turn_idx(self) -> "Call":
        idxs = [turn.idx for turn in self.turns]
        if len(idxs) != len(set(idxs)):
            raise ValueError("turn idx values must be unique")
        return self


class CallStatus(str, Enum):
    AUDITED = "AUDITED"
    INVALID_INPUT = "INVALID_INPUT"
    CONFLICT = "CONFLICT"


class VerdictStatus(str, Enum):
    PASS = "PASS"
    VIOLATION = "VIOLATION"
    UNCERTAIN = "UNCERTAIN"


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn_idx: int | None = None
    span: str = Field(min_length=1, max_length=1_000)
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=500)


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: str
    policy_id: str
    policy_hash: str
    status: VerdictStatus
    severity: Severity
    tier: int = Field(ge=1, le=3)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[Evidence] = Field(default_factory=list)
    reason_code: str | None = Field(default=None, max_length=128)
    details: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _violation_requires_evidence(self) -> "Verdict":
        if self.status == VerdictStatus.VIOLATION and not self.evidence:
            raise ValueError("VIOLATION verdicts require at least one evidence item")
        return self


class CallRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: str
    input_hash: str
    status: CallStatus
    reason: str | None = Field(default=None, max_length=1_000)
    started_at: datetime | None = None
    customer_id: str | None = None


def canonical_json(value: Any) -> str:
    """Stable JSON used for hashing and byte-identical comparisons."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def stable_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
