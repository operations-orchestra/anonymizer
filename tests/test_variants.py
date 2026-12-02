"""Step 6 (Variants): the forms each person on shift can be written in.

Synthetic people only: the ones in ``fixtures/people.example.yaml`` and its overlay, or built
here. The word list is passed in, so the tests do not depend on the tracked lists' contents.
"""
import pytest

from anonymizer.normalise import normalise, variant_forms
from anonymizer.people import Person, YamlPeopleDirectory
from anonymizer.variants import Variant, person_variants, variants

NO_WORDS = frozenset()


@pytest.fixture(scope="module")
def directory(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"),
                               fixture_path("people.overlay.example.yaml"))


def forms(person, words=NO_WORDS, kind=None):
    return {v.form for v in person_variants(person, words) if kind is None or v.kind == kind}


def by_form(person, words=NO_WORDS):
    out = {}
    for v in person_variants(person, words):
        out.setdefault(v.form, []).append(v)
    return out


LI_HUA = Person(id=1, familyname="Yu", givenname="Li Hua")


# --- box 1a: name orders, joined or hyphenated given names, "Family, Given" ----------------

def test_both_name_orders():
    f = forms(LI_HUA)
    assert {"li hua yu", "yu li hua"} <= f


def test_given_names_joined_or_hyphenated():
    f = forms(LI_HUA)
    # Li-Hua folds to "li hua" (hyphens are spaces), so the hyphenated form is the spaced one.
    assert {"lihua yu", "yu lihua", "li hua yu"} <= f


def test_family_comma_given():
    assert {"yu, li hua", "yu, lihua"} <= forms(LI_HUA)


def test_every_form_is_a_variant_of_that_person():
    for v in person_variants(LI_HUA, NO_WORDS):
        assert isinstance(v, Variant)
        assert v.person_id == 1


# --- box 1b: initial plus family name, given name plus initial ------------------------------

def test_initial_plus_family_name():
    f = forms(LI_HUA)
    assert {"l yu", "l. yu", "lh yu", "l.h. yu", "l. h. yu", "l h yu"} <= f


def test_given_name_plus_initial():
    f = forms(LI_HUA)
    assert {"li hua y", "li hua y.", "lihua y", "lihua y."} <= f


def test_initials_follow_the_folded_name():
    f = forms(Person(id=2, familyname="Ångström", givenname="Émile"))
    assert {"e angstrom", "e. angstrom", "emile a."} <= f


# --- box 1c: given name alone, family name alone, and each of its family_parts --------------

def test_given_name_alone_whole_and_joined():
    assert {"li hua", "lihua"} <= forms(LI_HUA)


def test_each_given_name_alone():
    assert {"jean", "pierre", "jean pierre", "jeanpierre"} <= forms(
        Person(id=3, familyname="Martin", givenname="Jean-Pierre"))


def test_family_name_alone_with_and_without_particles():
    assert {"van der berg", "berg"} <= forms(Person(id=4, familyname="van der Berg", givenname="Pieter"))


def test_each_family_part_alone():
    f = forms(Person(id=5, familyname="Espinoza García", givenname="Ana"))
    assert {"espinoza garcia", "espinoza", "garcia"} <= f


def test_transliterated_family_name_alone():
    assert {"muller", "mueller"} <= forms(Person(id=6, familyname="Müller", givenname="Anna"))


# --- box 1d: nickname plus family name, nicknames, spellings, aliases ------------------------

def test_nickname_plus_family_name_and_nickname_alone(directory):
    assert {"helen yu", "helen"} <= forms(directory.get(234567))


def test_aliases(directory):
    assert "余丽华" in forms(directory.get(234567))


def test_spellings(directory):
    assert {"muhammad", "muhamad", "mohammed"} <= forms(directory.get(345678))


def test_overlay_entries_are_folded():
    p = Person(id=7, familyname="Novak", givenname="Zoe", nicknames=("Zoë",), spellings=("NOWAK",))
    assert {"zoe novak", "nowak"} <= forms(p)


# --- box 1e: logins and emails -------------------------------------------------------------

def test_logins_and_emails_with_their_kind(directory):
    v = by_form(directory.get(123456))
    assert [x.kind for x in v["jdoe"]] == ["login"]
    assert [x.kind for x in v["jdoe@example.org"]] == ["email"]


