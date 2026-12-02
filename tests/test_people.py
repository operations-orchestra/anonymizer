"""Step 2 (People): the person record, the directory interface, the YAML directory and its overlay.

Synthetic data only: the example files in ``tests/fixtures/`` and files written to ``tmp_path``.
"""
import dataclasses

import pytest

from anonymizer.people import Person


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
