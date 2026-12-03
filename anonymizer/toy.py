"""The toy experiment (dev-plan step 11): the anonymizer on a synthetic toy set, scored by its marks.

A toy set is what ``orchestra synth --people people.example.yaml`` writes into its output folder:

  source/raw_text/records.jsonl   raw records with invented names, one per line
  source/shiftlist.example/       the synthetic shift list for them
  source/oncall.example/          the synthetic on-call list, copied in by this module
  marks.jsonl                     the names the generator inserted, in the audit's format (Q20):
                                  one line per string, keyed by its ``path`` (``/text`` when absent)

The generator writes no on-call list, so the first ``run`` or ``report`` copies the tracked
``tests/fixtures/oncall.example/`` into ``source/oncall.example/`` (dev-plan Q31); a list
already there is kept. The on-call ids must be in the people file: use the anonymizer's
``tests/fixtures/people.example.yaml``.

``run`` anonymizes every record, draws and exports the audit sample into ``<toy set>/audit/``
(``Anonymizer.audit``), fills it from the marks as a reviewer would, and scores it with
``audit.score``, unchanged. Because the marks list every inserted name, any replaced stretch
that covers none of them is listed as wrongly replaced.

``report`` runs both passes on every record and lists what went wrong, name by name: the marked
occurrences left in the text (misses) and the replacements of no marked name (false positives).
It also runs Pass 1 alone, so it can say what Pass 2 adds: the marked occurrences Pass 1 missed
and the model caught, the false positives only the model made, and the hints it resolved (step 17).
The toy set is synthetic, so the names may be printed.

Pass 2 is a named setup (``--setup``, ``anonymizer.setups``), default ``trf``: ``en_core_web_trf``
with the tag referee on the same pipeline (Q53). ``--model`` instead names a single spaCy pipeline
(e.g. ``en_core_web_sm``, Q40) or ``stub`` for Pass 1 alone; ``run`` and ``report`` take a pipeline
name (default ``en_core_web_trf``) or any ``SpanModel``. The hint referee is a setting too (``referee``): by default the tag referee on the same spaCy
pipeline (Q48, Q56), and the fixed ``word`` policy with ``stub`` or a ``SpanModel`` given as is,
so Pass 1 alone leaves its hints as before. Pass 1 alone always uses the ``word`` policy.

    python -m anonymizer.toy OUT --people people.example.yaml [--overlay people.overlay.example.yaml]
                             [--setup trf | --model en_core_web_sm]

Only synthetic ``*.example.yaml`` people files are accepted.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence, Union

from adapters.base import RawRecord

from anonymizer.anonymizer import Pass1Anonymizer
from anonymizer.audit import AUDIT_DIR, SAMPLE_FILE, TEXT_PATH, AuditScore, _covered, _occurrences, score
from anonymizer.model import Pass2Unavailable, SpacyModel, SpanModel, StubModel
from anonymizer.people import YamlPeopleDirectory
from anonymizer.referee import FixedReferee, HintReferee, TagReferee
from anonymizer.setups import DEFAULT_LLM_URL, SETUPS, load_setup
from anonymizer.shiftlist import ShiftList

__all__ = ["DEFAULT_MODEL", "DEFAULT_SETUP", "MARKS_FILE", "ONCALL_DIR", "RECORDS_FILE", "SHIFTLIST_DIR", "ToyReport", "apply_marks",
           "load_context", "load_records", "load_model", "load_referee", "main", "report", "run"]

RECORDS_FILE = "source/raw_text/records.jsonl"
SHIFTLIST_DIR = "source/shiftlist.example"
ONCALL_DIR = "source/oncall.example"
EXAMPLE_ONCALL = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "oncall.example"
MARKS_FILE = "marks.jsonl"
DEFAULT_MODEL = "en_core_web_trf"
DEFAULT_SETUP = "trf"
STUB = "stub"

Model = Union[str, SpanModel]


def load_model(model: Model) -> SpanModel:
    """``model`` as a ``SpanModel``: ``stub`` (Pass 1 alone), a spaCy pipeline name, or a model as is."""
    if not isinstance(model, str):
        return model
    return StubModel() if model == STUB else SpacyModel(model)


def load_referee(referee: Optional[HintReferee], model: Model) -> HintReferee:
    """``referee`` as is; by default the tag referee on the spaCy pipeline ``model`` names, and
    the fixed ``word`` policy (leave every hint) for ``stub`` or a model given as is."""
    if referee is not None:
        return referee
    if isinstance(model, str) and model != STUB:
        return TagReferee(model)
    return FixedReferee("word")


def _label(model: SpanModel) -> str:
    return STUB if isinstance(model, StubModel) else getattr(model, "model", type(model).__name__)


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
    marks, as a reviewer would, string by string (source, native_id, path). A sampled string with
    no marks line stops it. Returns the number of entries filled."""
    by_key = _marks(Path(marks))
    path = Path(audit_dir) / SAMPLE_FILE
    entries = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    for e in entries:
        key = (e["source"], e["native_id"], e.get("path", TEXT_PATH))
        if key not in by_key:
            raise ValueError(f"{e['source']} record {e['native_id']} {key[2]}: no marks in {Path(marks).name}")
        e["marked"] = list(by_key[key])
        e["wrongly_replaced"] = _wrong(e["raw"], e["replaced"], e["marked"])
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(e, ensure_ascii=False) + "\n" for e in entries)
    os.replace(tmp, path)
    return len(entries)


