"""Step 1 (Types): the shared types of Pass 1 and the Anonymized counters (Q8, Q10)."""
import anonymizer


def test_role_directory_is_gone():
    # Q10: the people directory and the shift list (steps 2 and 3) replace it.
    assert not hasattr(anonymizer, "RoleDirectory")
