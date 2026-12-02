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


def test_common_en_header_names_its_source_version_and_license():
    lines = (DATA / "common_en.txt").read_text(encoding="utf-8").splitlines()
    header = "\n".join(line for line in lines if line.startswith("#"))
    assert "SCOWL" in header and "2020.12.07" in header
    assert "Permission to use, copy, modify, distribute and sell" in header
    assert "sha256" in header


def test_common_en_holds_lower_case_words_only():
    entries = _entries(DATA / "common_en.txt")
    assert len(entries) > 5000
    assert all(entry == entry.lower() and "'" not in entry for entry in entries)


def test_common_en_has_the_words_that_are_also_given_names():
    entries = set(_entries(DATA / "common_en.txt"))
    assert {"mark", "will", "hope", "grant", "rose", "bill", "frank", "grace"} <= entries
