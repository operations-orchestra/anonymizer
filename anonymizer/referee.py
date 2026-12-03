"""Pass 2 hint referee: is a Pass 1 hint the candidate person, or an ordinary word?

The second pluggable part of Pass 2, next to the span finder (``model.SpanModel``); see the design
doc ``2026-12-03-anonymizer-llm-hint-referee.md``. Every backend answers ``person`` or ``word`` for
one hint, and raises on any failure, so the record can be held back (Q16).

- ``TagReferee``: spaCy's tags. A PERSON entity over the hint means ``person``. Otherwise a
  lowercase hint is a person only if tagged PROPN (L4's fallback), and any other hint is kept as
  a word only if tagged as a main verb, ``VERB`` (Q48).
- ``LlamaReferee``: one narrow question per hint to a local ``llama-server`` (option A, L2),
  temperature 0, a fixed seed, and a grammar that allows only ``person`` or ``word``.
- ``FixedReferee``: a fixed policy, always ``person`` (replace every hint) or always ``word``.

The anonymizer asks a referee through ``run_referee``, which turns any failure or any answer
other than ``person`` or ``word`` into ``Pass2Unavailable``: the record is held back (Q16).
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable, Iterable, Literal, Optional, Protocol, runtime_checkable

from .model import DeadlineExceeded, ModelLoadError, Pass2Unavailable, call_with_deadline, check_endpoint
from .types import Span

Verdict = Literal["person", "word"]
VERDICTS: frozenset[str] = frozenset({"person", "word"})


class RefereeError(RuntimeError):
    """The referee failed or broke its contract. The message never holds the record's text."""


@runtime_checkable
class HintReferee(Protocol):
    def judge(self, text: str, hint: Span, candidate: str) -> Verdict:
        """``person`` if ``hint`` (indexing ``text``) is the person ``candidate``, else ``word``."""
        ...


class FixedReferee:
    """A fixed policy: the same verdict for every hint."""

    def __init__(self, verdict: str):
        if verdict not in VERDICTS:
            raise ValueError(f"verdict {verdict!r} is not one of {sorted(VERDICTS)}")
        self.verdict: Verdict = verdict  # type: ignore[assignment]

    def judge(self, text: str, hint: Span, candidate: str) -> Verdict:
        return self.verdict


class TagReferee:
    """The verdict from a spaCy pipeline's entity and part-of-speech tags (Q48, L4).

    ``model`` is an installed pipeline name, loaded once here; ``nlp`` replaces it (tests).
    """

    def __init__(self, model: str = "en_core_web_sm", nlp: Optional[Callable[[str], Any]] = None):
        self.model = model
        if nlp is None:
            try:
                import spacy
                nlp = spacy.load(model)
            except Exception as e:
                raise ModelLoadError(f"spaCy pipeline {model!r} did not load ({type(e).__name__})") from e
        self._nlp = nlp

    def judge(self, text: str, hint: Span, candidate: str) -> Verdict:
        doc = self._nlp(text)
        if any(e.label_ == "PERSON" and e.start_char < hint.end and hint.start < e.end_char for e in doc.ents):
            return "person"
        pos = {t.pos_ for t in doc if t.idx < hint.end and hint.start < t.idx + len(t.text)}
        if hint.text.islower():
            return "person" if "PROPN" in pos else "word"
        return "word" if "VERB" in pos else "person"


SYSTEM_PROMPT = ("You read one sentence from a shift log of a particle-physics experiment. One word in it "
                 "is marked with double square brackets. Decide whether that word refers to the named "
                 "person, or is an ordinary word (including detector names, jargon and abbreviations). "
                 "Answer with exactly one word: person or word.")
GRAMMAR = 'root ::= "person" | "word"'

# The start-up health check's question: synthetic, so no record's text is sent before it is needed.
HEALTH_TEXT = "Asked Jane Doe about the plots."
HEALTH_HINT = Span(6, 10, "Jane", "name", "common-word")
HEALTH_CANDIDATE = "Jane Doe"


def mark_hint(text: str, hint: Span) -> str:
    """``text`` with ``hint`` wrapped in ``[[ ]]``, so the question names one occurrence."""
    return f"{text[:hint.start]}[[{hint.text}]]{text[hint.end:]}"


