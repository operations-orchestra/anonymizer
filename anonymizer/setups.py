"""Named Pass 2 setups: a span finder and a hint referee that go together (dev-plan Q53).

- ``trf``: ``SpacyModel("en_core_web_trf")`` finds names, and the tag referee (Q48) decides the
  hints no finder span confirms. Both run on one loaded pipeline, in this process: the non-LLM
  benchmark.
- ``qwen``: Qwen3-8B on ``llama-server`` finds names (``LlamaSpanModel``) and decides hints
  (``LlamaReferee``), on one server (Q53, step 23).
- ``combined``: the spans of both finders (``CombinedModel``, Q64), the Qwen referee.
- ``combined-tags``: the same spans, the tag referee (Q66).

    from anonymizer.setups import load_setup
    s = load_setup("trf")
    Pass1Anonymizer(people, shifts, model=s.model, referee=s.referee)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from .finder import LlamaSpanModel
from .model import CombinedModel, SpacyModel, SpanModel
from .referee import HintReferee, LlamaReferee, TagReferee

__all__ = ["DEFAULT_LLM_URL", "SETUPS", "Setup", "load_setup"]

TRF_PIPELINE = "en_core_web_trf"
SETUPS: tuple[str, ...] = ("trf", "qwen", "combined", "combined-tags")
# llama-server on this machine; elsewhere, pass llm_url (and allow) explicitly.
DEFAULT_LLM_URL = "http://127.0.0.1:8080"
LLM_LABEL = "qwen3-8b"


@dataclass(frozen=True)
class Setup:
    name: str
    model: SpanModel
    referee: HintReferee


def load_setup(name: str, *, llm_url: str = DEFAULT_LLM_URL, allow: Iterable[str] = (),
               spacy_model: Optional[SpacyModel] = None) -> Setup:
    """The setup ``name``, loaded. A model that does not load, or an LLM server that fails its
    health check, stops start-up (``ModelLoadError``, Q41); an ``llm_url`` that is not local or
    allowlisted is refused (``EndpointRefused``). ``spacy_model``, an ``en_core_web_trf``
    ``SpacyModel`` already loaded, is used instead of loading another, so several setups can
    share one pipeline (the step 27 benchmark)."""
    if name not in SETUPS:
        raise ValueError(f"unknown Pass 2 setup {name!r}: choose one of {', '.join(SETUPS)}")
    allow = tuple(allow)
    if name == "qwen":
        return Setup(name, LlamaSpanModel(llm_url, allow, model=LLM_LABEL),
                     LlamaReferee(llm_url, allow, model=LLM_LABEL))
    spacy_model = spacy_model if spacy_model is not None else SpacyModel(TRF_PIPELINE)
    tags = TagReferee(TRF_PIPELINE, nlp=spacy_model.nlp)
    if name == "trf":
        return Setup(name, spacy_model, tags)
    combined = CombinedModel(spacy_model, LlamaSpanModel(llm_url, allow, model=LLM_LABEL))
    if name == "combined":
        return Setup(name, combined, LlamaReferee(llm_url, allow, model=LLM_LABEL))
    return Setup(name, combined, tags)
