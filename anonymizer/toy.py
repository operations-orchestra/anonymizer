"""The toy experiment (dev-plan step 11): the anonymizer on a synthetic toy set, scored by its marks.

A toy set is what ``orchestra synth --people people.example.yaml`` writes into its output folder:

  source/raw_text/records.jsonl   raw records with invented names, one per line
  source/shiftlist.example/       the synthetic shift list for them
  marks.jsonl                     the names the generator inserted, in the audit's format (Q20)

``run`` anonymizes every record, draws and exports the audit sample into ``<toy set>/audit/``
(``Anonymizer.audit``), fills it from the marks as a reviewer would, and scores it with
``audit.score``, unchanged. Because the marks list every inserted name, any replaced stretch
that covers none of them is listed as wrongly replaced.

    python -m anonymizer.toy OUT --people people.example.yaml [--overlay people.overlay.example.yaml]

Only synthetic ``*.example.yaml`` people files are accepted.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Optional, Sequence

from adapters.base import RawRecord

from anonymizer.anonymizer import Pass1Anonymizer
from anonymizer.audit import AUDIT_DIR, SAMPLE_FILE, AuditScore, _occurrences, score
from anonymizer.people import YamlPeopleDirectory
from anonymizer.shiftlist import ShiftList

__all__ = ["MARKS_FILE", "RECORDS_FILE", "SHIFTLIST_DIR", "apply_marks", "load_records", "main", "run"]

RECORDS_FILE = "source/raw_text/records.jsonl"
SHIFTLIST_DIR = "source/shiftlist.example"
MARKS_FILE = "marks.jsonl"


def _check_example(path: os.PathLike | str) -> Path:
    p = Path(path)
    if not p.name.endswith(".example.yaml"):
        raise ValueError(f"{p.name!r}: the toy experiment reads only synthetic *.example.yaml people files")
    return p


def load_records(path: os.PathLike | str) -> list[RawRecord]:
    """The raw records of a toy set, in file order."""
    with open(path, encoding="utf-8") as f:
        return [RawRecord(**json.loads(line)) for line in f if line.strip()]


def _wrong(raw: str, replaced: Sequence[Sequence[int]], marked: Sequence[str]) -> list[str]:
    """The raw text of every replaced stretch that overlaps no occurrence of a marked name."""
    names = [(a, b) for n in set(marked) for a, b in _occurrences(raw, n)]
    out = []
    for s, e in replaced:
        text = raw[s:e]
        if not any(s < b and a < e for a, b in names) and text not in out:
            out.append(text)
    return out


def apply_marks(audit_dir: os.PathLike | str, marks: os.PathLike | str) -> int:
    """Fill ``marked`` and ``wrongly_replaced`` in ``audit_dir/sample.jsonl`` from the generator's
    marks, as a reviewer would. A sampled record with no marks line stops it. Returns the number
    of entries filled."""
    with open(marks, encoding="utf-8") as f:
        by_key = {(m["source"], m["native_id"]): m["marked"] for m in map(json.loads, filter(str.strip, f))}
    path = Path(audit_dir) / SAMPLE_FILE
    entries = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    for e in entries:
        key = (e["source"], e["native_id"])
        if key not in by_key:
            raise ValueError(f"{e['source']} record {e['native_id']}: no marks in {Path(marks).name}")
        e["marked"] = list(by_key[key])
        e["wrongly_replaced"] = _wrong(e["raw"], e["replaced"], e["marked"])
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(e, ensure_ascii=False) + "\n" for e in entries)
    os.replace(tmp, path)
    return len(entries)


def _anonymizer(out: Path, people: os.PathLike | str, overlay: Optional[os.PathLike | str]) -> Pass1Anonymizer:
    _check_example(people)
    if overlay is not None:
        _check_example(overlay)
    directory = YamlPeopleDirectory(people, overlay)
    return Pass1Anonymizer(directory, ShiftList.load(directory, out / SHIFTLIST_DIR))


def run(toy_set: os.PathLike | str, people: os.PathLike | str, overlay: Optional[os.PathLike | str] = None,
        *, n: int = 200, seed: int = 0, hint_cap: int = 50, force: bool = False) -> AuditScore:
    """The audit of a toy set: anonymize, sample and export, fill from the marks, score."""
    out = Path(toy_set)
    anon = _anonymizer(out, people, overlay)
    records = load_records(out / RECORDS_FILE)
    audit_dir = out / AUDIT_DIR
    if force:
        (audit_dir / SAMPLE_FILE).unlink(missing_ok=True)
    anon.audit(records, audit_dir, n=n, seed=seed, hint_cap=hint_cap)
    apply_marks(audit_dir, out / MARKS_FILE)
    return score(audit_dir)


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="python -m anonymizer.toy", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("toy_set", help="the output folder of orchestra synth --people")
    p.add_argument("--people", required=True, help="the synthetic people.example.yaml the set was made from")
    p.add_argument("--overlay", help="its synthetic overlay")
    p.add_argument("--n", type=int, default=200, help="audit sample size (default 200)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--hint-cap", type=int, default=50)
    p.add_argument("--force", action="store_true", help="replace an earlier audit sample of this set")
    args = p.parse_args(argv)
    s = run(args.toy_set, args.people, args.overlay, n=args.n, seed=args.seed, hint_cap=args.hint_cap,
            force=args.force)
    print(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
