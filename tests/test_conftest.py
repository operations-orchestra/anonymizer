"""The test harness itself: fixtures are synthetic, and real data stays out of reach."""
import os

import pytest

import anonymizer


def test_package_imports():
    assert anonymizer.Anonymized is not None


def test_fixtures_dir_is_the_synthetic_folder(fixtures_dir):
    assert fixtures_dir.is_dir()
    assert fixtures_dir.name == "fixtures"
    assert fixtures_dir.parent.name == "tests"


def test_real_data_env_vars_are_cleared():
    # The Docker image sets these to its mount points; no test may follow them.
    assert "ORCHESTRA_SHIFTLIST" not in os.environ
    assert "ORCHESTRA_PEOPLE" not in os.environ
    assert "ORCHESTRA_ONCALL" not in os.environ


def test_fixture_path_resolves_inside_fixtures(fixture_path, fixtures_dir):
    assert fixture_path("people.example.yaml") == fixtures_dir / "people.example.yaml"


@pytest.mark.parametrize("name", ["../other.yaml", "/etc/passwd", "sub/../../x.yaml"])
def test_fixture_path_refuses_to_leave_fixtures(fixture_path, name):
    with pytest.raises(ValueError, match="outside"):
        fixture_path(name)


@pytest.mark.parametrize("name", ["people.yaml", "people.overlay.yaml", "shiftlist/a.yaml", "oncall/a.yaml", "audit/s.jsonl"])
def test_fixture_path_refuses_real_file_names(fixture_path, name):
    with pytest.raises(ValueError, match="real"):
        fixture_path(name)
