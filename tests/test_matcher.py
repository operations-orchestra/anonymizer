"""Step 7 (Matcher): where the people on shift are named in a text.

Synthetic people only: the ones in ``fixtures/people.example.yaml`` and its overlay, or built
here. The word list is passed in, so the tests do not depend on the tracked lists' contents.
Every span indexes the original text; ``Matches.replaced`` and ``Matches.hints`` are sorted.
"""
import pytest

from anonymizer.matcher import Matches, match, possessive, role_token
from anonymizer.people import Person, YamlPeopleDirectory
from anonymizer.variants import variants

NO_WORDS = frozenset()

JANE, LI_HUA, MOHAMMAD, PIETER, MARK = 123456, 234567, 345678, 456789, 567890


@pytest.fixture(scope="module")
def directory(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"),
                               fixture_path("people.overlay.example.yaml"))


@pytest.fixture(scope="module")
def on_shift(directory):
    """The variants of everyone in the synthetic directory, with no common words."""
    return variants([directory.get(i) for i in directory.ids()], NO_WORDS)


def found(m: Matches, which="replaced"):
    return [(s.text, s.person_ids) for s in getattr(m, which)]


def texts(m: Matches, which="replaced"):
    return [s.text for s in getattr(m, which)]


# --- box 1: exact multi-token matching on normalised text -----------------------------------

def test_full_names_in_both_orders(on_shift):
    m = match("Li Hua Yu called; later Yu Li Hua again.", on_shift, NO_WORDS)
    assert found(m) == [("Li Hua Yu", (LI_HUA,)), ("Yu Li Hua", (LI_HUA,))]


def test_nickname_with_family_name_and_family_comma_given(on_shift):
    m = match("Helen Yu and Doe, Jane checked HBP02.", on_shift, NO_WORDS)
    assert found(m) == [("Helen Yu", (LI_HUA,)), ("Doe, Jane", (JANE,))]


def test_matching_is_on_folded_text(on_shift):
    # Case, hyphens, accents and runs of white space all fold away.
    m = match("JANE  DOE, li-hua yu and Piéter van der Berg", on_shift, NO_WORDS)
    assert texts(m) == ["JANE  DOE", "li-hua yu", "Piéter van der Berg"]


def test_offsets_index_the_original_text(on_shift):
    text = "Straße ﬁx: Jane Doe, then Li Hua Yu."
    m = match(text, on_shift, NO_WORDS)
    assert [text[s.start:s.end] for s in m.replaced] == ["Jane Doe", "Li Hua Yu"]
    assert all(s.reason == "exact" and s.kind == "name" for s in m.replaced)


def test_whole_words_only(on_shift):
    # "Haddad" inside a longer word, and a full name glued to letters, are not names.
    m = match("Haddadian wrote to Jane Doessel.", on_shift, NO_WORDS)
    assert texts(m) == ["Jane"]


def test_an_alias_in_another_script(on_shift):
    m = match("余丽华 called.", on_shift, NO_WORDS)
    assert found(m) == [("余丽华", (LI_HUA,))]


def test_scripts_written_without_spaces_have_no_word_boundary(on_shift):
    # Chinese and Japanese put no space between words, so the alias matches inside a sentence.
    m = match("今天余丽华值班。", on_shift, NO_WORDS)
    assert found(m) == [("余丽华", (LI_HUA,))]


def test_logins_match_exactly(on_shift):
    m = match("ssh by mhaddad at 03:00", on_shift, NO_WORDS)
    assert [(s.text, s.kind) for s in m.replaced] == [("mhaddad", "login")]


# --- box 2: whole-word, case-sensitive matching for short names -----------------------------

def test_short_names_match_with_the_directory_capitalisation(on_shift):
    m = match("Yu and Mo swapped; JD left.", on_shift, NO_WORDS)
    assert [(s.text, s.person_ids, s.reason) for s in m.replaced] == [
        ("Yu", (LI_HUA,), "short"), ("Mo", (MOHAMMAD,), "short"), ("JD", (JANE,), "short")]


def test_short_names_in_another_case_do_not_match(on_shift):
    m = match("yu, MO and jd: nothing here.", on_shift, NO_WORDS)
    assert m.replaced == ()


def test_short_names_match_whole_words_only(on_shift):
    m = match("Yuval moved the Mobile rack; JDK updated.", on_shift, NO_WORDS)
    assert m.replaced == ()


