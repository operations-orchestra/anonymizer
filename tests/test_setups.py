"""Step 21, box 3: named Pass 2 setups (dev-plan Q53).

A setup names a span finder and a hint referee that go together. ``trf`` is the non-LLM
benchmark: ``SpacyModel("en_core_web_trf")`` with the tag referee (Q48) on the same loaded
pipeline. Step 23 adds ``qwen`` (Qwen3-8B finds names and referees hints), ``combined`` (the spans
of both finders, the Qwen referee) and ``combined-tags`` (the same spans, the tag referee) (Q64,
Q66); their ``llama-server`` is a stub on 127.0.0.1 here. Synthetic text only.
"""
import pytest

from anonymizer.finder import LlamaSpanModel
from anonymizer.model import CombinedModel, SpacyModel
from utils.llama import EndpointRefused, ModelLoadError
from anonymizer.referee import LlamaReferee, TagReferee
from anonymizer.setups import SETUPS, Setup, load_setup
from anonymizer.types import Span

from utils.testing import StubLlama


@pytest.fixture(scope="module")
def trf():
    return load_setup("trf")


def test_the_named_setups():
    assert SETUPS == ("trf", "qwen", "combined", "combined-tags")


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


@pytest.mark.parametrize("name", ["qwen3", "sm", "TRF", ""])
def test_an_unknown_setup_is_refused(name):
    with pytest.raises(ValueError, match="trf"):
        load_setup(name)


# --- step 23, boxes 5 and 6: the qwen and combined setups ------------------------------------

def answer(body):
    """A referee question gets ``person``; a finder request gets the name Quince."""
    return "person" if "person" in body.get("grammar", "") else '["Quince"]'


@pytest.fixture
def server():
    s = StubLlama(answer=answer)
    yield s
    s.close()


def test_the_qwen_setup_is_the_llm_finder_and_referee_on_one_server(server):
    s = load_setup("qwen", llm_url=server.url)
    assert s.name == "qwen"
    assert isinstance(s.model, LlamaSpanModel) and isinstance(s.referee, LlamaReferee)
    assert s.model.url == s.referee.url == server.url
    assert server.health_checks == 2                    # each part checks at start-up


@pytest.mark.parametrize("name, referee", [("combined", LlamaReferee), ("combined-tags", TagReferee)])
def test_the_combined_setups_join_both_finders(server, name, referee):
    s = load_setup(name, llm_url=server.url)
    assert isinstance(s.model, CombinedModel) and isinstance(s.referee, referee)
    spacy_part, llm_part = s.model.models
    assert isinstance(spacy_part, SpacyModel) and spacy_part.model == "en_core_web_trf"
    assert isinstance(llm_part, LlamaSpanModel)
    if referee is TagReferee:
        assert s.referee._nlp is spacy_part.nlp         # one loaded pipeline
    text = "The shifter called Bartholomew Quince about the trip."
    assert sorted(x.text for x in s.model.find(text, ())) == ["Bartholomew Quince", "Quince"]


def test_a_hosted_llm_is_refused():
    with pytest.raises(EndpointRefused):
        load_setup("qwen", llm_url="https://api.example.com")


def test_an_allowlisted_host_is_accepted(server, monkeypatch):
    with pytest.raises(ModelLoadError):                 # allowed, but nothing listens there
        load_setup("qwen", llm_url="http://gpu.cms.example.org:9", allow=["gpu.cms.example.org"])


def test_no_server_stops_start_up():
    with pytest.raises(ModelLoadError):
        load_setup("qwen", llm_url="http://127.0.0.1:9")


def test_combined_model_raises_if_a_part_raises():
    class Broken:
        def find(self, text, hints):
            raise RuntimeError("down")

    class One:
        def find(self, text, hints):
            return [Span(0, 3, "Ola", "name", "model")]

    with pytest.raises(RuntimeError):
        CombinedModel(One(), Broken()).find("Ola called.", ())
    assert [x.text for x in CombinedModel(One(), One()).find("Ola called.", ())] == ["Ola", "Ola"]


def test_the_toy_passes_the_llm_url_to_the_setup(monkeypatch, tmp_path):
    import anonymizer.toy as toy
    seen = {}

    def fake(name, **kw):
        seen.update(name=name, **kw)
        raise SystemExit(0)

    monkeypatch.setattr(toy, "load_setup", fake)
    with pytest.raises(SystemExit):
        toy.main([str(tmp_path), "--people", "p.example.yaml", "--setup", "qwen",
                  "--llm-url", "http://127.0.0.1:8081", "--allow", "10.1.0.0/16"])
    assert seen == {"name": "qwen", "llm_url": "http://127.0.0.1:8081", "allow": ["10.1.0.0/16"]}
