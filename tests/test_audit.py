"""Step 10 (Audit): sampling, export and scoring (Q17–Q20).

Synthetic records only. The export folder is a pytest ``tmp_path``, never the real ``audit/``.
"""
import json
import stat
from collections import Counter

import pytest

from adapters.base import RawRecord

from anonymizer import Anonymized
from anonymizer.audit import SAMPLE_FILE, Traced, export, sample


def traced(source, i, hints=0, text="x", anonymized_text=None, replaced=()):
    raw = RawRecord(source=source, native_id=str(i), t_event=0, t_recorded=0, text=text)
    out = RawRecord(source=source, native_id=str(i), t_event=0, t_recorded=0,
                    text=text if anonymized_text is None else anonymized_text)
    return Traced(raw, Anonymized(out, None, 0, 0, 0), tuple(replaced), hints)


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

def test_export_writes_one_line_per_record(tmp_path):
    s = [traced("elog", 1, text="Called Jane Doe.", anonymized_text="Called [HCAL DOC].", replaced=[(7, 15)]),
         traced("downtime", 2, text="José paged", anonymized_text="[person] paged", replaced=[(0, 4)])]
    path = export(s, tmp_path / "audit")
    assert path == tmp_path / "audit" / SAMPLE_FILE
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [json.loads(l) for l in lines] == [
        {"native_id": "1", "source": "elog", "raw": "Called Jane Doe.", "anonymized": "Called [HCAL DOC].",
         "replaced": [[7, 15]], "marked": [], "wrongly_replaced": []},
        {"native_id": "2", "source": "downtime", "raw": "José paged", "anonymized": "[person] paged",
         "replaced": [[0, 4]], "marked": [], "wrongly_replaced": []},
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
