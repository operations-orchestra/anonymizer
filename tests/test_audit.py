"""Step 10 (Audit): sampling, export and scoring (Q17–Q20).

Synthetic records only. The export folder is a pytest ``tmp_path``, never the real ``audit/``.
"""
import json
import stat
from collections import Counter

import pytest

from adapters.base import RawRecord

from anonymizer import Anonymized
from anonymizer.audit import SAMPLE_FILE, AuditScore, Traced, TracedString, export, sample, score


def traced(source, i, hints=0, text="x", anonymized_text=None, replaced=(), fields=()):
    """``fields``: (path, raw, anonymized, replaced) for each field string."""
    raw = RawRecord(source=source, native_id=str(i), t_event=0, t_recorded=0, text=text)
    out = RawRecord(source=source, native_id=str(i), t_event=0, t_recorded=0,
                    text=text if anonymized_text is None else anonymized_text)
    return Traced(raw, Anonymized(out, None, 0, 0, 0), tuple(replaced), hints,
                  tuple(TracedString(p, r, a, tuple(map(tuple, x))) for p, r, a, x in fields))


def population(elog=60, downtime=30, runcontrol=10, hinted=()):
    out = []
    for source, k in (("elog", elog), ("downtime", downtime), ("runcontrol", runcontrol)):
        out += [traced(source, i, hints=int((source, i) in hinted)) for i in range(k)]
    return out


def ids(records):
    return [(t.raw.source, t.raw.native_id) for t in records]


# --- box 3: seeded, stratified by source, plus records with hints up to a cap (Q17) ---

def test_the_same_seed_gives_the_same_sample_whatever_the_input_order():
    pop = population()
    a = sample(pop, n=20, seed=7, hint_cap=0)
    b = sample(list(reversed(pop)), n=20, seed=7, hint_cap=0)
    assert ids(a) == ids(b) and len(a) == 20


def test_another_seed_gives_another_sample():
    pop = population()
    assert ids(sample(pop, n=20, seed=1, hint_cap=0)) != ids(sample(pop, n=20, seed=2, hint_cap=0))


def test_the_sample_is_stratified_by_source():
    counts = Counter(t.raw.source for t in sample(population(), n=20, seed=3, hint_cap=0))
    assert counts == {"elog": 12, "downtime": 6, "runcontrol": 2}


def test_rounding_keeps_the_total_and_gives_small_sources_their_share():
    counts = Counter(t.raw.source for t in sample(population(70, 20, 10), n=7, seed=0, hint_cap=0))
    assert sum(counts.values()) == 7
    assert counts["elog"] == 5 and counts["downtime"] == 1 and counts["runcontrol"] == 1


def test_records_with_unresolved_hints_are_added_up_to_the_cap():
    hinted = {("elog", i) for i in range(40)}
    pop = population(hinted=hinted)
    s = sample(pop, n=10, seed=5, hint_cap=15)
    base = sample(pop, n=10, seed=5, hint_cap=0)
    extra = [t for t in s if ids([t])[0] not in set(ids(base))]
    assert len(s) == 25 and len(extra) == 15
    assert all(t.unresolved_hints for t in extra)


def test_the_cap_is_not_reached_when_few_records_have_hints():
    pop = population(hinted={("downtime", 0), ("downtime", 1)})
    s = sample(pop, n=5, seed=5, hint_cap=50)
    assert {("downtime", "0"), ("downtime", "1")} <= set(ids(s))
    assert len(s) <= 7


def test_a_sample_larger_than_the_population_takes_everything():
    pop = population(3, 2, 1)
    assert sorted(ids(sample(pop, n=200, seed=0, hint_cap=10))) == sorted(ids(pop))


def test_n_must_not_be_negative():
    with pytest.raises(ValueError):
        sample(population(), n=-1, seed=0, hint_cap=0)


# --- box 4: one JSONL line per record, into a git-ignored audit/ folder (Q18, Q19) ---

def test_export_writes_one_line_per_string(tmp_path):
    s = [traced("elog", 1, text="Called Jane Doe.", anonymized_text="Called [HCAL DOC].", replaced=[(7, 15)]),
         traced("downtime", 2, text="José paged", anonymized_text="[person] paged", replaced=[(0, 4)])]
    path = export(s, tmp_path / "audit")
    assert path == tmp_path / "audit" / SAMPLE_FILE
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(l) for l in lines] == [
        {"native_id": "1", "source": "elog", "path": "/text", "raw": "Called Jane Doe.",
         "anonymized": "Called [HCAL DOC].", "replaced": [[7, 15]], "marked": [], "wrongly_replaced": []},
        {"native_id": "2", "source": "downtime", "path": "/text", "raw": "José paged",
         "anonymized": "[person] paged", "replaced": [[0, 4]], "marked": [], "wrongly_replaced": []},
    ]
    assert "José" in lines[1]   # written as UTF-8, not escaped