def load_context(toy_set: os.PathLike | str, people: os.PathLike | str,
                 overlay: Optional[os.PathLike | str] = None) -> tuple[YamlPeopleDirectory, ShiftList]:
    """The people directory and the shift list of a toy set, copying the tracked on-call example
    into it first when it has none."""
    out = Path(toy_set)
    _check_example(people)
    if overlay is not None:
        _check_example(overlay)
    directory = YamlPeopleDirectory(people, overlay)
    if not (out / ONCALL_DIR).exists():
        if not EXAMPLE_ONCALL.is_dir():
            raise FileNotFoundError(f"{EXAMPLE_ONCALL}: the tracked on-call example is missing; "
                                    f"put an on-call list in {out / ONCALL_DIR}")
        shutil.copytree(EXAMPLE_ONCALL, out / ONCALL_DIR)
    return directory, ShiftList.load(directory, out / SHIFTLIST_DIR, out / ONCALL_DIR)


def _anonymizer(out: Path, people: os.PathLike | str, overlay: Optional[os.PathLike | str],
                model: SpanModel, referee: HintReferee) -> Pass1Anonymizer:
    return Pass1Anonymizer(*load_context(out, people, overlay), model, referee)


def run(toy_set: os.PathLike | str, people: os.PathLike | str, overlay: Optional[os.PathLike | str] = None,
        *, n: int = 200, seed: int = 0, hint_cap: int = 50, force: bool = False,
        model: Model = DEFAULT_MODEL, referee: Optional[HintReferee] = None) -> AuditScore:
    """The audit of a toy set with Pass 2 ``model`` and ``referee`` (``load_referee``): anonymize,
    sample and export, fill from the marks, score."""
    out = Path(toy_set)
    anon = _anonymizer(out, people, overlay, load_model(model), load_referee(referee, model))
    records = load_records(out / RECORDS_FILE)
    audit_dir = out / AUDIT_DIR
    if force:
        (audit_dir / SAMPLE_FILE).unlink(missing_ok=True)
    anon.audit(records, audit_dir, n=n, seed=seed, hint_cap=hint_cap)
    apply_marks(audit_dir, out / MARKS_FILE)
    return score(audit_dir)


Found = tuple[tuple[str, str, str], ...]      # (source, native_id, text)


@dataclass(frozen=True)
class _Pass:
    """One anonymizer over every record of a toy set, measured against the marks."""

    held_back: int
    replaced: int
    found_by_model: int
    hints: int
    marked: int
    misses: Found
    false_positives: Found


@dataclass(frozen=True)
class ToyReport:
    """Both passes on every record of a toy set, measured against the generator's marks, and
    what Pass 2 adds to Pass 1 alone."""

    model: str              # the Pass 2 model: a spaCy pipeline name, or stub
    records: int
    held_back: int          # records Pass 2 held back
    replaced: int           # replaced stretches, both passes
    found_by_model: int     # tokens Pass 2 wrote
    hints: int              # Pass 1 hints no Pass 2 span resolved
    marked: int             # occurrences of marked names in the raw text
    misses: Found           # marked occurrences not covered by a replaced stretch
    false_positives: Found  # replaced stretches over no marked name
    pass1_hints: int        # the same three, with Pass 1 alone
    pass1_misses: Found
    pass1_false_positives: Found

    @property
    def caught_by_model(self) -> Found:
        """Marked occurrences Pass 1 alone missed and both passes cover."""
        return _minus(self.pass1_misses, self.misses)

    @property
    def model_false_positives(self) -> Found:
        """False positives of both passes that Pass 1 alone did not make."""
        return _minus(self.false_positives, self.pass1_false_positives)

    def __str__(self) -> str:
        lines = [f"Pass 1 + {self.model} on {self.records} records: {self.replaced} replaced "
                 f"({self.found_by_model} by the model), {self.hints} unresolved hints, "
                 f"{len(self.misses)} of {self.marked} marked occurrences missed, "
                 f"{len(self.false_positives)} false positives"
                 + (f", {self.held_back} held back" if self.held_back else ""),
                 f"Pass 1 alone: {len(self.pass1_misses)} of {self.marked} marked occurrences missed, "
                 f"{len(self.pass1_false_positives)} false positives, {self.pass1_hints} unresolved hints"]
        lines += [f"  caught by the model: {s} {i}: {t!r}" for s, i, t in self.caught_by_model]
        lines += [f"  model false positive: {s} {i}: {t!r}" for s, i, t in self.model_false_positives]
        lines += [f"  miss: {s} {i}: {t!r}" for s, i, t in self.misses]
        lines += [f"  false positive: {s} {i}: {t!r}" for s, i, t in self.false_positives]
        return "\n".join(lines)


