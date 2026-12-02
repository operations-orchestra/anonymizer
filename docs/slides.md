---
marp: true
theme: default
paginate: true
size: 16:9
title: The Operations Orchestra anonymizer
style: |
  section { font-size: 26px; }
  section h1 { font-size: 44px; }
  section h2 { font-size: 34px; margin-bottom: 0.3em; }
  code { white-space: pre-wrap; word-break: break-word; }
  pre code { font-size: 20px; }
  section.cases { font-size: 18px; padding: 36px 48px; justify-content: flex-start; }
  section.cases h2 { font-size: 28px; }
  section.cases p.ctx { font-size: 15px; color: #555; margin: 0 0 0.5em 0; }
  section.cases table { display: table; table-layout: fixed; width: 100%; border-collapse: collapse; }
  section.cases th:nth-child(1), section.cases td:nth-child(1) { width: 4%; text-align: center; font-size: 22px; }
  section.cases th:nth-child(2), section.cases td:nth-child(2) { width: 37%; }
  section.cases th:nth-child(3), section.cases td:nth-child(3) { width: 37%; }
  section.cases th:nth-child(4), section.cases td:nth-child(4) { width: 22%; }
  section.score { font-size: 19px; padding: 36px 48px; justify-content: flex-start; }
  section.score h2 { font-size: 28px; }
  section.score table { display: table; width: 62%; font-size: 17px; }
  section.score td, section.score th { padding: 2px 12px; text-align: center; }
  section.score p { margin: 0.5em 0 0 0; }
  section.score td:first-child, section.score th:first-child { text-align: left; }
  section.cases td, section.cases th { padding: 5px 8px; vertical-align: top; }
  section.cases code { font-size: 16px; }
  section.tokens td:nth-child(2) code { white-space: nowrap; }
  section.yaml { font-size: 20px; padding: 36px 48px; justify-content: flex-start; }
  section.yaml h1 { font-size: 36px; margin-bottom: 0.2em; }
  section.yaml .cols { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 14px; }
  section.yaml pre { margin: 0.3em 0; }
  section.yaml pre code { font-size: 14px; }
  section.yaml h4 { font-size: 17px; margin: 0.2em 0 0 0; }
  .ok { color: #1a7f37; font-weight: bold; }
  .hint { color: #9a6700; font-weight: bold; }
  .no { color: #57606a; font-weight: bold; }
  .bad { color: #cf222e; font-weight: bold; }
---

# The Operations Orchestra anonymizer

Names out, roles in: how shift-log records are anonymized before any hosted model sees them

---

# Introduction

* Goal: use human-generated operations records to correlate and perform root-cause analysis on detector incidents. 
* Use case: AI assistant for shifters and experts. Suggest possible solutions and guess at root-cause analysis for incidents. 


---

# Installation

Clone the sibling repositories side by side; the environment lives in `example-device`.

```bash
mkdir operations-orchestra && cd operations-orchestra
for r in aggregator anonymizer example-device orchestrator sparsifier summarizer utils; do
    git clone git@github.com:operations-orchestra/$r.git
done
```

```bash
cd example-device
pixi install          # Python 3.11, pytest, PyYAML, rapidfuzz, from pixi.lock
pixi run test-anon    # = pytest ../anonymizer/tests
```

Expected: every test passes, one is skipped (it needs a real Pass 2 model: `--run-model`).

- Tests use only the synthetic people and shifts in `tests/fixtures/`
- `ORCHESTRA_SHIFTLIST` and `ORCHESTRA_PEOPLE` are cleared before every test
- The same locked environment builds the Docker image

---

# Toy experiment interface

Score the anonymizer on a synthetic record set built by the example device.

```bash
cd operations-orchestra/example-device
F=../anonymizer/tests/fixtures
pixi run orchestra synth --out out \
    --people $F/people.example.yaml --overlay $F/people.overlay.example.yaml
pixi run python -m anonymizer.toy out \
    --people $F/people.example.yaml --overlay $F/people.overlay.example.yaml
```

- `synth` writes raw records with invented names, their shift list, and **marks**: every name it inserted
- `anonymizer.toy` anonymizes every record, draws the audit sample, fills it from the marks and scores it: **recall** and **over-redaction**
- Its report lists each miss and each false positive by name
- Only synthetic `*.example.yaml` people files are accepted

---

# Pass 1: deterministic

The people "declared" on shift are replaced by their roles.

- **Who:** everyone on shift at the event time or the recording time (shift list + people directory)
- **Variants** of each: both name orders, "Family, Given", nicknames, spellings, other scripts, logins, e-mails
- **Matching** on folded text (case, accents, hyphens); short names case-sensitive; typos within 1–2 edits
- **Hints, not replacements**, for uncertain hits: a name that is also a word at a sentence start, a fuzzy hit on a common word, the loser of an overlap
- Any e-mail address is removed, whoever it belongs to

---

# Pass 2: LLM-based

A model redacts what Pass 1 missed.

- Reads **only Pass 1's rewritten text**, with the hints: names Pass 1 replaced never reach it
- Returns spans; the code writes the tokens, so Pass 2 cannot rewrite the text
- **Local or private-network model only**: the anonymizer refuses any other endpoint, so raw text never reaches a hosted API
- If Pass 2 fails or times out, the record is **held back**, never forwarded half anonymized
- The model is not chosen yet (team vote); until then a stub finds nothing

---

<!-- _class: yaml -->

# Shift record format

One YAML file per shift, in the folder `$ORCHESTRA_SHIFTLIST` (never committed). The tests use the synthetic copy in `tests/fixtures/shiftlist.example/`; `orchestra synth` writes the same format.

<div class="cols">
<div>

#### 2040-03-01_morning.yaml

```yaml
start: 2040-03-01T07:00
end:   2040-03-01T15:00
timezone: Europe/Zurich
crew:
  - roles:  [DQM shifter, DCS shifter]
    people: [123456]   # Jane Doe
  - roles:  [HCAL DOC]
    people: [234567]   # Li Hua Yu
```

</div>
<div>

#### 2040-03-01_evening.yaml

```yaml
# starts an hour before the morning
# shift ends: the hand-over
start: 2040-03-01T14:00
end:   2040-03-01T22:00
timezone: Europe/Zurich
crew:
  - roles:  [DQM shifter]
    people: [345678]   # Mohammad Haddad
  - roles:  [Shift leader]
    people: [567890]   # Mark Ellis
```

</div>
<div>

#### 2040-03-02_morning.yaml

```yaml
# nobody on shift 22:00-07:00: the gap
start: 2040-03-02T07:00
end:   2040-03-02T15:00
timezone: Europe/Zurich
crew:
  - roles:  [DQM shifter]
    people: [456789]   # Pieter van der Berg
  - roles:  [Run coordinator]
    people: [234567]   # Li Hua Yu
```

</div>
</div>

<div class="cols">
<div>

#### people.example.yaml (directory)

```yaml
123456:
  familyname: Doe
  givenname: Jane
  emails: [jdoe@example.org]
  logins: [jdoe]
```

</div>
<div>

#### people.overlay.example.yaml

```yaml
123456: {nicknames: [JD]}
234567: {nicknames: [Helen],
         aliases: [余丽华]}
345678: {nicknames: [Mo], spellings:
         [Muhammad, Muhamad, Mohammed]}
```

</div>
<div>

#### How Pass 1 uses them

- Crew ids → people in the directory
- Directory + overlay → name variants
- Crew roles → the `[role]` token
- Real shift list and directory: local, git-ignored

</div>
</div>

---

# To do

- **Experts list (Pass 1).** People with a standing role who are not on shift, declared like shifters. With Ola Nordmann as HCAL PM and Kari Overwood as HCAL DPM:
  `Jane Doe met Ola Nordmann and Kari at P5.`
  today → `[HCAL DOC] met [person] and [person] at P5.` (only once Pass 2 finds them)
  with experts → `[HCAL DOC] met [HCAL PM] and [HCAL DPM] at P5.` (in Pass 1)
- **Pass 2 with language model tools.** A client for the chosen local or private model at `$ORCHESTRA_MODEL_ENDPOINT`: resolve Pass 1's hints, find names not declared, fix the known failures
- **Mask phone numbers (Pass 2)**, as a new token such as `[phone]`

---

<!-- _class: tokens -->

# Replacement tokens

| Who or what | Token | Example |
|---|---|---|
| A person on shift | `[role]` | `Jane Doe` → `[HCAL DOC]` |
| Someone with several roles | `[r1/r2]` | `Mohammad` → `[DQM shifter/DCS shifter]` |
| A shared name: the roles both share, else | `[person]` | two Marks on shift, no common role |
| Anyone not on shift (Pass 2) | `[person]` | `Ola Nordmann` → `[person]` |
| Any e-mail address | `[email]` | `ops@lists.example.net` → `[email]` |
| A possessive | `[token]'s` | `Mark Ellis' crew` → `[Tracker DOC]'s crew` |

The author field is removed; its role is kept as `author_role`.

---

<!-- _class: cases -->

## Examples 1/10 · Whole pipeline

<p class="ctx">Fixtures, 1 March 2040: morning Jane Doe = DQM shifter/DCS shifter, Li Hua Yu = HCAL DOC · evening Mohammad Haddad = DQM shifter, Mark Ellis = Shift leader · nobody overnight</p>

| P1 | Input | Output | What it shows |
|:-:|---|---|---|
| <span class="ok">✓</span> | *morning* · `Called Jane Doe about HBP02; cc lihua.yu@example.org.` (author Jane Doe) | `Called [DQM shifter/DCS shifter] about HBP02; cc [email].` | Name → role, e-mail → `[email]`, author → role |
| <span class="ok">✓</span> | *morning* · field `"Li Hua Yu checked"`, nested `{"by": "jdoe"}`, `run: 7` | `"[HCAL DOC] checked"`, `{"by": "[DQM shifter/DCS shifter]"}`, `7` | Nested fields and logins rewritten; numbers kept |
| <span class="ok">✓</span> | *event morning, recorded evening* · `Jane Doe handed over to Mohammad.` | `[DQM shifter/DCS shifter] handed over to [DQM shifter].` | Text checks both times; author only the recording time |
| <span class="bad">✗</span> | *overnight* · `Jane Doe, jdoe@example.org` | `Jane Doe, [email]` | Nobody on shift: names stay, e-mails always go |
| <span class="no">—</span> | *morning, fake Pass 2* · `Jane Doe and Smith checked HBP02.` | `[DQM shifter/DCS shifter] and [person] checked HBP02.` | Pass 2 sees only Pass 1's rewritten text |
| <span class="no">—</span> | *morning, fake Pass 2* · `ok`, field `{"by": "Smith"}` | field → `[person]` | Pass 2 runs on every field string |

---

<!-- _class: cases -->

## Examples 2/10 · Whole pipeline

<p class="ctx">Same fixtures · 2 March morning: Pieter van der Berg = DQM shifter, Li Hua Yu = Run coordinator</p>

| P1 | Input | Output | What it shows |
|:-:|---|---|---|
| <span class="no">—</span> | *morning, broken Pass 2* · `Jane Doe paged.` | no output: raises `Pass2Unavailable` | A failed Pass 2 holds the record back |
| <span class="bad">✗</span> | *evening* · `The tracker tripped. Mark the run bad.` | unchanged, 1 hint | "Mark" at a sentence start may be the verb: left to Pass 2 |
| <span class="no">—</span> | *evening, Pass 2 says name* · same | `The tracker tripped. [person] the run bad.` | The hint is resolved |
| <span class="ok">✓</span> | *evening* · `Called Mark about the tracker. Mohammad's plots look fine.` | `Called [Shift leader] about the tracker. [DQM shifter]'s plots look fine.` | Possessive kept |
| <span class="ok">✓</span> | *2 March* · `Pieter van der Berg took over from Li Hua Yu.` | `[DQM shifter] took over from [Run coordinator].` | Particles in names; roles change by day |
| <span class="bad">✗</span> | *overnight* · `Jane Doe paged nobody.` | unchanged | Counted as a miss by the audit score |

---

<!-- _class: cases -->

## Examples 3/10 · Writing the tokens (Pass 1)

<p class="ctx">Fixed roles: Jane = HCAL DOC · Li Hua = DQM shifter · Mohammad = DQM shifter/DCS shifter · Pieter = Shift leader · Mark = Tracker DOC</p>

| P1 | Input | Output | What it shows |
|:-:|---|---|---|
| <span class="ok">✓</span> | `Called Jane Doe and Li Hua Yu about HBP02.` | `Called [HCAL DOC] and [DQM shifter] about HBP02.` | Full names → roles |
| <span class="bad">✗</span> | `Jane Doe paged. Mark the run bad, said Mohammad.` (Jane, Mark on shift) | `[HCAL DOC] paged. Mark the run bad, said Mohammad.` | Mark is a hint; Mohammad is off shift |
| <span class="ok">✓</span> | `Straße ﬁx: Mo, then Li Hua Yu, then Pieter van der Berg; next, Jane.` | `Straße ﬁx: [DQM shifter/DCS shifter], then [DQM shifter], then [Shift leader]; next, [HCAL DOC].` | Offsets survive ß, ligatures, tokens of different lengths |
| <span class="ok">✓</span> | `HB occupancy fine.` | unchanged | Nothing to replace |
| <span class="ok">✓</span> | `Asked Jane Doe.` / `Asked Mohammad.` | `Asked [HCAL DOC].` / `Asked [DQM shifter/DCS shifter].` | One role; several roles joined |
| <span class="ok">✓</span> | `Asked Jane Doe.` (Jane not on shift) | `Asked [person].` | Known person, no role now |

---

<!-- _class: cases -->

## Examples 4/10 · Writing the tokens (Pass 1)

<p class="ctx">Fixed roles: Jane = HCAL DOC · Li Hua = DQM shifter · Mohammad = DQM shifter/DCS shifter · Pieter = Shift leader · Mark = Tracker DOC</p>

| P1 | Input | Output | What it shows |
|:-:|---|---|---|
| <span class="ok">✓</span> | `Asked Jane's crew.` / `Asked Jane’s crew.` | `Asked [HCAL DOC]'s crew.` / `Asked [HCAL DOC]’s crew.` | Possessive, either apostrophe |
| <span class="ok">✓</span> | `Asked Mark Ellis' crew.` | `Asked [Tracker DOC]'s crew.` | Bare `'` after s becomes `'s` |
| <span class="ok">✓</span> | `cc jdoe@example.org, ops@lists.example.net` | `cc [email], [email]` | Known and unknown addresses |
| <span class="ok">✓</span> | `Jane's mail jdoe@example.org's inbox` | `[HCAL DOC]'s mail [email]'s inbox` | Possessives on both kinds |
| <span class="ok">✓</span> | field key `"Jane Doe"`, value `"signed by Jane Doe"` | key kept, value `signed by [HCAL DOC]` | Keys are never scanned |
| <span class="ok">✓</span> | author `Jane Doe` · `  doe, jane ` · `mhaddad` · `jdoe@example.org` · `Yu` | role found for each | Author compared whole: folded, login, e-mail |
| <span class="bad">✗</span> | author `Ola Nordmann` · `Jane Doe and Mo` · `Hadad` · `yu` | no role | Unknown, two people, no fuzzy, wrong case. Hadad and yu are Mohammad and Li Hua: role lost |

---

<!-- _class: cases -->

## Examples 5/10 · Pass 2 writes the same tokens

<p class="ctx">Fixed roles as before · Pass 2 spans given by hand, indexing Pass 1's rewritten text</p>

| P1 | Input | Output | What it shows |
|:-:|---|---|---|
| <span class="no">—</span> | `Jane Doe met Ola Nordmann and Kari at P5.` + Pass 2 | `[HCAL DOC] met [person] and [person] at P5.` | People not on shift → `[person]` |
| <span class="no">—</span> | `Asked Mr. H. about it.` + Pass 2 links it to Mohammad | `Asked [DQM shifter/DCS shifter] about it.` | A Pass 2 span with an id gets the role |
| <span class="no">—</span> | `Ola Nordmann called.` + overlapping spans | `[person].` | Overlapping spans merge |
| <span class="no">—</span> | `Ola's plot, sent by ola at example dot org.` + Pass 2 | `[person]'s plot, sent by [email].` | Obfuscated e-mail only Pass 2 can see |
| <span class="bad">✗</span> | `Mark checked. Jane’s plot (jdoe@example.org) shows Ellis' HV; Kari said Mohamed's fix works.\nMark: ok, cc Li Hua Yu.` | Pass 1: `Mark checked. [HCAL DOC]’s plot ([email]) shows [Tracker DOC]'s HV; Kari said [DQM shifter/DCS shifter]'s fix works.\nMark: ok, cc [DQM shifter].` | Pass 2 then turns both Marks into `[Tracker DOC]` and Kari into `[person]` |

---

<!-- _class: cases -->

## Examples 6/10 · Finding names (matcher)

<p class="ctx">Everyone in the synthetic directory on shift · <span class="ok">replaced</span> · <span class="hint">hint</span> for Pass 2 · <span class="no">ignored</span></p>

| P1 | Input | Result | What it shows |
|:-:|---|---|---|
| <span class="ok">✓</span> | `Li Hua Yu called; later Yu Li Hua again.` | <span class="ok">replaced</span> both | Both name orders |
| <span class="ok">✓</span> | `Helen Yu and Doe, Jane checked HBP02.` | <span class="ok">replaced</span> both | Nickname + family name; "Family, Given" |
| <span class="ok">✓</span> | `JANE  DOE, li-hua yu and Piéter van der Berg` | <span class="ok">replaced</span> all three | Case, hyphens, accents, spaces fold away |
| <span class="ok">✓</span> | `Haddadian wrote to Jane Doessel.` | <span class="ok">replaced</span> `Jane` · <span class="no">ignored</span> the rest | Whole words only |
| <span class="ok">✓</span> | `余丽华 called.` / `今天余丽华值班。` | <span class="ok">replaced</span> `余丽华` | Alias in another script, no spaces needed |
| <span class="ok">✓</span> | `ssh by mhaddad at 03:00` | <span class="ok">replaced</span> `mhaddad` | Logins, exact |
| <span class="ok">✓</span> | `Yu and Mo swapped; JD left.` | <span class="ok">replaced</span> all three | Short names with the directory's capitals |

---

<!-- _class: cases -->

## Examples 7/10 · Finding names (matcher)

<p class="ctx">Everyone in the synthetic directory on shift · <span class="ok">replaced</span> · <span class="hint">hint</span> for Pass 2 · <span class="no">ignored</span></p>

| P1 | Input | Result | What it shows |
|:-:|---|---|---|
| <span class="ok">✓</span> | `yu, MO and jd` · `Yuval… Mobile… JDK` | <span class="no">ignored</span> | Short names: wrong case or inside a word |
| <span class="ok">✓</span> | `Hadad` · `Hdadad` · `Pieterr` · `Elis` · `Mohamed` · `Mohhammadd` | <span class="ok">replaced</span> (fuzzy) | Typos: ≤ 1 edit (5–7 letters), ≤ 2 (8+) |
| <span class="bad">✗</span> | `Hadxyd` · `Mxhxmmxd` · `Marc` · `Ji` · `lhyu` | <span class="no">ignored</span> | Over the limit, too short, or a login: the names stay |
| <span class="ok">✓</span> | `Mohammad, Muhammad, Muhamad, Mohammed and Mo…` | <span class="ok">replaced</span> all five | Spellings from the overlay are exact |
| <span class="ok">✓</span> | `Muhammad Haddad` · `Mohamed Haddad` · `Muhammad  Hadad` | <span class="ok">replaced</span> as one span | Adjacent hits of one person merge |
| <span class="ok">✓</span> | `Mohammad, Haddad` · `Mohammad Pieter` · `Mohammad mhaddad` | <span class="ok">replaced</span> as two spans | Punctuation, two people, a login: no merge |
| <span class="ok">✓</span> | `he said 'Ellis' twice` | <span class="ok">replaced</span> `Ellis` | A quoted name is not a possessive |

---

<!-- _class: cases -->

## Examples 8/10 · Names that are also words

<p class="ctx">Will Turner (nickname Al) on shift, "will" and "al" in the word list · "peter" in the word list for Pieter</p>

| P1 | Input | Result | What it shows |
|:-:|---|---|---|
| <span class="ok">✓</span> | `Asked Will to reset the crate.` | <span class="ok">replaced</span> | Capitalised mid-sentence: a name |
| <span class="bad">✗</span> | `Will reset the crate.` · after `.` `?` `:` · at a line start · after a bullet or a quote | <span class="hint">hint</span> | Sentence start: could be the word |
| <span class="bad">✗</span> | `ASKED WILL TO RESET IT` | <span class="hint">hint</span> | All caps: could be the word |
| <span class="ok">✓</span> | `The crate will trip again.` | <span class="no">ignored</span> | Lower case mid-sentence: the word |
| <span class="ok">✓</span> | `The fan tripped. Will Turner reset it.` | <span class="ok">replaced</span> `Will Turner` | A full name is never a hint |
| <span class="bad">✗</span> | `Called Al about it.` / `Al called.` | <span class="ok">replaced</span> / <span class="hint">hint</span> | The rule applies to short names too |
| <span class="bad">✗</span> | `Peter checked the cooling.` | <span class="hint">hint</span> | A fuzzy hit that is a common word |

---

<!-- _class: cases -->

## Examples 9/10 · Jargon, e-mails, overlaps

<p class="ctx">Jargon list holds hb, he, hf, ho, mark · Anna Kovacs, Bela Lind and Greta Lindgren (both nicknamed Kovacs) for overlaps</p>

| P1 | Input | Result | What it shows |
|:-:|---|---|---|
| <span class="ok">✓</span> | `HB turned off the HO; HF is fine.` | <span class="no">ignored</span> | Initials are never generated |
| <span class="bad">✗</span> | `HB turned off the HO. Asked HB again.` (HB a listed nickname) | <span class="hint">hint</span> × 2 | A nickname that is jargon goes to Pass 2 |
| <span class="ok">✓</span> | `Remember to mark the run bad.` (Mark Ellis on shift) | <span class="no">ignored</span> | The verb |
| <span class="bad">✗</span> | `Turner checked it. The turner was off.` | <span class="hint">hint</span> `Turner` · <span class="no">ignored</span> `turner` | A common word is never fuzzy for someone else |
| <span class="ok">✓</span> | `cc jdoe@example.org.` · `JDoe@Example.ORG` | <span class="ok">replaced</span>, owner Jane | Known address, folded |
| <span class="ok">✓</span> | `hcal-ops.list+night@lists.example.net` · `j.smith@sub.example.com` | <span class="ok">replaced</span>, no owner | Any e-mail pattern |
| <span class="ok">✓</span> | `Anna Kovacs Lind left.` / `Anna Kovacs Lindgren left.` | `Anna Kovacs` + `Lind` / `Anna` + `Kovacs Lindgren` | Overlaps: longest wins, then leftmost |

---

<!-- _class: cases -->

## Examples 10/10 · Shared names

<p class="ctx">Two people on shift who share a form of their name</p>

| P1 | Input | Result | What it shows |
|:-:|---|---|---|
| <span class="ok">✓</span> | `Called Mark, then Mark Osei.` (Mark Ellis and Mark Osei) | <span class="ok">replaced</span> `Mark` (shared) and `Mark Osei` | The full name picks one person |
| <span class="ok">✓</span> | shared `Mark`, roles DQM/DCS and DCS/HCAL DOC | `[DCS shifter]` | Shared name → the roles both hold |
| <span class="ok">✓</span> | shared `Mark`, roles DQM shifter and HCAL DOC | `[person]` | No common role → `[person]` |
| <span class="ok">✓</span> | `Jane handed over to Jane Ito; Jane Doe was off.` | `Jane` (shared), `Jane Ito`, `Jane Doe` | Two Janes on shift |
| <span class="ok">✓</span> | author `Jane`, both Janes share DQM shifter | `DQM shifter` | Author role from the shared roles |
| <span class="ok">✓</span> | author `Jane`, no role in common | no role | Ambiguous author |

---

<!-- _class: score -->

## Pass 1 score on the examples

| Slide | <span class="ok">✓</span> | <span class="bad">✗</span> | <span class="no">—</span> |
|---|:-:|:-:|:-:|
| 1 · Whole pipeline | 3 | 1 | 2 |
| 2 · Whole pipeline | 2 | 2 | 2 |
| 3 · Writing the tokens (Pass 1) | 5 | 1 | 0 |
| 4 · Writing the tokens (Pass 1) | 6 | 1 | 0 |
| 5 · Pass 2 writes the same tokens | 0 | 1 | 4 |
| 6 · Finding names (matcher) | 7 | 0 | 0 |
| 7 · Finding names (matcher) | 6 | 1 | 0 |
| 8 · Names that are also words | 3 | 4 | 0 |
| 9 · Jargon, e-mails, overlaps | 5 | 2 | 0 |
| 10 · Shared names | 6 | 0 | 0 |
| **Total** | **43** | **13** | **8** |

**Pass 1 is right on 43 of the 56 rows it is responsible for (77%).** Of the 13 crosses: 9 are hints left undecided for Pass 2, 2 are names with nobody on shift, 1 is typos over the fuzzy limit, 1 is author roles lost to a misspelling.

✓ Pass 1's output is already right · ✗ a name or an undecided hint remains, a non-name is replaced, or a role is wrong · — a Pass 2 row, not counted. One mark per row.

---

# Known failures

Given names that are also English words: Pass 1 gets all five rows on the next slide wrong (0 ✓, 5 ✗). Pass 1 is pinned to today's behaviour by five tests in `test_replace.py`; fixing them is work for Pass 2.

- **Product names**: a capitalised common word mid-sentence counts as a name, so *Mark 1* is replaced
- **Names missing from the word list** (Victor, Grace, Hope, Rose, Frank, Bill, …) match without regard to case: the noun *victor* is replaced too
- **Sentence starts**: the person is only a hint; with a stub Pass 2 the name reaches the record

```bash
pytest tests/test_replace.py -k "word_list or listing or product_name or left_to_pass_2"
```

---

<!-- _class: cases -->

## Known failures · Today's Pass 1 output

<p class="ctx">Each person alone on shift as Shift leader · word list holds mark, marked, will, willed, not victor (as common_en.txt today)</p>

| P1 | Input | Pass 1 output | Pass 2 must |
|:-:|---|---|---|
| <span class="bad">✗</span> | `Mark marked the Mark 1 prototype as failed.` (Mark Illaria) | `Mark marked the [Shift leader] 1 prototype as failed.` <span class="bad">product replaced, person only a hint</span> | Replace the first Mark; restore *Mark 1* |
| <span class="bad">✗</span> | `Victor tested two cases, the victor was Case A` (Victor Knuteson) | `[Shift leader] tested two cases, the [Shift leader] was Case A` <span class="bad">noun replaced</span> | Restore the noun *victor* |
| <span class="bad">✗</span> | `Victor tested two cases. Victor was Case A` | `[Shift leader] tested two cases. [Shift leader] was Case A` <span class="bad">no hint</span> | Decide the second Victor (the winner?) |
| <span class="bad">✗</span> | same two sentences, `victor` added to the word list | unchanged, Victor at each sentence start a <span class="hint">hint</span>; `Asked Victor` still replaced | Resolve the hints |
| <span class="bad">✗</span> | `Will willed the rack to win … Will will record the result.` (Will Williamson) | unchanged, both Wills <span class="hint">hints</span> | Replace both Wills; keep *willed*, *will* |
