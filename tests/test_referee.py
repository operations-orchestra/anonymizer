"""Step 19, box 3: the hint referee interface and its backends (design doc, "Goal: plug and play").

A referee decides, for one Pass 1 hint, whether it is the candidate person or an ordinary word.
The LLM backend is tested against a stub ``llama-server`` on 127.0.0.1: nothing leaves the machine.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from anonymizer.model import EndpointRefused, ModelLoadError
from anonymizer.referee import (FixedReferee, HintReferee, LlamaReferee, RefereeError, TagReferee,
                                mark_hint)
from anonymizer.types import Span


def hint(text: str, word: str, occurrence: int = 1) -> Span:
    at = -1
    for _ in range(occurrence):
        at = text.index(word, at + 1)
    return Span(at, at + len(word), word, "name", "common-word")


# --- the interface and the fixed policy ---------------------------------------------------

def test_every_backend_is_a_hint_referee():
    assert isinstance(FixedReferee("person"), HintReferee)
    assert isinstance(TagReferee(nlp=lambda text: None), HintReferee)
    assert isinstance(LlamaReferee("http://127.0.0.1:1", check=False), HintReferee)


@pytest.mark.parametrize("verdict", ["person", "word"])
def test_a_fixed_policy_always_gives_its_verdict(verdict):
    s = "Will the crate come back?"
    assert FixedReferee(verdict).judge(s, hint(s, "Will"), "Will Ames") == verdict


def test_a_fixed_policy_takes_only_person_or_word():
    with pytest.raises(ValueError):
        FixedReferee("maybe")


# --- the tag backend: Q48, and PERSON or PROPN for lowercase -------------------------------

def fake_nlp(tags: dict[str, str], persons: tuple[str, ...] = ()):
    """A stand-in pipeline: each whitespace token gets the POS in ``tags`` (default NOUN), and
    each text in ``persons`` is a PERSON entity."""
    def nlp(text):
        toks, at = [], 0
        for w in text.split():
            at = text.index(w, at)
            toks.append(SimpleNamespace(idx=at, text=w, pos_=tags.get(w, "NOUN")))
            at += len(w)
        ents = [SimpleNamespace(start_char=text.index(p), end_char=text.index(p) + len(p), label_="PERSON")
                for p in persons]
        return FakeDoc(toks, ents)
    return nlp


class FakeDoc(list):
    """Iterates over its tokens like a spaCy ``Doc``, and has ``ents``."""

    def __init__(self, toks, ents):
        super().__init__(toks)
        self.ents = ents


@pytest.mark.parametrize("text, word, tags, persons, verdict", [
    ("Mark the run bad.", "Mark", {"Mark": "VERB"}, (), "word"),          # a main verb is kept (Q48)
    ("Mark checked.", "Mark", {"Mark": "PROPN"}, (), "person"),
    ("Will the crate come back?", "Will", {"Will": "AUX"}, (), "person"),  # AUX is no reason to keep it
    ("Turner checked HBP02.", "Turner", {"Turner": "NOUN"}, (), "person"),
    ("Mark the run bad.", "Mark", {"Mark": "VERB"}, ("Mark",), "person"),  # a PERSON span wins
    ("victor checked the plots", "victor", {"victor": "PROPN"}, (), "person"),
    ("victor checked the plots", "victor", {"victor": "NOUN"}, ("victor",), "person"),
    ("hunter reset the crate", "hunter", {"hunter": "NOUN"}, (), "word"),  # lowercase: PERSON or PROPN only
])
def test_the_tag_rules(text, word, tags, persons, verdict):
    referee = TagReferee(nlp=fake_nlp(tags, persons))
    assert referee.judge(text, hint(text, word), "Someone") == verdict


def test_the_tag_backend_loads_a_real_pipeline():
    referee = TagReferee("en_core_web_sm")
    word, person = "Mark the run bad.", "Mark checked."
    assert referee.judge(word, hint(word, "Mark"), "Mark Ellis") == "word"
    assert referee.judge(person, hint(person, "Mark"), "Mark Ellis") == "person"


# --- the LLM backend -----------------------------------------------------------------------

class StubLlama:
    """A stub ``llama-server`` on 127.0.0.1: answers each chat completion with ``answer`` (or
    ``answer(body)`` when it is callable) and keeps every request body."""

    def __init__(self, answer="person", status=200, health=200, fail_first=0, delay=0.0):
        self.answer, self.status, self.health, self.requests = answer, status, health, []
        self.fail_first, self.delay, self.health_checks = fail_first, delay, 0
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                stub.health_checks += 1
                ok = self.path == "/health" and stub.health == 200
                self.send_response(stub.health if self.path == "/health" else 404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "ok" if ok else "loading model"}).encode())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.requests.append((self.path, body))
                if stub.delay:
                    time.sleep(stub.delay)
                failing = len(stub.requests) <= stub.fail_first
                content = stub.answer(body) if callable(stub.answer) else stub.answer
                payload = json.dumps({"choices": [{"message": {"role": "assistant", "content": content}}]})
                self.send_response(500 if failing else stub.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(payload.encode())

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def llama():
    servers = []

    def make(**kw):
        servers.append(StubLlama(**kw))
        return servers[-1]

    yield make
    for s in servers:
        s.close()


def test_hosted_endpoints_are_refused_at_construction():
    with pytest.raises(EndpointRefused):
        LlamaReferee("https://api.example.com")


@pytest.mark.parametrize("answer", ["person", "word"])
def test_the_llm_answer_is_the_verdict(llama, answer):
    server = llama(answer=answer)
    s = "victor checked the plots"
    assert LlamaReferee(server.url).judge(s, hint(s, "victor"), "Victor Knuteson") == answer


def test_one_narrow_deterministic_question_per_hint(llama):
    server = llama()
    s = "victor checked the plots"
    LlamaReferee(server.url, seed=7, check=False).judge(s, hint(s, "victor"), "Victor Knuteson")
    [(path, body)] = server.requests
    assert path == "/v1/chat/completions"
    assert body["temperature"] == 0 and body["seed"] == 7
    assert body["grammar"] == 'root ::= "person" | "word"'
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    prompt = body["messages"][-1]["content"]
    assert "[[victor]] checked the plots" in prompt and "Victor Knuteson" in prompt


def test_the_hint_is_marked_where_it_is():
    s = "Victor checked the plots and the Victor of the bet buys coffee."
    assert mark_hint(s, hint(s, "Victor", 2)) == "Victor checked the plots and the [[Victor]] of the bet buys coffee."


@pytest.mark.parametrize("answer", ["maybe", "", "Person."])
def test_an_answer_that_is_not_person_or_word_raises(llama, answer):
    server = llama(answer=answer)
    s = "Will the crate come back?"
    with pytest.raises(RefereeError):
        LlamaReferee(server.url, check=False).judge(s, hint(s, "Will"), "Will Ames")
    assert len(server.requests) == 1                     # a broken answer is not retried


def test_a_server_error_raises(llama):
    server = llama(status=500)
    s = "Will the crate come back?"
    with pytest.raises(RefereeError):
        LlamaReferee(server.url, check=False).judge(s, hint(s, "Will"), "Will Ames")


def test_an_unreachable_server_raises():
    s = "Will the crate come back?"
    with pytest.raises(RefereeError):
        LlamaReferee("http://127.0.0.1:9", timeout=2, check=False).judge(s, hint(s, "Will"), "Will Ames")


# --- step 20, box 4: a short timeout, one retry, and a health check at start-up ------------

WILL = "Will the crate come back?"


def test_the_timeout_is_a_short_setting_with_one_retry():
    r = LlamaReferee("http://127.0.0.1:1", check=False)
    assert (r.timeout, r.retries) == (10.0, 1)
    assert LlamaReferee("http://127.0.0.1:1", timeout=0.5, retries=0, check=False).timeout == 0.5


def test_a_failed_call_is_retried_once(llama):
    server = llama(fail_first=1)
    assert LlamaReferee(server.url, check=False).judge(WILL, hint(WILL, "Will"), "Will Ames") == "person"
    assert len(server.requests) == 2


def test_two_failed_calls_raise(llama):
    server = llama(fail_first=2)
    with pytest.raises(RefereeError):
        LlamaReferee(server.url, check=False).judge(WILL, hint(WILL, "Will"), "Will Ames")
    assert len(server.requests) == 2


def test_no_retry_when_retries_is_zero(llama):
    server = llama(fail_first=1)
    with pytest.raises(RefereeError):
        LlamaReferee(server.url, retries=0, check=False).judge(WILL, hint(WILL, "Will"), "Will Ames")
    assert len(server.requests) == 1


def test_a_slow_server_times_out_and_is_retried(llama):
    server = llama(delay=0.5)
    t0 = time.monotonic()
    with pytest.raises(RefereeError):
        LlamaReferee(server.url, timeout=0.1, check=False).judge(WILL, hint(WILL, "Will"), "Will Ames")
    assert len(server.requests) == 2 and time.monotonic() - t0 < 2


def test_the_health_check_runs_at_start_up(llama):
    server = llama(answer="word")
    LlamaReferee(server.url)
    assert server.health_checks == 1
    [(path, body)] = server.requests                   # one synthetic question: the model answers
    assert path == "/v1/chat/completions"


@pytest.mark.parametrize("kw", [{"health": 503}, {"health": 500}, {"answer": "maybe"}, {"status": 500}])
def test_a_server_or_model_that_does_not_answer_fails_start_up(llama, kw):
    server = llama(**kw)
    with pytest.raises(ModelLoadError):
        LlamaReferee(server.url)


def test_no_server_fails_start_up():
    with pytest.raises(ModelLoadError):
        LlamaReferee("http://127.0.0.1:9", timeout=0.5)


def test_the_health_check_can_be_skipped(llama):
    server = llama(health=503)
    LlamaReferee(server.url, check=False)
    assert (server.health_checks, server.requests) == (0, [])
