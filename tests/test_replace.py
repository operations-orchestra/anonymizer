"""Step 8 (Replacement and fields): rewriting text, fields and the author.

Synthetic people only: the ones in ``fixtures/people.example.yaml`` and its overlay, or built
here. Roles are given as ``on_shift`` would return them. The word list is passed in.
"""
import pytest

from adapters.base import RawRecord

from anonymizer.matcher import Matches, match
from anonymizer.people import Person, YamlPeopleDirectory
from anonymizer.replace import author_role, pass1, pass2, rewrite_fields, strip_author
from anonymizer.types import Span
from anonymizer.variants import variants

NO_WORDS = frozenset()
JANE, LI_HUA, MOHAMMAD, PIETER, MARK = 123456, 234567, 345678, 456789, 567890
ROLES = {JANE: ("HCAL DOC",), LI_HUA: ("DQM shifter",), MOHAMMAD: ("DQM shifter", "DCS shifter"),
         PIETER: ("Shift leader",), MARK: ("Tracker DOC",)}


def keep(hint):
    """A referee that leaves every hint it is asked about (``word``)."""
    return "word"


@pytest.fixture(scope="module")
def directory(fixture_path):
    return YamlPeopleDirectory(fixture_path("people.example.yaml"),
                               fixture_path("people.overlay.example.yaml"))


@pytest.fixture(scope="module")
def on_shift(directory):
    return variants([directory.get(i) for i in ROLES], NO_WORDS)


def run(text, vs, words=NO_WORDS, roles=ROLES):
    return pass1(text, match(text, vs, words), roles)


# --- box 1: Pass 1 applies its spans to the original text; hints are mapped into the result ---

def test_names_become_roles(on_shift):
    r = run("Called Jane Doe and Li Hua Yu about HBP02.", on_shift)
    assert r.text == "Called [HCAL DOC] and [DQM shifter] about HBP02."
    assert [s.text for s in r.replaced] == ["Jane Doe", "Li Hua Yu"]


def test_replaced_spans_keep_their_original_offsets(on_shift):
    text = "Jane Doe, then Li Hua Yu."
    r = run(text, on_shift)
    assert [text[s.start:s.end] for s in r.replaced] == ["Jane Doe", "Li Hua Yu"]


def test_hints_are_mapped_into_the_rewritten_text(directory):
    words = frozenset({"mark"})
    vs = variants([directory.get(JANE), directory.get(MARK)], words)
    r = run("Jane Doe paged. Mark the run bad, said Mohammad.", vs, words)
    assert r.text == "[HCAL DOC] paged. Mark the run bad, said Mohammad."
    (h,) = r.hints
    assert (h.text, h.reason) == ("Mark", "common-word")
    assert r.text[h.start:h.end] == "Mark"


def test_offsets_after_several_replacements_of_different_lengths(on_shift):
    text = "Straße ﬁx: Mo, then Li Hua Yu, then Pieter van der Berg; next, Jane."
    vs = on_shift
    m = match(text, vs, NO_WORDS)
    # a hint placed by hand after all the replacements: "next"
    at = text.index("next")
    hint = Span(at, at + 4, "next", "name", "model")
    r = pass1(text, Matches(m.replaced, (hint,)), ROLES)
    assert r.text == ("Straße ﬁx: [DQM shifter/DCS shifter], then [DQM shifter], "
                      "then [Shift leader]; next, [HCAL DOC].")
    (h,) = r.hints
    assert r.text[h.start:h.end] == "next"


def test_no_matches_leave_the_text_unchanged(on_shift):
    r = run("HB occupancy fine.", on_shift)
    assert (r.text, r.replaced, r.hints) == ("HB occupancy fine.", (), ())


# --- box 2: Pass 2's spans are applied to the rewritten text ---------------------------------

def model_span(text, sub, kind="name", ids=(), nth=0):
    at = -1
    for _ in range(nth + 1):
        at = text.index(sub, at + 1)
    return Span(at, at + len(sub), sub, kind, "model", ids)


def test_pass2_spans_index_the_rewritten_text(on_shift):
    r = run("Jane Doe met Ola Nordmann and Kari at P5.", on_shift)
    assert r.text == "[HCAL DOC] met Ola Nordmann and Kari at P5."
    text, applied = pass2(r, [model_span(r.text, "Ola Nordmann"), model_span(r.text, "Kari")], ROLES, judge=keep)
    assert text == "[HCAL DOC] met [person] and [person] at P5."
    assert [s.text for s in applied] == ["Ola Nordmann", "Kari"]


