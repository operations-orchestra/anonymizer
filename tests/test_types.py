"""Step 1 (Types): the shared types of Pass 1 and the Anonymized counters (Q8, Q10)."""
import ast
import dataclasses
import inspect
import re

import pytest

import anonymizer
import record
import record.anonymized
from anonymizer.types import KINDS, REASONS, Pass1Result, Span


def test_role_directory_is_gone():
    # Q10: the people directory and the shift list (steps 2 and 3) replace it.
    assert not hasattr(anonymizer, "RoleDirectory")


# --- Span (Q8) ---------------------------------------------------------------------------

TEXT = "Called Jane D. about HBP02."


def _span(**kw):
    args = dict(start=7, end=14, text="Jane D.", kind="name", reason="exact", person_ids=(123456,))
    args.update(kw)
    return Span(**args)


def test_span_fields_in_q8_order():
    assert [f.name for f in dataclasses.fields(Span)] == ["start", "end", "text", "kind", "reason", "person_ids"]


def test_span_is_frozen_and_hashable():
    s = _span()
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.start = 0
    assert {s, _span()} == {s}


def test_span_indexes_the_original_text():
    s = _span()
    assert TEXT[s.start:s.end] == s.text


def test_span_kinds_and_reasons():
    assert KINDS == frozenset({"name", "initials", "email", "login", "phone"})
    assert {"exact", "fuzzy", "ambiguous-word", "short", "shared-name"} <= REASONS


@pytest.mark.parametrize("kind", ["person", "", "NAME"])
def test_span_rejects_unknown_kind(kind):
    with pytest.raises(ValueError, match="kind"):
        _span(kind=kind)


def test_span_rejects_unknown_reason():
    with pytest.raises(ValueError, match="reason"):
        _span(reason="guess")


@pytest.mark.parametrize("start,end", [(-1, 6), (7, 7), (9, 7), (7, 13)])
def test_span_rejects_bad_offsets(start, end):
    with pytest.raises(ValueError, match="offsets"):
        _span(start=start, end=end)


def test_span_person_ids_become_a_tuple():
    assert _span(person_ids=[123456, 234567]).person_ids == (123456, 234567)


def test_span_without_person_is_allowed():
    # Pass 2 spans and [email] hits are not linked to anyone.
    assert _span(kind="email", reason="exact", person_ids=()).person_ids == ()


# --- Pass1Result (Q8) --------------------------------------------------------------------


def test_pass1_result_fields_in_q8_order():
    assert [f.name for f in dataclasses.fields(Pass1Result)] == ["text", "replaced", "hints"]


def test_pass1_result_is_frozen_and_holds_tuples():
    r = Pass1Result(text="Called [HCAL DOC] about HBP02.", replaced=[_span()], hints=[])
    assert r.replaced == (_span(),) and r.hints == ()
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.text = ""


def test_pass1_result_rejects_non_spans():
    with pytest.raises(TypeError, match="Span"):
        Pass1Result(text="", replaced=[(7, 14)], hints=())


def test_types_are_exported_from_the_package():
    assert anonymizer.Span is Span and anonymizer.Pass1Result is Pass1Result


# --- Anonymized counters (Q10) -----------------------------------------------------------



def _field_notes() -> dict[str, str]:
    """The trailing comment of each Anonymized field: the note the example-device viewer shows."""
    src = inspect.getsource(record.anonymized)
    lines = src.splitlines()
    cls = next(n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "Anonymized")
    return {st.target.id: lines[st.lineno - 1].split("#", 1)[1].strip()
            for st in cls.body if isinstance(st, ast.AnnAssign)}


def test_anonymized_counter_notes_follow_q10():
    notes = _field_notes()
    assert "role token" in notes["replaced"]
    assert "[person]" in notes["removed"] and "[email]" in notes["removed"]
    assert "0 until Pass 2" in notes["found_by_model"]


def test_anonymized_docstring_names_the_tokens():
    doc = inspect.getdoc(record.Anonymized)
    for token in ("[<role>]", "[person]", "[email]"):
        assert token in doc


# --- EXAMPLE matches the replacement tokens -----------------------------------------------


TOKEN = re.compile(r"\[([^\]]+)\]")


def _call_kwargs(src: str) -> dict:
    call = ast.parse(src, mode="eval").body
    return {kw.arg: ast.literal_eval(kw.value) for kw in call.keywords}


def test_example_counts_match_its_tokens():
    out = _call_kwargs(anonymizer.EXAMPLE["output"])
    tokens = TOKEN.findall(out["text"])
    roles = [t for t in tokens if t not in ("person", "email")]
    assert out["replaced"] == len(roles)
    assert out["removed"] == len(tokens) - len(roles)
    assert out["found_by_model"] == 0          # Q10: no Pass 2 yet


def test_example_author_role_is_the_role_of_their_own_name():
    # The author named in the text is the same person on shift: one role, written the same way.
    inp = _call_kwargs(anonymizer.EXAMPLE["input"])
    out = _call_kwargs(anonymizer.EXAMPLE["output"])
    assert inp["author"].split()[0] in inp["text"]
    assert f"[{out['author_role']}]" in out["text"]


def test_example_output_keeps_no_address():
    inp = _call_kwargs(anonymizer.EXAMPLE["input"])
    out = _call_kwargs(anonymizer.EXAMPLE["output"])
    assert "@" in inp["text"] and "@" not in out["text"] and "[email]" in out["text"]


# --- Pass 2 reads the rewritten text (Q22) ------------------------------------------------


def test_pass1_hints_index_the_rewritten_text():
    text = "Called [HCAL DOC] about it. Mark the run bad."
    hint = Span(start=28, end=32, text="Mark", kind="name", reason="common-word", person_ids=(567890,))
    assert Pass1Result(text=text, replaced=[_span()], hints=[hint]).hints == (hint,)


def test_pass1_rejects_a_hint_that_does_not_fit_the_rewritten_text():
    # The same hint at its offset in the original "Called Jane D. about it. Mark the run bad."
    hint = Span(start=25, end=29, text="Mark", kind="name", reason="common-word")
    with pytest.raises(ValueError, match="rewritten text"):
        Pass1Result(text="Called [HCAL DOC] about it. Mark the run bad.", replaced=[], hints=[hint])


@pytest.mark.parametrize("bad", [("123456",), (1.0,), (True,)])
def test_span_person_ids_are_directory_ids(bad):
    # Person.id and Variant.person_id are ints; a span holds the same ids.
    with pytest.raises(TypeError):
        _span(person_ids=bad)