def test_a_short_name_inside_a_full_name_is_not_matched_twice(on_shift):
    m = match("Li Hua Yu", on_shift, NO_WORDS)
    assert texts(m) == ["Li Hua Yu"]


# --- box 3: per-token fuzzy matching, Damerau-Levenshtein ≤ 1 (5-7 chars), ≤ 2 (8 or more) ---

@pytest.mark.parametrize("typo, who", [
    ("Hadad", MOHAMMAD),      # haddad (6): one deletion
    ("Hdadad", MOHAMMAD),     # haddad (6): one transposition
    ("Pieterr", PIETER),      # pieter (6): one insertion
    ("Elis", MARK),           # ellis (5): one deletion
    ("Mohamed", MOHAMMAD),    # mohammad (8): two edits
    ("Mohhammadd", MOHAMMAD), # mohammad (8): two insertions
])
def test_misspellings_within_the_limit(on_shift, typo, who):
    m = match(f"Paged {typo} at noon.", on_shift, NO_WORDS)
    assert [(s.text, s.person_ids, s.reason) for s in m.replaced] == [(typo, (who,), "fuzzy")]


@pytest.mark.parametrize("typo", [
    "Hadxyd",     # haddad (6): two edits, over the limit of 1
    "Mxhxmmxd",   # mohammad (8): three edits
    "Marc",       # mark (4): too short to match fuzzily
    "Ji",         # li (short): never fuzzy
    "lhyu",       # lyu: logins are exact only
])
def test_misspellings_over_the_limit_or_not_fuzzy(on_shift, typo):
    m = match(f"Paged {typo} at noon.", on_shift, NO_WORDS)
    assert m.replaced == ()


def test_an_exact_spelling_is_not_reported_as_fuzzy(on_shift):
    m = match("Muhamad and Mohammad", on_shift, NO_WORDS)
    assert [s.reason for s in m.replaced] == ["exact", "exact"]


# --- box 4: a fuzzy hit that is a common or jargon word is a hint, not replaced -------------

def test_a_fuzzy_hit_on_a_common_word_is_a_hint(directory):
    words = frozenset({"peter"})
    vs = variants([directory.get(PIETER)], words)
    m = match("Peter checked the cooling.", vs, words)
    assert m.replaced == ()
    assert [(s.text, s.person_ids, s.reason) for s in m.hints] == [("Peter", (PIETER,), "ambiguous-word")]


def test_a_fuzzy_hit_on_a_name_that_is_itself_a_word_is_a_hint():
    words = frozenset({"baker"})
    vs = variants([Person(id=1, familyname="Baker", givenname="Anneliese")], words)
    m = match("The Bakers rack is warm.", vs, words)
    assert m.replaced == ()
    assert [(s.text, s.reason) for s in m.hints] == [("Bakers", "ambiguous-word")]


def test_without_the_word_list_the_same_hit_is_replaced(directory):
    m = match("Peter checked the cooling.", variants([directory.get(PIETER)], NO_WORDS), NO_WORDS)
    assert [(s.text, s.reason) for s in m.replaced] == [("Peter", "fuzzy")]
    assert m.hints == ()


# --- box 5: an exact single-token common word (Q15): the position rule ----------------------

WILL = Person(id=7, familyname="Turner", givenname="Will", nicknames=("Al",))
WILL_WORDS = frozenset({"will", "al"})


def will(text):
    return match(text, variants([WILL], WILL_WORDS), WILL_WORDS)


def test_a_common_word_capitalised_mid_sentence_is_replaced():
    m = will("Asked Will to reset the crate.")
    assert [(s.text, s.reason) for s in m.replaced] == [("Will", "exact")]
    assert m.hints == ()


@pytest.mark.parametrize("text", [
    "Will reset the crate.",                 # start of the text
    "The fan tripped. Will reset it.",       # start of a sentence
    "Is it on? Will check.",
    "Note: Will reset it.",
    "Fans off.\nWill reset them",            # start of a line
    "Actions:\n  - Will reset the crate",    # a bullet
    'Fans off. "Will reset them"',          # an opening quote at a sentence start
])
def test_a_common_word_at_a_sentence_or_line_start_is_a_hint(text):
    m = will(text)
    assert m.replaced == ()
    assert [(s.text, s.reason, s.person_ids) for s in m.hints] == [("Will", "common-word", (7,))]


