"""Step 23: ``LlamaSpanModel``, the LLM span finder on the same ``llama-server`` as the referee.

Box 1: timeout, retry and health check shared with ``LlamaReferee`` (``utils.llama``).
Box 2: the jargon (Q39) and digit filters apply. Box 3: output that breaks the contract holds the
record back (Q16). Box 4: a returned name not found as written gets a case-insensitive second look
(Q63). Tested against a stub ``llama-server`` on 127.0.0.1: nothing leaves the machine.
"""
from __future__ import annotations

import time

import pytest

from anonymizer.finder import FinderError, LlamaSpanModel, locate_names
from anonymizer.model import Pass2Unavailable, SpanModel, run_pass2
from anonymizer.referee import LlamaReferee
from anonymizer.types import Pass1Result
from utils.llama import EndpointRefused, LlamaClient, LlamaError, ModelLoadError

from test_referee import StubLlama

TEXT = "[Shift leader] and Smith checked HBP02."


@pytest.fixture
def llama():
    servers = []

    def make(**kw):
        servers.append(StubLlama(**kw))
        return servers[-1]

    yield make
    for s in servers:
        s.close()


def texts(spans):
    return [(s.text, s.start) for s in spans]


# --- box 1: one client, shared with the referee -------------------------------------------

def test_it_is_a_span_model():
    assert isinstance(LlamaSpanModel("http://127.0.0.1:1", check=False), SpanModel)


def test_finder_and_referee_use_the_same_client():
    f = LlamaSpanModel("http://127.0.0.1:1", check=False)
    r = LlamaReferee("http://127.0.0.1:1", check=False)
    assert isinstance(f.client, LlamaClient) and isinstance(r.client, LlamaClient)
    assert (f.timeout, f.retries) == (r.timeout, r.retries) == (10.0, 1)


def test_the_client_retries_once_then_raises(llama):
    server = llama(fail_first=2, answer="x")
    c = LlamaClient(server.url)
    with pytest.raises(LlamaError):
        c.chat([{"role": "user", "content": "hi"}], max_tokens=4)
    assert len(server.requests) == 2


def test_a_failed_call_is_retried_once(llama):
    server = llama(fail_first=1, answer='["Smith"]')
    assert texts(LlamaSpanModel(server.url, check=False).find(TEXT, [])) == [("Smith", 19)]
    assert len(server.requests) == 2


def test_two_failed_calls_raise(llama):
    server = llama(fail_first=2, answer='["Smith"]')
    with pytest.raises(FinderError):
        LlamaSpanModel(server.url, check=False).find(TEXT, [])


def test_a_slow_server_times_out_and_is_retried(llama):
    server = llama(delay=0.5, answer='["Smith"]')
    t0 = time.monotonic()
    with pytest.raises(FinderError):
        LlamaSpanModel(server.url, timeout=0.1, check=False).find(TEXT, [])
    assert len(server.requests) == 2 and time.monotonic() - t0 < 2


def test_the_health_check_runs_at_start_up(llama):
    server = llama(answer="[]")
    LlamaSpanModel(server.url)
    assert server.health_checks == 1
    [(path, body)] = server.requests                   # one synthetic text: the model answers a list
    assert path == "/v1/chat/completions" and "Jane Doe" in body["messages"][-1]["content"]


@pytest.mark.parametrize("kw", [{"health": 503}, {"answer": "Smith"}, {"status": 500}])
def test_a_server_or_model_that_does_not_answer_fails_start_up(llama, kw):
    server = llama(**kw)
    with pytest.raises(ModelLoadError):
        LlamaSpanModel(server.url)


def test_no_server_fails_start_up():
    with pytest.raises(ModelLoadError):
        LlamaSpanModel("http://127.0.0.1:9", timeout=0.5)


def test_the_health_check_can_be_skipped(llama):
    server = llama(health=503)
    LlamaSpanModel(server.url, check=False)
    assert (server.health_checks, server.requests) == (0, [])


def test_a_hosted_endpoint_is_refused():
    with pytest.raises(EndpointRefused):
        LlamaSpanModel("https://api.example.com", check=False)


# --- box 2: the jargon and digit filters apply --------------------------------------------

def test_jargon_is_dropped_by_the_finder(llama):
    server = llama(answer='["Smith", "DQM"]')
    spans = LlamaSpanModel(server.url, check=False, jargon={"DQM"}).find("Smith checked the DQM plots.", [])
    assert [s.text for s in spans] == ["Smith"]


def test_digits_and_detector_names_are_dropped_in_pass2(llama):
    server = llama(answer='["Smith", "HBP02", "LV-HB"]')
    text = "Smith checked HBP02 and LV-HB."
    found = run_pass2(LlamaSpanModel(server.url, check=False, jargon=()), Pass1Result(text, (), ()))
    assert [s.text for s in found] == ["Smith"]


# --- box 3: broken output holds the record back -------------------------------------------

@pytest.mark.parametrize("answer", ["Smith", '{"names": []}', "[1]", '["Smith"'])
def test_broken_output_holds_the_record_back(llama, answer):
    server = llama(answer=answer)
    with pytest.raises(Pass2Unavailable):
        run_pass2(LlamaSpanModel(server.url, check=False), Pass1Result(TEXT, (), ()))


def test_a_dead_server_holds_the_record_back():
    with pytest.raises(Pass2Unavailable):
        run_pass2(LlamaSpanModel("http://127.0.0.1:9", timeout=0.3, check=False), Pass1Result(TEXT, (), ()))


# --- box 4: a case-insensitive second look (Q63) -------------------------------------------

def test_a_name_in_another_case_is_found_on_a_second_look():
    spans, missing = locate_names("told marta about the noisy channel", ["Marta"])
    assert texts(spans) == [("marta", 5)] and missing == []


def test_the_second_look_is_only_for_names_not_found_as_written():
    spans, _ = locate_names("Mo said mo is fine", ["Mo"])
    assert texts(spans) == [("Mo", 0)]


def test_the_second_look_is_still_whole_word():
    spans, missing = locate_names("the monitor is fine", ["MO"])
    assert spans == [] and missing == ["MO"]


def test_the_model_finds_a_recased_name(llama):
    server = llama(answer='["Ingrid"]')
    spans = LlamaSpanModel(server.url, check=False).find("waiting for ingrid to reply", [])
    assert texts(spans) == [("ingrid", 12)]


def test_the_client_and_the_endpoint_check_come_from_utils():
    """Summarizer-text step 0 (Q14): one client in ``utils``, shared with the summarizer."""
    import utils.llama
    f = LlamaSpanModel("http://127.0.0.1:1", check=False)
    assert type(f.client) is utils.llama.LlamaClient
    assert EndpointRefused is utils.llama.EndpointRefused and ModelLoadError is utils.llama.ModelLoadError
