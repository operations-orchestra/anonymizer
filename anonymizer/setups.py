"""Named Pass 2 setups: a span finder and a hint referee that go together (dev-plan Q53).

- ``trf``: ``SpacyModel("en_core_web_trf")`` finds names, and the tag referee (Q48) decides the
  hints no finder span confirms. Both run on one loaded pipeline, in this process. It is the
  non-LLM benchmark against the ``qwen`` setup (Qwen3-8B as finder and referee), added in step 23.

    from anonymizer.setups import load_setup
    s = load_setup("trf")
    Pass1Anonymizer(people, shifts, model=s.model, referee=s.referee)
"""
from __future__ import annotations

from dataclasses import dataclass

from .model import SpacyModel, SpanModel
from .referee import HintReferee, TagReferee

__all__ = ["SETUPS", "Setup", "load_setup"]

TRF_PIPELINE = "en_core_web_trf"
SETUPS: tuple[str, ...] = ("trf",)


@dataclass(frozen=True)
class Setup:
    name: str
    model: SpanModel
    referee: HintReferee


def _trf() -> Setup:
    model = SpacyModel(TRF_PIPELINE)
    return Setup("trf", model, TagReferee(TRF_PIPELINE, nlp=model.nlp))


def load_setup(name: str) -> Setup:
    """The setup ``name``, loaded: a model that does not load stops start-up (``ModelLoadError``, Q41)."""
    if name == "trf":
        return _trf()
    raise ValueError(f"unknown Pass 2 setup {name!r}: choose one of {', '.join(SETUPS)}")