def test_an_opening_bracket_mid_sentence_is_not_a_sentence_start():
    assert [s.text for s in will("Done (Will reset it).").replaced] == ["Will"]


def test_a_common_word_in_all_caps_is_a_hint():
    m = will("ASKED WILL TO RESET IT")
    assert m.replaced == ()
    assert [(s.text, s.reason) for s in m.hints] == [("WILL", "common-word")]


def test_a_common_word_in_lower_case_mid_sentence_is_a_hint():
    # Step 24 (Q60 a): the referee decides "the crate will trip" against "asked will".
    m = will("The crate will trip again.")
    assert m.replaced == ()
    assert [(s.text, s.reason, s.person_ids) for s in m.hints] == [("will", "ambiguous-word", (7,))]


MARK_W = Person(id=8, familyname="Ellis", givenname="Mark")
MARK_WORDS = frozenset({"mark"})


def mark(text):
    return match(text, variants([MARK_W], MARK_WORDS), MARK_WORDS)


@pytest.mark.parametrize("text", [
    "Tested the Mark 1 prototype.",
    "Mark 1 prototype tested.",            # also at a sentence start
    "The Mark II board is in.",
    "Moved to Mark-2 boards.",
    "MARK 3 IS IN",
])
def test_a_capitalised_common_word_name_followed_by_a_number_is_a_word(text):
    # Step 24 (Q60 b): a product name, neither replaced nor a hint.
    m = mark(text)
    assert m.replaced == () and m.hints == ()


@pytest.mark.parametrize("text, replaced, hinted", [
    ("Asked Mark 2 times.", [], []),          # accepted: read as a product name (Q60 b)
    ("Asked Mark I think.", ["Mark"], []),    # a lone I is the pronoun, not a numeral
    ("Asked Mark, 2 runs bad.", ["Mark"], []),
    ("Asked Mark\n2 runs bad.", ["Mark"], []),
    ("set mark 2 on the plot", [], ["mark"]),  # only a capitalised name is spared
])
def test_only_a_number_right_after_a_capitalised_name_makes_it_a_word(text, replaced, hinted):
    m = mark(text)
    assert [s.text for s in m.replaced] == replaced
    assert [s.text for s in m.hints] == hinted


def test_a_name_that_is_not_a_common_word_is_matched_before_a_number():
    m = match("Asked Ellis 2 times.", variants([MARK_W], MARK_WORDS), MARK_WORDS)
    assert [s.text for s in m.replaced] == ["Ellis"]


def test_the_full_name_is_not_a_single_token():
    m = will("The fan tripped. Will Turner reset it.")
    assert [(s.text, s.reason) for s in m.replaced] == [("Will Turner", "exact")]
    assert m.hints == ()


def test_the_rule_applies_to_short_names_too():
    assert [s.text for s in will("Called Al about it.").replaced] == ["Al"]
    m = will("Al called.")
    assert m.replaced == () and [(s.text, s.reason) for s in m.hints] == [("Al", "common-word")]


# --- box 6: any e-mail address --------------------------------------------------------------

def test_a_known_address_is_an_email_span_of_its_owner(on_shift):
    m = match("cc jdoe@example.org.", on_shift, NO_WORDS)
    assert [(s.text, s.kind, s.reason, s.person_ids) for s in m.replaced] == [
        ("jdoe@example.org", "email", "exact", (JANE,))]


def test_an_address_is_compared_folded(on_shift):
    m = match("Mail: JDoe@Example.ORG", on_shift, NO_WORDS)
    assert [(s.text, s.person_ids) for s in m.replaced] == [("JDoe@Example.ORG", (JANE,))]


def test_any_other_address_is_an_email_span_with_no_owner(on_shift):
    m = match("Ask hcal-ops.list+night@lists.example.net or j.smith@sub.example.com today",
              on_shift, NO_WORDS)
    assert [(s.text, s.kind, s.reason, s.person_ids) for s in m.replaced] == [
        ("hcal-ops.list+night@lists.example.net", "email", "pattern", ()),
        ("j.smith@sub.example.com", "email", "pattern", ())]


