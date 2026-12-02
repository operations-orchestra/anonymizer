"""Audit: how many names the anonymizer misses, measured on a sample people check (dev-plan Q17–Q20).

1. ``sample``: a seeded random sample of the anonymized records, stratified by ``source``, plus
   records whose Pass 1 hints Pass 2 left unresolved, up to a cap (Q17).
2. ``export``: one JSONL line per sampled record, holding its raw and anonymized text, into a
   git-ignored ``audit/`` folder on the machine that holds the raw records (Q18, Q19). Reviewers
   fill ``marked`` (the names they find in the raw text) and ``wrongly_replaced``.
3. ``score``: recall (go/no-go) and over-redaction (reported only) from the reviewed file. Only
   these aggregates are printed; the file itself never leaves the machine.

In toy experiments the synthetic generator writes the names it inserted as ``marked``, in the
same format, so ``score`` runs unchanged (Q20).
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Sequence

from adapters.base import RawRecord

from anonymizer import Anonymized

__all__ = ["Traced", "sample"]


@dataclass(frozen=True)
class Traced:
    """One record through the anonymizer, with what the audit needs besides the result."""

    raw: RawRecord                          # the record as the source gave it; stays on this machine
    anonymized: Anonymized
    replaced: tuple[tuple[int, int], ...]   # stretches of raw.text replaced by either pass, [start, end)
    unresolved_hints: int                   # Pass 1 hints, in the text and fields, no Pass 2 span covers


def _key(t: Traced) -> tuple[str, str]:
    return t.raw.source, t.raw.native_id


def _quotas(sizes: dict[str, int], n: int) -> dict[str, int]:
    """``n`` split across sources in proportion to their sizes, by largest remainder (ties: by name)."""
    total = sum(sizes.values())
    exact = {s: n * k / total for s, k in sizes.items()}
    quota = {s: int(x) for s, x in exact.items()}
    left = n - sum(quota.values())
    for s in sorted(sizes, key=lambda s: (quota[s] - exact[s], s))[:left]:
        quota[s] += 1
    return quota


def sample(records: Sequence[Traced], n: int = 200, seed: int = 0, hint_cap: int = 50) -> list[Traced]:
    """A sample of ``n`` records stratified by source, plus up to ``hint_cap`` more of those with
    unresolved hints (Q17). The same records and seed always give the same sample, whatever
    their order. Returned sorted by (source, native_id)."""
    if n < 0 or hint_cap < 0:
        raise ValueError("n and hint_cap must not be negative")
    rng = random.Random(seed)
    ordered = sorted(records, key=_key)
    strata: dict[str, list[Traced]] = {}
    for t in ordered:
        strata.setdefault(t.raw.source, []).append(t)
    if n >= len(ordered):
        chosen = list(ordered)
    else:
        quota = _quotas({s: len(v) for s, v in strata.items()}, n)
        chosen = [t for s in sorted(strata) for t in rng.sample(strata[s], quota[s])]
    taken = {_key(t) for t in chosen}
    hinted = [t for t in ordered if t.unresolved_hints and _key(t) not in taken]
    chosen += rng.sample(hinted, min(hint_cap, len(hinted)))
    return sorted(chosen, key=_key)
