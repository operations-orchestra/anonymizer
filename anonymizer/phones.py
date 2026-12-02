"""Phone numbers: found by pattern in Pass 1, next to the e-mail regex (dev-plan step 14, Q44–Q46).

Every phone number becomes ``[phone]`` (``Span.kind == "phone"``, reason ``pattern``), whoever it
belongs to, and is counted as removed. Three forms are caught (Q45):

- **International**, always, whatever the country: ``+`` and the country code, an optional
  ``(0)``, then 9 to 15 digits in all (country code included), in groups split by single spaces,
  dots, hyphens or slashes: ``+41 22 767 12 34``, ``+41 (0)22 767 12 34``, ``+41227671234``.
- **National**, for the configured countries only, and only written with separators, so a bare
  run of digits is never one: ``022 767 12 34``, ``076/555.12.34``, ``(022) 767 12 34``.
- **Short internal extensions** (4 to 6 digits), and bare 10-digit national numbers, only right
  after a cue word: ``tel``, ``phone``, ``call``, ``ext``, ``mobile`` (any case, then an optional
  ``.`` or ``:`` and spaces), or ``x`` written against the number (``x71234``), so that
  "2 x 1234 bunches" is left alone. The span is the number, not the cue word.

A number never starts or ends inside a longer run of letters or digits, so run numbers, fill
numbers, dates and timestamps survive.
"""
from __future__ import annotations

import re

from anonymizer.types import Span

__all__ = ["find_phones", "phone_pattern"]

# National numbers with separators, by country: a leading 0, then the groups in use there.
_NATIONAL = {
    # 0xx xxx xx xx, 0xx xxx xxxx, (0xx) xxx xx xx
    "CH": r"(?:0\d{2}|\(0\d{2}\))[ ./-]?\d{3}(?:[ .-]\d{2}[ .-]\d{2}|[ .-]\d{4})",
}

_SEP = r"[ ./-]"
_INTERNATIONAL = rf"\+\d{{1,3}}(?:{_SEP}?\(0\))?(?:{_SEP}?\d){{6,14}}"
_CUE = r"(?i:\b(?:tel|phone|call|ext|mobile)\b\.?:?\s*|(?<![\w])x\.?)"
_EXTENSION = r"\d{4,6}|0\d{9}"
_INTERNATIONAL_DIGITS = range(9, 16)


def phone_pattern() -> re.Pattern:
    """The compiled phone pattern."""
    national = "|".join(_NATIONAL.values())
    return re.compile(
        rf"(?<![\w+])(?P<intl>{_INTERNATIONAL})(?!\d)"
        rf"|(?<![\w.+/-])(?P<nat>{national})(?![\w]|[./-]\d)"
        rf"|{_CUE}(?P<ext>{_EXTENSION})(?![\w]|[.,/-]\d)")


_DEFAULT = phone_pattern()


def find_phones(text: str, pattern: re.Pattern | None = None) -> list[Span]:
    """Every phone number in ``text`` as a ``phone`` span with reason ``pattern``, sorted."""
    out = []
    for m in (pattern or _DEFAULT).finditer(text):
        group = next(g for g in ("intl", "nat", "ext") if m.group(g) is not None)
        number = m.group(group)
        if group == "intl" and len(re.sub(r"\D", "", number.replace("(0)", ""))) not in _INTERNATIONAL_DIGITS:
            continue
        out.append(Span(m.start(group), m.end(group), number, "phone", "pattern"))
    return out