def test_a_pass2_span_linked_to_someone_on_shift_gets_their_role(on_shift):
    r = run("Asked Mr. H. about it.", on_shift)
    text, _ = pass2(r, [model_span(r.text, "Mr. H.", ids=(MOHAMMAD,))], ROLES, judge=keep)
    assert text == "Asked [DQM shifter/DCS shifter] about it."


def test_overlapping_pass2_spans_merge(on_shift):
    r = run("Ola Nordmann called.", on_shift)
    spans = [model_span(r.text, "Ola Nordmann"), model_span(r.text, "Nordmann called")]
    text, applied = pass2(r, spans, ROLES, judge=keep)
    assert text == "[person]."
    assert [s.text for s in applied] == ["Ola Nordmann called"]


def test_a_pass2_span_that_does_not_fit_the_text_is_refused(on_shift):
    r = run("Ola Nordmann called.", on_shift)
    with pytest.raises(ValueError):
        pass2(r, [Span(0, 3, "Kar", "name", "model")], ROLES, judge=keep)
    with pytest.raises(ValueError):
        pass2(r, [Span(15, 30, "x" * 15, "name", "model")], ROLES, judge=keep)


def test_no_pass2_spans_leave_the_text_unchanged(on_shift):
    r = run("Jane Doe called.", on_shift)
    assert pass2(r, [], ROLES, judge=keep) == ("[HCAL DOC] called.", ())


# --- box 3: tokens [role], [r1/r2], [role]'s, [person], [email] ------------------------------

@pytest.mark.parametrize("text, out", [
    ("Asked Jane Doe.", "Asked [HCAL DOC]."),
    ("Asked Mohammad.", "Asked [DQM shifter/DCS shifter]."),
    ("Asked Jane's crew.", "Asked [HCAL DOC]'s crew."),
    ("Asked Jane’s crew.", "Asked [HCAL DOC]’s crew."),
    ("Asked Mark Ellis' crew.", "Asked [Tracker DOC]'s crew."),
    ("cc jdoe@example.org, ops@lists.example.net", "cc [email], [email]"),
    ("Jane's mail jdoe@example.org's inbox", "[HCAL DOC]'s mail [email]'s inbox"),
])
def test_tokens(on_shift, text, out):
    assert run(text, on_shift).text == out


def test_a_person_with_no_role_on_shift_is_person(on_shift):
    roles = {i: r for i, r in ROLES.items() if i != JANE}
    assert run("Asked Jane Doe.", on_shift, roles=roles).text == "Asked [person]."


def test_pass2_writes_the_same_tokens(on_shift):
    r = run("Ola's plot, sent by ola at example dot org.", on_shift)   # no address for the regex
    spans = [model_span(r.text, "Ola"), model_span(r.text, "ola at example dot org", kind="email")]
    text, _ = pass2(r, spans, ROLES, judge=keep)
    assert text == "[person]'s plot, sent by [email]."


# --- box 4: every string value in fields, recursively; keys are not scanned -----------------

def test_nested_string_values_are_rewritten(on_shift):
    fields = {
        "Jane Doe": "signed by Jane Doe",                       # the key stays as it is
        "crew": ["Li Hua Yu", {"oncall": "Mo", "pager": 4711}],
        "pair": ("Pieter van der Berg", None, 3.5, True),
        "empty": {},
    }
    out = rewrite_fields(fields, lambda t: run(t, on_shift).text)
    assert out == {
        "Jane Doe": "signed by [HCAL DOC]",
        "crew": ["[DQM shifter]", {"oncall": "[DQM shifter/DCS shifter]", "pager": 4711}],
        "pair": ("[Shift leader]", None, 3.5, True),
        "empty": {},
    }


def test_the_fields_are_not_changed_in_place(on_shift):
    fields = {"crew": ["Jane Doe"]}
    rewrite_fields(fields, lambda t: run(t, on_shift).text)
    assert fields == {"crew": ["Jane Doe"]}


# --- box 5: author → None, with author_role from on_shift(t_recorded) ------------------------

@pytest.mark.parametrize("author, role", [
    ("Jane Doe", "HCAL DOC"),
    ("  doe, jane ", "HCAL DOC"),                     # folded and stripped
    ("mhaddad", "DQM shifter/DCS shifter"),           # a login; several roles joined (Q21)
    ("jdoe@example.org", "HCAL DOC"),                  # an e-mail
    ("Yu", "DQM shifter"),                             # a short name, as the directory writes it
])
def test_the_author_role(on_shift, author, role):
    assert author_role(author, ROLES, on_shift) == role


