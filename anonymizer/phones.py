"""Phone numbers: found by pattern in Pass 1, next to the e-mail regex (dev-plan step 14, Q44–Q46).

Every phone number becomes ``[phone]`` (``Span.kind == "phone"``, reason ``pattern``), whoever it
belongs to, and is counted as removed. Three forms are caught (Q45):

- **International**, always, whatever the country: ``+`` and the country code, an optional
  ``(0)``, then 9 to 15 digits in all (country code included), in groups split by single spaces,
  dots, hyphens or slashes: ``+41 22 767 12 34``, ``+41 (0)22 767 12 34``, ``+41227671234``.
- **National**, for the configured countries only, and only written with separators, so a bare
  run of digits is never one: ``022 767 12 34``, ``076/555.12.34``, ``(022) 767 12 34`` in
  Switzerland, ``04 50 12 34 56`` or ``04.50.12.34.56`` in France. A configured country's numbers
  are also caught with ``00`` in place of ``+`` (``0041 22 767 12 34``).
- **Short internal extensions** (4 to 6 digits), and bare 10-digit national numbers, only right
  after a cue word: ``tel``, ``phone``, ``call``, ``ext``, ``mobile`` (any case, then an optional
  ``.`` or ``:`` and spaces), or ``x`` written against the number (``x71234``), so that
  "2 x 1234 bunches" is left alone. The span is the number, not the cue word.

A number never starts or ends inside a longer run of letters or digits, so run numbers, fill
numbers, dates and timestamps survive. An extension followed by more digit groups is not one:
it is the start of a longer number, or of nothing to replace.

The countries are a setting (``phone_pattern(countries)``, ``Pass1Anonymizer(phone_countries=…)``),
default Switzerland: CERN numbers are Swiss, sometimes French, and France is one setting away
(``("CH", "FR")``). An unknown country stops start-up.
"""
from __future__ import annotations

import re

from anonymizer.types import Span

__all__ = ["COUNTRIES", "DEFAULT_COUNTRIES", "find_phones", "phone_pattern"]

# By country: the calling code, and national numbers with separators (a leading 0, then the
# groups in use there).
COUNTRIES: dict[str, tuple[str, str]] = {
    # 0xx xxx xx xx, 0xx xxx xxxx, (0xx) xxx xx xx
    "CH": ("41", r"(?:0\d{2}|\(0\d{2}\))[ ./-]?\d{3}(?:[ .-]\d{2}[ .-]\d{2}|[ .-]\d{4})"),
    # 0x xx xx xx xx, the same separator throughout
    "FR": ("33", r"0[1-9](?P<fr>[ .-])\d{2}(?:(?P=fr)\d{2}){3}"),
}
DEFAULT_COUNTRIES: tuple[str, ...] = ("CH",)

_SEP = r"[ ./-]"
_INTERNATIONAL_TAIL = rf"(?:{_SEP}?\(0\))?(?:{_SEP}?\d){{6,14}}"
_CUE = r"(?i:\b(?:tel|phone|call|ext|mobile)\b\.?:?\s*|(?<![\w])x\.?)"
_EXTENSION = r"\d{4,6}|0\d{9}"
_INTERNATIONAL_DIGITS = range(9, 16)


def phone_pattern(countries: tuple[str, ...] = DEFAULT_COUNTRIES) -> re.Pattern:
    """The compiled phone pattern for ``countries`` (codes of ``COUNTRIES``, any case)."""
    codes = tuple(c.upper() for c in countries)
    unknown = [c for c in codes if c not in COUNTRIES]
    if unknown:
        raise ValueError(f"phone countries {unknown} are not among the known ones {sorted(COUNTRIES)}")
    national = "|".join(COUNTRIES[c][1] for c in codes) or r"(?!)"
    trunk = "|".join(COUNTRIES[c][0] for c in codes)
    international = rf"\+\d{{1,3}}|00(?:{trunk})" if codes else r"\+\d{1,3}"
    return re.compile(
        rf"(?<![\w+])(?P<intl>(?:{international}){_INTERNATIONAL_TAIL})(?!\d)"
        rf"|(?<![\w.+/-])(?P<nat>{national})(?![\w]|[./-]\d)"
        rf"|{_CUE}(?P<ext>{_EXTENSION})(?![\w]|[ .,/-]\d)")


_DEFAULT = phone_pattern()


def _digits(number: str) -> int:
    """How many digits an international number has, country code included: not its ``00`` or ``(0)``."""
    digits = re.sub(r"\D", "", number.replace("(0)", ""))
    return len(digits) - 2 if number.startswith("00") else len(digits)


def find_phones(text: str, pattern: re.Pattern | None = None) -> list[Span]:
    """Every phone number in ``text`` as a ``phone`` span with reason ``pattern``, sorted."""
    out = []
    for m in (pattern or _DEFAULT).finditer(text):
        group = next(g for g in ("intl", "nat", "ext") if m.group(g) is not None)
        number = m.group(group)
        if group == "intl" and _digits(number) not in _INTERNATIONAL_DIGITS:
            continue
        out.append(Span(m.start(group), m.end(group), number, "phone", "pattern"))
    return out
