"""The LLM span finder's contract, as probed in dev-plan step 22 (design doc L7, Q54).

The model reads Pass 1's rewritten text (Q22), never the raw record, and returns the people it
sees **as written**, as a JSON list constrained by ``FINDER_GRAMMAR``. The code then finds each
name, whole word and case as written, in the text it sent (``locate_names``): the model never
gives offsets, so it cannot point at the wrong place. A name the text does not hold is dropped
and counted, never replaced: there is nothing to replace, and nothing of it can leak.

``LlamaFinder`` is the probe's client: one request, no retry and no start-up health check. Step 23
builds ``LlamaSpanModel`` on it, with the timeout, retry and health check of ``LlamaReferee``.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any, Iterable, Sequence

from .model import check_endpoint
from .types import Span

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


def _occurrences(text: str, name: str) -> list[tuple[int, int]]:
    pattern = re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)")
    return [(m.start(), m.end()) for m in pattern.finditer(text)]


def locate_names(text: str, names: Iterable[str]) -> tuple[list[Span], list[str]]:
    """``(spans, missing)``: every whole-word occurrence in ``text`` of each name, as written, and
    the names ``text`` does not hold. A span inside a longer one is dropped; spans are in text order."""
    found: list[tuple[int, int]] = []
    missing: list[str] = []
    seen: set[str] = set()
    for name in names:
        if not name.strip() or name in seen:
            continue
        seen.add(name)
        at = _occurrences(text, name)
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


class LlamaFinder:
    """Asks a local ``llama-server`` for the people in one text (option A of the design, L2).

    ``url`` must pass ``check_endpoint(url, allow)``. Temperature 0, ``seed``, ``FINDER_GRAMMAR``,
    Qwen3's thinking off. ``model`` is only a label. Any failure raises ``FinderError``.
    """

    def __init__(self, url: str, allow: Iterable[str] = (), *, timeout: float = 60.0, seed: int = 0,
                 model: str = "local", max_tokens: int = 256):
        self.url = check_endpoint(url, allow).rstrip("/")
        self.timeout, self.seed, self.model, self.max_tokens = timeout, seed, model, max_tokens
        self.missing: list[str] = []   # names the last ``find`` dropped: not in its text

    def request(self, text: str) -> dict:
        return {
            "model": self.model,
            "messages": [{"role": "system", "content": FINDER_SYSTEM_PROMPT},
                         {"role": "user", "content": f"Entry:\n{text}"}],
            "temperature": 0,
            "seed": self.seed,
            "max_tokens": self.max_tokens,
            "grammar": FINDER_GRAMMAR,
            "chat_template_kwargs": {"enable_thinking": False},
        }

    def _ask(self, text: str) -> Any:
        req = urllib.request.Request(f"{self.url}/v1/chat/completions",
                                     data=json.dumps(self.request(text)).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.load(resp)["choices"][0]["message"]["content"]
        except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, TypeError) as e:
            raise FinderError(f"span finder at {self.url} failed ({type(e).__name__})") from e

    def names(self, text: str) -> list[str]:
        """The names the model lists for ``text``, as written."""
        answer = self._ask(text)
        try:
            names = json.loads(answer) if isinstance(answer, str) else None
        except ValueError:
            names = None
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise FinderError(f"span finder at {self.url} answered outside a JSON list of names")
        return names

    def find(self, text: str, hints: Sequence[Span]) -> list[Span]:
        spans, self.missing = locate_names(text, self.names(text))
        return spans
