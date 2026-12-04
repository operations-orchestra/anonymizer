"""Step 15 (``SpacyModel``): Pass 2 with spaCy named-entity recognition (dev-plan Q32–Q41).

Synthetic text only. spaCy and ``en_core_web_sm`` are pinned in ``example-device/pixi.lock``
and run in-process, so these tests need no endpoint and no network.
"""
import importlib.util

import pytest

from anonymizer.model import SpacyModel, SpanModel
from utils.llama import ModelLoadError
from anonymizer.types import Span


# --- box 1: text-anonymizer is gone; spaCy and en_core_web_sm stay (Q33) ---

def test_text_anonymizer_is_not_installed():
    assert importlib.util.find_spec("text_anonymizer") is None


def test_spacy_and_the_small_english_pipeline_are_installed():
    assert importlib.util.find_spec("spacy") is not None
    assert importlib.util.find_spec("en_core_web_sm") is not None


# --- step 21, box 2: en_core_web_trf and a CPU torch are in the environment and the image (Q53) ---

def test_the_transformer_pipeline_and_a_cpu_torch_are_installed():
    assert importlib.util.find_spec("en_core_web_trf") is not None
    import torch
    assert not torch.cuda.is_available()


def test_the_transformer_pipeline_loads_and_finds_a_name():
    trf = SpacyModel("en_core_web_trf")
    text = "The shifter called Bartholomew Quince about the trip."
    assert [s.text for s in trf.find(text, ())] == ["Bartholomew Quince"]


# --- box 2: SpacyModel(model="en_core_web_sm"), a SpanModel, loaded once when built (Q40, Q41) ---

@pytest.fixture(scope="module")
def sm():
    """The small pipeline, loaded once for this file: these tests pin its tags (the default is trf since step 21)."""
    return SpacyModel("en_core_web_sm")


def test_spacy_model_is_a_span_model(sm):
    assert isinstance(sm, SpanModel)


def test_the_small_pipeline_is_a_setting(sm):
    assert sm.model == "en_core_web_sm"


# --- step 21, box 1: SpacyModel defaults to en_core_web_trf; en_core_web_sm stays a setting (Q53) ---

def test_the_default_pipeline_is_en_core_web_trf():
    import inspect
    from anonymizer.model import DEFAULT_PIPELINE
    assert DEFAULT_PIPELINE == "en_core_web_trf"
    assert inspect.signature(SpacyModel).parameters["model"].default == DEFAULT_PIPELINE


def test_the_pipeline_is_loaded_once_when_built(monkeypatch):
    import spacy
    calls = []
    real = spacy.load
    monkeypatch.setattr(spacy, "load", lambda name, **kw: calls.append(name) or real(name, **kw))
    model = SpacyModel("en_core_web_sm")
    model.find("Bartholomew Quince restarted the run.", ())
    model.find("The shifter called Sienna Varga.", ())
    assert calls == ["en_core_web_sm"]


def test_a_pipeline_that_does_not_load_stops_start_up():
    with pytest.raises(ModelLoadError, match="no_such_pipeline"):
        SpacyModel("no_such_pipeline")


# --- box 3: PERSON entities become Span(kind="name", reason="model"); jargon is dropped (Q35, Q39) ---

def test_a_person_becomes_a_model_name_span(sm):
    text = "The shifter called Bartholomew Quince about the trip."
    assert sm.find(text, ()) == [Span(19, 37, "Bartholomew Quince", "name", "model")]


def test_only_people_are_returned(sm):
    # spaCy tags HCAL and HV as ORG and HBP02 as GPE here; only the person is kept (Q35)
    spans = sm.find("Called Sienna Varga about HV trips in HBP02.", ())
    assert [(s.text, s.kind, s.reason, s.person_ids) for s in spans] == [("Sienna Varga", "name", "model", ())]


def test_a_jargon_term_tagged_as_a_person_is_dropped(sm):
    # spaCy tags "Pixel" as PERSON in this sentence; Pixel is in jargon.txt (Q39)
    assert sm.find("Pixel restarted the crate.", ()) == []


def test_jargon_is_compared_as_written(sm):
    # OSCAR (the simulation) is in jargon.txt; Oscar the person is not dropped with it
    assert [s.text for s in sm.find("Oscar says the PLT is fine.", ())] == ["Oscar"]


