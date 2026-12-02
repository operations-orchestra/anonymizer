"""Step 2 (People): the person record, the directory interface, the YAML directory and its overlay.

Synthetic data only: the example files in ``tests/fixtures/`` and files written to ``tmp_path``.
"""
import dataclasses
import fnmatch
import re
import textwrap

import pytest

from anonymizer.people import PeopleDirectory, PeopleFileError, Person, YamlPeopleDirectory


# --- Person ------------------------------------------------------------------------------

def test_person_fields_in_plan_order():
    assert [f.name for f in dataclasses.fields(Person)] == [
        "id", "familyname", "givenname", "emails", "logins", "nicknames", "spellings", "aliases",
    ]


def test_person_is_frozen_and_hashable():
    p = Person(id=123456, familyname="Doe", givenname="Jane")
    with pytest.raises(dataclasses.FrozenInstanceError):
        p.familyname = "Roe"
    assert {p, Person(id=123456, familyname="Doe", givenname="Jane")} == {p}


def test_person_collections_default_to_empty_tuples():
    p = Person(id=123456, familyname="Doe", givenname="Jane")
    assert (p.emails, p.logins, p.nicknames, p.spellings, p.aliases) == ((),) * 5


def test_person_collections_become_tuples():
    p = Person(id=1, familyname="Doe", givenname="Jane", emails=["jdoe@example.org"], logins=["jdoe"])
    assert p.emails == ("jdoe@example.org",) and p.logins == ("jdoe",)


@pytest.mark.parametrize("kw", [
    dict(id="123456"), dict(id=True), dict(familyname=""), dict(givenname=" "),
    dict(familyname=None), dict(emails="jdoe@example.org"), dict(nicknames=[""]), dict(logins=[3]),
])
def test_person_rejects_bad_values(kw):
    args = dict(id=123456, familyname="Doe", givenname="Jane")
    args.update(kw)
    with pytest.raises((TypeError, ValueError)):
        Person(**args)


# --- PeopleDirectory protocol (Q13) ------------------------------------------------------

class _ListDirectory:
    def __init__(self, *people):
        self._people = {p.id: p for p in people}

    def get(self, id):
        return self._people[id]

    def ids(self):
        return frozenset(self._people)

    def refresh(self):
        pass


def test_any_class_with_get_ids_refresh_is_a_directory():
    assert isinstance(_ListDirectory(), PeopleDirectory)


@pytest.mark.parametrize("missing", ["get", "ids", "refresh"])
def test_a_class_missing_a_method_is_not_a_directory(missing):
    cls = type("Partial", (), {m: (lambda self, *a: None) for m in {"get", "ids", "refresh"} - {missing}})
    assert not isinstance(cls(), PeopleDirectory)


# --- YamlPeopleDirectory -----------------------------------------------------------------

def _write(tmp_path, name, body):
    path = tmp_path / name
    path.write_text(textwrap.dedent(body))
    return path