@pytest.mark.parametrize("author", [None, "", "Ola Nordmann", "Jane Doe and Mo", "Hadad", "yu"])
def test_an_author_that_is_no_one_on_shift_has_no_role(on_shift, author):
    # Unknown, two people, a misspelling (no fuzzy matching here), a short name in the wrong case.
    assert author_role(author, ROLES, on_shift) is None


def test_an_author_not_on_shift_has_no_role(on_shift):
    roles = {i: r for i, r in ROLES.items() if i != JANE}
    assert author_role("Jane Doe", roles, on_shift) is None


def test_a_common_word_author_is_still_the_person(directory):
    words = frozenset({"mark"})
    vs = variants([directory.get(MARK)], words)
    assert author_role("Mark", ROLES, vs) == "Tracker DOC"


def test_a_shared_name_author_gets_the_shared_roles(directory):
    jane2 = Person(id=31, familyname="Ito", givenname="Jane")
    vs = variants([directory.get(JANE), jane2], NO_WORDS)
    assert author_role("Jane", {JANE: ("HCAL DOC", "DQM shifter"), 31: ("DQM shifter",)}, vs) == "DQM shifter"
    assert author_role("Jane", {JANE: ("HCAL DOC",), 31: ("DQM shifter",)}, vs) is None


def test_strip_author(on_shift):
    rec = RawRecord(source="elog", native_id="4711", t_event=10, t_recorded=20,
                    text="HB fine.", author="Jane Doe", fields={"k": "v"})
    out, role = strip_author(rec, ROLES, on_shift)
    assert role == "HCAL DOC"
    assert out.author is None
    assert (out.text, out.fields, out.native_id) == ("HB fine.", {"k": "v"}, "4711")
    assert rec.author == "Jane Doe"


# --- box 6: offsets after several replacements, end to end -----------------------------------

def test_offsets_through_both_passes(directory):
    words = frozenset({"mark"})
    vs = variants([directory.get(i) for i in ROLES], words)
    text = ("Mark checked. Jane’s plot (jdoe@example.org) shows Ellis' HV; "
            "Kari said Mohamed's fix works.\nMark: ok, cc Li Hua Yu.")
    r = run(text, vs, words)
    assert r.text == ("Mark checked. [HCAL DOC]’s plot ([email]) shows [Tracker DOC]'s HV; "
                      "Kari said [DQM shifter/DCS shifter]'s fix works.\nMark: ok, cc [DQM shifter].")
    assert [(h.text, h.reason) for h in r.hints] == [("Mark", "common-word"), ("Mark", "common-word")]
    for h in r.hints:
        assert r.text[h.start:h.end] == h.text
    # Pass 2 decides both Marks are the person, and finds Kari.
    found = [Span(h.start, h.end, h.text, "name", "model", h.person_ids) for h in r.hints]
    found.append(model_span(r.text, "Kari"))
    final, applied = pass2(r, found, ROLES, judge=keep)
    assert final == ("[Tracker DOC] checked. [HCAL DOC]’s plot ([email]) shows [Tracker DOC]'s HV; "
                     "[person] said [DQM shifter/DCS shifter]'s fix works.\n[Tracker DOC]: ok, cc [DQM shifter].")
    assert len(applied) == 3


# --- step 10: offsets in the rewritten text, mapped back to the original ---

def test_to_original_maps_around_and_over_tokens(on_shift):
    from anonymizer.replace import pass1_edits, to_original
    text = "Jane Doe's run, then Li Hua Yu."
    r = run(text, on_shift)
    assert r.text == "[HCAL DOC]'s run, then [DQM shifter]."
    edits = pass1_edits(text, r.replaced, ROLES)
    def back(sub):
        i = r.text.index(sub)
        a, b = to_original(edits, i, i + len(sub))
        return text[a:b]
    assert back("run") == "run"
    assert back(".") == "."
    assert back("then [DQM") == "then Li Hua Yu"
    assert back("DOC]'s run") == "Jane Doe's run"
    assert back("[HCAL DOC]'s") == "Jane Doe's"


# --- known Pass 1 limits: given names that are also English words (to address in Pass 2) ----
# These pin today's Pass 1 behaviour, wrong parts included, so a change to it is seen. The word
# list is passed in, as elsewhere here: "mark"/"marked" and "will"/"willed" are in it, "victor"
# is not (the tracked lists hold it in name_words.txt since step 24; see the slides' rows below).