def test_spans_fit_the_text_they_were_found_in(sm):
    text = "Handed over to [HCAL DOC]; Bartholomew Quince will check HBP02 tonight."
    for s in sm.find(text, ()):
        assert text[s.start:s.end] == s.text


# --- box 4: the anonymizer takes the model as a setting; StubModel stays for tests ---

from datetime import datetime                                     # noqa: E402
from zoneinfo import ZoneInfo                                     # noqa: E402

from adapters.base import RawRecord                               # noqa: E402

from anonymizer.anonymizer import Pass1Anonymizer                 # noqa: E402
from anonymizer.model import StubModel                            # noqa: E402
from anonymizer.people import YamlPeopleDirectory                 # noqa: E402
from anonymizer.shiftlist import ShiftList                        # noqa: E402
from anonymizer.referee import FixedReferee                      # noqa: E402

KEEP = FixedReferee("word")   # leaves every hint no finder span confirms

ONCALL_GAP = int(datetime(2040, 3, 15, 12, 0, tzinfo=ZoneInfo("Europe/Zurich")).timestamp())   # nobody on shift or call


@pytest.fixture(scope="module")
def directory(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"), fixture_path("people.overlay.example.yaml"))


@pytest.fixture(scope="module")
def shifts(directory, fixture_path):
    return ShiftList.load(directory, fixture_path("shiftlist.example"), fixture_path("oncall.example"))


def record(text: str) -> RawRecord:
    return RawRecord(source="elog", native_id="1", t_event=ONCALL_GAP, t_recorded=ONCALL_GAP, author=None, text=text,
                     fields={})


def test_the_model_is_a_required_setting(directory, shifts):
    with pytest.raises(TypeError, match="model"):
        Pass1Anonymizer(directory, shifts)


def test_the_anonymizer_uses_the_model_it_is_given(directory, shifts, sm):
    a = Pass1Anonymizer(directory, shifts, model=sm, referee=KEEP).anonymize(record("The shifter called Bartholomew Quince about the trip."))
    assert a.record.text == "The shifter called [person] about the trip."
    assert (a.removed, a.found_by_model) == (1, 1)


def test_the_stub_still_finds_nothing(directory, shifts):
    text = "The shifter called Bartholomew Quince about the trip."
    assert Pass1Anonymizer(directory, shifts, model=StubModel(), referee=KEEP).anonymize(record(text)).record.text == text


# --- box 6: names mid-sentence and at a sentence start; a failure on one record is held back (Q41) ---
# (a jargon term tagged as a person: box 3; a pipeline that does not load: box 2)

from anonymizer.model import Pass2Unavailable                     # noqa: E402


@pytest.mark.parametrize("text, name", [
    ("Bartholomew Quince restarted the run.", "Bartholomew Quince"),          # sentence start
    ("Run 412 ended. Sienna Varga restarted it.", "Sienna Varga"),           # second sentence start
    ("The shifter called Bartholomew Quince about the trip.", "Bartholomew Quince"),   # mid-sentence
])
def test_names_mid_sentence_and_at_a_sentence_start(sm, text, name):
    assert [s.text for s in sm.find(text, ())] == [name]
    assert [(s.start, s.end) for s in sm.find(text, ())] == [(text.index(name), text.index(name) + len(name))]


class _FailsOn:
    """A spaCy pipeline that breaks on one text and works on the others."""

    def __init__(self, nlp, bad: str):
        self.nlp, self.bad = nlp, bad

    def __call__(self, text):
        if self.bad in text:
            raise ValueError("pipeline broke")
        return self.nlp(text)


def test_an_exception_on_one_record_holds_that_record_back(directory, shifts):
    model = SpacyModel("en_core_web_sm")
    model._nlp = _FailsOn(model._nlp, "Quince")
    anon = Pass1Anonymizer(directory, shifts, model=model, referee=KEEP)
    assert anon.anonymize(record("Sienna Varga restarted the run.")).record.text == "[person] restarted the run."
    with pytest.raises(Pass2Unavailable) as e:
        anon.anonymize(record("Bartholomew Quince restarted the run."))
    assert "Quince" not in str(e.value)
    assert anon.anonymize(record("Sienna Varga restarted it.")).record.text == "[person] restarted it."
