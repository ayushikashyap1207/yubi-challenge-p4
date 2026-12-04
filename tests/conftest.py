from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.policies import PolicyPack  # noqa: E402


@pytest.fixture(scope="session")
def pack() -> PolicyPack:
    return PolicyPack.load(ROOT / "policies")
