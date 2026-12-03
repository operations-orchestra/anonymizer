"""Step 21, box 3: named Pass 2 setups (dev-plan Q53).

A setup names a span finder and a hint referee that go together. ``trf`` is the non-LLM
benchmark: ``SpacyModel("en_core_web_trf")`` with the tag referee (Q48) on the same loaded
pipeline. ``qwen`` comes in step 23. Synthetic text only; everything runs in this process.
"""
import pytest

from anonymizer.model import SpacyModel
from anonymizer.referee import TagReferee
from anonymizer.setups import SETUPS, Setup, load_setup
from anonymizer.types import Span


@pytest.fixture(scope="module")
def trf():
    return load_setup("trf")


def test_the_named_setups():
    assert SETUPS == ("trf",)                 # qwen is added in step 23


def test_trf_is_the_transformer_pipeline_with_the_tag_referee(trf):
    assert isinstance(trf, Setup) and trf.name == "trf"
    assert isinstance(trf.model, SpacyModel) and trf.model.model == "en_core_web_trf"
    assert isinstance(trf.referee, TagReferee) and trf.referee.model == "en_core_web_trf"


def test_the_finder_and_the_referee_share_one_loaded_pipeline(trf, monkeypatch):
    import spacy
    calls = []
    real = spacy.load
    monkeypatch.setattr(spacy, "load", lambda name, **kw: calls.append(name) or real(name, **kw))
    s = load_setup("trf")
    assert calls == ["en_core_web_trf"]
    assert s.referee._nlp is s.model.nlp


def test_the_trf_setup_finds_and_referees(trf):
    text = "The shifter called Bartholomew Quince about the trip."
    assert [s.text for s in trf.model.find(text, ())] == ["Bartholomew Quince"]
    word = "Mark the run bad."
    assert trf.referee.judge(word, Span(0, 4, "Mark", "name", "common-word"), "Mark Ellis") == "word"


@pytest.mark.parametrize("name", ["qwen", "sm", "TRF", ""])
def test_an_unknown_setup_is_refused(name):
    with pytest.raises(ValueError, match="trf"):
        load_setup(name)
