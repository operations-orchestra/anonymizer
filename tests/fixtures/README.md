# Test fixtures: synthetic only

Every file here is invented for the tests. Never copy a real shift list, people
directory, overlay or audit sample into this folder: the names `people.yaml`,
`people.overlay.yaml`, `shiftlist/` and `audit/` are refused by `fixture_path()`
in `../conftest.py`, and git-ignored in this repository.
