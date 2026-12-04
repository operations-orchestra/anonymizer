"""The facade: one raw record in, one anonymized record out (dev-plan step 10).

For each record: who was on shift (``on_shift_any(t_event, t_recorded)``, Q1), their variants,
then for the text and every string value in ``fields``: the matcher, Pass 1's replacement, Pass 2
on Pass 1's rewritten text, and Pass 2's replacement, its spans clipped to the text outside Pass 1's
tokens (Q22, Q38). Every hint no finder span confirms goes to the hint referee with its candidate
person, and is replaced only if the referee says ``person`` (Q56). The author is removed, and its role
taken from ``on_shift(t_recorded)`` only (Q1, Q21).

Counters (Q10): ``replaced`` counts the role tokens written, ``removed`` the ``[person]``,
``[email]`` and ``[phone]`` tokens (Q46), ``found_by_model`` the tokens Pass 2 wrote (finder and
referee), ``unresolved_hints`` the hints left in the text (the referee said ``word``), and ``hints``
every hint Pass 1 made (step 27). A Pass 2 failure raises
``Pass2Unavailable`` and nothing is returned: the record is held back (Q16).
"""
from __future__ import annotations

import dataclasses
from collections import OrderedDict
from dataclasses import dataclass
import os
from pathlib import Path
from typing import Iterable, Mapping, Optional

from adapters.base import RawRecord

from anonymizer import Anonymized
from anonymizer import audit as _audit
from anonymizer.audit import Traced, TracedString
from anonymizer.matcher import match, role_token
from anonymizer.model import Pass2Unavailable, SpanModel, run_pass2
from anonymizer.people import PeopleDirectory
from anonymizer.referee import HintReferee, run_referee
from anonymizer.phones import DEFAULT_COUNTRIES, phone_pattern
from anonymizer.replace import pass1, pass1_edits, pass2, rewrite_paths, strip_author, to_original, token_stretches
from anonymizer.shiftlist import ShiftList
from anonymizer.types import Span
from anonymizer.variants import Variant, variants
from anonymizer.wordlists import common_words

__all__ = ["Pass1Anonymizer"]

Roles = Mapping[int, tuple[str, ...]]

# Seconds each Pass 2 call (one finder call per string, one referee call per hint) may take.
# Above LlamaReferee's worst case with its defaults (two 10 s attempts), so its own timeout fires first.
DEFAULT_PASS2_DEADLINE = 30.0


@dataclass
class _Counts:
    replaced: int = 0
    removed: int = 0
    found_by_model: int = 0
    unresolved_hints: int = 0
    hints: int = 0

    def add(self, spans: Iterable[Span], roles: Roles, by_model: bool = False) -> None:
        for s in spans:
            if s.kind not in ("email", "phone") and role_token(s.person_ids, roles) != "[person]":
                self.replaced += 1
            else:
                self.removed += 1
            self.found_by_model += by_model


