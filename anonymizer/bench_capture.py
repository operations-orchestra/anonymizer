"""pytest plugin: record every text the test suite runs through Pass 1, with its context (step 27).

    python -m pytest tests -p anonymizer.bench_capture --bench-capture=OUT.jsonl

(``python -m anonymizer.bench collect OUT.jsonl`` runs exactly that.) Loading the plugin wraps
``variants.variants``, ``matcher.match``, ``replace.pass1`` and ``Pass1Anonymizer._rewrite``; with
``--bench-capture`` each test that passes adds one JSON line per text it ran:

- ``kind``: ``facade`` (a string through both passes, ``_rewrite``), ``pass1`` (``match`` then
  ``pass1``) or ``match`` (the matcher alone);
- ``text``, ``people`` (the people on shift, as directory entries; ``null`` when the test built
  its variants by hand, so the context cannot be rebuilt), ``roles`` (``null`` for ``match``),
  ``words`` (``"default"`` for the tracked lists, else the folded words);
- ``expected``: the output the test's own run gave (``facade``: the final text; ``pass1``: Pass 1's
  rewritten text; ``match``: ``null``), and ``setup``, the finder and referee it ran with.

The test suite is synthetic, so the file holds no real name; it is still written only where asked.
"""
from __future__ import annotations

import dataclasses
import functools
import json
from pathlib import Path

import pytest

import anonymizer.matcher as _matcher
import anonymizer.replace as _replace
import anonymizer.variants as _variants
from anonymizer.wordlists import common_words

_built: dict[int, tuple[tuple, tuple]] = {}     # id(variants) -> (people, the variants, kept alive)
_pending: dict[int, tuple[dict, object]] = {}   # id(matches) -> (capture, the matches, kept alive)
_captured: list[dict] = []
_depth = [0]                                    # > 0 inside Pass1Anonymizer._rewrite


def _words(words) -> object:
    if words is None:
        return "default"
    default = common_words()
    if words is default or (len(words) == len(default) and words == default):
        return "default"
    return sorted(words)


def _person(p) -> dict:
    return {k: list(v) if isinstance(v, tuple) else v for k, v in dataclasses.asdict(p).items()}


def _roles(roles) -> dict:
    return {str(k): list(v) for k, v in roles.items()}


_orig_variants = _variants.variants
_orig_match = _matcher.match
_orig_pass1 = _replace.pass1


@functools.wraps(_orig_variants)
def variants(people, words=None):
    people = tuple(people)
    out = _orig_variants(people, words)
    _built[id(out)] = (people, out)
    return out


@functools.wraps(_orig_match)
def match(text, variants, words=None, phones=None):
    out = _orig_match(text, variants, words, phones)
    if not _depth[0]:
        built = _built.get(id(variants))
        cap = {"kind": "match", "text": text,
               "people": [_person(p) for p in built[0]] if built else None,
               "roles": None, "words": _words(words), "expected": None, "setup": None,
               "phones": phones is not None}
        _captured.append(cap)
        _pending[id(out)] = (cap, out)
    return out


@functools.wraps(_orig_pass1)
def pass1(text, matches, roles):
    out = _orig_pass1(text, matches, roles)
    pending = _pending.pop(id(matches), None)
    if pending is not None and pending[0]["text"] == text:
        pending[0].update(kind="pass1", roles=_roles(roles), expected=out.text)
    return out


_variants.variants = variants
_matcher.match = match
_replace.pass1 = pass1

import anonymizer.anonymizer as _facade   # noqa: E402  (binds the wrapped functions above)

_facade.variants, _facade.match, _facade.pass1 = variants, match, pass1
_orig_rewrite = _facade.Pass1Anonymizer._rewrite


def _setup(anon) -> str:
    referee = anon.referee
    while hasattr(referee, "referee"):           # a counting wrapper
        referee = referee.referee
    verdict = getattr(referee, "verdict", None)
    return f"{type(anon.model).__name__}+{type(referee).__name__}" + (f":{verdict}" if verdict else "")


@functools.wraps(_orig_rewrite)
def _rewrite(self, text, vs, roles, counts):
    _depth[0] += 1
    try:
        final, stretches = _orig_rewrite(self, text, vs, roles, counts)
    finally:
        _depth[0] -= 1
    ids = sorted({v.person_id for v in vs})
    try:
        people = [_person(self.people.get(i)) for i in ids]
    except Exception:
        people = None
    _captured.append({"kind": "facade", "text": text, "people": people, "roles": _roles(roles),
                      "words": _words(self.words), "expected": final, "setup": _setup(self), "phones": False})
    return final, stretches


_facade.Pass1Anonymizer._rewrite = _rewrite


def pytest_addoption(parser):
    parser.addoption("--bench-capture", default=None,
                     help="write every text the tests run through Pass 1, with its context, to this JSONL file")


def pytest_configure(config):
    path = config.getoption("--bench-capture")
    if path:
        Path(path).write_text("", encoding="utf-8")


@pytest.hookimpl(trylast=True)
def pytest_runtest_logreport(report):
    if report.when != "teardown":
        if report.failed:                    # setup or call failed: nothing of this test is kept
            _captured.append({"kind": "failed"})
        return
    path = getattr(_config, "path", None)
    caps = list(_captured)
    _captured.clear()
    _pending.clear()
    if not path or any(c.get("kind") == "failed" for c in caps) or report.failed:
        return
    with open(path, "a", encoding="utf-8") as f:
        for c in caps:
            f.write(json.dumps({"test": report.nodeid, **c}, ensure_ascii=False) + "\n")


class _Config:
    path = None


_config = _Config()


@pytest.hookimpl(trylast=True)
def pytest_sessionstart(session):
    _config.path = session.config.getoption("--bench-capture")
