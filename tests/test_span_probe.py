"""Step 22, box 3: ``python -m anonymizer.probe --finder`` runs each span finder over the span probe
set and reports, per group and per half, the people caught, the words kept, the other spans, the
names not in the text, and the time per record."""
from __future__ import annotations

import json

import pytest

from anonymizer.finder import LlamaSpanModel, locate_names
from anonymizer.model import SpacyModel, StubModel
from anonymizer.probe import main
from anonymizer.span_probe import (SpanProbeItem, parse_finder, run_span_probe, summarise_spans)

from utils.testing import StubLlama


class Fixed:
    """Finds the given names, as an LLM finder would, and records the names not in the text."""

    def __init__(self, *names, fail_on=None):
        self.names, self.fail_on, self.missing = names, fail_on, []

    def find(self, text, hints):
        if self.fail_on and self.fail_on in text:
            raise RuntimeError("down")
        spans, self.missing = locate_names(text, self.names)
        return spans


ITEMS = [
    SpanProbeItem.build("family-name", "tune", "[Shift leader] and Smith checked HBP02.", ("Smith",), ("HBP02",)),
    SpanProbeItem.build("login", "held-out", "asked lyu about ch13", ("lyu",), ("ch13",)),
    SpanProbeItem.build("product", "tune", "Mark tested the Mark 1 prototype.", ("Mark",), ("Mark 1",)),
    SpanProbeItem.build("jargon", "held-out", "DQM GUI slow, WBM fine.", (), ("DQM", "WBM")),
]


def test_a_finder_that_finds_nothing_keeps_every_word_and_catches_no_one():
    s = summarise_spans(run_span_probe(StubModel(), ITEMS))
    assert s["all"]["people"] == [0, 3] and s["all"]["words"] == [5, 5]
    assert s["all"]["other"] == 0 and s["all"]["records"] == 4 and s["all"]["errors"] == 0


def test_people_caught_words_kept_and_other_spans():
    finder = Fixed("Smith", "lyu", "Mark", "slow", "Jane Doe")
    s = summarise_spans(run_span_probe(finder, ITEMS))
    assert s["all"]["people"] == [3, 3]
    # "Mark" is also found inside "Mark 1": that word is not kept.
    assert s["all"]["words"] == [4, 5] and s["product"]["words"] == [0, 1]
    assert s["all"]["other"] == 1                    # "slow" touches no labelled stretch
    assert s["all"]["not_in_text"] == 16             # each name, in every record that lacks it
    assert s["tune"]["people"] == [2, 2] and s["held-out"]["people"] == [1, 1]


def test_the_pipeline_filters_apply_to_every_finder():
    """The digit and detector-name filter (step 21) and the jargon filter (Q39) drop spans before scoring."""
    finder = Fixed("lyu", "ch13", "DQM", "HBP02")
    outcomes = run_span_probe(finder, ITEMS)
    s = summarise_spans(outcomes)
    assert s["all"]["words"] == [5, 5] and s["all"]["filtered"] == 3
    assert [sp.text for sp in outcomes[1].spans] == ["lyu"]


def test_a_failing_record_is_counted_not_scored():
    s = summarise_spans(run_span_probe(Fixed("lyu", fail_on="lyu"), ITEMS))
    assert s["all"]["errors"] == 1 and s["login"]["people"] == [0, 1]


def test_time_per_record_is_reported():
    s = summarise_spans(run_span_probe(StubModel(), ITEMS))
    assert 0 <= s["all"]["ms_median"] <= s["all"]["ms_max"]


@pytest.mark.parametrize("spec, cls", [("stub", StubModel), ("spacy:en_core_web_sm", SpacyModel),
                                       ("llm:qwen=http://127.0.0.1:8080", LlamaSpanModel)])
def test_finder_specs(spec, cls):
    name, finder = parse_finder(spec)
    assert isinstance(finder, cls) and name == spec.split("=")[0]


@pytest.mark.parametrize("spec", ["llm:http://127.0.0.1:8080", "gpt:x", "spacy", "llm:x=https://api.example.com"])
def test_bad_or_hosted_finder_specs_are_refused(spec):
    with pytest.raises(ValueError):
        parse_finder(spec)


def test_the_docker_host_needs_an_explicit_allow():
    with pytest.raises(ValueError):
        parse_finder("llm:x=http://host.docker.internal:8080")
    _, finder = parse_finder("llm:x=http://host.docker.internal:8080", allow=["host.docker.internal"])
    assert finder.url == "http://host.docker.internal:8080"


def test_main_prints_a_report_per_finder_with_groups_and_halves(capsys):
    assert main(["--finder", "stub"]) == 0
    out = capsys.readouterr().out
    for word in ("== stub", "family-name", "product", "tune", "held-out", "people", "words", "ms/record"):
        assert word in out


def test_main_against_a_stub_llm_writes_json(tmp_path):
    server = StubLlama(answer='["Smith", "Nobody"]')
    try:
        out = tmp_path / "probe.json"
        assert main(["--finder", f"llm:stub={server.url}", "--json", str(out), "--misses"]) == 0
    finally:
        server.close()
    data = json.loads(out.read_text())["llm:stub"]
    assert data["summary"]["all"]["not_in_text"] >= 60   # Nobody, in every record
    first = data["items"][0]
    assert first["spans"] == ["Smith"] and first["not_in_text"] == ["Nobody"]


def test_referee_and_finder_modes_are_exclusive(capsys):
    with pytest.raises(SystemExit):
        main(["--finder", "stub", "--referee", "fixed:person"])
    with pytest.raises(SystemExit):
        main([])
