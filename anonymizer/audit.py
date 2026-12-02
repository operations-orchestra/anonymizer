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

import json
import os
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional, Sequence

from adapters.base import RawRecord

from anonymizer import Anonymized

__all__ = ["AUDIT_DIR", "SAMPLE_FILE", "AuditScore", "Traced", "export", "sample", "score"]

AUDIT_DIR = "audit"           # git-ignored in every repository (Q19)
SAMPLE_FILE = "sample.jsonl"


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


def _entry(t: Traced) -> dict:
    return {"native_id": t.raw.native_id, "source": t.raw.source, "raw": t.raw.text,
            "anonymized": t.anonymized.record.text, "replaced": [list(r) for r in t.replaced],
            "marked": [], "wrongly_replaced": []}


def export(records: Sequence[Traced], dir: os.PathLike | str) -> Path:
    """Write ``records`` to ``dir/sample.jsonl``, one JSON object per line, for review (Q18).

    The file holds raw text, so it goes only into a folder named ``audit`` (git-ignored, Q19),
    readable by its owner only, and never over an existing sample, which may hold reviews.
    Returns the file's path.
    """
    folder = Path(dir)
    if folder.name != AUDIT_DIR:
        raise ValueError(f"the audit sample holds raw text: write it only into a folder named "
                         f"{AUDIT_DIR!r} (git-ignored), not {folder.name!r}")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    path = folder / SAMPLE_FILE
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # FileExistsError if present
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for t in records:
            f.write(json.dumps(_entry(t), ensure_ascii=False) + "\n")
    path.chmod(0o600)
    return path


@dataclass(frozen=True)
class AuditScore:
    """The aggregates of a reviewed sample: the only numbers that leave the machine (Q19)."""

    records: int
    marked: int          # occurrences in the raw text of the names reviewers marked
    covered: int         # of those, the ones a replaced stretch covers entirely
    replacements: int    # replaced stretches, both passes
    wrong: int           # of those, the ones reviewers listed as wrongly replaced

    @property
    def recall(self) -> Optional[float]:
        """The go/no-go number (Q18); ``None`` when nothing was marked."""
        return self.covered / self.marked if self.marked else None

    @property
    def over_redaction(self) -> Optional[float]:
        """Reported only (Q18); ``None`` when nothing was replaced."""
        return self.wrong / self.replacements if self.replacements else None

    def __str__(self) -> str:
        def ratio(x: Optional[float]) -> str:
            return "n/a" if x is None else f"{x:.3f}"
        return (f"audit of {self.records} records: recall {ratio(self.recall)} "
                f"({self.covered}/{self.marked} marked occurrences); over-redaction "
                f"{ratio(self.over_redaction)} ({self.wrong}/{self.replacements} replacements)")


def _occurrences(raw: str, name: str) -> Iterator[tuple[int, int]]:
    """Whole-word, case-sensitive occurrences of ``name`` in ``raw``: reviewers copy it as written."""
    for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", raw):
        yield m.start(), m.end()


def _covered(raw: str, a: int, b: int, replaced: Sequence[tuple[int, int]]) -> bool:
    """Every character of ``raw[a:b]`` but white space lies in a replaced stretch."""
    return all(raw[i].isspace() or any(s <= i < e for s, e in replaced) for i in range(a, b))


def score(dir: os.PathLike | str) -> AuditScore:
    """Recall and over-redaction of the reviewed ``dir/sample.jsonl`` (Q18).

    Recall: the fraction of occurrences of the ``marked`` names in the raw text that a replaced
    stretch covers. Over-redaction: the fraction of replaced stretches whose raw text is listed
    in ``wrongly_replaced``. A marked name absent from the raw text, or a listed wrong
    replacement matching no replaced stretch, is a reviewing slip: it stops scoring, and the
    error gives the line number only, never the text.
    """
    path = Path(dir) / SAMPLE_FILE
    records = marked = covered = replacements = wrong = 0
    with open(path, encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            entry = json.loads(line)
            raw = entry["raw"]
            replaced = [tuple(r) for r in entry["replaced"]]
            records += 1
            for name in set(filter(None, entry["marked"])):
                found = list(_occurrences(raw, name))
                if not found:
                    raise ValueError(f"{path} line {line_no}: a marked name does not occur in the raw text")
                marked += len(found)
                covered += sum(_covered(raw, a, b, replaced) for a, b in found)
            listed = set(filter(None, entry["wrongly_replaced"]))
            texts = [raw[a:b] for a, b in replaced]
            if listed - set(texts):
                raise ValueError(f"{path} line {line_no}: a wrongly replaced entry matches no replaced stretch")
            replacements += len(texts)
            wrong += sum(t in listed for t in texts)
    return AuditScore(records, marked, covered, replacements, wrong)
