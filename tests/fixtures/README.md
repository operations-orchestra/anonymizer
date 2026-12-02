# Test fixtures: synthetic only

Every file here is invented for the tests. Never copy a real shift list, people
directory, on-call list, overlay or audit sample into this folder: the names `people.yaml`,
`people.overlay.yaml`, `shiftlist/`, `oncall/` and `audit/` are refused by `fixture_path()`
in `../conftest.py`, and git-ignored in this repository.

## Files

| File | What it is |
|---|---|
| `people.example.yaml` | A synthetic people directory: six invented people (Ingrid Solberg is on call but never on shift), addresses on `example.org`. The format of the real `people.yaml`: each integer directory id maps to `familyname` and `givenname` (required), `emails` and `logins` (optional). |
| `people.overlay.example.yaml` | A synthetic overlay for it: `nicknames`, `spellings` and `aliases`, keyed by the same ids. The format of the real, git-ignored `people.overlay.yaml`. |
| `shiftlist.example/` | A synthetic shift list: one file per shift, in the format of the real, git-ignored `$ORCHESTRA_SHIFTLIST` folder (`start`, `end`, local `timezone`, a `crew` of postings with `roles` and `people` by directory id). Two shifts on 2040-03-01 overlap for an hour (a hand-over), then nobody is on shift until 2040-03-02 07:00 (a gap). Li Hua Yu holds a different role on each day. |
| `oncall.example/` | A synthetic on-call list: one file per on-call week, in the shift-file format, in the format of the real, git-ignored `$ORCHESTRA_ONCALL` folder (anonymizer dev-plan Q23). Role names end in `on-call` by convention (Q25). Ingrid Solberg is `HCAL on-call` for the week of 2040-02-27, which covers every shift in `shiftlist.example/`; Pieter van der Berg takes over at 2040-03-05 09:00 (a hand-over at the week boundary); nobody is on call in the week of 2040-03-12 (a gap). The last week crosses the change to summer time (2040-03-25), so it is an hour short in UTC. |