def test_export_is_readable_by_its_owner_only(tmp_path):
    path = export([traced("elog", 1)], tmp_path / "audit")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_export_goes_only_into_a_folder_named_audit(tmp_path):
    with pytest.raises(ValueError, match="audit"):
        export([traced("elog", 1)], tmp_path / "review")


def test_export_never_overwrites_a_sample(tmp_path):
    export([traced("elog", 1)], tmp_path / "audit")
    with pytest.raises(FileExistsError):
        export([traced("elog", 2)], tmp_path / "audit")


# --- box 5: recall and over-redaction from the reviewed file ---

def reviewed(tmp_path, *entries):
    """A reviewed sample: ``entries`` are (raw, replaced, marked, wrongly_replaced), one record
    each, or (native_id, path, raw, replaced, marked, wrongly_replaced)."""
    folder = tmp_path / "audit"
    folder.mkdir()
    with open(folder / SAMPLE_FILE, "w", encoding="utf-8") as f:
        for i, e in enumerate(entries):
            nid, path, (raw, replaced, marked, wrong) = (str(i), "/text", e) if len(e) == 4 else (e[0], e[1], e[2:])
            f.write(json.dumps({"native_id": nid, "source": "elog", "path": path, "raw": raw, "anonymized": "?",
                                "replaced": replaced, "marked": marked, "wrongly_replaced": wrong}) + "\n")
    return folder


def test_recall_counts_every_marked_occurrence(tmp_path):
    #             0         1         2         3
    #             0123456789012345678901234567890123456
    raw_a = "Jane Doe paged Mark; Jane Doe again."
    folder = reviewed(tmp_path,
                      (raw_a, [[0, 8]], ["Jane Doe", "Mark"], []),       # 1 of 3 covered
                      ("Called Li Hua Yu.", [[7, 16]], ["Li Hua Yu"], []))  # 1 of 1
    s = score(folder)
    assert (s.marked, s.covered) == (4, 2)
    assert s.recall == 0.5


def test_an_occurrence_split_over_two_spans_counts_as_covered(tmp_path):
    s = score(reviewed(tmp_path, ("Jane Doe paged.", [[0, 4], [5, 8]], ["Jane Doe"], [])))
    assert s.recall == 1.0


def test_a_partly_covered_occurrence_is_missed(tmp_path):
    s = score(reviewed(tmp_path, ("Jane Doe paged.", [[0, 4]], ["Jane Doe"], [])))
    assert s.recall == 0.0


def test_marks_match_whole_words_only(tmp_path):
    s = score(reviewed(tmp_path, ("Mark marked Marker; Mark.", [[0, 4]], ["Mark"], [])))
    assert (s.marked, s.covered) == (2, 1)


def test_over_redaction_counts_replacements_listed_as_wrong(tmp_path):
    folder = reviewed(tmp_path,
                      ("Will check. Jane Doe paged.", [[0, 4], [12, 20]], ["Jane Doe"], ["Will"]),
                      ("Rose paged.", [[0, 4]], ["Rose"], []))
    s = score(folder)
    assert (s.replacements, s.wrong) == (3, 1)
    assert s.over_redaction == pytest.approx(1 / 3)
    assert s.recall == 1.0


def test_no_marks_or_no_replacements_give_no_ratio(tmp_path):
    s = score(reviewed(tmp_path, ("HB hot towers.", [], [], [])))
    assert (s.recall, s.over_redaction) == (None, None)


def test_a_mark_missing_from_the_raw_text_stops_scoring_without_showing_it(tmp_path):
    folder = reviewed(tmp_path, ("ok", [], [], []), ("Jane Doe paged.", [], ["Jnae Doe"], []))
    with pytest.raises(ValueError, match="line 2") as e:
        score(folder)
    assert "Jnae" not in str(e.value)


def test_a_wrong_replacement_matching_no_span_stops_scoring(tmp_path):
    with pytest.raises(ValueError, match="line 1"):
        score(reviewed(tmp_path, ("Will check.", [], [], ["Will"])))


def test_the_printed_score_holds_only_aggregates(tmp_path):
    s = score(reviewed(tmp_path, ("Jane Doe paged Mark.", [[0, 8]], ["Jane Doe", "Mark"], [])))
    out = str(s)
    assert "recall 0.500 (1/2 marked occurrences)" in out
    assert "over-redaction 0.000 (0/1 replacements)" in out
    assert "Jane" not in out and "Mark" not in out and "paged" not in out
    assert isinstance(s, AuditScore)