def _union(spans: Iterable[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    """``spans`` sorted, with overlapping ones merged: a Pass 2 span over a Pass 1 token is one stretch."""
    out: list[tuple[int, int]] = []
    for a, b in sorted(spans):
        if out and a < out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return tuple(out)


class Pass1Anonymizer:
    """Pass 1 (shift list and people directory) followed by Pass 2: the span finder ``model``
    and the hint ``referee`` (design doc L3, "plug and play").

    Both are required settings, so no caller runs without Pass 2 by accident: ``model`` is a
    ``model.SpacyModel`` in use, a ``model.StubModel`` (finds nothing) in tests; ``referee`` is a
    ``referee.TagReferee`` or ``referee.LlamaReferee`` in use, a ``referee.FixedReferee`` in tests.

    ``pass2_deadline`` is the hard deadline, in seconds, on each Pass 2 call: a finder or referee
    that has not answered by then holds the record back (``Pass2Unavailable``, Q16), even if it
    hangs without raising. ``None`` waits for ever.

    ``phone_countries`` are the countries whose national phone numbers Pass 1 replaces
    (``phones.phone_pattern``, Q45); numbers written with ``+`` are replaced whatever the country.

    The variants of a crew are built once and kept, keyed by the frozenset of ids on shift, for
    the ``cache_size`` crews used last: records arrive roughly in time order, so a few suffice.
    """

    def __init__(self, people: PeopleDirectory, shifts: ShiftList, model: SpanModel, referee: HintReferee,
                 words: Optional[frozenset[str]] = None, cache_size: int = 64,
                 phone_countries: tuple[str, ...] = DEFAULT_COUNTRIES,
                 pass2_deadline: Optional[float] = DEFAULT_PASS2_DEADLINE):
        if pass2_deadline is not None and not pass2_deadline > 0:
            raise ValueError(f"pass2_deadline must be a positive number of seconds or None, not {pass2_deadline!r}")
        self.people = people
        self.shifts = shifts
        self.model = model
        self.referee = referee
        self.pass2_deadline = pass2_deadline
        self.words = words if words is not None else common_words()
        self.phones = phone_pattern(phone_countries)
        self._cache: OrderedDict[frozenset[int], tuple[Variant, ...]] = OrderedDict()
        self._cache_size = max(1, cache_size)

    def _variants(self, ids: Iterable[int]) -> tuple[Variant, ...]:
        key = frozenset(ids)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        vs = variants([self.people.get(i) for i in sorted(key)], self.words)
        self._cache[key] = vs
        if len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return vs

    def _candidate(self, hint: Span) -> str:
        """The person a hint may be, as the referee is told: given and family name, several
        people joined with " or " (a shared name)."""
        names = [f"{p.givenname} {p.familyname}" for p in map(self.people.get, hint.person_ids)]
        return " or ".join(names) or "a person on shift"

    def _rewrite(self, text: str, vs: tuple[Variant, ...], roles: Roles,
                 counts: _Counts) -> tuple[str, tuple[tuple[int, int], ...]]:
        """``text`` through both passes, and the stretches of it either pass replaced."""
        if not text:
            return text, ()
        r1 = pass1(text, match(text, vs, self.words, self.phones), roles)
        found = run_pass2(self.model, r1, self.pass2_deadline)
        edits = pass1_edits(text, r1.replaced, roles)
        final, applied = pass2(r1, found, roles, token_stretches(edits),
                               judge=lambda h: run_referee(self.referee, r1.text, h, self._candidate(h),
                                                           self.pass2_deadline))
        counts.add(r1.replaced, roles)
        counts.add(applied, roles, by_model=True)
        counts.hints += len(r1.hints)
        counts.unresolved_hints += sum(not any(s.start < h.end and h.start < s.end for s in applied)
                                       for h in r1.hints)
        spans = [(s.start, s.end) for s in r1.replaced] + [to_original(edits, s.start, s.end) for s in applied]
        return final, _union(spans)

    def trace(self, record: RawRecord) -> Traced:
        """``anonymize``, with what the audit needs besides: the stretches of the raw text that
        were replaced, and the number of hints Pass 2 left unresolved."""
        roles = self.shifts.on_shift_any(record.t_event, record.t_recorded)
        vs = self._variants(roles)
        at_recorded = self.shifts.on_shift(record.t_recorded)
        stripped, author_role = strip_author(record, at_recorded, [v for v in vs if v.person_id in at_recorded])
        counts = _Counts()
        text, replaced = self._rewrite(record.text, vs, roles, counts)
        traced: list[TracedString] = []

        def field(path: str, raw: str) -> str:
            final, stretches = self._rewrite(raw, vs, roles, counts)
            traced.append(TracedString(path, raw, final, stretches))
            return final

        fields = rewrite_paths(record.fields, field)
        out = dataclasses.replace(stripped, text=text, fields=fields)
        anonymized = Anonymized(out, author_role, counts.replaced, counts.removed, counts.found_by_model)
        return Traced(record, anonymized, replaced, counts.unresolved_hints, tuple(traced), counts.hints)

    def anonymize(self, record: RawRecord) -> Anonymized:
        """Both passes on ``record``. Raises ``Pass2Unavailable`` when Pass 2 fails (Q16)."""
        return self.trace(record).anonymized

    def audit(self, records: Iterable[RawRecord], dir: os.PathLike | str, *, n: int = 200, seed: int = 0,
              hint_cap: int = 50) -> Path:
        """Anonymize ``records``, draw the audit sample (``audit.sample``, Q17) and write it for
        review into ``dir`` (``audit.export``, Q18, Q19). Returns the file's path; once reviewed,
        ``audit.score(dir)`` gives recall and over-redaction.

        Records Pass 2 holds back never reach the Record, so they are left out of the sample.
        """
        traced = []
        for r in records:
            try:
                traced.append(self.trace(r))
            except Pass2Unavailable:
                continue
        return _audit.export(_audit.sample(traced, n=n, seed=seed, hint_cap=hint_cap), dir)
