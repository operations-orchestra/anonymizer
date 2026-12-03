"""Replacement: writing the tokens into the text (design, "Replacement tokens"; dev-plan step 8).

Two texts, two coordinate systems (Q22). Pass 1's spans index the **original** text: ``pass1``
replaces them right to left, so earlier offsets stay valid while it writes, and gives
``Pass1Result.text``. Its hints never overlap a replaced span (the matcher trims them), so each
one moves by the change in length of the replacements before it.

Pass 2 reads only ``Pass1Result.text``, so its spans index that text: ``pass2`` checks that each
one fits it, clips it to the text outside Pass 1's tokens (``token_stretches``, Q38: a span inside
a token is dropped, one over a token keeps only its words outside it, as hints do in the matcher),
resolves the hints it overlaps (``resolve_hints``, Q36, Q37: it grows to cover them and takes their
``person_ids``), merges spans that overlap into one, and writes them right to left. A Pass 2 span
becomes ``[person]`` unless it carries the ids of someone on shift (design, "Pass 2"). A hint no
clipped span overlaps goes to the hint referee (``judge``, Q56): ``person`` replaces it with its
own ``person_ids`` (its role token), ``word`` leaves it in the text.

Tokens (design table): a person on shift becomes ``[<role>]``, several roles ``[r1/r2]``, anyone
else ``[person]``, any e-mail address ``[email]``, any phone number ``[phone]``. A possessive after a span ('s, ’s, or a bare '
after a final s) becomes ``'s`` after the token, keeping its apostrophe: Ellis' → [role]'s.

``rewrite_fields`` passes every string value in a record's ``fields`` through the same rewriting,
in nested dicts, lists and tuples too (Q12). Keys are never scanned; other values are kept.

The author (``strip_author``) is set to ``None``; ``author_role`` is the roles at ``t_recorded``
of the person the author field names, joined with ``/`` (Q21). The author field names a person by
definition, so it is compared whole and exactly with the variants of the people on shift (folded,
or as written for a short form): no fuzzy matching and no position rule. An author who is no
one on shift, or several people with no role in common, gets ``None``.
"""
from __future__ import annotations

import dataclasses
from dataclasses import replace
from typing import Any, Callable, Iterable, Mapping, NamedTuple, Optional

from adapters.base import RawRecord

from anonymizer.matcher import Matches, outside, possessive, role_token, shared_roles
from anonymizer.normalise import normalise
from anonymizer.types import Pass1Result, Span
from anonymizer.variants import Variant

__all__ = ["author_role", "clip", "pass1", "pass1_edits", "pass2", "resolve_hints", "rewrite_fields", "rewrite_paths", "strip_author",
           "to_original", "token_stretches"]

Roles = Mapping[int, tuple[str, ...]]

# Kinds written as a fixed token whoever they belong to (Q5, Q44).
_PATTERN_TOKENS = {"email": "[email]", "phone": "[phone]"}


def _edit(text: str, span: Span, roles: Roles) -> tuple[int, int, str]:
    """The edit that writes ``span``'s token over it, and over its possessive suffix if any."""
    token = _PATTERN_TOKENS.get(span.kind) or role_token(span.person_ids, roles)
    suffix = possessive(text, span)
    if suffix:
        token += suffix[0] + "s"
    return span.start, span.end + len(suffix), token


def _rewrite(text: str, edits: list[tuple[int, int, str]]) -> str:
    """``text`` with each ``(start, end, new)`` written in, right to left. Edits must not overlap."""
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def _shift(offset: int, edits: list[tuple[int, int, str]]) -> int:
    """Where ``offset``, outside every edit, lands once the edits are written."""
    return offset + sum(len(new) - (end - start) for start, end, new in edits if end <= offset)


def pass1_edits(text: str, replaced: Iterable[Span], roles: Roles) -> list[tuple[int, int, str]]:
    """The ``(start, end, token)`` edits Pass 1 writes into ``text``, possessives included."""
    return [_edit(text, s, roles) for s in replaced]


def token_stretches(edits: Iterable[tuple[int, int, str]]) -> tuple[tuple[int, int], ...]:
    """Where each token ``edits`` wrote sits in the text they produced, possessive included, in order."""
    out: list[tuple[int, int]] = []
    delta = 0
    for s, e, new in sorted(edits):
        out.append((s + delta, s + delta + len(new)))
        delta += len(new) - (e - s)
    return tuple(out)


def to_original(edits: Iterable[tuple[int, int, str]], start: int, end: int) -> tuple[int, int]:
    """``[start, end)`` in the text ``edits`` produced, mapped back to the text they were written
    into. An end that falls inside a token stretches over all it replaced; so does a start."""
    a = b = None
    delta = 0
    for s, e, new in sorted(edits):
        rs, re_ = s + delta, s + delta + len(new)
        if a is None and start < re_:
            a = start - delta if start < rs else s
        if b is None and end <= re_:
            b = end - delta if end <= rs else e
        delta += len(new) - (e - s)
    return (start - delta if a is None else a), (end - delta if b is None else b)


def pass1(text: str, matches: Matches, roles: Roles) -> Pass1Result:
    """Pass 1's result for ``text``: every replaced span written as its token, given ``roles``
    (``on_shift``), and every hint moved into the rewritten text."""
    edits = pass1_edits(text, matches.replaced, roles)
    hints = tuple(replace(h, start=_shift(h.start, edits), end=_shift(h.start, edits) + len(h.text))
                  for h in matches.hints)
    return Pass1Result(_rewrite(text, edits), matches.replaced, hints)