def test_names_and_logins_inside_an_address_are_not_matched_apart(on_shift):
    # lihua.yu holds the given name, the family name and nothing else to replace on its own.
    m = match("<lihua.yu@example.org>, <mark.ellis@example.org>", on_shift, NO_WORDS)
    assert [s.kind for s in m.replaced] == ["email", "email"]
    assert m.hints == ()


# --- box 7: possessives: 's, ’s, and a bare ' after s ---------------------------------------

@pytest.mark.parametrize("text, name, suffix", [
    ("Jane's shift ended.", "Jane", "'s"),
    ("Jane’s shift ended.", "Jane", "’s"),
    ("Mark Ellis' shift ended.", "Mark Ellis", "'"),
    ("Yu's plots", "Yu", "'s"),
    ("Mohamed's plots", "Mohamed", "'s"),           # a fuzzy hit
    ("Haddad's.", "Haddad", "'s"),
    ("Jane Doe called.", "Jane Doe", ""),
    ("Jane' is not a possessive", "Jane", ""),      # a bare ' only after s
    ("he said 'Ellis' twice", "Ellis", ""),          # a quoted name, not a possessive
])
def test_the_span_stops_before_the_possessive_suffix(on_shift, text, name, suffix):
    m = match(text, on_shift, NO_WORDS)
    (span,) = m.replaced
    assert span.text == name
    assert possessive(text, span) == suffix


# --- box 8: overlaps: the longest match, then the leftmost (Q7); the losers become hints ----

ANNA = Person(id=1, familyname="Kovacs", givenname="Anna")
BELA = Person(id=2, familyname="Lind", givenname="Bela", nicknames=("Kovacs",))
GRETA = Person(id=3, familyname="Lindgren", givenname="Greta", nicknames=("Kovacs",))


def spans(ss):
    return [(s.text, s.reason, s.person_ids) for s in ss]


def test_the_leftmost_wins_between_equal_lengths():
    m = match("Anna Kovacs Lind left.", variants([ANNA, BELA], NO_WORDS), NO_WORDS)
    assert spans(m.replaced) == [("Anna Kovacs", "exact", (1,)), ("Lind", "exact", (2,))]
    assert m.hints == ()   # the loser "Kovacs Lind" lies wholly in replaced spans: nothing left


def test_the_longest_wins():
    m = match("Anna Kovacs Lindgren left.", variants([ANNA, GRETA], NO_WORDS), NO_WORDS)
    assert spans(m.replaced) == [("Anna", "exact", (1,)), ("Kovacs Lindgren", "exact", (3,))]
    assert m.hints == ()


def test_a_loser_keeps_only_the_part_nothing_replaced():
    lena = Person(id=4, familyname="Yu", givenname="Lena")
    ivo = Person(id=5, familyname="Marsh", givenname="Ivo", nicknames=("Yu",))
    m = match("Ask L. Yu Marsh now.", variants([lena, ivo], NO_WORDS), NO_WORDS)
    assert spans(m.replaced) == [("Yu Marsh", "exact", (5,))]
    assert [(h.start, h.text, h.reason, h.person_ids) for h in m.hints] == [(4, "L", "overlap", (4,))]


def test_hints_never_overlap_a_replaced_span(on_shift):
    text = "Jane Doe Yu Li Hua Yu Mohammad Haddad Mo Mark Ellis Pieter van der Berg"
    m = match(text, on_shift, NO_WORDS)
    assert not any(h.start < r.end and r.start < h.end for h in m.hints for r in m.replaced)


def test_a_match_within_the_winner_is_not_a_hint():
    m = match("Anna Kovacs left.", variants([ANNA], NO_WORDS), NO_WORDS)
    assert spans(m.replaced) == [("Anna Kovacs", "exact", (1,))]
    assert m.hints == ()


def test_replaced_spans_never_overlap(on_shift):
    text = "Jane Doe Yu Li Hua Yu Mohammad Haddad Mo Mark Ellis Pieter van der Berg"
    m = match(text, on_shift, NO_WORDS)
    for a, b in zip(m.replaced, m.replaced[1:]):
        assert a.end <= b.start


# --- box 9: two people on shift match one form: the roles they share, or [person] -----------

MARK_A = Person(id=11, familyname="Ellis", givenname="Mark")
MARK_B = Person(id=12, familyname="Osei", givenname="Mark")


