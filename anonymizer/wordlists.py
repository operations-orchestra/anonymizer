"""Word lists: words a name can collide with (design, "Ambiguous hits"; dev-plan Q3, Q15, step 5).

Two tracked lists in ``data/``: ``jargon.txt`` (detector and operations terms, kept by the team)
and ``common_en.txt`` (a frozen English list, source and license in its header). One entry per
line; ``#`` starts a comment. The loader folds every entry with ``normalise``, so the set compares
directly with the folded forms the variants and the matcher use.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from anonymizer.normalise import normalise

__all__ = ["COMMON_EN", "JARGON", "common_words", "load_word_lists"]

DATA = Path(__file__).resolve().parent / "data"
JARGON = DATA / "jargon.txt"
COMMON_EN = DATA / "common_en.txt"


def load_word_lists(*paths: Path) -> frozenset[str]:
    """The folded forms of every entry in ``paths``, as one set. Entries that fold to nothing are skipped."""
    words: set[str] = set()
    for path in paths:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            folded = normalise(line.split("#", 1)[0]).text.strip()
            if folded:
                words.add(folded)
    return frozenset(words)


@lru_cache(maxsize=1)
def common_words() -> frozenset[str]:
    """The tracked jargon and English lists, loaded once."""
    return load_word_lists(JARGON, COMMON_EN)
