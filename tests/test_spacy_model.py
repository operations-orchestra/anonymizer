"""Step 15 (``SpacyModel``): Pass 2 with spaCy named-entity recognition (dev-plan Q32–Q41).

Synthetic text only. spaCy and ``en_core_web_sm`` are pinned in ``example-device/pixi.lock``
and run in-process, so these tests need no endpoint and no network.
"""
import importlib.util

import pytest

from anonymizer.model import ModelLoadError, SpacyModel, SpanModel
from anonymizer.types import Span


# --- box 1: text-anonymizer is gone; spaCy and en_core_web_sm stay (Q33) ---

def test_text_anonymizer_is_not_installed():
    assert importlib.util.find_spec("text_anonymizer") is None


def test_spacy_and_the_small_english_pipeline_are_installed():
    assert importlib.util.find_spec("spacy") is not None
    assert importlib.util.find_spec("en_core_web_sm") is not None


# --- box 2: SpacyModel(model="en_core_web_sm"), a SpanModel, loaded once when built (Q40, Q41) ---

@pytest.fixture(scope="module")
def sm():
    """The default pipeline, loaded once for this file."""
    return SpacyModel()


def test_spacy_model_is_a_span_model(sm):
    assert isinstance(sm, SpanModel)


def test_the_default_pipeline_is_en_core_web_sm(sm):
    assert sm.model == "en_core_web_sm"


def test_the_pipeline_is_loaded_once_when_built(monkeypatch):
    import spacy
    calls = []
    real = spacy.load
    monkeypatch.setattr(spacy, "load", lambda name, **kw: calls.append(name) or real(name, **kw))
    model = SpacyModel()
    model.find("Bartholomew Quince restarted the run.", ())
    model.find("The shifter called Sienna Varga.", ())
    assert calls == ["en_core_web_sm"]


def test_a_pipeline_that_does_not_load_stops_start_up():
    with pytest.raises(ModelLoadError, match="no_such_pipeline"):
        SpacyModel("no_such_pipeline")
