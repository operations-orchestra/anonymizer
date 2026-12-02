"""The facade: one raw record in, one anonymized record out (dev-plan step 10).

For each record: who was on shift (``on_shift_any(t_event, t_recorded)``, Q1), their variants,
then for the text and every string value in ``fields``: the matcher, Pass 1's replacement, Pass 2
on Pass 1's rewritten text, and Pass 2's replacement (Q22). The author is removed, and its role
taken from ``on_shift(t_recorded)`` only (Q1, Q21).

Counters (Q10): ``replaced`` counts the role tokens written, ``removed`` the ``[person]`` and
``[email]`` tokens, and ``found_by_model`` the tokens Pass 2 wrote. A Pass 2 failure raises
``Pass2Unavailable`` and nothing is returned: the record is held back (Q16).
"""
from __future__ import annotations

import dataclasses
from collections import OrderedDict
from dataclasses import dataclass
from typing import Iterable, Mapping, Optional

from adapters.base import RawRecord

from anonymizer import Anonymized
from anonymizer.matcher import match, role_token
from anonymizer.model import SpanModel, StubModel, run_pass2
from anonymizer.people import PeopleDirectory
from anonymizer.replace import pass1, pass2, rewrite_fields, strip_author
from anonymizer.shiftlist import ShiftList
from anonymizer.types import Span
from anonymizer.variants import Variant, variants
from anonymizer.wordlists import common_words

__all__ = ["Pass1Anonymizer"]

Roles = Mapping[int, tuple[str, ...]]


@dataclass
class _Counts:
    replaced: int = 0
    removed: int = 0
    found_by_model: int = 0

    def add(self, spans: Iterable[Span], roles: Roles, by_model: bool = False) -> None:
        for s in spans:
            if s.kind != "email" and role_token(s.person_ids, roles) != "[person]":
                self.replaced += 1
            else:
                self.removed += 1
            self.found_by_model += by_model


class Pass1Anonymizer:
    """Pass 1 (shift list and people directory) followed by Pass 2 (``model``, a stub by default).

    The variants of a crew are built once and kept, keyed by the frozenset of ids on shift, for
    the ``cache_size`` crews used last: records arrive roughly in time order, so a few suffice.
    """

    def __init__(self, people: PeopleDirectory, shifts: ShiftList, model: Optional[SpanModel] = None,
                 words: Optional[frozenset[str]] = None, cache_size: int = 64):
        self.people = people
        self.shifts = shifts
        self.model = model if model is not None else StubModel()
        self.words = words if words is not None else common_words()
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

    def _rewrite(self, text: str, vs: tuple[Variant, ...], roles: Roles, counts: _Counts) -> str:
        if not text:
            return text
        r1 = pass1(text, match(text, vs, self.words), roles)
        found = run_pass2(self.model, r1)
        final, applied = pass2(r1, found, roles)
        counts.add(r1.replaced, roles)
        counts.add(applied, roles, by_model=True)
        return final

    def anonymize(self, record: RawRecord) -> Anonymized:
        roles = self.shifts.on_shift_any(record.t_event, record.t_recorded)
        vs = self._variants(roles)
        at_recorded = self.shifts.on_shift(record.t_recorded)
        stripped, author_role = strip_author(record, at_recorded, [v for v in vs if v.person_id in at_recorded])
        counts = _Counts()
        rewrite = lambda s: self._rewrite(s, vs, roles, counts)  # noqa: E731
        out = dataclasses.replace(stripped, text=rewrite(record.text),
                                  fields=rewrite_fields(record.fields, rewrite))
        return Anonymized(out, author_role, counts.replaced, counts.removed, counts.found_by_model)
