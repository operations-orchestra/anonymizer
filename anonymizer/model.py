"""Pass 2 interface: a local model that finds the names Pass 1 missed (design, "Pass 2: model contract").

The model reads Pass 1's rewritten text (``Pass1Result.text``), never the original, so names
Pass 1 replaced never reach it (dev-plan Q22). It returns spans only; the code does the
replacement (``replace.pass2``).
"""
from __future__ import annotations

from typing import Protocol, Sequence, runtime_checkable

from .types import Span


@runtime_checkable
class SpanModel(Protocol):
    def find(self, text: str, hints: Sequence[Span]) -> list[Span]:
        """Spans in ``text`` that name a person, or might.

        ``text`` is ``Pass1Result.text`` and ``hints`` are ``Pass1Result.hints``; every span
        returned, like every hint, indexes ``text``. Raise on any failure, timeouts included:
        the record is then held back (Q16).
        """
        ...


class StubModel:
    """Finds nothing. Stands in for the model until the team chooses one (design, open section)."""

    def find(self, text: str, hints: Sequence[Span]) -> list[Span]:
        return []
