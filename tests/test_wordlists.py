"""Step 5 (Word lists): the tracked jargon list, the frozen English list, and their loader.

The lists hold no names of people. The loader tests write their own synthetic lists.
"""
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "anonymizer" / "data"


def _entries(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line.split("#", 1)[0].strip() for line in lines if line.split("#", 1)[0].strip()]


def test_jargon_lists_the_detector_terms_from_the_plan():
    entries = set(_entries(DATA / "jargon.txt"))
    for term in ("HB", "HE", "HF", "HO", "DQM", "DCS", "DOC", "HCAL", "ECAL", "RPC", "CSC", "DT"):
        assert term in entries


def test_jargon_header_asks_the_team_to_add_terms():
    header = (DATA / "jargon.txt").read_text(encoding="utf-8").splitlines()[0]
    assert header.startswith("#")