# --- box 7: the file export writes is the file score reads, once reviewers have marked it ---

def test_export_then_hand_marks_then_score(tmp_path):
    s = [traced("elog", 1, text="Called Jane Doe and Smith.", anonymized_text="Called [HCAL DOC] and Smith.",
                replaced=[(7, 15)]),
         traced("elog", 2, text="Will check HB.", anonymized_text="[person] check HB.", replaced=[(0, 4)])]
    path = export(s, tmp_path / "audit")
    entries = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()]
    entries[0]["marked"] = ["Jane Doe", "Smith"]           # a reviewer finds Smith, missed
    entries[1]["wrongly_replaced"] = ["Will"]              # and a word wrongly replaced
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries), encoding="utf-8")
    result = score(tmp_path / "audit")
    assert (result.records, result.recall, result.over_redaction) == (2, 0.5, 0.5)


# --- step 26, box 1: one entry per string, the text and each field path, each scored ---

NESTED = ("/fields/shift/checks/0/by", "Jane Doe", "[HCAL DOC]", [(0, 8)])
NO_NAME = ("/fields/status", "ok", "ok", [])


def test_export_writes_the_text_then_each_field_string_with_its_path(tmp_path):
    t = traced("elog", 1, text="HB hot towers.", fields=[NESTED, NO_NAME])
    entries = [json.loads(l) for l in export([t], tmp_path / "audit").read_text(encoding="utf-8").splitlines()]
    assert [(e["path"], e["raw"], e["anonymized"], e["replaced"]) for e in entries] == [
        ("/text", "HB hot towers.", "HB hot towers.", []),
        ("/fields/shift/checks/0/by", "Jane Doe", "[HCAL DOC]", [[0, 8]]),
        ("/fields/status", "ok", "ok", [])]
    assert {(e["source"], e["native_id"]) for e in entries} == {("elog", "1")}
    assert all(e["marked"] == [] and e["wrongly_replaced"] == [] for e in entries)


def test_traced_strings_list_the_text_first(tmp_path):
    t = traced("elog", 1, text="x", replaced=[(0, 1)], fields=[NESTED])
    assert [(s.path, s.raw, s.replaced) for s in t.strings] == [
        ("/text", "x", ((0, 1),)), ("/fields/shift/checks/0/by", "Jane Doe", ((0, 8),))]


def test_a_name_in_a_nested_field_is_scored(tmp_path):
    folder = reviewed(tmp_path,
                      ("1", "/text", "Called Smith.", [], ["Smith"], []),                        # missed
                      ("1", "/fields/shift/checks/0/by", "Jane Doe", [[0, 8]], ["Jane Doe"], []),  # covered
                      ("1", "/fields/shift/checks/1/by", "Mark", [], ["Mark"], []))                # missed
    s = score(folder)
    assert (s.records, s.strings, s.marked, s.covered) == (1, 3, 3, 1)


def test_a_field_with_no_name_is_scored_and_its_wrong_replacement_counts(tmp_path):
    folder = reviewed(tmp_path,
                      ("1", "/text", "Jane Doe paged.", [[0, 8]], ["Jane Doe"], []),
                      ("1", "/fields/status", "ok", [], [], []),
                      ("1", "/fields/system", "Will check", [[0, 4]], [], ["Will"]))
    s = score(folder)
    assert (s.records, s.strings, s.recall) == (1, 3, 1.0)
    assert (s.replacements, s.wrong) == (2, 1)


def test_the_slip_names_the_line_of_the_field_entry(tmp_path):
    folder = reviewed(tmp_path, ("1", "/text", "ok", [], [], []),
                      ("1", "/fields/by", "Jane Doe", [], ["Jnae Doe"], []))
    with pytest.raises(ValueError, match="line 2") as e:
        score(folder)
    assert "Jnae" not in str(e.value) and "/fields/by" not in str(e.value)


def test_an_entry_without_a_path_is_the_text(tmp_path):
    folder = tmp_path / "audit"
    folder.mkdir()
    (folder / SAMPLE_FILE).write_text(json.dumps({"native_id": "1", "source": "elog", "raw": "Jane Doe",
                                                  "anonymized": "?", "replaced": [[0, 8]],
                                                  "marked": ["Jane Doe"], "wrongly_replaced": []}) + "\n")
    assert (score(folder).strings, score(folder).recall) == (1, 1.0)


def test_the_printed_score_counts_records_and_strings(tmp_path):
    s = score(reviewed(tmp_path, ("1", "/text", "x", [], [], []), ("1", "/fields/by", "y", [], [], [])))
    assert str(s).startswith("audit of 1 records (2 strings):")
