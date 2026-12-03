"""Re-score the example rows of ``docs/slides.md`` with today's Pass 2 setups.

Every row of the example slides (1/10 to 10/10) and of "Known failures · Output after each pass"
is run through the whole anonymizer (Pass 1, then Pass 2 with a span finder and a hint referee)
in the context its slide states. Synthetic people and shifts only: the tracked fixtures and the
invented people of the tests.

Setups:

- ``p1``: Pass 1 alone (no finder, every hint left);
- ``trf``: the ``trf`` setup, ``en_core_web_trf`` finder + tag referee (Q48);
- ``qwen``: Qwen3-8B as finder (``finder.LlamaFinder``, the step 22 probe client) and as referee;
- ``both``: the spans of ``trf`` and Qwen3-8B together, Qwen3-8B as referee.

Run in the image, with ``llama-server`` on the host::

    python docs/rescore_examples.py --llm http://host.docker.internal:8080 --allow host.docker.internal \
        --json /tmp/rescore.json

It prints each row's output per setup; the slides' marks are judged from them by hand.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from adapters.base import RawRecord

from anonymizer import Pass2Unavailable
from anonymizer.anonymizer import Pass1Anonymizer, _Counts
from anonymizer.finder import LlamaFinder
from anonymizer.model import StubModel
from anonymizer.people import Person, YamlPeopleDirectory
from anonymizer.referee import FixedReferee, LlamaReferee
from anonymizer.setups import load_setup
from anonymizer.shiftlist import ShiftList
from anonymizer.variants import variants

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
ZURICH = ZoneInfo("Europe/Zurich")
MORNING = int(datetime(2040, 3, 1, 10, 0, tzinfo=ZURICH).timestamp())
EVENING = int(datetime(2040, 3, 1, 18, 0, tzinfo=ZURICH).timestamp())
GAP = int(datetime(2040, 3, 2, 3, 0, tzinfo=ZURICH).timestamp())
MARCH2 = int(datetime(2040, 3, 2, 10, 0, tzinfo=ZURICH).timestamp())

JANE, LI_HUA, MOHAMMAD, PIETER, MARK = 123456, 234567, 345678, 456789, 567890
ROLES = {JANE: ("HCAL DOC",), LI_HUA: ("DQM shifter",), MOHAMMAD: ("DQM shifter", "DCS shifter"),
         PIETER: ("Shift leader",), MARK: ("Tracker DOC",)}
NO_WORDS: frozenset[str] = frozenset()
SL = ("Shift leader",)

WILL = Person(id=7, familyname="Turner", givenname="Will", nicknames=("Al",))
HANA = Person(id=21, familyname="Berg", givenname="Hana")
HB_NICK = Person(id=22, familyname="Brandt", givenname="Hugo", nicknames=("HB",))
ANNA = Person(id=1, familyname="Kovacs", givenname="Anna")
BELA = Person(id=2, familyname="Lind", givenname="Bela", nicknames=("Kovacs",))
GRETA = Person(id=3, familyname="Lindgren", givenname="Greta", nicknames=("Kovacs",))
MARK_A = Person(id=11, familyname="Ellis", givenname="Mark")
MARK_B = Person(id=12, familyname="Osei", givenname="Mark")
JANE_ITO = Person(id=31, familyname="Ito", givenname="Jane")
TURNER = Person(id=41, familyname="Turner", givenname="Anneliese")
TURNEY = Person(id=42, familyname="Turney", givenname="Bartholomew")
MARK_I = Person(id=61, familyname="Illaria", givenname="Mark")
VICTOR = Person(id=62, familyname="Knuteson", givenname="Victor")
WILL_W = Person(id=63, familyname="Williamson", givenname="Will")
JARGON = frozenset({"hb", "he", "hf", "ho", "mark"})
KF_WORDS = frozenset({"mark", "marked", "will", "willed"})


@dataclass
class Case:
    """One slide row: one or more texts (or one record), in one context."""
    row: str                         # slide · row, as on the slides
    texts: tuple[str, ...] = ()
    people: tuple[Any, ...] = ()     # Person objects, or directory ids
    roles: dict = field(default_factory=dict)
    words: frozenset[str] = NO_WORDS
    record: Optional[dict] = None    # a full record against the tracked shift list


def cases() -> list[Case]:
    fx = tuple(ROLES)
    jane_mark = {JANE: ROLES[JANE], MARK: ROLES[MARK]}
    no_jane = {k: v for k, v in ROLES.items() if k != JANE}
    c = [
        # 1/10 · whole pipeline (tracked shift list, real word lists)
        Case("1.1", record=dict(text="Called Jane Doe about HBP02; cc lihua.yu@example.org.", author="Jane Doe")),
        Case("1.2", record=dict(text="ok", fields={"note": "Li Hua Yu checked", "nested": {"by": "jdoe"}, "run": 7})),
        Case("1.3", record=dict(text="Jane Doe handed over to Mohammad.", t_event=MORNING, t_recorded=EVENING)),
        Case("1.4", record=dict(text="Jane Doe, jdoe@example.org", t_event=GAP, t_recorded=GAP)),
        Case("1.5", record=dict(text="Jane Doe and Smith checked HBP02.")),
        Case("1.6", record=dict(text="ok", fields={"by": "Smith"})),
        # 2/10 (2.1, a broken Pass 2, is structural: not run)
        Case("2.2", record=dict(text="The tracker tripped. Mark the run bad.", t_event=EVENING, t_recorded=EVENING)),
        Case("2.3", record=dict(text="Paged Ingrid Solberg (isolberg).", t_event=GAP, t_recorded=GAP)),
        Case("2.4", record=dict(text="Called Mark about the tracker. Mohammad's plots look fine.",
                                t_event=EVENING, t_recorded=EVENING)),
        Case("2.5", record=dict(text="Pieter van der Berg took over from Li Hua Yu.", t_event=MARCH2, t_recorded=MARCH2)),
        Case("2.6", record=dict(text="Jane Doe paged nobody.", t_event=GAP, t_recorded=GAP)),
        # 3/10 · fixed roles
        Case("3.1", ("Called Jane Doe and Li Hua Yu about HBP02.",), fx, ROLES),
        Case("3.2", ("Jane Doe paged. Mark the run bad, said Mohammad.",), (JANE, MARK), jane_mark, frozenset({"mark"})),
        Case("3.3", ("Straße ﬁx: Mo, then Li Hua Yu, then Pieter van der Berg; next, Jane.",), fx, ROLES),
        Case("3.4", ("HB occupancy fine.",), fx, ROLES),
        Case("3.5", ("Asked Jane Doe.", "Asked Mohammad."), fx, ROLES),
        Case("3.6", ("Asked Jane Doe.",), fx, no_jane),
        # 4/10 (4.6 and 4.7 are about the author, which Pass 2 never sees: not run)
        Case("4.1", ("Asked Jane's crew.", "Asked Jane’s crew."), fx, ROLES),
        Case("4.2", ("Asked Mark Ellis' crew.",), fx, ROLES),
        Case("4.3", ("cc jdoe@example.org, ops@lists.example.net",), fx, ROLES),
        Case("4.4", ("Jane's mail jdoe@example.org's inbox",), fx, ROLES),
        Case("4.5", ("signed by Jane Doe",), fx, ROLES),
        # 5/10
        Case("5.1", ("Jane Doe met Ola Nordmann and Kari at P5.",), fx, ROLES),
        Case("5.2", ("Asked Mr. H. about it.",), fx, ROLES),
        Case("5.3", ("Ola Nordmann called.",), fx, ROLES),
        Case("5.4", ("Ola's plot, sent by ola at example dot org.",), fx, ROLES),
        Case("5.5", ("Mark checked. Jane’s plot (jdoe@example.org) shows Ellis' HV; Kari said Mohamed's fix works.\n"
                     "Mark: ok, cc Li Hua Yu.",), fx, ROLES, frozenset({"mark"})),
        # 6/10 · matcher, everyone on shift
        Case("6.1", ("Li Hua Yu called; later Yu Li Hua again.",), fx, ROLES),
        Case("6.2", ("Helen Yu and Doe, Jane checked HBP02.",), fx, ROLES),
        Case("6.3", ("JANE  DOE, li-hua yu and Piéter van der Berg",), fx, ROLES),
        Case("6.4", ("Haddadian wrote to Jane Doessel.",), fx, ROLES),
        Case("6.5", ("余丽华 called.", "今天余丽华值班。"), fx, ROLES),
        Case("6.6", ("ssh by mhaddad at 03:00",), fx, ROLES),
        Case("6.7", ("Yu and Mo swapped; JD left.",), fx, ROLES),
        # 7/10
        Case("7.1", ("yu, MO and jd: nothing here.", "Yuval moved the Mobile rack; JDK updated."), fx, ROLES),
        Case("7.2", tuple(f"Paged {t} at noon." for t in ("Hadad", "Hdadad", "Pieterr", "Elis", "Mohamed", "Mohhammadd")), fx, ROLES),
        Case("7.3", tuple(f"Paged {t} at noon." for t in ("Hadxyd", "Mxhxmmxd", "Marc", "Ji", "lhyu")), fx, ROLES),
        Case("7.4", ("Mohammad, Muhammad, Muhamad, Mohammed and Mo called.",), fx, ROLES),
        Case("7.5", ("Muhammad Haddad called.", "Mohamed Haddad called.", "Muhammad  Hadad called."), fx, ROLES),
        Case("7.6", ("Mohammad, Haddad", "Mohammad Pieter", "Mohammad mhaddad"), fx, ROLES),
        Case("7.7", ("he said 'Ellis' twice",), fx, ROLES),
        # 8/10 · Will Turner (Al) Shift leader; "will", "al" listed; "peter" listed for Pieter
        Case("8.1", ("Asked Will to reset the crate.",), (WILL,), {7: SL}, frozenset({"will", "al"})),
        Case("8.2", ("Will reset the crate.", "The fan tripped. Will reset it.", "Is it on? Will check.",
                     "Note: Will reset it.", "Fans off.\nWill reset them", "Actions:\n  - Will reset the crate",
                     'Fans off. "Will reset them"'), (WILL,), {7: SL}, frozenset({"will", "al"})),
        Case("8.3", ("ASKED WILL TO RESET IT",), (WILL,), {7: SL}, frozenset({"will", "al"})),
        Case("8.4", ("The crate will trip again.",), (WILL,), {7: SL}, frozenset({"will", "al"})),
        Case("8.5", ("The fan tripped. Will Turner reset it.",), (WILL,), {7: SL}, frozenset({"will", "al"})),
        Case("8.6", ("Called Al about it.", "Al called."), (WILL,), {7: SL}, frozenset({"will", "al"})),
        Case("8.7", ("Peter checked the cooling.",), (PIETER,), {PIETER: SL}, frozenset({"peter"})),
        # 9/10
        Case("9.1", ("HB turned off the HO; HF is fine.",), (HANA,), {21: SL}, JARGON),
        Case("9.2", ("HB turned off the HO. Asked HB again.",), (HB_NICK,), {22: SL}, JARGON),
        Case("9.3", ("Remember to mark the run bad.",), (MARK,), {MARK: SL}, JARGON),
        Case("9.4", ("Turner checked it. The turner was off.",), (TURNER, TURNEY), {41: SL, 42: ("DQM shifter",)},
             frozenset({"turner"})),
        Case("9.5", ("cc jdoe@example.org.", "JDoe@Example.ORG"), fx, ROLES),
        Case("9.6", ("hcal-ops.list+night@lists.example.net", "j.smith@sub.example.com"), fx, ROLES),
        Case("9.7", ("Anna Kovacs Lind left.",), (ANNA, BELA), {1: ("DQM shifter",), 2: ("HCAL DOC",)}),
        Case("9.7b", ("Anna Kovacs Lindgren left.",), (ANNA, GRETA), {1: ("DQM shifter",), 3: ("HCAL DOC",)}),
        # 10/10 (10.5 and 10.6 are about the author: not run)
        Case("10.1", ("Called Mark, then Mark Osei.",), (MARK_A, MARK_B),
             {11: ("DQM shifter", "DCS shifter"), 12: ("DCS shifter", "HCAL DOC")}),
        Case("10.2", ("Called Mark about it.",), (MARK_A, MARK_B),
             {11: ("DQM shifter", "DCS shifter"), 12: ("DCS shifter", "HCAL DOC")}),
        Case("10.3", ("Called Mark about it.",), (MARK_A, MARK_B), {11: ("DQM shifter",), 12: ("HCAL DOC",)}),
        Case("10.4", ("Jane handed over to Jane Ito; Jane Doe was off.",), (JANE, JANE_ITO),
             {JANE: ("DQM shifter",), 31: ("HCAL DOC",)}),
        # Known failures · each person alone on shift as Shift leader
        Case("K.1", ("Mark marked the Mark 1 prototype as failed.",), (MARK_I,), {61: SL}, KF_WORDS),
        Case("K.2", ("Victor tested two cases, the victor was Case A",), (VICTOR,), {62: SL}, KF_WORDS),
        Case("K.3", ("Victor tested two cases. Victor was Case A",), (VICTOR,), {62: SL}, KF_WORDS),
        Case("K.4", ("Victor tested two cases, the victor was Case A", "Victor tested two cases. Victor was Case A"),
             (VICTOR,), {62: SL}, KF_WORDS | {"victor"}),
        Case("K.5", ("Will willed the rack to win and somehow it worked on the second pass. Will will record the result.",),
             (WILL_W,), {63: SL}, KF_WORDS),
    ]
    return c


class Directory:
    """The people of one case, looked up by id (the anonymizer asks only ``get``)."""

    def __init__(self, people):
        self.people = {p.id: p for p in people}

    def get(self, i):
        return self.people[i]


class Both:
    """Spans of two finders together (the combined setup proposed in step 22)."""

    def __init__(self, a, b):
        self.a, self.b = a, b

    def find(self, text, hints):
        return list(self.a.find(text, hints)) + list(self.b.find(text, hints))


def run_case(case: Case, setup, directory, shifts) -> list:
    model, referee = setup
    if case.record is not None:
        r = dict(case.record)
        rec = RawRecord(source="elog", native_id="1", t_event=r.pop("t_event", MORNING),
                        t_recorded=r.pop("t_recorded", MORNING), text=r.pop("text"),
                        author=r.pop("author", None), fields=r.pop("fields", {}))
        a = Pass1Anonymizer(directory, shifts, model, referee, pass2_deadline=120)
        try:
            out = a.anonymize(rec)
        except Pass2Unavailable as e:
            return [f"HELD BACK: {e}"]
        return [out.record.text] + ([json.dumps(out.record.fields, ensure_ascii=False)] if out.record.fields else [])
    people = [directory.get(p) if isinstance(p, int) else p for p in case.people]
    a = Pass1Anonymizer(Directory(people), None, model, referee, words=case.words, pass2_deadline=120)
    vs = variants(people, case.words)
    outs = []
    for t in case.texts:
        try:
            outs.append(a._rewrite(t, vs, case.roles, _Counts())[0])
        except Pass2Unavailable as e:
            outs.append(f"HELD BACK: {e}")
    return outs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--llm", required=True, help="llama-server url for Qwen3-8B")
    ap.add_argument("--allow", action="append", default=[])
    ap.add_argument("--json", type=Path)
    args = ap.parse_args(argv)
    directory = YamlPeopleDirectory(FIXTURES / "people.example.yaml", FIXTURES / "people.overlay.example.yaml")
    shifts = ShiftList.load(directory, FIXTURES / "shiftlist.example", FIXTURES / "oncall.example")
    trf = load_setup("trf")
    qwen_finder = LlamaFinder(args.llm, args.allow, model="qwen3-8b", timeout=120)
    qwen_referee = LlamaReferee(args.llm, args.allow, model="qwen3-8b", timeout=120)
    setups = {
        "p1": (StubModel(), FixedReferee("word")),
        "trf": (trf.model, trf.referee),
        "qwen": (qwen_finder, qwen_referee),
        "both": (Both(trf.model, qwen_finder), qwen_referee),
    }
    report = {}
    for case in cases():
        report[case.row] = {"input": list(case.texts) or [case.record["text"]],
                            **{name: run_case(case, s, directory, shifts) for name, s in setups.items()}}
        print(f"== {case.row}")
        for i, t in enumerate(report[case.row]["input"]):
            print(f"   in   {t!r}")
        for name in setups:
            print(f"   {name:<4} {report[case.row][name]}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