def test_emails_are_folded():
    p = Person(id=8, familyname="Kim", givenname="Sora", emails=("Sora.Kim@Example.org",))
    assert "sora.kim@example.org" in forms(p, kind="email")


# --- box 2: initials only when they are listed as a nickname --------------------------------

def test_initials_are_never_generated():
    f = forms(LI_HUA) | forms(Person(id=9, familyname="Doe", givenname="Jane"))
    for initials in ("lhy", "lh", "l.h.", "ly", "l.y.", "jd", "j.d.", "j. d."):
        assert initials not in f
        assert initials.upper() not in f


def test_initials_listed_as_a_nickname_have_kind_initials(directory):
    kinds = {v.kind for v in person_variants(directory.get(123456), NO_WORDS) if v.form in {"JD", "jd"}}
    assert kinds == {"initials"}


@pytest.mark.parametrize("nick", ["JD", "J.D.", "J. D.", "JPM"])
def test_what_counts_as_initials(nick):
    p = Person(id=10, familyname="Doe", givenname="Jane", nicknames=(nick,))
    assert {v.kind for v in person_variants(p, NO_WORDS) if v.form in {nick, nick.casefold()}} == {"initials"}


def test_a_capitalised_nickname_is_a_name():
    p = Person(id=11, familyname="Doe", givenname="Jane", nicknames=("Jo",))
    assert {v.kind for v in person_variants(p, NO_WORDS) if v.form in {"Jo", "jo"}} == {"name"}


# --- box 3: short = 3 characters or fewer, capitalisation as in the directory, never fuzzy ----

def short_forms(person):
    return {v.form for v in person_variants(person, NO_WORDS) if v.short}


def test_short_names_keep_the_directory_capitalisation():
    assert {"Li", "Hua", "Yu"} <= short_forms(LI_HUA)
    assert not {"li", "hua", "yu"} & forms(LI_HUA)


def test_short_nickname_login_and_initials(directory):
    assert "Mo" in short_forms(directory.get(345678))
    assert "lyu" in short_forms(directory.get(234567))
    assert "JD" in short_forms(directory.get(123456))


def test_longer_forms_are_not_short():
    assert not any(v.short for v in person_variants(LI_HUA, NO_WORDS) if len(v.form) > 3)


def test_a_form_in_a_script_without_case_is_not_short(directory):
    v = by_form(directory.get(234567))["余丽华"]
    assert not any(x.short for x in v)


def test_short_forms_are_never_fuzzy(directory):
    for pid in directory.ids():
        assert not any(v.short and v.fuzzy_ok for v in person_variants(directory.get(pid), NO_WORDS))


# --- box 4: fuzzy_ok = a given or family token of 5 or more characters (Q4) ------------------

def fuzzy_forms(person):
    return {v.form for v in person_variants(person, NO_WORDS) if v.fuzzy_ok}


def test_given_and_family_tokens_of_five_or_more_are_fuzzy(directory):
    assert {"mohammad", "haddad"} <= fuzzy_forms(directory.get(345678))
    assert {"pieter"} <= fuzzy_forms(directory.get(456789))
    assert {"ellis"} <= fuzzy_forms(directory.get(567890))
    assert {"lihua"} <= fuzzy_forms(directory.get(234567))


def test_tokens_under_five_are_not_fuzzy(directory):
    assert not {"berg", "mark", "jane"} & (fuzzy_forms(directory.get(456789))
                                           | fuzzy_forms(directory.get(567890))
                                           | fuzzy_forms(directory.get(123456)))


def test_overlay_logins_emails_and_multi_word_forms_are_exact_only(directory):
    for pid in directory.ids():
        p = directory.get(pid)
        exact = {normalise(x).text for x in p.nicknames + p.spellings + p.aliases + p.logins + p.emails}
        given_family = {w for x in (p.givenname, p.familyname) for f in variant_forms(x)
                        for w in (f, f.replace(" ", ""), *f.split(" "))}
        for v in person_variants(p, NO_WORDS):
            if v.fuzzy_ok:
                assert " " not in v.form and v.kind == "name"
                assert v.form in given_family or v.form not in exact


def test_spellings_are_not_fuzzy(directory):
    assert not {"muhammad", "muhamad", "mohammed", "helen"} & (
        fuzzy_forms(directory.get(345678)) | fuzzy_forms(directory.get(234567)))


