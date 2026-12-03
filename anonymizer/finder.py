"""The LLM span finder's contract, as probed in dev-plan step 22 (design doc L7, Q54).

The model reads Pass 1's rewritten text (Q22), never the raw record, and returns the people it
sees **as written**, as a JSON list constrained by ``FINDER_GRAMMAR``. The code then finds each
name, whole word (as written, then ignoring case: Q63), in the text it sent (``locate_names``): the model never
gives offsets, so it cannot point at the wrong place. A name the text does not hold is dropped
and counted, never replaced: there is nothing to replace, and nothing of it can leak.

``LlamaSpanModel`` (step 23) is the finder Pass 2 uses: the timeout, retry and start-up health check
are those of ``LlamaReferee``, through the shared ``llama.LlamaClient``.
"""
from __future__ import annotations

import json
import re
from typing import Iterable, Optional, Sequence

from .llama import LlamaClient, LlamaError
from .model import ModelLoadError
from .types import Span
from .wordlists import jargon_terms

FINDER_SYSTEM_PROMPT = (
    "You read one entry from the shift log of a particle-physics experiment. Names already known "
    "have been replaced by role tokens in square brackets, such as [Shift leader]; leave those alone. "
    "List every other reference to a person: full names, given or family names alone, nicknames, "
    "logins and initials, exactly as written in the entry. Do not list detector, channel or subsystem "
    "names, run or fill numbers, jargon, abbreviations, product or software names, or ordinary words. "
    "Answer with a JSON list of strings, [] if there is none.")

# A JSON list of short strings, nothing else. No quote, backslash or control character inside a
# name, so the answer always parses.
FINDER_GRAMMAR = (
    'root ::= "[" ( name ( ", " name )* )? "]"\n'
    'name ::= "\\"" char{1,48} "\\""\n'
    'char ::= [^"\\\\\\x00-\\x1F\\x7F]\n')


class FinderError(RuntimeError):
    """The span finder failed or broke its contract. The message never holds the record's text."""


def _occurrences(text: str, name: str, ignore_case: bool = False) -> list[tuple[int, int]]:
    pattern = re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)", re.IGNORECASE if ignore_case else 0)
    return [(m.start(), m.end()) for m in pattern.finditer(text)]


def locate_names(text: str, names: Iterable[str]) -> tuple[list[Span], list[str]]:
    """``(spans, missing)``: every whole-word occurrence in ``text`` of each name, as written, and
    the names ``text`` does not hold. A name not found as written gets a second look that ignores
    case, still whole word (Q63): the model may write ``marta`` as ``Marta``. A span inside a
    longer one is dropped; spans are in text order."""
    found: list[tuple[int, int]] = []
    missing: list[str] = []
    seen: set[str] = set()
    for name in names:
        if not name.strip() or name in seen:
            continue
        seen.add(name)
        at = _occurrences(text, name) or _occurrences(text, name, ignore_case=True)
        if not at:
            missing.append(name)
        found.extend(at)
    found.sort(key=lambda se: (se[0], -se[1]))
    spans: list[Span] = []
    for start, end in found:
        if spans and start < spans[-1].end:   # inside (or across) the longer span before it
            continue
        spans.append(Span(start, end, text[start:end], "name", "model"))
    return spans, missing


# The start-up health check's text: synthetic, so no record's text is sent before it is needed.
HEALTH_TEXT = "Asked Jane Doe about the plots."


class LlamaSpanModel:
    """The LLM span finder (``SpanModel``): asks a local ``llama-server`` for the people in one text.

    The request goes through ``llama.LlamaClient``, shared with ``LlamaReferee``: ``url`` must pass
    ``check_endpoint(url, allow)``; temperature 0, ``seed``, ``FINDER_GRAMMAR``, Qwen3's thinking
    off; each request waits ``timeout`` seconds and is tried ``retries`` more times. ``model`` is
    only a label. A span whose text is a ``jargon.txt`` entry, as written, is dropped (Q39), as in
    ``SpacyModel``; ``run_pass2`` drops spans with a digit or a detector name. Any failure, or an answer that is not a JSON list of names, raises
    ``FinderError``, and ``run_pass2`` holds the record back (Q16).

    With ``check`` (the default), building it is the start-up health check: ``/health`` must say
    ``ok`` and the model must answer one synthetic text with a list, or ``ModelLoadError`` stops
    start-up (Q41).
    """

    def __init__(self, url: str, allow: Iterable[str] = (), *, timeout: float = 10.0, retries: int = 1,
                 seed: int = 0, model: str = "local", max_tokens: int = 256, check: bool = True,
                 jargon: Optional[Iterable[str]] = None):
        self.client = LlamaClient(url, allow, timeout=timeout, retries=retries, seed=seed, model=model)
        self.max_tokens = max_tokens
        self.jargon = jargon_terms() if jargon is None else frozenset(jargon)
        self.missing: list[str] = []   # names the last ``find`` dropped: not in its text
        if check:
            self.health()

    url = property(lambda self: self.client.url)
    timeout = property(lambda self: self.client.timeout)
    retries = property(lambda self: self.client.retries)
    model = property(lambda self: self.client.model)

    def health(self) -> None:
        """Raise ``ModelLoadError`` unless the server is up and the model answers a list of names."""
        self.client.server_up("span finder")
        try:
            self.names(HEALTH_TEXT)
        except FinderError as e:
            raise ModelLoadError(f"the model behind the span finder at {self.url} did not answer: "
                                 "Pass 2 cannot start") from e

    def request(self, text: str) -> dict:
        return self.client.body([{"role": "system", "content": FINDER_SYSTEM_PROMPT},
                                 {"role": "user", "content": f"Entry:\n{text}"}],
                                max_tokens=self.max_tokens, grammar=FINDER_GRAMMAR)

    def names(self, text: str) -> list[str]:
        """The names the model lists for ``text``, as written."""
        try:
            answer = self.client.post(self.request(text))
        except LlamaError as e:
            raise FinderError(f"span finder at {self.url} failed: {e}") from e
        try:
            names = json.loads(answer) if isinstance(answer, str) else None
        except ValueError:
            names = None
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise FinderError(f"span finder at {self.url} answered outside a JSON list of names")
        return names

    def find(self, text: str, hints: Sequence[Span]) -> list[Span]:
        spans, self.missing = locate_names(text, self.names(text))
        return [s for s in spans if s.text not in self.jargon]


# The step 22 probe's name for it, kept for scripts written then.
LlamaFinder = LlamaSpanModel