@pytest.fixture
def example(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"))


def test_yaml_directory_is_a_people_directory(example):
    assert isinstance(example, PeopleDirectory)


def test_loads_the_example_directory(example):
    assert example.ids() == frozenset({123456, 234567, 345678, 456789, 567890, 678901})
    assert example.get(123456) == Person(
        id=123456, familyname="Doe", givenname="Jane", emails=("jdoe@example.org",), logins=("jdoe",))
    assert example.get(234567).givenname == "Li Hua"
    assert example.get(456789).familyname == "van der Berg"


def test_without_overlay_the_overlay_fields_are_empty(example):
    p = example.get(345678)
    assert (p.nicknames, p.spellings, p.aliases) == ((), (), ())


def test_unknown_id_raises_key_error(example):
    with pytest.raises(KeyError):
        example.get(999999)


def test_emails_and_logins_are_optional(tmp_path):
    d = YamlPeopleDirectory(_write(tmp_path, "people.example.yaml", """\
        1: {familyname: Doe, givenname: Jane}
        """))
    assert d.get(1).emails == () and d.get(1).logins == ()


def test_refresh_rereads_the_file(tmp_path):
    path = _write(tmp_path, "people.example.yaml", "1: {familyname: Doe, givenname: Jane}\n")
    d = YamlPeopleDirectory(path)
    path.write_text("1: {familyname: Roe, givenname: Jane}\n2: {familyname: Poe, givenname: Ed}\n")
    assert d.get(1).familyname == "Doe"
    d.refresh()
    assert d.get(1).familyname == "Roe" and d.ids() == frozenset({1, 2})


def test_failed_refresh_keeps_the_old_snapshot(tmp_path):
    path = _write(tmp_path, "people.example.yaml", "1: {familyname: Doe, givenname: Jane}\n")
    d = YamlPeopleDirectory(path)
    path.write_text("1: {givenname: Jane}\n")
    with pytest.raises(PeopleFileError):
        d.refresh()
    assert d.get(1).familyname == "Doe"


@pytest.mark.parametrize("body, line, words", [
    ("1: {familyname: Doe, givenname: Jane}\njdoe: {familyname: Doe, givenname: Jane}\n", 2, "id"),
    ("1: {familyname: Doe, givenname: Jane}\n1: {familyname: Roe, givenname: Jane}\n", 2, "duplicate"),
    ("1: {familyname: Doe, givenname: Jane}\n2: Roe\n", 2, "mapping"),
    ("1: {familyname: Doe, givenname: Jane, nicknames: [JD]}\n", 1, "nicknames"),
    ("- {familyname: Doe, givenname: Jane}\n", 1, "mapping"),
    ("1: {familyname: Doe, givenname: Jane, logins: jdoe}\n", 1, "logins"),
])
def test_bad_directory_names_file_and_line(tmp_path, body, line, words):
    path = _write(tmp_path, "people.example.yaml", body)
    with pytest.raises(PeopleFileError) as err:
        YamlPeopleDirectory(path)
    assert err.value.path == path and err.value.line == line
    assert str(err.value).startswith(f"{path}:{line}: ") and words in str(err.value)


# --- Overlay (Q12) -----------------------------------------------------------------------

@pytest.fixture
def merged(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"),
                               overlay=fixture_path("people.overlay.example.yaml"))


def test_overlay_adds_nicknames_spellings_aliases(merged):
    assert merged.get(234567).nicknames == ("Helen",)
    assert merged.get(234567).aliases == ("余丽华",)
    assert merged.get(345678).nicknames == ("Mo",)
    assert merged.get(345678).spellings == ("Muhammad", "Muhamad", "Mohammed")


def test_overlay_keeps_the_directory_fields(merged, example):
    for pid in example.ids():
        a, b = example.get(pid), merged.get(pid)
        assert (a.familyname, a.givenname, a.emails, a.logins) == (b.familyname, b.givenname, b.emails, b.logins)


def test_overlay_adds_no_people(merged, example):
    assert merged.ids() == example.ids()


def test_people_without_overlay_entry_are_unchanged(merged, example):
    assert merged.get(567890) == example.get(567890)


def test_unknown_overlay_id_stops_start_up_and_names_file_and_line(tmp_path, fixture_path):
    overlay = _write(tmp_path, "people.overlay.example.yaml", """\
        234567: {nicknames: [Helen]}
        # a comment
        999999: {nicknames: [Nobody]}
        """)
    with pytest.raises(PeopleFileError) as err:
        YamlPeopleDirectory(fixture_path("people.example.yaml"), overlay=overlay)
    assert err.value.path == overlay and err.value.line == 3
    assert str(err.value).startswith(f"{overlay}:3: ") and "999999" in str(err.value)


@pytest.mark.parametrize("body, line, words", [
    ("234567: {familyname: Roe}\n", 1, "familyname"),
    ("234567: {nickname: [Helen]}\n", 1, "nickname"),
    ("234567: {nicknames: Helen}\n", 1, "nicknames"),
    ("234567: {nicknames: [Helen]}\n234567: {aliases: [余丽华]}\n", 2, "duplicate"),
])
def test_bad_overlay_names_file_and_line(tmp_path, fixture_path, body, line, words):
    overlay = _write(tmp_path, "people.overlay.example.yaml", body)
    with pytest.raises(PeopleFileError) as err:
        YamlPeopleDirectory(fixture_path("people.example.yaml"), overlay=overlay)
    assert err.value.path == overlay and err.value.line == line and words in str(err.value)


def test_refresh_rereads_the_overlay(tmp_path, fixture_path):
    overlay = _write(tmp_path, "people.overlay.example.yaml", "234567: {nicknames: [Helen]}\n")
    d = YamlPeopleDirectory(fixture_path("people.example.yaml"), overlay=overlay)
    overlay.write_text("234567: {nicknames: [Lihua]}\n")
    d.refresh()
    assert d.get(234567).nicknames == ("Lihua",)


# --- The tracked example files are synthetic ---------------------------------------------

EXAMPLES = ("people.example.yaml", "people.overlay.example.yaml")
RESERVED = re.compile(r"@example\.(org|com|net)$")


@pytest.mark.parametrize("name", EXAMPLES)
def test_example_addresses_are_on_reserved_domains(fixture_path, name):
    text = fixture_path(name).read_text(encoding="utf-8")
    addresses = re.findall(r"[\w.+-]+@[\w.-]+", text)
    assert addresses or name.startswith("people.overlay")
    assert all(RESERVED.search(a) for a in addresses), addresses


@pytest.mark.parametrize("name", EXAMPLES)
def test_examples_are_not_git_ignored(fixtures_dir, name):
    lines = (fixtures_dir.parents[1] / ".gitignore").read_text().splitlines()
    patterns = [ln.strip() for ln in lines if ln.strip() and not ln.startswith(("#", "!"))]
    assert not [p for p in patterns if fnmatch.fnmatch(name, p.rstrip("/"))]


@pytest.mark.parametrize("name", EXAMPLES)
def test_examples_are_documented_in_the_fixtures_readme(fixtures_dir, name):
    assert f"`{name}`" in (fixtures_dir / "README.md").read_text(encoding="utf-8")


# --- Missing fields and malformed files --------------------------------------------------

MULTILINE = """\
123456:
  familyname: Doe
  givenname: Jane
234567:
  givenname: Li Hua
  emails: [lihua.yu@example.org]
"""


@pytest.mark.parametrize("missing, kept", [("familyname", "  givenname: Li Hua"), ("givenname", "  familyname: Yu")])
def test_missing_name_field_names_the_id_and_its_line(tmp_path, missing, kept):
    body = MULTILINE.replace("  givenname: Li Hua", kept)
    path = _write(tmp_path, "people.example.yaml", body)
    with pytest.raises(PeopleFileError) as err:
        YamlPeopleDirectory(path)
    assert err.value.line == 4 and missing in str(err.value) and "234567" in str(err.value)


def test_bad_value_names_the_line_of_its_field(tmp_path):
    path = _write(tmp_path, "people.example.yaml", MULTILINE.replace("  givenname: Li Hua\n",
                                                                   "  familyname: Yu\n  givenname: ''\n"))
    with pytest.raises(PeopleFileError) as err:
        YamlPeopleDirectory(path)
    assert err.value.line == 6 and "givenname" in str(err.value)


@pytest.mark.parametrize("body", ["", "# only a comment\n", "~\n"])
def test_empty_directory_stops_start_up(tmp_path, body):
    with pytest.raises(PeopleFileError) as err:
        YamlPeopleDirectory(_write(tmp_path, "people.example.yaml", body))
    assert err.value.line == 1


def test_empty_overlay_is_allowed(tmp_path, fixture_path, example):
    overlay = _write(tmp_path, "people.overlay.example.yaml", "# nothing yet\n")
    assert YamlPeopleDirectory(fixture_path("people.example.yaml"), overlay=overlay).get(234567) == example.get(234567)


def test_invalid_yaml_names_file_and_line(tmp_path):
    path = _write(tmp_path, "people.example.yaml", "1: {familyname: Doe, givenname: Jane}\n2: {familyname: [\n")
    with pytest.raises(PeopleFileError) as err:
        YamlPeopleDirectory(path)
    assert err.value.path == path and err.value.line >= 2 and "YAML" in str(err.value)


def test_missing_file_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        YamlPeopleDirectory(tmp_path / "people.example.yaml")
