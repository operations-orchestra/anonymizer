"""Step 9 (Pass 2 interface): the model protocol, the stub, the endpoint check, failures.

No model and no network: the protocol is exercised with the stub and with test doubles,
and the endpoint check only parses URLs (it never resolves or connects).
"""
import inspect

import pytest

from anonymizer.model import SpanModel, StubModel
from anonymizer.types import Pass1Result, Span

TEXT = "Called [HCAL DOC] about HBP02; Mark said fine."
HINT = Span(31, 35, "Mark", "name", "common-word", (567890,))
RESULT = Pass1Result(TEXT, (), (HINT,))


# --- box 1: SpanModel.find(text, hints) -> list[Span], spans index Pass1Result.text (Q22) ---

class FindsMark:
    def find(self, text, hints):
        i = text.index("Mark")
        return [Span(i, i + 4, "Mark", "name", "model")]


def test_a_class_with_find_is_a_span_model():
    assert isinstance(FindsMark(), SpanModel)


def test_a_class_without_find_is_not_a_span_model():
    assert not isinstance(object(), SpanModel)


def test_find_takes_the_rewritten_text_and_the_hints():
    assert list(inspect.signature(SpanModel.find).parameters) == ["self", "text", "hints"]


def test_spans_index_the_text_the_model_read():
    (s,) = FindsMark().find(RESULT.text, RESULT.hints)
    assert RESULT.text[s.start:s.end] == s.text


# --- box 2: StubModel finds nothing ---

def test_the_stub_is_a_span_model():
    assert isinstance(StubModel(), SpanModel)


def test_the_stub_finds_nothing():
    assert StubModel().find(RESULT.text, RESULT.hints) == []