def test_a_form_of_two_people_on_shift_is_a_shared_name():
    m = match("Called Mark, then Mark Osei.", variants([MARK_A, MARK_B], NO_WORDS), NO_WORDS)
    assert spans(m.replaced) == [("Mark", "shared-name", (11, 12)), ("Mark Osei", "exact", (12,))]


def test_the_roles_two_people_share():
    roles = {11: ("DQM shifter", "DCS shifter"), 12: ("DCS shifter", "HCAL DOC")}
    assert role_token((11, 12), roles) == "[DCS shifter]"


def test_no_shared_role_gives_person():
    roles = {11: ("DQM shifter",), 12: ("HCAL DOC",)}
    assert role_token((11, 12), roles) == "[person]"


def test_one_person_with_several_roles():
    roles = {11: ("DQM shifter", "DCS shifter")}
    assert role_token((11,), roles) == "[DQM shifter/DCS shifter]"


def test_shared_roles_keep_the_first_persons_order():
    roles = {11: ("B", "A", "C"), 12: ("A", "B")}
    assert role_token((11, 12), roles) == "[B/A]"


def test_no_one_on_shift_or_no_owner_gives_person():
    assert role_token((11,), {}) == "[person]"
    assert role_token((), {11: ("DQM shifter",)}) == "[person]"


# --- box 10: the design's test list, and Mark on shift ---------------------------------------

def test_mohammad_muhammad_muhamad_mo(on_shift):
    m = match("Mohammad, Muhammad, Muhamad, Mohammed and Mo all mean one person.", on_shift, NO_WORDS)
    assert spans(m.replaced) == [(n, "exact" if n != "Mo" else "short", (MOHAMMAD,))
                                 for n in ("Mohammad", "Muhammad", "Muhamad", "Mohammed", "Mo")]


def test_li_hua_yu_yu_li_hua_helen_yu_yu(on_shift):
    m = match("Li Hua Yu; Yu, Li Hua; Helen Yu. Yu signed off.", on_shift, NO_WORDS)
    assert [(s.text, s.person_ids) for s in m.replaced] == [
        ("Li Hua Yu", (LI_HUA,)), ("Yu, Li Hua", (LI_HUA,)), ("Helen Yu", (LI_HUA,)), ("Yu", (LI_HUA,))]


JARGON = frozenset({"hb", "he", "hf", "ho", "mark"})
HANA = Person(id=21, familyname="Berg", givenname="Hana")
HB_NICK = Person(id=22, familyname="Brandt", givenname="Hugo", nicknames=("HB",))


def test_hb_and_ho_are_never_generated_initials():
    m = match("HB turned off the HO; HF is fine.", variants([HANA], JARGON), JARGON)
    assert m.replaced == () and m.hints == ()


def test_hb_as_a_listed_nickname_is_left_to_pass_2():
    m = match("HB turned off the HO. Asked HB again.", variants([HB_NICK], JARGON), JARGON)
    assert m.replaced == ()
    assert spans(m.hints) == [("HB", "common-word", (22,)), ("HB", "common-word", (22,))]


def test_two_people_with_the_same_given_name(directory):
    jane2 = Person(id=31, familyname="Ito", givenname="Jane")
    vs = variants([directory.get(JANE), jane2], NO_WORDS)
    m = match("Jane handed over to Jane Ito; Jane Doe was off.", vs, NO_WORDS)
    assert spans(m.replaced) == [("Jane", "shared-name", (31, JANE)), ("Jane Ito", "exact", (31,)),
                                 ("Jane Doe", "exact", (JANE,))]


def test_misspellings_in_a_sentence(on_shift):
    m = match("Pietre and Mohamed paged Hadad and Elis.", on_shift, NO_WORDS)
    assert spans(m.replaced) == [("Pietre", "fuzzy", (PIETER,)), ("Mohamed", "fuzzy", (MOHAMMAD,)),
                                 ("Hadad", "fuzzy", (MOHAMMAD,)), ("Elis", "fuzzy", (MARK,))]


@pytest.fixture(scope="module")
def mark_on_shift(directory):
    return variants([directory.get(MARK)], JARGON)


