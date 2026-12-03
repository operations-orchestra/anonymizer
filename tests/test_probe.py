"""Step 19, box 4: ``python -m anonymizer.probe`` runs each referee over the probe set and reports
accuracy per group (people caught, words kept) and time per call."""
from __future__ import annotations

import json

import pytest

from anonymizer.probe import DEFAULT_SET, load_probe_set, main, parse_referee, run_probe, summarise
from anonymizer.referee import FixedReferee, LlamaReferee, RefereeError, TagReferee

from test_referee import StubLlama


@pytest.fixture(scope="module")
def items(fixture_path):
    return load_probe_set(fixture_path("hint_probe.example.yaml"))


def test_the_default_set_is_the_tracked_fixture(fixture_path):
    assert DEFAULT_SET == fixture_path("hint_probe.example.yaml")


def test_always_person_catches_every_person_and_keeps_no_word(items):
    s = summarise(run_probe(FixedReferee("person"), items))
    people = sum(i.label == "person" for i in items)
    words = sum(i.label == "word" for i in items)
    assert s["all"]["people"] == [people, people] and s["all"]["words"] == [0, words]
    assert s["lowercase"]["people"] == [13, 13] and s["hb"]["words"] == [0, 12]
    assert s["all"]["ambiguous"] == {"person": 2}
    assert s["all"]["errors"] == 0


def test_always_word_keeps_every_word(items):
    s = summarise(run_probe(FixedReferee("word"), items))
    assert s["all"]["people"][0] == 0 and s["all"]["words"][0] == s["all"]["words"][1]


def test_a_failing_call_is_counted_not_scored(items):
    class Flaky:
        def judge(self, text, hint, candidate):
            if hint.text == "HB":
                raise RefereeError("down")
            return "person"

    s = summarise(run_probe(Flaky(), items))
    assert s["all"]["errors"] == 21 and s["hb"]["people"] == [0, 9]


def test_time_per_call_is_reported(items):
    s = summarise(run_probe(FixedReferee("person"), items))
    assert s["all"]["calls"] == len(items)
    assert 0 <= s["all"]["ms_median"] <= s["all"]["ms_max"]


@pytest.mark.parametrize("spec, cls", [("fixed:person", FixedReferee), ("tags:en_core_web_sm", TagReferee),
                                       ("llm:qwen=http://127.0.0.1:8080", LlamaReferee)])
def test_referee_specs(spec, cls):
    name, referee = parse_referee(spec)
    assert isinstance(referee, cls) and name == spec.split("=")[0]


@pytest.mark.parametrize("spec", ["fixed:maybe", "llm:http://127.0.0.1:8080", "gpt:x", "tags"])
def test_bad_referee_specs_are_refused(spec):
    with pytest.raises(ValueError):
        parse_referee(spec)


def test_a_hosted_llm_is_refused():
    with pytest.raises(ValueError):
        parse_referee("llm:x=https://api.example.com")


def test_an_allowlisted_host_is_accepted():
    _, referee = parse_referee("llm:x=http://gpu.cms.example.org:8080", allow=["gpu.cms.example.org"])
    assert referee.url == "http://gpu.cms.example.org:8080"


def test_main_prints_a_report_per_referee(capsys):
    assert main(["--referee", "fixed:person", "--referee", "fixed:word"]) == 0
    out = capsys.readouterr().out
    assert "fixed:person" in out and "fixed:word" in out and "lowercase" in out and "ms/call" in out


def test_main_against_a_stub_llm_writes_json(tmp_path):
    server = StubLlama(answer="word")
    try:
        out = tmp_path / "probe.json"
        assert main(["--referee", f"llm:stub={server.url}", "--json", str(out)]) == 0
    finally:
        server.close()
    data = json.loads(out.read_text())
    assert data["llm:stub"]["summary"]["all"]["people"][0] == 0
    assert len(data["llm:stub"]["items"]) == 68


# --- box 5: from the container to a llama-server on the host -------------------------------

def test_the_docker_host_needs_an_explicit_allow():
    """The probe in the container reaches the host's server as ``host.docker.internal``. It is not
    a default local name: it is accepted only when allowlisted, and the gate keeps --network none."""
    with pytest.raises(ValueError):
        parse_referee("llm:x=http://host.docker.internal:8080")
    _, referee = parse_referee("llm:x=http://host.docker.internal:8080", allow=["host.docker.internal"])
    assert referee.url == "http://host.docker.internal:8080"
