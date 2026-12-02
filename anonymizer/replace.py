"""Replacement: writing the tokens into the text (design, "Replacement tokens"; dev-plan step 8).

Two texts, two coordinate systems (Q22). Pass 1's spans index the **original** text: ``pass1``
replaces them right to left, so earlier offsets stay valid while it writes, and gives
``Pass1Result.text``. Its hints never overlap a replaced span (the matcher trims them), so each
one moves by the change in length of the replacements before it.

Pass 2 reads only ``Pass1Result.text``, so its spans index that text: ``pass2`` checks that each
one fits it, merges spans that overlap into one, and writes them right to left. A Pass 2 span
becomes ``[person]`` unless it carries the ids of someone on shift (design, "Pass 2").

Tokens (design table): a person on shift becomes ``[<role>]``, several roles ``[r1/r2]``, anyone
else ``[person]``, any e-mail address ``[email]``. A possessive after a span ('s, ’s, or a bare '
after a final s) becomes ``'s`` after the token, keeping its apostrophe: Ellis' → [role]'s.

``rewrite_fields`` passes every string value in a record's ``fields`` through the same rewriting,
in nested dicts, lists and tuples too (Q12). Keys are never scanned; other values are kept.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Callable, Iterable, Mapping

from anonymizer.matcher import Matches, possessive, role_token
from anonymizer.types import Pass1Result, Span

__all__ = ["pass1", "pass2", "rewrite_fields"]

Roles = Mapping[int, tuple[str, ...]]


def _edit(text: str, span: Span, roles: Roles) -> tuple[int, int, str]:
    """The edit that writes ``span``'s token over it, and over its possessive suffix if any."""
    token = "[email]" if span.kind == "email" else role_token(span.person_ids, roles)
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


def pass1(text: str, matches: Matches, roles: Roles) -> Pass1Result:
    """Pass 1's result for ``text``: every replaced span written as its token, given ``roles``
    (``on_shift``), and every hint moved into the rewritten text."""
    edits = [_edit(text, s, roles) for s in matches.replaced]
    hints = tuple(replace(h, start=_shift(h.start, edits), end=_shift(h.start, edits) + len(h.text))
                  for h in matches.hints)
    return Pass1Result(_rewrite(text, edits), matches.replaced, hints)


def _merged(spans: Iterable[Span], text: str) -> tuple[Span, ...]:
    """``spans`` sorted, with overlapping ones merged into their union (all their ids; kind
    ``email`` if any part was one). Every span must fit ``text``."""
    out: list[Span] = []
    for s in sorted(spans, key=lambda s: (s.start, s.end)):
        if text[s.start:s.end] != s.text:
            raise ValueError(f"Pass 2 span {s.text!r} at [{s.start}, {s.end}) does not fit the rewritten text")
        if out and s.start < out[-1].end:
            p = out[-1]
            end = max(p.end, s.end)
            kind = "email" if "email" in (p.kind, s.kind) else p.kind
            ids = tuple(sorted(set(p.person_ids) | set(s.person_ids)))
            out[-1] = Span(p.start, end, text[p.start:end], kind, p.reason, ids)
        else:
            out.append(s)
    return tuple(out)


def pass2(result: Pass1Result, spans: Iterable[Span], roles: Roles) -> tuple[str, tuple[Span, ...]]:
    """Pass 2's ``spans`` written into ``result.text`` (Q22). Returns the final text and the spans
    applied, overlapping ones merged."""
    applied = _merged(spans, result.text)
    return _rewrite(result.text, [_edit(result.text, s, roles) for s in applied]), applied


def rewrite_fields(value: Any, rewrite: Callable[[str], str]) -> Any:
    """A copy of ``value`` with ``rewrite`` applied to every string in it, at any depth of dicts
    (values only), lists and tuples. ``value`` itself is left unchanged."""
    if isinstance(value, str):
        return rewrite(value)
    if isinstance(value, dict):
        return {k: rewrite_fields(v, rewrite) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(rewrite_fields(v, rewrite) for v in value)
    return value
