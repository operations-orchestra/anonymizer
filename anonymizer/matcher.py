"""Matcher: where the people on shift are named in a text (design, "Pass 1"; dev-plan step 7).

``match(text, variants, words)`` returns ``Matches(replaced, hints)``: the spans Pass 1 will
replace, and the uncertain spans it leaves to Pass 2. **Both index the original text**; step 8
(replacement) maps the hints into the rewritten text (Q22).

Exact forms are found in the folded text (``normalise``) by walking a trie of every folded
variant from each word start, so every candidate is seen, overlapping ones included, and the
offset map turns each one back into original offsets. A match must start and end on a word
boundary: the neighbouring folded character is not a letter or digit. Scripts written without
spaces (Chinese, Japanese) have no word boundaries, so a name there matches inside a sentence.

Short forms (3 characters or fewer: Yu, Mo, JD) are matched in the original text instead, whole
word and with the directory's capitalisation, so "yu" or "Yuval" never match Yu.

Misspellings are matched per token (a run of letters and digits in the folded text) against the
variants marked ``fuzzy_ok`` (single given or family tokens of 5 or more characters, Q4), with
the Damerau-Levenshtein distance: at most 1 for a name of 5-7 characters, 2 for 8 or more. A
span that is an exact match for anyone is never reported as fuzzy. A fuzzy hit is only a hint
for Pass 2 (``ambiguous-word``) when the token, or the name it is close to, is a common or
jargon word: "Peter" near Pieter, "Bakers" near Baker.

An exact single-token match that is a common or jargon word ("Mark the run bad") follows the
position rule (Q15): replaced when capitalised mid-sentence ("Called Mark"); a hint
(``common-word``) at the start of the text, a sentence or a line, or in all caps ("MARK"); and a
hint (``ambiguous-word``) in lower case mid-sentence ("the victor of the bet" against "asked
victor"), so the hint referee decides it (Q60 a, step 24). A capitalised one directly followed by
a number ("Mark 1 prototype", "Mark II", "Mark-2") is a product name: neither replaced nor a hint
(Q60 b, step 24).

Every e-mail address is replaced (Q5): a known address keeps its owner (``exact``), any other one
has none (``pattern``). Nothing inside an address is matched apart from it. Phone numbers
(``phones.find_phones``, Q44–Q46) are found the same way, kind ``phone`` and reason ``pattern``,
and likewise hide any name inside them; one that overlaps an address is left to the address.

Overlapping candidates are resolved by the longest match, then the leftmost (Q7). A loser
that is not wholly inside a winner becomes a hint (``overlap``) for Pass 2. Hints never overlap
a replaced span: each keeps only its words outside every replaced span ("L. Yu" losing to
"Yu Marsh" leaves the hint "L"), and a hint with nothing left is dropped. So a hint is always
text that survives Pass 1 unchanged.

Possessives stay outside the span: "Jane's" gives the span "Jane". ``possessive(text, span)``
returns the suffix that follows it ('s, ’s, or a bare ' after a final s), so that step 8 can
write ``[role]'s`` in every case.

Adjacent replaced names that share a person, with only white space between them, merge into
one span of the people they share: "Muhammad Haddad" is a spelling and a family name, but one
person and one token. The merged span is ``fuzzy`` if either part was. Logins and e-mails never
merge. A word hint (``common-word`` or ``ambiguous-word``) next to such a name, with only white
space between and a person in common, is replaced with it (step 24): in "Mark Elils confirmed."
the sentence-start "Mark" joins the misspelt family name.

A replaced form that belongs to several people on shift is a ``shared-name``: it keeps all their
ids, and ``role_token`` gives it the roles they share, or ``[person]`` if they share none.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Iterable, Mapping

from rapidfuzz.distance import DamerauLevenshtein

from anonymizer.normalise import normalise
from anonymizer.phones import find_phones
from anonymizer.types import Span
from anonymizer.variants import Variant
from anonymizer.wordlists import common_words

__all__ = ["Matches", "match", "outside", "possessive", "role_token", "shared_roles"]


@dataclass(frozen=True)
class Matches:
    """What the matcher found in one text. Offsets index the original text."""

    replaced: tuple[Span, ...]   # to replace, sorted by start, never overlapping
    hints: tuple[Span, ...]      # left to Pass 2, sorted by start


_END = ""  # trie key that holds the variants ending at a node (a character is never empty)
_UNSPACED = ("CJK UNIFIED IDEOGRAPH", "CJK COMPATIBILITY IDEOGRAPH", "HIRAGANA", "KATAKANA")


def _wordy(ch: str) -> bool:
    """A character that joins the next one into a word: a letter or digit of a spaced script."""
    return ch.isalnum() and not unicodedata.name(ch, "").startswith(_UNSPACED)


def _trie(vs: Iterable[Variant]) -> dict:
    root: dict = {}
    for v in vs:
        node = root
        for ch in v.form:
            node = node.setdefault(ch, {})
        node.setdefault(_END, []).append(v)
    return root


def _exact(folded: str, trie: dict):
    """(start, end, variants) of every variant found in ``folded``, on word boundaries."""
    n = len(folded)
    for i in range(n):
        if i and _wordy(folded[i - 1]) and _wordy(folded[i]):
            continue
        node, j = trie, i
        while j < n and folded[j] in node:
            node = node[folded[j]]
            j += 1
            if _END in node and (j == n or not (_wordy(folded[j - 1]) and _wordy(folded[j]))):
                yield i, j, node[_END]


def _short(text: str, vs: list[Variant]):
    """(start, end, variants) of every short form in ``text``: whole word, case-sensitive."""
    by_form: dict[str, list[Variant]] = {}
    for v in vs:
        by_form.setdefault(v.form, []).append(v)
    if not by_form:
        return
    forms = sorted(by_form, key=lambda f: (-len(f), f))
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, forms)) + r")(?!\w)")
    for m in pattern.finditer(text):
        yield m.start(), m.end(), by_form[m.group()]


_TOKEN = re.compile(r"[^\W_]+")
_FUZZY_LONG = 8  # a name this long or longer may be 2 edits away; a shorter one, 1


def _limit(form: str) -> int:
    return 2 if len(form) >= _FUZZY_LONG else 1


def _fuzzy(folded: str, vs: list[Variant]):
    """(start, end, variants) of every token of ``folded`` within the limit of a fuzzy variant."""
    for tok in _TOKEN.finditer(folded):
        hits = []
        for v in vs:
            limit = _limit(v.form)
            if abs(len(tok.group()) - len(v.form)) <= limit and \
                    0 < DamerauLevenshtein.distance(tok.group(), v.form, score_cutoff=limit) <= limit:
                hits.append(v)
        if hits:
            yield tok.start(), tok.end(), hits


def _span(text: str, start: int, end: int, vs: list[Variant], reason: str) -> Span:
    ids = tuple(sorted({v.person_id for v in vs}))
    return Span(start, end, text[start:end], vs[0].kind, reason, ids)


def match(text: str, variants: Iterable[Variant], words: frozenset[str] | None = None,
          phones: re.Pattern | None = None) -> Matches:
    """The names of ``variants`` (the people on shift) in ``text``. ``words`` are the folded common
    and jargon words; ``None`` means the tracked lists (``wordlists.common_words()``). ``phones``
    is a ``phones.phone_pattern``; ``None`` means the default countries."""
    if words is None:
        words = common_words()
    norm = normalise(text)
    variants = list(variants)
    found: dict[tuple[int, int, str], list[Variant]] = {}
    for i, j, vs in _exact(norm.text, _trie(v for v in variants if not v.short)):
        found.setdefault((*norm.to_original(i, j), "exact"), []).extend(vs)
    for a, b, vs in _short(text, [v for v in variants if v.short]):
        found.setdefault((a, b, "short"), []).extend(vs)
    exact = {(a, b) for a, b, _ in found}  # never matched fuzzily, whatever Q15 does with them
    for (a, b, reason), vs in list(found.items()):
        if any(v.common_word and " " not in v.form for v in vs):
            del found[a, b, reason]
            if text[a].isupper() and _NUMBER_AFTER.match(text, b):
                continue  # "Mark 1 prototype", "Mark II": a word (Q60 b)
            position = _position(text, a, b)
            found.setdefault((a, b, _POSITION_REASON.get(position, reason)), []).extend(vs)
    for i, j, vs in _fuzzy(norm.text, [v for v in variants if v.fuzzy_ok]):
        a, b = norm.to_original(i, j)
        if (a, b) in exact:
            continue
        word = norm.text[i:j] in words
        for v in vs:
            reason = "ambiguous-word" if word or v.common_word else "fuzzy"
            found.setdefault((a, b, reason), []).append(v)
    patterns = [_email(text, m, found) for m in _EMAIL.finditer(text)]
    patterns += [p for p in find_phones(text, phones) if not any(_overlap(p, e) for e in patterns)]
    spans = [_span(text, a, b, vs, reason) for (a, b, reason), vs in found.items()]
    spans = patterns + [s for s in spans if not any(_overlap(s, p) for p in patterns)]
    replaced, losers = _resolve([s for s in spans if s.reason not in _HINTS])
    word_hints = [h for h in spans if h.reason in _HINTS]
    replaced, word_hints = _join(text, replaced, word_hints)
    replaced = _merge(text, _sorted(replaced))
    replaced = [replace(s, reason="shared-name") if len(s.person_ids) > 1 and s.kind not in ("email", "phone") else s
                for s in replaced]
    hints = word_hints + losers
    hints = [piece for h in hints for piece in outside(text, h, replaced)]
    return Matches(_sorted(replaced), _sorted(hints))


def _join(text: str, replaced: list[Span], hints: list[Span]) -> tuple[list[Span], list[Span]]:
    """Step 24: a word hint with only white space between it and a replaced name of a person it
    shares becomes a replaced candidate (``exact``, or ``fuzzy`` for an ``ambiguous-word`` hint),
    for ``_merge`` to join: "Mark Elils confirmed." is replaced whole. Repeats until nothing moves."""
    replaced, hints = list(replaced), list(hints)
    moved = True
    while moved:
        moved = False
        for h in hints:
            if any(_overlap(h, r) for r in replaced):
                continue
            if any(r.kind in ("name", "initials") and set(h.person_ids) & set(r.person_ids)
                   and (_gap(text, h, r) or _gap(text, r, h)) for r in replaced):
                hints.remove(h)
                replaced.append(replace(h, reason="fuzzy" if h.reason == "ambiguous-word" else "exact"))
                moved = True
                break
    return replaced, hints


def _gap(text: str, left: Span, right: Span) -> bool:
    """Only white space (at least one character) lies between ``left`` and ``right``."""
    return left.end < right.start and text[left.end:right.start].isspace()


def _merge(text: str, spans: tuple[Span, ...]) -> list[Span]:
    """Merge each run of adjacent name spans with a person in common (see the module docstring)."""
    out: list[Span] = []
    for s in spans:
        prev = out[-1] if out else None
        shared = tuple(i for i in prev.person_ids if i in s.person_ids) if prev else ()
        if prev and shared and {prev.kind, s.kind} <= {"name", "initials"} \
                and text[prev.end:s.start].isspace():
            reason = "fuzzy" if "fuzzy" in (prev.reason, s.reason) else "exact"
            out[-1] = Span(prev.start, s.end, text[prev.start:s.end], "name", reason, shared)
        else:
            out.append(s)
    return out


def outside(text: str, hint: Span, replaced: Iterable[Span]) -> list[Span]:
    """The pieces of ``hint`` outside every replaced span (anything with ``start`` and ``end``), trimmed to letters and digits at both
    ends; pieces with no letter or digit are dropped."""
    pieces = [(hint.start, hint.end)]
    for r in replaced:
        pieces = [p for a, b in pieces
                  for p in ((a, min(b, r.start)), (max(a, r.end), b)) if p[0] < p[1]]
    out = []
    for a, b in pieces:
        while a < b and not text[a].isalnum():
            a += 1
        while b > a and not text[b - 1].isalnum():
            b -= 1
        if a < b:
            out.append(replace(hint, start=a, end=b, text=text[a:b]))
    return out


def _resolve(candidates: list[Span]) -> tuple[list[Span], list[Span]]:
    """Q7: the longest candidate wins, then the leftmost. Returns the winners and, as
    ``overlap`` hints, the losers not wholly inside a winner."""
    order = sorted(candidates, key=lambda s: (-(s.end - s.start), s.start))
    winners: list[Span] = []
    losers: list[Span] = []
    for s in order:
        if not any(_overlap(s, w) for w in winners):
            winners.append(s)
        elif not any(_covers(w, s) for w in winners):
            losers.append(replace(s, reason="overlap"))
    return winners, losers


_EMAIL = re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)+")


def _email(text: str, m: re.Match, found: dict) -> Span:
    """The span of an address; its owners are the people one of whose e-mail variants is exactly it."""
    owners = {v.person_id for v in found.get((m.start(), m.end(), "exact"), ()) if v.kind == "email"}
    return Span(m.start(), m.end(), m.group(), "email", "exact" if owners else "pattern", tuple(sorted(owners)))


def _overlap(s: Span, o: Span) -> bool:
    return s.start < o.end and o.start < s.end


_HINTS = frozenset({"ambiguous-word", "common-word"})
_SENTENCE_END = frozenset(".!?:\n\r")
_OPENERS = frozenset(" \t\"'“‘«([{-*•#>")


# A number right after a word: spaces or a hyphen, then a digit or a Roman numeral of two letters
# or more (a lone "I" is the pronoun). Not across a line break or punctuation.
_NUMBER_AFTER = re.compile(r"(?:[ \t]+|-)(?:\d|[IVX]{2,}(?!\w))")
_POSITION_REASON = {"hint": "common-word", "lower": "ambiguous-word"}  # "replace" keeps the match's reason


def _position(text: str, start: int, end: int) -> str:
    """Q15 for a common word at ``text[start:end]``: "replace", "hint", or "lower" (lower case
    mid-sentence: a hint too since step 24, Q60 a)."""
    word = text[start:end]
    if len(word) > 1 and word.isupper():
        return "hint"
    i = start - 1
    while i >= 0 and text[i] in _OPENERS:
        i -= 1
    if i < 0 or text[i] in _SENTENCE_END:
        return "hint"
    return "replace" if word[:1].isupper() else "lower"


def _sorted(spans: list[Span]) -> tuple[Span, ...]:
    return tuple(sorted(spans, key=lambda s: (s.start, s.end)))


def _covers(o: Span, s: Span) -> bool:
    """``s`` lies within ``o`` (or is the same span)."""
    return o.start <= s.start and s.end <= o.end


_APOSTROPHES = ("'", "’")


def possessive(text: str, span: Span) -> str:
    """The possessive suffix right after ``span`` in ``text``: 's, ’s, a bare ' after a final s,
    or "". A bare ' that closes a quote opened right before the span ('Ellis') is not one."""
    after = text[span.end:span.end + 3]
    for a in _APOSTROPHES:
        if after[:2] in (a + "s", a + "S") and not (after[2:3].isalnum()):
            return after[:2]
        if after[:1] == a and span.text[-1:] in ("s", "S") and not after[1:2].isalnum() \
                and text[span.start - 1:span.start] not in _APOSTROPHES:
            return a
    return ""


def shared_roles(person_ids: Iterable[int], roles: Mapping[int, tuple[str, ...]]) -> tuple[str, ...]:
    """The roles every one of ``person_ids`` holds, given everyone's roles on shift (``on_shift``),
    in the first person's order (Q6). Empty when they share none, when one of them is not on
    shift, or when there are no ids."""
    held = [roles.get(i, ()) for i in person_ids]
    if not held or not all(held):
        return ()
    return tuple(r for r in held[0] if all(r in h for h in held[1:]))


def role_token(person_ids: Iterable[int], roles: Mapping[int, tuple[str, ...]]) -> str:
    """The token for a span of ``person_ids``: their shared roles joined with ``/`` (Q6, Q21),
    or ``[person]`` when there are none (``shared_roles``)."""
    shared = shared_roles(person_ids, roles)
    return f"[{'/'.join(shared)}]" if shared else "[person]"
