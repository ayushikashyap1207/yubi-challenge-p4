from pathlib import Path

import pytest

from src.policies import PolicyCompileError, PolicyPack

ROOT = Path(__file__).resolve().parents[1]


def test_policy_pack_has_eight_policies(pack: PolicyPack) -> None:
    assert len(pack.policies) == 8
    assert pack.get("PII_BEFORE_VERIFY").tier == 1
    assert pack.get("NO_THREATS").tier == 2
    assert len(pack.hash) == 64
    assert pack.version == pack.hash[:12]


def test_policy_hash_is_stable() -> None:
    first = PolicyPack.load(ROOT / "policies")
    second = PolicyPack.load(ROOT / "policies")
    assert first.hash == second.hash


def test_invalid_policy_missing_param_fails(tmp_path: Path) -> None:
    (tmp_path / "broken.yaml").write_text(
        """
id: AI_DISCLOSURE
severity: high
type: temporal
description: broken
params: {}
""",
        encoding="utf-8",
    )
    with pytest.raises(PolicyCompileError):
        PolicyPack.load(tmp_path)


def test_invalid_regex_fails(tmp_path: Path) -> None:
    (tmp_path / "broken.yaml").write_text(
        """
id: BROKEN
severity: high
type: content
description: broken
params:
  confidence: 0.5
  patterns: ['[unclosed']
""",
        encoding="utf-8",
    )
    with pytest.raises(PolicyCompileError):
        PolicyPack.load(tmp_path)


def test_call_hours_start_must_precede_end(tmp_path: Path) -> None:
    (tmp_path / "hours.yaml").write_text(
        """
id: CALL_HOURS
severity: high
type: hard
description: broken hours
params:
  start: '19:00'
  end: '08:00'
  tz: Asia/Kolkata
""",
        encoding="utf-8",
    )
    with pytest.raises(PolicyCompileError):
        PolicyPack.load(tmp_path)