def _fitting(spans: Iterable[Span], text: str) -> list[Span]:
    """``spans`` as a list, once each is checked to fit ``text``."""
    spans = list(spans)
    for s in spans:
        if text[s.start:s.end] != s.text:
            raise ValueError(f"Pass 2 span {s.text!r} at [{s.start}, {s.end}) does not fit the rewritten text")
    return spans


class _Stretch(NamedTuple):
    start: int
    end: int


def clip(spans: Iterable[Span], tokens: Iterable[tuple[int, int]], text: str) -> list[Span]:
    """``spans`` cut back to the text outside every ``(start, end)`` token (Q38). A span clear of
    every token is kept as found; one that overlaps a token keeps its pieces outside it, trimmed
    to letters and digits at both ends; a piece with neither, or a span inside a token, is dropped."""
    toks = [_Stretch(a, b) for a, b in tokens]
    out: list[Span] = []
    for s in spans:
        if any(t.start < s.end and s.start < t.end for t in toks):
            out.extend(outside(text, s, toks))
        else:
            out.append(s)
    return out


def resolve_hints(spans: Iterable[Span], hints: Iterable[Span], text: str) -> list[Span]:
    """Each of ``spans`` grown to cover every hint it overlaps, with those hints' ``person_ids``
    added to its own (Q36, Q37), so it gets their role token. A span over no hint is kept as is."""
    hints = list(hints)
    out: list[Span] = []
    for s in spans:
        over = [h for h in hints if h.start < s.end and s.start < h.end]
        if not over:
            out.append(s)
            continue
        a, b = min(s.start, *(h.start for h in over)), max(s.end, *(h.end for h in over))
        ids = tuple(sorted(set(s.person_ids).union(*(h.person_ids for h in over))))
        out.append(Span(a, b, text[a:b], s.kind, s.reason, ids))
    return out


def _merged(spans: Iterable[Span], text: str) -> tuple[Span, ...]:
    """``spans`` sorted, with overlapping ones merged into their union (all their ids; kind
    ``email`` if any part was one, else ``phone`` if any part was one)."""
    out: list[Span] = []
    for s in sorted(spans, key=lambda s: (s.start, s.end)):
        if out and s.start < out[-1].end:
            p = out[-1]
            end = max(p.end, s.end)
            kind = next((k for k in _PATTERN_TOKENS if k in (p.kind, s.kind)), p.kind)
            ids = tuple(sorted(set(p.person_ids) | set(s.person_ids)))
            out[-1] = Span(p.start, end, text[p.start:end], kind, p.reason, ids)
        else:
            out.append(s)
    return tuple(out)


def pass2(result: Pass1Result, spans: Iterable[Span], roles: Roles,
          tokens: Iterable[tuple[int, int]] = (), *, judge: Callable[[Span], str]) -> tuple[str, tuple[Span, ...]]:
    """Pass 2's ``spans`` written into ``result.text`` (Q22), clipped to the text outside
    ``tokens``, Pass 1's tokens in that text (``token_stretches``, Q38). Every hint no clipped
    span overlaps is passed to ``judge``, the hint referee (Q56), in text order: ``"person"``
    replaces it, anything else leaves it. Returns the final text and the spans applied: clipped,
    grown over the hints they overlap (``resolve_hints``), the hints the referee called people,
    merged where they overlap."""
    clipped = clip(_fitting(spans, result.text), tokens, result.text)
    unconfirmed = [h for h in result.hints if not any(h.start < s.end and s.start < h.end for s in clipped)]
    people = [h for h in unconfirmed if judge(h) == "person"]
    applied = _merged(resolve_hints(clipped, result.hints, result.text) + people, result.text)
    return _rewrite(result.text, [_edit(result.text, s, roles) for s in applied]), applied


def rewrite_fields(value: Any, rewrite: Callable[[str], str]) -> Any:
    """A copy of ``value`` with ``rewrite`` applied to every string in it, at any depth of dicts
    (values only), lists and tuples. ``value`` itself is left unchanged."""
    return rewrite_paths(value, lambda _, s: rewrite(s))


def _pointer_token(key: Any) -> str:
    return str(key).replace("~", "~0").replace("/", "~1")


def rewrite_paths(value: Any, rewrite: Callable[[str, str], str], path: str = "/fields") -> Any:
    """``rewrite_fields``, with ``rewrite`` also given each string's path: a JSON Pointer
    (RFC 6901) from the record, ``/fields/<key>/<index>/…``, ``~`` and ``/`` in keys escaped."""
    if isinstance(value, str):
        return rewrite(path, value)
    if isinstance(value, dict):
        return {k: rewrite_paths(v, rewrite, f"{path}/{_pointer_token(k)}") for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(rewrite_paths(v, rewrite, f"{path}/{i}") for i, v in enumerate(value))
    return value


def author_role(author: Optional[str], roles: Roles, variants: Iterable[Variant]) -> Optional[str]:
    """The roles of the person ``author`` names, joined with ``/``; ``None`` if no one on shift.
    ``roles`` is ``on_shift(t_recorded)`` and ``variants`` the variants of those people."""
    written = (author or "").strip()
    if not written:
        return None
    folded = normalise(written).text.strip()
    ids = sorted({v.person_id for v in variants if v.form == (written if v.short else folded)})
    return "/".join(shared_roles(ids, roles)) or None


def strip_author(record: RawRecord, roles: Roles, variants: Iterable[Variant]) -> tuple[RawRecord, Optional[str]]:
    """A copy of ``record`` with no author, and the author's role (``author_role``)."""
    return dataclasses.replace(record, author=None), author_role(record.author, roles, variants)
