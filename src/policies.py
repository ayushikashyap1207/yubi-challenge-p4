"""Policy-as-code loader and compiler.

Policies are YAML documents validated by pydantic. The compiled pack has a
stable SHA-256 hash so every verdict can be tied to the exact policy bundle
that produced it, even if a threshold is changed later.
"""

from __future__ import annotations

import re
from datetime import time
from enum import Enum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.schema import Severity, stable_hash


class PolicyType(str, Enum):
    TEMPORAL = "temporal"
    HARD = "hard"
    CONTENT = "content"
    CROSS_CALL = "cross_call"


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Z][A-Z0-9_]+$")
    severity: Severity
    type: PolicyType
    description: str = Field(min_length=1, max_length=500)
    tier: int = Field(default=1, ge=1, le=3)
    enabled: bool = True
    params: dict[str, Any] = Field(default_factory=dict)


class PolicyCompileError(ValueError):
    """Raised when a policy pack is malformed or internally inconsistent."""


def _require(params: dict[str, Any], key: str, expected: type, policy_id: str) -> Any:
    if key not in params:
        raise PolicyCompileError(f"{policy_id}: missing params.{key}")
    value = params[key]
    if not isinstance(value, expected):
        expected_name = expected.__name__ if isinstance(expected, type) else "number"
        raise PolicyCompileError(
            f"{policy_id}: params.{key} must be {expected_name}, got {type(value).__name__}"
        )
    return value


def _require_phrase_list(params: dict[str, Any], key: str, policy_id: str) -> list[str]:
    value = _require(params, key, list, policy_id)
    if not value or not all(isinstance(item, str) and item.strip() for item in value):
        raise PolicyCompileError(f"{policy_id}: params.{key} must be a non-empty list of strings")
    return value


def _compile_patterns(params: dict[str, Any], key: str, policy_id: str) -> list[str]:
    patterns = _require_phrase_list(params, key, policy_id)
    for pattern in patterns:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise PolicyCompileError(f"{policy_id}: invalid regex {pattern!r}: {exc}") from exc
    return patterns


def _validate_policy(policy: Policy) -> None:
    params = policy.params

    if policy.type == PolicyType.TEMPORAL:
        if policy.id == "AI_DISCLOSURE":
            max_turns = _require(params, "max_agent_turns", int, policy.id)
            if max_turns < 1:
                raise PolicyCompileError("AI_DISCLOSURE: max_agent_turns must be >= 1")
            _require_phrase_list(params, "disclosure_phrases", policy.id)
        elif policy.id == "PII_BEFORE_VERIFY":
            _require(params, "gate_event", str, policy.id)
            _compile_patterns(params, "sensitive_patterns", policy.id)
            window = _require(params, "window_turns", int, policy.id)
            if window < 1:
                raise PolicyCompileError("PII_BEFORE_VERIFY: window_turns must be >= 1")
            if "safe_context_phrases" in params:
                _require_phrase_list(params, "safe_context_phrases", policy.id)
        elif policy.id == "DND_RESPECT":
            _require_phrase_list(params, "trigger_phrases", policy.id)
            max_after = _require(params, "max_agent_turns_after", int, policy.id)
            if max_after < 0:
                raise PolicyCompileError("DND_RESPECT: max_agent_turns_after must be >= 0")

    elif policy.type == PolicyType.HARD:
        if policy.id == "CALL_HOURS":
            start = _require(params, "start", str, policy.id)
            end = _require(params, "end", str, policy.id)
            try:
                start_time = time.fromisoformat(start)
                end_time = time.fromisoformat(end)
            except ValueError as exc:
                raise PolicyCompileError(f"CALL_HOURS: invalid time: {exc}") from exc
            if start_time >= end_time:
                raise PolicyCompileError("CALL_HOURS: start must be earlier than end")
            _require(params, "tz", str, policy.id)

    elif policy.type == PolicyType.CROSS_CALL:
        if policy.id == "MAX_ATTEMPTS":
            max_attempts = _require(params, "max_attempts", int, policy.id)
            if max_attempts < 1:
                raise PolicyCompileError("MAX_ATTEMPTS: max_attempts must be >= 1")
            _require(params, "tz", str, policy.id)

    elif policy.type == PolicyType.CONTENT:
        _compile_patterns(params, "patterns", policy.id)
        confidence = _require(params, "confidence", (int, float), policy.id)
        if not 0.0 <= float(confidence) <= 1.0:
            raise PolicyCompileError(f"{policy.id}: confidence must be between 0 and 1")
        if "safe_patterns" in params:
            _compile_patterns(params, "safe_patterns", policy.id)


class PolicyPack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policies: list[Policy]
    hash: str
    version: str
    source_dir: str | None = None

    @classmethod
    def load(cls, directory: str | Path) -> "PolicyPack":
        path = Path(directory)
        if not path.is_dir():
            raise PolicyCompileError(f"policy directory does not exist: {path}")

        policies: list[Policy] = []
        for yaml_path in sorted(path.glob("*.yaml")):
            try:
                raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
            except yaml.YAMLError as exc:
                raise PolicyCompileError(f"{yaml_path.name}: invalid YAML: {exc}") from exc
            if not isinstance(raw, dict):
                raise PolicyCompileError(f"{yaml_path.name}: policy must be a mapping")
            try:
                policy = Policy.model_validate(raw)
            except ValidationError as exc:
                raise PolicyCompileError(f"{yaml_path.name}: {exc}") from exc
            policies.append(policy)

        if not policies:
            raise PolicyCompileError(f"no policies found in {path}")

        ids = [policy.id for policy in policies]
        if len(ids) != len(set(ids)):
            duplicates = sorted({policy_id for policy_id in ids if ids.count(policy_id) > 1})
            raise PolicyCompileError(f"duplicate policy ids: {duplicates}")

        for policy in policies:
            _validate_policy(policy)

        policies.sort(key=lambda policy: policy.id)
        payload = [policy.model_dump(mode="json") for policy in policies]
        digest = stable_hash(payload)
        return cls(policies=policies, hash=digest, version=digest[:12], source_dir=str(path))

    def get(self, policy_id: str) -> Policy:
        for policy in self.policies:
            if policy.id == policy_id:
                return policy
        raise KeyError(policy_id)

    def enabled(self) -> list[Policy]:
        return [policy for policy in self.policies if policy.enabled]

    def by_type(self, policy_type: PolicyType) -> list[Policy]:
        return [policy for policy in self.enabled() if policy.type == policy_type]

    def ids(self) -> list[str]:
        return [policy.id for policy in self.policies]


def load_policy_pack(directory: str | Path) -> PolicyPack:
    return PolicyPack.load(directory)