def test_compound_family_parts_are_fuzzy():
    assert {"espinoza", "garcia"} <= fuzzy_forms(Person(id=5, familyname="Espinoza García", givenname="Ana"))


# --- box 5: common_word = the form is in the jargon or English list --------------------------

def common_forms(person, words):
    return {v.form for v in person_variants(person, words) if v.common_word}


def test_common_word_follows_the_word_list(directory):
    words = frozenset({"mark", "ellis", "mo"})
    assert common_forms(directory.get(567890), words) == {"mark", "ellis"}
    assert common_forms(directory.get(345678), words) == {"Mo"}   # short forms compare folded


def test_multi_word_forms_are_not_common_words(directory):
    assert not any(" " in f for f in common_forms(directory.get(567890), frozenset({"mark", "ellis"})))


def test_the_tracked_lists_are_the_default(directory):
    assert "mark" in common_forms(directory.get(567890), None)
    assert "ellis" not in common_forms(directory.get(567890), None)


def test_variants_of_several_people_in_a_stable_order(directory):
    people = [directory.get(i) for i in sorted(directory.ids())]
    first = variants(people, NO_WORDS)
    assert first == variants(reversed(people), NO_WORDS)
    assert {v.person_id for v in first} == set(directory.ids())


# --- box 6: the full variant sets for Li Hua Yu, Mohammad (with Mo), and van der Berg --------
# (kind, form, flags): F = fuzzy_ok, S = short, C = common_word. Word list: the tracked one.

def table(person):
    return {(v.kind, v.form, "F" * v.fuzzy_ok + "S" * v.short + "C" * v.common_word)
            for v in person_variants(person)}


def test_variant_set_li_hua_yu(directory):
    assert table(directory.get(234567)) == {
        ("email", "lihua.yu@example.org", ""), ("login", "lyu", "S"),
        ("name", "Li", "S"), ("name", "Hua", "S"), ("name", "Yu", "S"),
        ("name", "li hua", ""), ("name", "lihua", "F"),
        ("name", "li hua yu", ""), ("name", "lihua yu", ""),
        ("name", "yu li hua", ""), ("name", "yu lihua", ""),
        ("name", "yu, li hua", ""), ("name", "yu, lihua", ""),
        ("name", "l yu", ""), ("name", "l. yu", ""),
        ("name", "lh yu", ""), ("name", "l.h. yu", ""), ("name", "l. h. yu", ""), ("name", "l h yu", ""),
        ("name", "li hua y", ""), ("name", "li hua y.", ""), ("name", "lihua y", ""), ("name", "lihua y.", ""),
        ("name", "helen", ""), ("name", "helen yu", ""), ("name", "余丽华", ""),
    }


def test_variant_set_mohammad_with_mo(directory):
    assert table(directory.get(345678)) == {
        ("email", "mhaddad@example.org", ""), ("login", "mhaddad", ""),
        ("name", "mohammad", "F"), ("name", "haddad", "F"),
        ("name", "mohammad haddad", ""), ("name", "haddad mohammad", ""), ("name", "haddad, mohammad", ""),
        ("name", "m haddad", ""), ("name", "m. haddad", ""),
        ("name", "mohammad h", ""), ("name", "mohammad h.", ""),
        ("name", "Mo", "S"), ("name", "mo haddad", ""),
        ("name", "muhammad", ""), ("name", "muhamad", ""), ("name", "mohammed", ""),
    }


def test_variant_set_van_der_berg(directory):
    assert table(directory.get(456789)) == {
        ("email", "pvdberg@example.org", ""), ("login", "pvanderb", ""),
        ("name", "pieter", "F"), ("name", "van der berg", ""), ("name", "berg", ""),
        ("name", "pieter van der berg", ""), ("name", "pieter berg", ""),
        ("name", "van der berg pieter", ""), ("name", "berg pieter", ""),
        ("name", "van der berg, pieter", ""), ("name", "berg, pieter", ""),
        ("name", "p van der berg", ""), ("name", "p. van der berg", ""), ("name", "p berg", ""), ("name", "p. berg", ""),
        ("name", "pieter v", ""), ("name", "pieter v.", ""), ("name", "pieter b", ""), ("name", "pieter b.", ""),
    }
