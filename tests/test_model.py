"""Step 9 (Pass 2 interface): the model protocol, the stub, the endpoint check, failures.

No model and no network: the protocol is exercised with the stub and with test doubles,
and the endpoint check only parses URLs (it never resolves or connects).
"""
import inspect
from pathlib import Path

import pytest

import anonymizer
from anonymizer.model import Pass2Unavailable, SpacyModel, SpanModel, StubModel, run_pass2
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


# --- box 3: the endpoint check moved to utils with the client (summarizer-text step 0): utils/tests/test_llama.py ---


# --- box 4: a failing or timed-out Pass 2 holds the record back (Q16) ---

class Fails:
    def __init__(self, error):
        self.error = error

    def find(self, text, hints):
        raise self.error


class Returns:
    def __init__(self, spans):
        self.spans = spans

    def find(self, text, hints):
        return self.spans


def test_the_stub_gives_no_spans():
    assert run_pass2(StubModel(), RESULT) == ()


def test_model_spans_are_returned_as_a_tuple():
    assert run_pass2(FindsMark(), RESULT) == (Span(31, 35, "Mark", "name", "model"),)


def test_the_model_gets_the_rewritten_text_and_the_hints():
    seen = []

    class Spy:
        def find(self, text, hints):
            seen.append((text, tuple(hints)))
            return []

    run_pass2(Spy(), RESULT)
    assert seen == [(RESULT.text, RESULT.hints)]


@pytest.mark.parametrize("error", [RuntimeError("boom"), TimeoutError("no answer in 30 s"),
                                   ConnectionError("refused"), ValueError("bad JSON")])
def test_a_failing_model_raises_pass2_unavailable(error):
    with pytest.raises(Pass2Unavailable) as e:
        run_pass2(Fails(error), RESULT)
    assert e.value.__cause__ is error


@pytest.mark.parametrize("output", [
    None,
    "Mark",
    [("Mark", 31, 35)],
    [Span(0, 4, "Mark", "name", "model")],          # does not fit the text it read
    [Span(31, 35, "Mark", "name", "model"), None],
])
def test_output_that_breaks_the_contract_raises_pass2_unavailable(output):
    with pytest.raises(Pass2Unavailable):
        run_pass2(Returns(output), RESULT)


def test_the_error_does_not_carry_the_text_or_the_model_message():
    with pytest.raises(Pass2Unavailable) as e:
        run_pass2(Fails(RuntimeError(f"could not parse {TEXT}")), RESULT)
    assert "Mark" not in str(e.value) and "HBP02" not in str(e.value)
    assert "RuntimeError" in str(e.value)


def test_pass2_unavailable_is_exported_by_the_package():
    assert anonymizer.Pass2Unavailable is Pass2Unavailable


# --- box 5: tests marked ``model`` run only with ``--run-model`` (the real Pass 2 model) ---

MARKED = """
import pytest

@pytest.mark.model
def test_needs_the_model():
    pass

def test_plain():
    pass
"""


@pytest.fixture
def with_our_conftest(pytester):
    pytester.makeconftest((Path(__file__).parent / "conftest.py").read_text())
    pytester.makepyfile(MARKED)
    return pytester


def test_model_tests_are_skipped_by_default(with_our_conftest):
    with_our_conftest.runpytest("-p", "no:cacheprovider").assert_outcomes(passed=1, skipped=1)


def test_model_tests_run_with_run_model(with_our_conftest):
    with_our_conftest.runpytest("-p", "no:cacheprovider", "--run-model").assert_outcomes(passed=2)


def test_the_model_marker_is_registered(with_our_conftest):
    with_our_conftest.runpytest("-p", "no:cacheprovider", "--strict-markers").assert_outcomes(passed=1, skipped=1)


@pytest.fixture(scope="module")
def span_model():
    """The real Pass 2 model: ``SpacyModel`` with its default pipeline, in this process (step 15)."""
    return SpacyModel()


@pytest.mark.model
def test_the_model_finds_a_name_pass1_missed(span_model):
    text = "Handed over to [HCAL DOC]; Bartholomew Quince will check HBP02 tonight."
    spans = run_pass2(span_model, Pass1Result(text, (), ()))
    found = {s.text for s in spans}
    assert "Bartholomew Quince" in found or {"Bartholomew", "Quince"} <= found
    assert not any(s.text in ("HBP02", "[HCAL DOC]") for s in spans)


# --- step 21, box 4: a finder span that holds a digit or is a detector name is dropped, for every finder ---

def _found(text: str, *names: str) -> list[Span]:
    return [Span(text.index(n), text.index(n) + len(n), n, "name", "model") for n in names]


@pytest.mark.parametrize("text, name", [
    ("Run 900015 ended early.", "Run 900015"),
    ("Masked ch12 and ch13.", "ch13"),
    ("Power cycled LV-HB-01.", "LV-HB-01"),
    ("Checked LV-HB again.", "LV-HB"),
    ("HB_P cratefault.", "HB_P"),
    ("Mark 1 prototype is back.", "Mark 1"),
])
def test_a_finder_span_with_a_digit_or_a_detector_name_is_dropped(text, name):
    assert run_pass2(Returns(_found(text, name)), Pass1Result(text, (), ())) == ()


@pytest.mark.parametrize("text, name", [
    ("Called Sienna Varga.", "Sienna Varga"),
    ("Called Jean-Pierre Duval.", "Jean-Pierre Duval"),
    ("MARIE-CLAIRE checked it.", "MARIE-CLAIRE"),      # an all-caps hyphenated name: segments longer than 4
    ("Asked HB again.", "HB"),                          # a single all-caps word is no detector-name pattern
])
def test_a_name_is_kept(text, name):
    assert [s.text for s in run_pass2(Returns(_found(text, name)), Pass1Result(text, (), ()))] == [name]


def test_only_the_offending_spans_are_dropped():
    text = "Sienna Varga masked ch13."
    assert [s.text for s in run_pass2(Returns(_found(text, "Sienna Varga", "ch13")), Pass1Result(text, (), ()))] \
        == ["Sienna Varga"]


def test_the_contract_is_checked_before_the_filter():
    with pytest.raises(Pass2Unavailable):
        run_pass2(Returns([Span(0, 3, "ch9", "name", "model")]), Pass1Result("Run 4 ok.", (), ()))