MARK_I = Person(id=61, familyname="Illaria", givenname="Mark")
VICTOR = Person(id=62, familyname="Knuteson", givenname="Victor")
WILL_W = Person(id=63, familyname="Williamson", givenname="Will")
WORDS = frozenset({"mark", "marked", "will", "willed"})


def alone(person, text, words=WORDS):
    """Pass 1 with ``person`` alone on shift as Shift leader."""
    return run(text, variants([person], words), words, roles={person.id: ("Shift leader",)})


def test_a_capitalised_common_word_used_as_a_product_name_is_left_as_a_word():
    # Step 24 (Q60 b): "Mark 1" is a product name, neither replaced nor a hint; the person at
    # the sentence start is a hint, for the referee.
    r = alone(MARK_I, "Mark marked the Mark 1 prototype as failed.")
    assert r.text == "Mark marked the Mark 1 prototype as failed."
    assert r.replaced == ()
    assert [(h.text, h.reason, h.start) for h in r.hints] == [("Mark", "common-word", 0)]


def test_a_given_name_missing_from_the_word_list_is_replaced_in_lower_case():
    # Over-redaction: "victor" is not a listed common word, so the noun is matched as the name.
    r = alone(VICTOR, "Victor tested two cases, the victor was Case A")
    assert r.text == "[Shift leader] tested two cases, the [Shift leader] was Case A"
    assert [(s.text, s.reason) for s in r.replaced] == [("Victor", "exact"), ("victor", "exact")]
    assert r.hints == ()


def test_a_given_name_missing_from_the_word_list_is_replaced_at_a_sentence_start():
    # The second "Victor" likely means the winner; with no word-list entry it is replaced, no hint.
    r = alone(VICTOR, "Victor tested two cases. Victor was Case A")
    assert r.text == "[Shift leader] tested two cases. [Shift leader] was Case A"
    assert r.hints == ()


def test_listing_the_word_turns_the_sentence_start_and_the_noun_into_hints():
    words = WORDS | {"victor"}
    a = alone(VICTOR, "Victor tested two cases, the victor was Case A", words)
    assert a.text == "Victor tested two cases, the victor was Case A"
    # Since step 24 (Q60 a) the lower-case noun is a hint too: the referee decides it.
    assert [(h.text, h.reason) for h in a.hints] == [("Victor", "common-word"), ("victor", "ambiguous-word")]
    b = alone(VICTOR, "Victor tested two cases. Victor was Case A", words)
    assert b.text == "Victor tested two cases. Victor was Case A"
    assert [h.text for h in b.hints] == ["Victor", "Victor"]
    assert alone(VICTOR, "Asked Victor about it.", words).text == "Asked [Shift leader] about it."


def test_a_common_word_name_at_every_sentence_start_is_left_to_pass_2():
    # Correct for Pass 1, but with no Pass 2 decision both Wills reach the record as written.
    text = ("Will willed the rack to win and somehow it worked on the second pass. "
            "Will will record the result.")
    r = alone(WILL_W, text)
    assert r.text == text and r.replaced == ()
    assert [(h.text, h.reason) for h in r.hints] == [("Will", "common-word"), ("Will", "common-word"),
                                                     ("will", "ambiguous-word")]  # step 24 (Q60 a)


# --- step 16, box 1: model spans are clipped to the text outside Pass 1's tokens (Q38) ---------

def test_token_stretches_index_the_rewritten_text(on_shift):
    from anonymizer.replace import pass1_edits, token_stretches
    text = "Jane Doe's run, then Li Hua Yu."
    r = run(text, on_shift)
    stretches = token_stretches(pass1_edits(text, r.replaced, ROLES))
    assert [r.text[a:b] for a, b in stretches] == ["[HCAL DOC]'s", "[DQM shifter]"]


# --- step 24: the slides' rows, with the tracked word lists (Q60) -----------------------------
# ``words=None`` uses the tracked lists, so "victor" comes from name_words.txt. Pass 2 runs with
# no finder spans and a stub referee that reads the word before the hint: after "the", a word.

def _by_article(r):
    def judge(hint):
        return "word" if r.text[:hint.start].rstrip().lower().endswith("the") else "person"
    return judge


def both_passes(person, text):
    r = alone(person, text, None)
    out, _ = pass2(r, [], {person.id: ("Shift leader",)}, judge=_by_article(r))
    return r, out


