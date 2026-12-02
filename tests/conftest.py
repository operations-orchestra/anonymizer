"""Shared fixtures for the anonymizer tests. Synthetic data only.

The tests never read the real shift list, on-call list, people directory, overlay or audit sample
(operations-orchestra/CLAUDE.md, "Personal data: hard rules"). Two guards hold that:

- The environment variables that point at real data are cleared for every test, so code
  under test that falls back to them finds nothing. The Docker image sets them all.
- ``fixture_path`` resolves names only inside ``tests/fixtures/`` and refuses the names
  of the real files, so a fixture cannot be swapped for one.

Tests marked ``@pytest.mark.model`` run the real Pass 2 model (``SpacyModel``) on whole texts and
are skipped unless pytest is given ``--run-model``.
"""
from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Callable

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"

pytest_plugins = ["pytester"]

REAL_DATA_ENV = ("ORCHESTRA_SHIFTLIST", "ORCHESTRA_ONCALL", "ORCHESTRA_PEOPLE")
REAL_FILE_NAMES = frozenset({"people.yaml", "people.overlay.yaml"})
REAL_DIR_NAMES = frozenset({"shiftlist", "oncall", "audit"})


@pytest.fixture(autouse=True)
def _no_real_data_env(monkeypatch):
    for var in REAL_DATA_ENV:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture(scope="session")
def fixture_path() -> Callable[[str], Path]:
    def resolve(name: str) -> Path:
        parts = PurePosixPath(name).parts
        if parts and (parts[-1] in REAL_FILE_NAMES or REAL_DIR_NAMES.intersection(parts)):
            raise ValueError(f"{name!r} is the name of a real data file; use a synthetic *.example name")
        path = (FIXTURES / name).resolve()
        if not path.is_relative_to(FIXTURES):
            raise ValueError(f"{name!r} resolves outside {FIXTURES}")
        return path

    return resolve


def pytest_addoption(parser):
    parser.addoption("--run-model", action="store_true", default=False,
                     help="run the tests marked 'model', which run the real Pass 2 model (SpacyModel)")


def pytest_configure(config):
    config.addinivalue_line("markers", "model: needs a real Pass 2 model; skipped unless --run-model")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--run-model"):
        return
    skip = pytest.mark.skip(reason="needs a real Pass 2 model: pass --run-model")
    for item in items:
        if item.get_closest_marker("model"):
            item.add_marker(skip)
