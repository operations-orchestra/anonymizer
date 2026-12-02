"""Step 15 (``SpacyModel``): Pass 2 with spaCy named-entity recognition (dev-plan Q32–Q41).

Synthetic text only. spaCy and ``en_core_web_sm`` are pinned in ``example-device/pixi.lock``
and run in-process, so these tests need no endpoint and no network.
"""
import importlib.util


# --- box 1: text-anonymizer is gone; spaCy and en_core_web_sm stay (Q33) ---

def test_text_anonymizer_is_not_installed():
    assert importlib.util.find_spec("text_anonymizer") is None


def test_spacy_and_the_small_english_pipeline_are_installed():
    assert importlib.util.find_spec("spacy") is not None
    assert importlib.util.find_spec("en_core_web_sm") is not None