@pytest.mark.parametrize("text, replaced, hinted", [
    ("The tracker tripped. Mark the run bad.", [], ["Mark"]),
    ("Called Mark about it.", ["Mark"], []),
    ("MARK\nNothing to report.", [], ["MARK"]),
    ("Run 3 bad.\nMark checked the HV.", [], ["Mark"]),
    ("Remember to mark the run bad.", [], ["mark"]),   # a hint since step 24 (Q60 a)
])
def test_mark_on_shift(mark_on_shift, text, replaced, hinted):
    m = match(text, mark_on_shift, JARGON)
    assert texts(m) == replaced
    assert texts(m, "hints") == hinted
    assert all(s.person_ids == (MARK,) for s in m.replaced + m.hints)


def test_an_exact_common_word_is_never_matched_fuzzily_for_someone_else():
    words = frozenset({"turner"})
    turner = Person(id=41, familyname="Turner", givenname="Anneliese")
    turney = Person(id=42, familyname="Turney", givenname="Bartholomew")
    vs = variants([turner, turney], words)
    m = match("Turner checked it. The turner was off.", vs, words)
    assert m.replaced == ()
    assert spans(m.hints) == [("Turner", "common-word", (41,)), ("turner", "ambiguous-word", (41,))]


# --- step 24, box 4: a hint joins the replaced span of the same person next to it -------------

MARK_IN = frozenset({"mark"})


@pytest.fixture(scope="module")
def mark_ellis(directory):
    return variants([directory.get(MARK)], MARK_IN)


@pytest.mark.parametrize("text, joined, reason", [
    ("Mark Elils confirmed.", "Mark Elils", "fuzzy"),        # a sentence-start hint + a fuzzy hit
    ("Shift leader: Mark Elils", "Mark Elils", "fuzzy"),     # after a colon
    ("the HV was ok, mark  Elils said", "mark  Elils", "fuzzy"),  # lower-case hint, two spaces
])
def test_a_hint_next_to_a_replaced_span_of_the_same_person_is_replaced_with_it(mark_ellis, text, joined, reason):
    m = match(text, mark_ellis, MARK_IN)
    assert spans(m.replaced) == [(joined, reason, (MARK,))]
    assert m.hints == ()


@pytest.mark.parametrize("text, hinted", [
    ("Elils. Mark checked.", ["Mark"]),        # punctuation between: not joined
    ("Mark, Elils checked.", ["Mark"]),
])
def test_a_hint_is_joined_only_across_white_space(mark_ellis, text, hinted):
    m = match(text, mark_ellis, MARK_IN)
    assert [s.text for s in m.replaced] == ["Elils"]
    assert [s.text for s in m.hints] == hinted


def test_a_hint_next_to_someone_else_is_not_joined(directory):
    vs = variants([directory.get(MARK), directory.get(JANE)], MARK_IN)
    m = match("Mark Jane Doe called.", vs, MARK_IN)
    assert spans(m.replaced) == [("Jane Doe", "exact", (JANE,))]
    assert spans(m.hints) == [("Mark", "common-word", (MARK,))]


# --- adjacent hits of one person merge into one span (step 6's known limitation) ------------

@pytest.mark.parametrize("text, merged, reason", [
    ("Muhammad Haddad called.", "Muhammad Haddad", "exact"),     # a spelling + the family name
    ("Mohamed Haddad called.", "Mohamed Haddad", "fuzzy"),       # a fuzzy hit + the family name
    ("Muhammad  Hadad called.", "Muhammad  Hadad", "fuzzy"),
])
def test_adjacent_hits_of_one_person_merge(on_shift, text, merged, reason):
    m = match(text, on_shift, NO_WORDS)
    assert spans(m.replaced) == [(merged, reason, (MOHAMMAD,))]


def test_a_shared_name_next_to_one_persons_name_merges_to_that_person():
    a = Person(id=51, familyname="Kowalski", givenname="Anneliese")
    b = Person(id=52, familyname="Brandt", givenname="Anneliese")
    m = match("Anneliese Kowalsky left.", variants([a, b], NO_WORDS), NO_WORDS)
    assert spans(m.replaced) == [("Anneliese Kowalsky", "fuzzy", (51,))]


@pytest.mark.parametrize("text", [
    "Mohammad, Haddad",        # punctuation between: two hits
    "Mohammad Pieter",         # two people
    "Mohammad mhaddad",        # a login is never merged
])
def test_hits_that_do_not_merge(on_shift, text):
    assert len(match(text, on_shift, NO_WORDS).replaced) == 2
