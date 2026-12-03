"""Step 5 (Word lists): the tracked jargon list, the frozen English list, and their loader.

The lists hold no names of people. The loader tests write their own synthetic lists.
"""
from pathlib import Path

from anonymizer.normalise import normalise
from anonymizer.wordlists import COMMON_EN, JARGON, NAME_WORDS, common_words, load_word_lists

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


def test_loader_returns_one_frozenset_of_normalised_forms(tmp_path):
    jargon = tmp_path / "jargon.txt"
    jargon.write_text("# a comment\n\nHCAL\nDOC  # trailing comment\nLi-Hua\n", encoding="utf-8")
    english = tmp_path / "english.txt"
    english.write_text("café\nmark\nstraße\n   \n", encoding="utf-8")
    words = load_word_lists(jargon, english)
    assert isinstance(words, frozenset)
    assert words == {"hcal", "doc", "li hua", "cafe", "mark", "strasse"}


def test_loader_skips_entries_that_fold_to_nothing(tmp_path):
    path = tmp_path / "words.txt"
    path.write_text("\u00ad\nrun\n", encoding="utf-8")
    assert load_word_lists(path) == {"run"}


def test_default_lists_are_the_tracked_files():
    assert JARGON == DATA / "jargon.txt" and COMMON_EN == DATA / "common_en.txt"
    assert NAME_WORDS == DATA / "name_words.txt"
    words = common_words()
    assert words == load_word_lists(JARGON, COMMON_EN, NAME_WORDS)
    assert {"hcal", "he", "doc", "mark", "cafe"} <= words
    assert all(normalise(word).text == word for word in words)
    assert common_words() is words


def test_jargon_has_the_cms_workbook_glossary_terms():
    entries = set(_entries(DATA / "jargon.txt"))
    assert {"CMSSW", "CRAB", "PhEDEx", "XDAQ", "MadGraph", "HGCAL", "CRUZET", "Tier0", "IGUANA", "PYTHIA"} <= entries


def test_jargon_leaves_out_glossary_terms_that_are_given_names():
    # Held back on purpose: matching these as jargon would weaken matching of people with that name.
    entries = {entry.casefold() for entry in _entries(DATA / "jargon.txt")}
    assert not {"victor", "alice", "ann", "rob", "susy", "ping", "roi", "bran", "bu", "fu", "mao"} & entries


# --- dev-plan step 24, box 1: names that are English words but not in common_en.txt (Q60 a) ---

def test_name_words_holds_names_that_are_words_missing_from_the_english_list():
    entries = _entries(DATA / "name_words.txt")
    assert {"victor", "dean", "june", "hunter"} <= set(entries)
    assert all(entry == entry.lower() for entry in entries)
    assert not set(entries) & set(_entries(DATA / "common_en.txt"))  # only what the English list lacks
    assert len(entries) == len(set(entries))


def test_name_words_header_says_what_belongs_in_it():
    header = (DATA / "name_words.txt").read_text(encoding="utf-8").splitlines()[0]
    assert header.startswith("#") and "Q60" in header


def test_name_words_are_common_words():
    assert {"victor", "dean", "june", "hunter", "grace", "rose"} <= common_words()
