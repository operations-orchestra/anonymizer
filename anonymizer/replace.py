"""Replacement: writing the tokens into the text (design, "Replacement tokens"; dev-plan step 8).

Two texts, two coordinate systems (Q22). Pass 1's spans index the **original** text: ``pass1``
replaces them right to left, so earlier offsets stay valid while it writes, and gives
``Pass1Result.text``. Its hints never overlap a replaced span (the matcher trims them), so each
one moves by the change in length of the replacements before it.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Mapping

from anonymizer.matcher import Matches, role_token
from anonymizer.types import Pass1Result, Span

__all__ = ["pass1"]

Roles = Mapping[int, tuple[str, ...]]


def _token(span: Span, roles: Roles) -> str:
    return role_token(span.person_ids, roles)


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
    edits = [(s.start, s.end, _token(s, roles)) for s in matches.replaced]
    hints = tuple(replace(h, start=_shift(h.start, edits), end=_shift(h.start, edits) + len(h.text))
                  for h in matches.hints)
    return Pass1Result(_rewrite(text, edits), matches.replaced, hints)
