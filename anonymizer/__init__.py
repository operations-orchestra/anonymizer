"""Anonymizer: removes personal identifiers before anything enters the Record. Skeleton.

Two passes (proposal Sec. 2.3). A deterministic pass replaces each author and each known name
with the person's operational role, or removes it when no role is known. A second pass, a
locally hosted open-weight language model, finds names, initials and e-mail addresses the
first pass missed. No key from name to role is kept, so the result cannot be reversed.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Protocol

from .model import Pass2Unavailable
from .types import Pass1Result, Span

if TYPE_CHECKING:                          # annotations only: the types live in record (Q22)
    from record import Anonymized, RawRecord

__all__ = ["Anonymizer", "Pass1Result", "Pass2Unavailable", "Span"]

STATUS = "skeleton"
ROLE = "Replaces names with operational roles, in two passes, keeping no key."
EXAMPLE = {
    "input": "RawRecord(author='Jane Doe', text='Called Jane D. about the hot towers around HBP02; "
             "cc jdoe@example.org.')",
    "output": "Anonymized(author_role='HCAL DOC', text='Called [HCAL DOC] about the hot towers around HBP02; "
              "cc [email].', replaced=1, removed=1, found_by_model=0)",
    "produces": "elog/shift_note",
}


class Anonymizer(Protocol):
    def anonymize(self, record: RawRecord) -> Anonymized:
        """Both passes. Must run where the raw records are, before anything leaves that machine.

        Raises ``Pass2Unavailable`` when Pass 2 fails or times out: the caller must not forward
        the record (Q16), since Pass 1 output alone never reaches the Record.
        """
        raise NotImplementedError

    def audit(self, records: Iterable[RawRecord], dir: os.PathLike | str, *, n: int = 200, seed: int = 0,
              hint_cap: int = 50) -> Path:
        """Write a seeded sample of ``records``, stratified by source plus records with unresolved
        hints, raw and anonymized, into the git-ignored ``dir`` for review (Q17–Q19). Returns the
        file. Reviewers mark the names they find; ``audit.score(dir)`` then gives recall and
        over-redaction, and only those aggregates are printed."""
        raise NotImplementedError