@pytest.mark.parametrize("person, text, hinted, final", [
    (MARK_I, "Mark marked the Mark 1 prototype",
     ["Mark"], "[Shift leader] marked the Mark 1 prototype"),
    (VICTOR, "Victor tested two cases, the victor was Case A",
     ["Victor", "victor"], "[Shift leader] tested two cases, the victor was Case A"),
    (VICTOR, "Victor tested two cases. Victor was Case A",       # the second one is ambiguous (Q60 c)
     ["Victor", "Victor"], "[Shift leader] tested two cases. [Shift leader] was Case A"),
    (VICTOR, "The run was bad, so we asked victor about it.",
     ["victor"], "The run was bad, so we asked [Shift leader] about it."),
    (VICTOR, "Ana was the victor of the bet.",
     ["victor"], "Ana was the victor of the bet."),
])
def test_the_slides_rows_with_the_tracked_lists(person, text, hinted, final):
    r, out = both_passes(person, text)
    assert r.text == text and r.replaced == ()
    assert [h.text for h in r.hints] == hinted
    assert out == final


def test_mark_elils_is_replaced_whole_by_pass_1_with_the_tracked_lists():
    mark_ellis = Person(id=64, familyname="Ellis", givenname="Mark")
    r, out = both_passes(mark_ellis, "Mark Elils confirmed.")
    assert r.text == out == "[Shift leader] confirmed."
    assert r.hints == ()


def run_with_tokens(text, vs, roles=ROLES):
    from anonymizer.replace import pass1_edits, token_stretches
    r = run(text, vs, roles=roles)
    return r, token_stretches(pass1_edits(text, r.replaced, roles))


def test_a_span_over_a_token_is_cut_back_to_the_text_outside_it(directory):
    # Mark is not on shift; Pieter van der Berg is the shift leader.
    r, tokens = run_with_tokens("Mark Pieter van der Berg called.", variants([directory.get(PIETER)], NO_WORDS))
    assert r.text == "Mark [Shift leader] called."
    text, applied = pass2(r, [model_span(r.text, "Mark [Shift leader]")], ROLES, tokens, judge=keep)
    assert text == "[person] [Shift leader] called."
    assert [s.text for s in applied] == ["Mark"]


def test_a_span_inside_a_token_is_dropped(on_shift):
    r, tokens = run_with_tokens("Jane Doe called.", on_shift)
    text, applied = pass2(r, [model_span(r.text, "HCAL DOC")], ROLES, tokens, judge=keep)
    assert (text, applied) == ("[HCAL DOC] called.", ())


def test_a_span_covering_a_token_keeps_both_sides(on_shift):
    r, tokens = run_with_tokens("Ola Jane Doe Nordmann called.", on_shift)
    assert r.text == "Ola [HCAL DOC] Nordmann called."
    text, applied = pass2(r, [model_span(r.text, "Ola [HCAL DOC] Nordmann")], ROLES, tokens, judge=keep)
    assert text == "[person] [HCAL DOC] [person] called."
    assert [s.text for s in applied] == ["Ola", "Nordmann"]


def test_a_span_with_only_punctuation_outside_the_token_is_dropped(on_shift):
    r, tokens = run_with_tokens("(Jane Doe) called.", on_shift)
    text, applied = pass2(r, [model_span(r.text, "([HCAL DOC])")], ROLES, tokens, judge=keep)
    assert (text, applied) == ("([HCAL DOC]) called.", ())


def test_a_span_clear_of_every_token_is_kept_as_found(on_shift):
    r, tokens = run_with_tokens("Jane Doe asked Mr. H. about it.", on_shift)
    text, applied = pass2(r, [model_span(r.text, "Mr. H.")], ROLES, tokens, judge=keep)
    assert text == "[HCAL DOC] asked [person] about it."
    assert [s.text for s in applied] == ["Mr. H."]


# --- step 16, box 2: a hint is resolved only where a model span overlaps it (Q36, Q37) ---------

MARK_HINT = "The tracker tripped. Mark the run bad."   # Mark at a sentence start: a hint


@pytest.fixture
def mark_hint(directory):
    words = frozenset({"mark"})
    r = run(MARK_HINT, variants([directory.get(i) for i in ROLES], words), words)
    assert [(h.text, h.person_ids) for h in r.hints] == [("Mark", (MARK,))]
    return r


def test_a_span_over_a_hint_takes_its_person_and_role(mark_hint):
    r = mark_hint
    text, applied = pass2(r, [model_span(r.text, "Mark")], ROLES, judge=keep)
    assert text == "The tracker tripped. [Tracker DOC] the run bad."
    assert applied[0].person_ids == (MARK,)


