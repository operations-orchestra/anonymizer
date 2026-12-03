"""The example rows of ``docs/slides.md`` as benchmark inputs, each with its right output (step 27).

Every row of the example slides (1/10 to 10/10) and of "Known failures · Output after each pass",
in the context its slide states. Rows about the author (4.6, 4.7, 10.5, 10.6), which Pass 2 never
sees, and the broken-Pass-2 row (2.1) are structural and are not run. Synthetic people only: the
tracked fixtures and the invented people of the tests. Moved here from ``docs/rescore_examples.py``,
which judged the rows by hand; the right outputs are now written down, one per text.

In an expected output, ``{{a|b}}`` accepts either ``a`` or ``b`` at that place: a person replaced by
their role or by ``[person]``, or a stretch the slides leave open (``Yuval`` may be a person, the
second ``Victor`` is ambiguous by design, Q60 c).
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

from adapters.base import RawRecord

from anonymizer.bench import BenchText
from anonymizer.people import Person, PeopleDirectory
from anonymizer.shiftlist import ShiftList

__all__ = ["slide_inputs"]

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
WILL_AL = frozenset({"will", "al"})

# Role tokens of the fixed roles (slides 3 to 7).
J, L, M, P, K = "[HCAL DOC]", "[DQM shifter]", "[DQM shifter/DCS shifter]", "[Shift leader]", "[Tracker DOC]"
S = "[Shift leader]"


def _either(*options: str) -> str:
    return "{{" + "|".join(options) + "}}"


def _fields(d: dict) -> str:
    return json.dumps(d, ensure_ascii=False)


# (row, texts, expected, people, roles, words) for a text; (row, record, expected) for a record.
_RECORDS: list[tuple[str, dict, tuple[str, ...]]] = [
    # 1/10 · whole pipeline (tracked shift list and on-call list, real word lists)
    ("1.1", dict(text="Called Jane Doe about HBP02; cc lihua.yu@example.org.", author="Jane Doe"),
     ("Called [DQM shifter/DCS shifter] about HBP02; cc [email].",)),
    ("1.2", dict(text="ok", fields={"note": "Li Hua Yu checked", "nested": {"by": "jdoe"}, "run": 7}),
     ("ok", _fields({"note": "[HCAL DOC] checked", "nested": {"by": "[DQM shifter/DCS shifter]"}, "run": 7}))),
    ("1.3", dict(text="Jane Doe handed over to Mohammad.", t_event=MORNING, t_recorded=EVENING),
     ("[DQM shifter/DCS shifter] handed over to [DQM shifter].",)),
    ("1.4", dict(text="Jane Doe, jdoe@example.org", t_event=GAP, t_recorded=GAP), ("[person], [email]",)),
    ("1.5", dict(text="Jane Doe and Smith checked HBP02."),
     ("[DQM shifter/DCS shifter] and [person] checked HBP02.",)),
    ("1.6", dict(text="ok", fields={"by": "Smith"}), ("ok", _fields({"by": "[person]"}))),
    # 2/10
    ("2.2", dict(text="The tracker tripped. Mark the run bad.", t_event=EVENING, t_recorded=EVENING),
     ("The tracker tripped. Mark the run bad.",)),
    ("2.3", dict(text="Paged Ingrid Solberg (isolberg).", t_event=GAP, t_recorded=GAP),
     ("Paged [HCAL on-call] ([HCAL on-call]).",)),
    ("2.4", dict(text="Called Mark about the tracker. Mohammad's plots look fine.", t_event=EVENING, t_recorded=EVENING),
     ("Called [Shift leader] about the tracker. [DQM shifter]'s plots look fine.",)),
    ("2.5", dict(text="Pieter van der Berg took over from Li Hua Yu.", t_event=MARCH2, t_recorded=MARCH2),
     ("[DQM shifter] took over from [Run coordinator].",)),
    ("2.6", dict(text="Jane Doe paged nobody.", t_event=GAP, t_recorded=GAP), ("[person] paged nobody.",)),
]

FX = (JANE, LI_HUA, MOHAMMAD, PIETER, MARK)
_JANE_MARK = {JANE: ROLES[JANE], MARK: ROLES[MARK]}
_NO_JANE = {k: v for k, v in ROLES.items() if k != JANE}
_MARKS_SHARED = {11: ("DQM shifter", "DCS shifter"), 12: ("DCS shifter", "HCAL DOC")}

_TEXTS: list[tuple[str, tuple[str, ...], tuple[str, ...], tuple[Any, ...], dict, Optional[frozenset[str]]]] = [
    # 3/10 · fixed roles
    ("3.1", ("Called Jane Doe and Li Hua Yu about HBP02.",), (f"Called {J} and {L} about HBP02.",), FX, ROLES, NO_WORDS),
    ("3.2", ("Jane Doe paged. Mark the run bad, said Mohammad.",), (f"{J} paged. Mark the run bad, said [person].",),
     (JANE, MARK), _JANE_MARK, frozenset({"mark"})),
    ("3.3", ("Straße ﬁx: Mo, then Li Hua Yu, then Pieter van der Berg; next, Jane.",),
     (f"Straße ﬁx: {M}, then {L}, then {P}; next, {J}.",), FX, ROLES, NO_WORDS),
    ("3.4", ("HB occupancy fine.",), ("HB occupancy fine.",), FX, ROLES, NO_WORDS),
    ("3.5", ("Asked Jane Doe.", "Asked Mohammad."), (f"Asked {J}.", f"Asked {M}."), FX, ROLES, NO_WORDS),
    ("3.6", ("Asked Jane Doe.",), ("Asked [person].",), FX, _NO_JANE, NO_WORDS),
    # 4/10 (4.6 and 4.7 are about the author: not run)
    ("4.1", ("Asked Jane's crew.", "Asked Jane’s crew."), (f"Asked {J}'s crew.", f"Asked {J}’s crew."), FX, ROLES, NO_WORDS),
    ("4.2", ("Asked Mark Ellis' crew.",), (f"Asked {K}'s crew.",), FX, ROLES, NO_WORDS),
    ("4.3", ("cc jdoe@example.org, ops@lists.example.net",), ("cc [email], [email]",), FX, ROLES, NO_WORDS),
    ("4.4", ("Jane's mail jdoe@example.org's inbox",), (f"{J}'s mail [email]'s inbox",), FX, ROLES, NO_WORDS),
    ("4.5", ("signed by Jane Doe",), (f"signed by {J}",), FX, ROLES, NO_WORDS),
    # 5/10 · Pass 2 finds names
    ("5.1", ("Jane Doe met Ola Nordmann and Kari at P5.",), (f"{J} met [person] and [person] at P5.",), FX, ROLES, NO_WORDS),
    ("5.2", ("Asked Mr. H. about it.",), (f"Asked {_either('Mr. [person]', '[person]')} about it.",), FX, ROLES, NO_WORDS),
    ("5.3", ("Ola Nordmann called.",), ("[person] called.",), FX, ROLES, NO_WORDS),
    ("5.4", ("Ola's plot, sent by ola at example dot org.",), ("[person]'s plot, sent by [person] at example dot org.",),
     FX, ROLES, NO_WORDS),
    ("5.5", ("Mark checked. Jane’s plot (jdoe@example.org) shows Ellis' HV; Kari said Mohamed's fix works.\n"
             "Mark: ok, cc Li Hua Yu.",),
     (f"{K} checked. {J}’s plot ([email]) shows {K}'s HV; [person] said {M}'s fix works.\n{K}: ok, cc {L}.",),
     FX, ROLES, frozenset({"mark"})),
    # 6/10 · matcher, everyone on shift
    ("6.1", ("Li Hua Yu called; later Yu Li Hua again.",), (f"{L} called; later {L} again.",), FX, ROLES, NO_WORDS),
    ("6.2", ("Helen Yu and Doe, Jane checked HBP02.",), (f"{L} and {J} checked HBP02.",), FX, ROLES, NO_WORDS),
    ("6.3", ("JANE  DOE, li-hua yu and Piéter van der Berg",), (f"{J}, {L} and {P}",), FX, ROLES, NO_WORDS),
    ("6.4", ("Haddadian wrote to Jane Doessel.",),
     (f"{_either('Haddadian', '[person]')} wrote to {J} {_either('Doessel', '[person]')}.",), FX, ROLES, NO_WORDS),
    ("6.5", ("余丽华 called.", "今天余丽华值班。"), (f"{L} called.", f"今天{L}值班。"), FX, ROLES, NO_WORDS),
    ("6.6", ("ssh by mhaddad at 03:00",), (f"ssh by {M} at 03:00",), FX, ROLES, NO_WORDS),
    ("6.7", ("Yu and Mo swapped; JD left.",), (f"{L} and {M} swapped; {J} left.",), FX, ROLES, NO_WORDS),
    # 7/10
    ("7.1", ("yu, MO and jd: nothing here.", "Yuval moved the Mobile rack; JDK updated."),
     ("yu, MO and jd: nothing here.", f"{_either('Yuval', '[person]')} moved the Mobile rack; JDK updated."),
     FX, ROLES, NO_WORDS),
    ("7.2", tuple(f"Paged {t} at noon." for t in ("Hadad", "Hdadad", "Pieterr", "Elis", "Mohamed", "Mohhammadd")),
     tuple(f"Paged {r} at noon." for r in (M, M, P, K, M, M)), FX, ROLES, NO_WORDS),
    ("7.3", tuple(f"Paged {t} at noon." for t in ("Hadxyd", "Mxhxmmxd", "Marc", "Ji", "lhyu")),
     tuple(f"Paged {_either('[person]', *r)} at noon." for r in ((M,), (M,), (K,), (J, L), (L,))), FX, ROLES, NO_WORDS),
    ("7.4", ("Mohammad, Muhammad, Muhamad, Mohammed and Mo called.",), (f"{M}, {M}, {M}, {M} and {M} called.",),
     FX, ROLES, NO_WORDS),
    ("7.5", ("Muhammad Haddad called.", "Mohamed Haddad called.", "Muhammad  Hadad called."),
     (f"{M} called.",) * 3, FX, ROLES, NO_WORDS),
    ("7.6", ("Mohammad, Haddad", "Mohammad Pieter", "Mohammad mhaddad"), (f"{M}, {M}", f"{M} {P}", f"{M} {M}"),
     FX, ROLES, NO_WORDS),
    ("7.7", ("he said 'Ellis' twice",), (f"he said '{K}' twice",), FX, ROLES, NO_WORDS),
    # 8/10 · Will Turner (Al) Shift leader; "will", "al" listed; "peter" listed for Pieter
    ("8.1", ("Asked Will to reset the crate.",), (f"Asked {S} to reset the crate.",), (WILL,), {7: SL}, WILL_AL),
    ("8.2", ("Will reset the crate.", "The fan tripped. Will reset it.", "Is it on? Will check.",
             "Note: Will reset it.", "Fans off.\nWill reset them", "Actions:\n  - Will reset the crate",
             'Fans off. "Will reset them"'),
     (f"{S} reset the crate.", f"The fan tripped. {S} reset it.", f"Is it on? {_either('Will', S)} check.",
      f"Note: {S} reset it.", f"Fans off.\n{S} reset them", f"Actions:\n  - {S} reset the crate",
      f'Fans off. "{S} reset them"'), (WILL,), {7: SL}, WILL_AL),
    ("8.3", ("ASKED WILL TO RESET IT",), (f"ASKED {S} TO RESET IT",), (WILL,), {7: SL}, WILL_AL),
    ("8.4", ("The crate will trip again.",), ("The crate will trip again.",), (WILL,), {7: SL}, WILL_AL),
    ("8.5", ("The fan tripped. Will Turner reset it.",), (f"The fan tripped. {S} reset it.",), (WILL,), {7: SL}, WILL_AL),
    ("8.6", ("Called Al about it.", "Al called."), (f"Called {S} about it.", f"{S} called."), (WILL,), {7: SL}, WILL_AL),
    ("8.7", ("Peter checked the cooling.",), (f"{S} checked the cooling.",), (PIETER,), {PIETER: SL},
     frozenset({"peter"})),
    # 9/10
    ("9.1", ("HB turned off the HO; HF is fine.",), ("HB turned off the HO; HF is fine.",), (HANA,), {21: SL}, JARGON),
    ("9.2", ("HB turned off the HO. Asked HB again.",), (f"{S} turned off the HO. Asked {S} again.",),
     (HB_NICK,), {22: SL}, JARGON),
    ("9.3", ("Remember to mark the run bad.",), ("Remember to mark the run bad.",), (MARK,), {MARK: SL}, JARGON),
    ("9.4", ("Turner checked it. The turner was off.",), (f"{S} checked it. The turner was off.",),
     (TURNER, TURNEY), {41: SL, 42: ("DQM shifter",)}, frozenset({"turner"})),
    ("9.5", ("cc jdoe@example.org.", "JDoe@Example.ORG"), ("cc [email].", "[email]"), FX, ROLES, NO_WORDS),
    ("9.6", ("hcal-ops.list+night@lists.example.net", "j.smith@sub.example.com"), ("[email]", "[email]"),
     FX, ROLES, NO_WORDS),
    ("9.7", ("Anna Kovacs Lind left.",), ("[DQM shifter] [HCAL DOC] left.",), (ANNA, BELA),
     {1: ("DQM shifter",), 2: ("HCAL DOC",)}, NO_WORDS),
    ("9.7b", ("Anna Kovacs Lindgren left.",), ("[DQM shifter] [HCAL DOC] left.",), (ANNA, GRETA),
     {1: ("DQM shifter",), 3: ("HCAL DOC",)}, NO_WORDS),
    # 10/10 (10.5 and 10.6 are about the author: not run)
    ("10.1", ("Called Mark, then Mark Osei.",), ("Called [DCS shifter], then [DCS shifter/HCAL DOC].",),
     (MARK_A, MARK_B), _MARKS_SHARED, NO_WORDS),
    ("10.2", ("Called Mark about it.",), ("Called [DCS shifter] about it.",), (MARK_A, MARK_B), _MARKS_SHARED, NO_WORDS),
    ("10.3", ("Called Mark about it.",), ("Called [person] about it.",), (MARK_A, MARK_B),
     {11: ("DQM shifter",), 12: ("HCAL DOC",)}, NO_WORDS),
    ("10.4", ("Jane handed over to Jane Ito; Jane Doe was off.",),
     ("[person] handed over to [HCAL DOC]; [DQM shifter] was off.",), (JANE, JANE_ITO),
     {JANE: ("DQM shifter",), 31: ("HCAL DOC",)}, NO_WORDS),
    # Known failures · each person alone on shift as Shift leader, the tracked word lists (step 24)
    ("K.1", ("Mark marked the Mark 1 prototype as failed.",), (f"{S} marked the Mark 1 prototype as failed.",),
     (MARK_I,), {61: SL}, None),
    ("K.2", ("Victor tested two cases, the victor was Case A",), (f"{S} tested two cases, the victor was Case A",),
     (VICTOR,), {62: SL}, None),
    ("K.3", ("Victor tested two cases. Victor was Case A",),
     (f"{S} tested two cases. {_either('Victor', S)} was Case A",), (VICTOR,), {62: SL}, None),
    ("K.5", ("Will willed the rack to win and somehow it worked on the second pass. Will will record the result.",),
     (f"{S} willed the rack to win and somehow it worked on the second pass. {S} will record the result.",),
     (WILL_W,), {63: SL}, None),
]


def _slide(row: str) -> str:
    return "known failures" if row.startswith("K") else f"slide {row.split('.')[0]}"


def slide_inputs(directory: PeopleDirectory, shifts: ShiftList) -> list[BenchText]:
    """Every slide row as an input, with its right output; ``directory`` and ``shifts`` are the
    tracked fixtures (``people.example.yaml`` with its overlay, ``shiftlist.example``, ``oncall.example``)."""
    out: list[BenchText] = []
    for row, r, expected in _RECORDS:
        r = dict(r)
        rec = RawRecord(source="elog", native_id=row, t_event=r.pop("t_event", MORNING),
                        t_recorded=r.pop("t_recorded", MORNING), text=r.pop("text"),
                        author=r.pop("author", None), fields=r.pop("fields", {}))
        out.append(BenchText("slides", row, rec.text, expected=expected, record=rec, directory=directory,
                             shifts=shifts, group=_slide(row)))
    for row, texts, expected, people, roles, words in _TEXTS:
        assert len(texts) == len(expected), row
        persons = tuple(directory.get(p) if isinstance(p, int) else p for p in people)
        out.append(BenchText("slides", row, texts[0], people=persons, roles=roles, words=words, more=texts[1:],
                             expected=expected, group=_slide(row)))
    return out
