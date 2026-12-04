from pathlib import Path

from src.cli import main


def test_demo_and_verify_end_to_end(tmp_path: Path) -> None:
    out = tmp_path / "artifacts"
    assert main(["demo", "--calls", "30", "--out", str(out), "--seed", "4"]) == 0
    assert (out / "report.html").exists()
    assert (out / "metrics.json").exists()
    assert (out / "audit.db").exists()
    assert main(["verify", "--db", str(out / "audit.db")]) == 0