def test_a_span_over_part_of_a_hint_covers_the_whole_hint(mark_hint):
    r = mark_hint
    text, applied = pass2(r, [model_span(r.text, "Mar")], ROLES, judge=keep)
    assert text == "The tracker tripped. [Tracker DOC] the run bad."
    assert [s.text for s in applied] == ["Mark"]


def test_a_hint_no_span_overlaps_is_left_when_the_referee_says_word(mark_hint):
    r = mark_hint
    text, applied = pass2(r, [model_span(r.text, "tracker")], ROLES, judge=keep)
    assert text == "The [person] tripped. Mark the run bad."
    assert applied[0].person_ids == ()


def test_a_span_over_hints_of_two_people_gets_their_shared_roles():
    from anonymizer.types import Pass1Result
    text = "Ask Mo Li today."
    hints = (Span(4, 6, "Mo", "name", "short", (MOHAMMAD,)), Span(7, 9, "Li", "name", "short", (LI_HUA,)))
    r = Pass1Result(text, (), hints)
    out, applied = pass2(r, [model_span(text, "Mo Li")], ROLES, judge=keep)
    assert out == "Ask [DQM shifter] today."
    assert applied[0].person_ids == (LI_HUA, MOHAMMAD)


# --- step 20, box 2: every hint no finder span confirms goes to the referee (Q56) ---

class Judge:
    """Answers ``verdict`` and keeps every hint it was asked about."""

    def __init__(self, verdict):
        self.verdict, self.asked = verdict, []

    def __call__(self, hint):
        self.asked.append(hint)
        return self.verdict


def test_a_hint_the_referee_calls_a_person_gets_the_role(mark_hint):
    r, judge = mark_hint, Judge("person")
    text, applied = pass2(r, [], ROLES, judge=judge)
    assert text == "The tracker tripped. [Tracker DOC] the run bad."
    assert [(s.text, s.person_ids) for s in applied] == [("Mark", (MARK,))]
    assert judge.asked == list(r.hints)                       # the hint itself, with its candidate's id


def test_a_hint_the_referee_calls_a_word_is_left(mark_hint):
    r, judge = mark_hint, Judge("word")
    text, applied = pass2(r, [], ROLES, judge=judge)
    assert (text, applied) == (MARK_HINT, ())
    assert judge.asked == list(r.hints)


def test_a_hint_under_a_finder_span_is_never_sent_to_the_referee(mark_hint):
    r, judge = mark_hint, Judge("word")
    text, _ = pass2(r, [model_span(r.text, "Mar")], ROLES, judge=judge)
    assert text == "The tracker tripped. [Tracker DOC] the run bad."   # resolved as before (Q37)
    assert judge.asked == []


def test_a_finder_span_elsewhere_does_not_confirm_the_hint(mark_hint):
    r, judge = mark_hint, Judge("person")
    text, applied = pass2(r, [model_span(r.text, "tracker")], ROLES, judge=judge)
    assert text == "The [person] tripped. [Tracker DOC] the run bad."
    assert [s.text for s in applied] == ["tracker", "Mark"]
    assert [h.text for h in judge.asked] == ["Mark"]


def test_a_finder_span_clipped_away_confirms_nothing():
    from anonymizer.types import Pass1Result
    text = "[HCAL DOC] and Mark agreed."
    hint = Span(15, 19, "Mark", "name", "common-word", (MARK,))
    r = Pass1Result(text, (), (hint,))
    judge = Judge("word")
    out, applied = pass2(r, [model_span(text, "HCAL DOC")], ROLES, [(0, 10)], judge=judge)
    assert (out, applied) == (text, ())                       # the span lay inside a token (Q38)
    assert judge.asked == [hint]


def test_each_of_several_hints_is_asked_once():
    from anonymizer.types import Pass1Result
    text = "Mark: ok. Mark the run bad."
    hints = (Span(0, 4, "Mark", "name", "common-word", (MARK,)), Span(10, 14, "Mark", "name", "common-word", (MARK,)))
    verdicts = iter(["person", "word"])
    asked = []

    def judge(h):
        asked.append(h)
        return next(verdicts)

    out, applied = pass2(Pass1Result(text, (), hints), [], ROLES, judge=judge)
    assert out == "[Tracker DOC]: ok. Mark the run bad."
    assert asked == list(hints)


def test_the_referee_is_a_required_setting_of_pass2(mark_hint):
    with pytest.raises(TypeError, match="judge"):
        pass2(mark_hint, [], ROLES)
