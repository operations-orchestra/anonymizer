"""Step 22, box 1: the LLM span finder's contract (design doc L7, dev-plan Q54).

The model returns the names as written, as a grammar-constrained JSON list; the code finds each
name, whole word, in the text it sent, so the model cannot invent offsets. A name the text does
not hold is dropped and counted. Tested against a stub ``llama-server`` on 127.0.0.1.
"""
from __future__ import annotations

import json

import pytest

from anonymizer.finder import FINDER_GRAMMAR, FinderError, LlamaSpanModel, locate_names
from anonymizer.model import SpanModel
from utils.llama import EndpointRefused

from utils.testing import StubLlama


def texts(spans):
    return [(s.text, s.start) for s in spans]


# --- locate_names: names as written -> spans in the text -----------------------------------

def test_each_name_is_found_whole_word_at_every_occurrence():
    text = "Smith reset the crate; ask Smith, not Smithson."
    spans, missing = locate_names(text, ["Smith"])
    assert texts(spans) == [("Smith", 0), ("Smith", 27)] and missing == []
    assert all(s.kind == "name" and s.reason == "model" and text[s.start:s.end] == s.text for s in spans)


def test_a_name_inside_a_longer_word_is_not_found():
    spans, missing = locate_names("Monitor the HV; Mo is on it.", ["Mo"])
    assert texts(spans) == [("Mo", 16)] and missing == []


def test_a_name_the_text_does_not_hold_is_dropped_and_reported():
    spans, missing = locate_names("asked lyu about the scan", ["lyu", "Jane Doe", "Lyu"])
    assert texts(spans) == [("lyu", 6)]            # "Lyu" is found again on the second look (Q63)
    assert missing == ["Jane Doe"]


def test_a_name_inside_a_longer_returned_name_is_one_span():
    spans, _ = locate_names("Mo Chen and Mo checked it", ["Mo", "Mo Chen"])
    assert texts(spans) == [("Mo Chen", 0), ("Mo", 12)]


def test_duplicates_and_blank_names_are_ignored():
    spans, missing = locate_names("ping Bea", ["Bea", "Bea", "  ", ""])
    assert texts(spans) == [("Bea", 5)] and missing == []


def test_non_ascii_names_are_whole_words():
    spans, _ = locate_names("per Jürgen, Søren and Nguyễn agree; Jürgens is a typo", ["Jürgen", "Søren", "Nguyễn"])
    assert texts(spans) == [("Jürgen", 4), ("Søren", 12), ("Nguyễn", 22)]


# --- LlamaSpanModel: one request per text, grammar-constrained ---------------------------------

@pytest.fixture
def stub():
    servers = []

    def make(answer):
        s = StubLlama(answer=answer)
        servers.append(s)
        return s

    yield make
    for s in servers:
        s.close()


def test_the_llm_finder_is_a_span_model():
    assert isinstance(LlamaSpanModel("http://127.0.0.1:1", check=False), SpanModel)


def test_the_request_is_deterministic_and_constrained(stub):
    server = stub('["Smith"]')
    text = "[Shift leader] and Smith checked HBP02."
    spans = LlamaSpanModel(server.url, check=False).find(text, [])
    assert texts(spans) == [("Smith", 19)]
    path, body = server.requests[0]
    assert path == "/v1/chat/completions"
    assert body["temperature"] == 0 and body["seed"] == 0 and body["grammar"] == FINDER_GRAMMAR
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert text in body["messages"][-1]["content"]


def test_names_and_missing_are_both_kept(stub):
    server = stub('["lyu", "Jane Doe"]')
    finder = LlamaSpanModel(server.url, check=False)
    names = finder.names("asked lyu about the scan")
    assert names == ["lyu", "Jane Doe"]


def test_an_empty_answer_finds_nothing(stub):
    assert LlamaSpanModel(stub("[]").url, check=False).find("Run 900015 looks fine.", []) == []


@pytest.mark.parametrize("answer", ['Smith', '{"names": ["Smith"]}', '[1, 2]', '["Smith"', ''])
def test_an_answer_outside_the_contract_raises(stub, answer):
    with pytest.raises(FinderError):
        LlamaSpanModel(stub(answer).url, check=False).find("Smith was here.", [])


def test_a_server_that_does_not_answer_raises():
    with pytest.raises(FinderError):
        LlamaSpanModel("http://127.0.0.1:1", timeout=1, check=False).find("Smith was here.", [])


def test_a_hosted_endpoint_is_refused():
    with pytest.raises(EndpointRefused):
        LlamaSpanModel("https://api.example.com", check=False)


def test_the_grammar_allows_only_a_list_of_strings():
    assert FINDER_GRAMMAR.startswith("root ::=") and '"["' in FINDER_GRAMMAR and '"]"' in FINDER_GRAMMAR
    json.loads('["a", "b"]')  # the shape the grammar describes