class LlamaReferee:
    """Asks a local ``llama-server`` (OpenAI-compatible ``/v1/chat/completions``), one hint at a time.

    ``url`` must pass ``check_endpoint(url, allow)``: raw text goes only to this machine or the
    experiment's network. Answers are deterministic (temperature 0, ``seed``) and constrained by
    ``GRAMMAR``; Qwen3's thinking is turned off through the chat template. ``model`` is only a label.

    Each request waits ``timeout`` seconds at most, and a request that fails (no connection, a
    timeout, an HTTP error, a reply that is not a chat completion) is tried ``retries`` more
    times; an answer outside person/word is not retried, since the same question gets the same
    answer. With ``check`` (the default), building it is the start-up health check: the server's
    ``/health`` must say ``ok`` and the model must answer one synthetic question with person or
    word, or ``ModelLoadError`` stops start-up (as Q41 for the span finder).
    """

    def __init__(self, url: str, allow: Iterable[str] = (), *, timeout: float = 10.0, retries: int = 1,
                 seed: int = 0, model: str = "local", check: bool = True):
        self.url = check_endpoint(url, allow).rstrip("/")
        self.timeout, self.retries, self.seed, self.model = timeout, max(0, retries), seed, model
        if check:
            self.health()

    def health(self) -> None:
        """Raise ``ModelLoadError`` unless the server is up and the model answers person or word."""
        try:
            with urllib.request.urlopen(f"{self.url}/health", timeout=self.timeout) as resp:
                status = json.load(resp).get("status")
        except (urllib.error.URLError, OSError, ValueError, AttributeError) as e:
            raise ModelLoadError(f"hint referee at {self.url} failed its health check ({type(e).__name__}): "
                                 "Pass 2 cannot start") from e
        if status != "ok":
            raise ModelLoadError(f"hint referee at {self.url} is not ready: Pass 2 cannot start")
        try:
            self.judge(HEALTH_TEXT, HEALTH_HINT, HEALTH_CANDIDATE)
        except RefereeError as e:
            raise ModelLoadError(f"the model behind the hint referee at {self.url} did not answer: "
                                 "Pass 2 cannot start") from e

    def request(self, text: str, hint: Span, candidate: str) -> dict:
        question = (f'Sentence: "{mark_hint(text, hint)}"\n'
                    f'Is [[{hint.text}]] here the person {candidate}, or an ordinary word? '
                    "Answer person or word.")
        return {
            "model": self.model,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}],
            "temperature": 0,
            "seed": self.seed,
            "max_tokens": 4,
            "grammar": GRAMMAR,
            "chat_template_kwargs": {"enable_thinking": False},
        }

    def _ask(self, body: bytes) -> Any:
        req = urllib.request.Request(f"{self.url}/v1/chat/completions", data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.load(resp)["choices"][0]["message"]["content"]

    def judge(self, text: str, hint: Span, candidate: str) -> Verdict:
        body = json.dumps(self.request(text, hint, candidate)).encode()
        for attempt in range(self.retries + 1):
            try:
                answer = self._ask(body)
                break
            except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, TypeError) as e:
                if attempt == self.retries:
                    raise RefereeError(f"hint referee at {self.url} failed ({type(e).__name__}) "
                                       f"after {attempt + 1} attempt(s)") from e
        answer = answer.strip() if isinstance(answer, str) else answer
        if answer not in VERDICTS:
            raise RefereeError(f"hint referee at {self.url} answered outside person/word")
        return answer  # type: ignore[return-value]

def run_referee(referee: HintReferee, text: str, hint: Span, candidate: str,
                deadline: Optional[float] = None) -> Verdict:
    """``referee``'s verdict on ``hint``; raise ``Pass2Unavailable`` on any failure, on no answer
    within ``deadline`` seconds (``model.call_with_deadline``; ``None`` waits for ever), or on an
    answer that is not exactly ``person`` or ``word``. The message never holds the text."""
    try:
        verdict = call_with_deadline(lambda: referee.judge(text, hint, candidate), deadline)
    except DeadlineExceeded as e:
        raise Pass2Unavailable(f"hint referee missed its deadline ({e}); record held back") from e
    except Exception as e:
        raise Pass2Unavailable(f"hint referee failed ({type(e).__name__}); record held back") from e
    if not isinstance(verdict, str) or verdict not in VERDICTS:
        raise Pass2Unavailable(f"hint referee answered {type(verdict).__name__}, not person or word; "
                               "record held back")
    return verdict  # type: ignore[return-value]