def _minus(a: Found, b: Found) -> Found:
    """The items of ``a`` not in ``b``, counted with multiplicity, in ``a``'s order."""
    left = Counter(b)
    out = []
    for x in a:
        if left[x]:
            left[x] -= 1
        else:
            out.append(x)
    return tuple(out)


Marks = dict[tuple[str, str, str], list[str]]    # (source, native_id, path) -> marked names


def _marks(path: Path) -> Marks:
    with open(path, encoding="utf-8") as f:
        return {(m["source"], m["native_id"], m.get("path", TEXT_PATH)): m["marked"]
                for m in map(json.loads, filter(str.strip, f))}


def _measure(anon: Pass1Anonymizer, records: Sequence[RawRecord], marks: Marks) -> _Pass:
    held = replaced = by_model = hints = marked = 0
    misses: list[tuple[str, str, str]] = []
    wrong: list[tuple[str, str, str]] = []
    for r in records:
        try:
            t = anon.trace(r)
        except Pass2Unavailable:
            held += 1
            continue
        by_model += t.anonymized.found_by_model
        hints += t.unresolved_hints
        for s in t.strings:
            names = marks.get((r.source, r.native_id, s.path), [])
            replaced += len(s.replaced)
            for name in dict.fromkeys(names):
                for a, b in _occurrences(s.raw, name):
                    marked += 1
                    if not _covered(s.raw, a, b, s.replaced):
                        misses.append((r.source, r.native_id, name))
            wrong += [(r.source, r.native_id, w) for w in _wrong(s.raw, s.replaced, names)]
    return _Pass(held, replaced, by_model, hints, marked, tuple(misses), tuple(wrong))


def report(toy_set: os.PathLike | str, people: os.PathLike | str,
           overlay: Optional[os.PathLike | str] = None, *, model: Model = DEFAULT_MODEL,
           referee: Optional[HintReferee] = None) -> ToyReport:
    """Both passes, and Pass 1 alone, on every record of the toy set; nothing is written but the
    on-call copy."""
    out = Path(toy_set)
    pass2 = load_model(model)
    marks = _marks(out / MARKS_FILE)
    records = load_records(out / RECORDS_FILE)
    both = _measure(_anonymizer(out, people, overlay, pass2, load_referee(referee, model)), records, marks)
    alone = _measure(_anonymizer(out, people, overlay, StubModel(), FixedReferee("word")), records, marks)
    return ToyReport(_label(pass2), len(records), both.held_back, both.replaced, both.found_by_model, both.hints,
                     both.marked, both.misses, both.false_positives, alone.hints, alone.misses,
                     alone.false_positives)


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
    pass2 = p.add_mutually_exclusive_group()
    pass2.add_argument("--setup", choices=SETUPS,
                       help=f"Pass 2: a named finder and referee (default {DEFAULT_SETUP})")
    pass2.add_argument("--model",
                       help=f"Pass 2: one installed spaCy pipeline with its tag referee, or {STUB} for Pass 1 alone")
    p.add_argument("--llm-url", default=DEFAULT_LLM_URL,
                   help=f"llama-server for the qwen and combined setups (default {DEFAULT_LLM_URL})")
    p.add_argument("--allow", action="append", default=[],
                   help="extra host or network for --llm-url, e.g. host.docker.internal")
    args = p.parse_args(argv)
    if args.model is None:
        s = load_setup(args.setup or DEFAULT_SETUP, llm_url=args.llm_url, allow=args.allow)
        model, referee = s.model, s.referee
    else:
        model, referee = load_model(args.model), load_referee(None, args.model)
    s = run(args.toy_set, args.people, args.overlay, n=args.n, seed=args.seed, hint_cap=args.hint_cap,
            force=args.force, model=model, referee=referee)
    print(s)
    print(report(args.toy_set, args.people, args.overlay, model=model, referee=referee))
    return 0


if __name__ == "__main__":
    sys.exit(main())
