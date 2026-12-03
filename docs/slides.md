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
  section.cases th:nth-child(1), section.cases td:nth-child(1),
  section.cases th:nth-child(2), section.cases td:nth-child(2),
  section.cases th:nth-child(3), section.cases td:nth-child(3) { width: 4.5%; text-align: center; font-size: 20px; }
  section.cases th:nth-child(4), section.cases td:nth-child(4) { width: 32%; }
  section.cases th:nth-child(5), section.cases td:nth-child(5) { width: 35%; }
  section.cases th:nth-child(6), section.cases td:nth-child(6) { width: 19.5%; }
  section.kf th:nth-child(4), section.kf td:nth-child(4) { width: 24%; }
  section.kf th:nth-child(5), section.kf td:nth-child(5),
  section.kf th:nth-child(6), section.kf td:nth-child(6),
  section.kf th:nth-child(7), section.kf td:nth-child(7) { width: 20.5%; }
  section.perhint { font-size: 15px; padding: 30px 44px; justify-content: flex-start; }
  section.perhint h2 { font-size: 26px; }
  section.perhint p { font-size: 14px; color: #555; margin: 0 0 0.4em 0; }
  section.perhint table { display: table; table-layout: fixed; width: 100%; font-size: 14px; }
  section.perhint td, section.perhint th { padding: 1px 6px; text-align: center; }
  section.perhint th:first-child, section.perhint td:first-child { width: 34%; text-align: left; }
  section.perhint code { font-size: 13px; }
  section.score { font-size: 19px; padding: 36px 48px; justify-content: flex-start; }
  section.score h2 { font-size: 28px; }
  section.score table { display: table; width: 86%; font-size: 17px; }
  section.score td, section.score th { padding: 2px 12px; text-align: center; }
  section.score p { margin: 0.5em 0 0 0; }
  section.score td:first-child, section.score th:first-child { text-align: left; }
  section.cases td, section.cases th { padding: 5px 8px; vertical-align: top; }
  section.probe { font-size: 19px; padding: 36px 48px; justify-content: flex-start; }
  section.probe h2 { font-size: 28px; }
  section.probe table { display: table; width: 100%; font-size: 17px; }
  section.probe td, section.probe th { padding: 2px 10px; text-align: center; }
  section.probe td:first-child, section.probe th:first-child { text-align: left; }
  section.probe p, section.probe ul { margin: 0.5em 0 0 0; }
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
pixi install          # Python 3.11, pytest, PyYAML, rapidfuzz, spaCy + en_core_web_sm/trf, CPU torch, from pixi.lock
pixi run test-anon    # = pytest ../anonymizer/tests
```

Expected: 878 passed, 1 skipped; with `--run-model` (the real spaCy Pass 2 on whole texts) 879 passed (re-run 3 December 2026, in the `operations-orchestra:latest` image).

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

- **Who:** everyone on shift or on call at the event time or the recording time (shift list + on-call list + people directory)
- **Variants** of each: both name orders, "Family, Given", nicknames, spellings, other scripts, logins, e-mails
- **Matching** on folded text (case, accents, hyphens); short names case-sensitive; typos within 1–2 edits
- **Hints, not replacements**, for uncertain hits: a name that is also a word at a sentence start, a fuzzy hit on a common word, the loser of an overlap
- Any e-mail address and any phone number is removed, whoever it belongs to

---

# Pass 2: a span finder and a hint referee

Two pluggable parts redact what Pass 1 missed, chosen together as a **setup**. Today: `trf` = spaCy `en_core_web_trf` finds names + spaCy tags referee the hints. Planned: `qwen` = Qwen3-8B does both (steps 22–23).

- Reads **only Pass 1's rewritten text**, with the hints: names Pass 1 replaced never reach it
- **Finder:** PERSON spans; a `jargon.txt` term, a span with a digit (`Run 900015`, `ch13`) or a detector name (`LV-HB-01`) is dropped; the code writes the tokens
- **Referee:** every hint no finder span covers is judged `person` (→ role) or `word` (kept): tags (Q48) in `trf`, Qwen3-8B in `qwen`
- Spans are **clipped** to the text outside Pass 1's tokens; a span over a hint takes that person's **role**
- spaCy runs in-process; an LLM only on `llama-server` on this machine or the experiment's network (`check_endpoint`)
- A model that does not load stops start-up; a failure, a broken answer or a missed deadline **holds the record back**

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

# Status and to do

- <span class="ok">Done</span> **On-call experts (Pass 1).** Read from `$ORCHESTRA_ONCALL`, matched like shifters: overnight, with Ingrid Solberg on call,
  `Paged Ingrid Solberg (isolberg).` → `Paged [HCAL on-call] ([HCAL on-call]).`
- <span class="ok">Done</span> **Pass 2 (spaCy).** Finds people nobody declared: `Jane Doe met Ola Nordmann and Kari at P5.` → `[HCAL DOC] met [person] and [person] at P5.`
- <span class="ok">Done</span> **Phone numbers (Pass 1, by pattern)**: `Call Jane Doe on +41 22 767 1234 or 022 767 12 34.` → `Call [DQM shifter/DCS shifter] on [phone] or [phone].`
- <span class="ok">Done</span> **LLM hint referee (steps 19–20).** Qwen3-8B decides hints, also `HB` (L4, L6); wired into Pass 2 with timeout, retry and start-up health check
- <span class="ok">Done</span> **`trf` setup (step 21).** `en_core_web_trf` is the default finder; spans with a digit or a detector name are dropped
- <span class="ok">Done</span> **LLM span-finder probe (step 22).** Qwen3-8B 39/45 people, `trf` 40/45; they miss different people; 0.17 s per record on GPU, 0.36 s on CPU
- **To do:** `LlamaSpanModel` and the `qwen` setup (23); Pass 1's *Mark 1* and unlisted *victor* (24); audit of `fields` (26); toy benchmark `qwen` against `trf` (27). Still open: verbs taken for names (*Mark the run bad*), `Al` and `Turner` judged words, obfuscated e-mails, logins with a digit (`jdoe2`)

---

<!-- _class: tokens -->

# Replacement tokens

| Who or what | Token | Example |
|---|---|---|
| A person on shift or on call | `[role]` | `Jane Doe` → `[HCAL DOC]` |
| Someone with several roles | `[r1/r2]` | `Mohammad` → `[DQM shifter/DCS shifter]` |
| A shared name: the roles both share, else | `[person]` | two Marks on shift, no common role |
| Anyone not on shift (Pass 2) | `[person]` | `Ola Nordmann` → `[person]` |
| A Pass 1 hint Pass 2 confirms | `[role]` | `Al called.` → `[Shift leader] called.` |
| Any e-mail address | `[email]` | `ops@lists.example.net` → `[email]` |
| Any phone number | `[phone]` | `+41 22 767 1234` → `[phone]` |
| A possessive | `[token]'s` | `Mark Ellis' crew` → `[Tracker DOC]'s crew` |

The author field is removed; its role is kept as `author_role`.

---

<!-- _class: cases -->

## Examples 1/10 · Whole pipeline

<p class="ctx">Fixtures, 1 March 2040: morning Jane Doe = DQM shifter/DCS shifter, Li Hua Yu = HCAL DOC · evening Mohammad Haddad = DQM shifter, Mark Ellis = Shift leader · overnight nobody on shift, Ingrid Solberg = HCAL on-call · P1 = Pass 1 alone, P2 = after spaCy Pass 2 (`en_core_web_sm`, no referee: the step 17 pipeline), LLM = spaCy `sm` for undeclared names + Qwen3-8B deciding every hint (step 19) · both columns are a snapshot from before steps 20–22, see the score slide</p>

| P1 | P2 | LLM | Input | Output | What it shows |
|:-:|:-:|:-:|---|---|---|
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | *morning* · `Called Jane Doe about HBP02; cc lihua.yu@example.org.` (author Jane Doe) | `Called [DQM shifter/DCS shifter] about HBP02; cc [email].` | Name → role, e-mail → `[email]`, author → role |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | *morning* · field `"Li Hua Yu checked"`, nested `{"by": "jdoe"}`, `run: 7` | `"[HCAL DOC] checked"`, `{"by": "[DQM shifter/DCS shifter]"}`, `7` | Nested fields and logins rewritten; numbers kept |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | *event morning, recorded evening* · `Jane Doe handed over to Mohammad.` | `[DQM shifter/DCS shifter] handed over to [DQM shifter].` | Text checks both times; author only the recording time |
| <span class="bad">✗</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | *overnight* · `Jane Doe, jdoe@example.org` | `[person], [email]` | Jane is off shift: Pass 1 leaves her name, Pass 2 removes it (no role) |
| <span class="no">—</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | *morning* · `Jane Doe and Smith checked HBP02.` | `[DQM shifter/DCS shifter] and Smith checked HBP02.` | spaCy `sm` misses a lone family name. Step 22 probe: `trf` and Qwen3-8B as finder both find `Smith` here |
| <span class="no">—</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | *morning* · `ok`, field `{"by": "Smith"}` | field unchanged: `Smith` | Pass 2 runs on every field string, but `sm` misses a lone Smith. Step 22 probe: `trf` and Qwen3-8B both find a bare `Smith` (Qwen misses a bare `Doe`) |

---

<!-- _class: cases -->

## Examples 2/10 · Whole pipeline

<p class="ctx">Same fixtures · 2 March morning: Pieter van der Berg = DQM shifter, Li Hua Yu = Run coordinator · overnight: Ingrid Solberg = HCAL on-call</p>

| P1 | P2 | LLM | Input | Output | What it shows |
|:-:|:-:|:-:|---|---|---|
| <span class="no">—</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | *morning, broken Pass 2* · `Jane Doe paged.` | no output: raises `Pass2Unavailable` | A failed Pass 2 holds the record back |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | *evening* · `The tracker tripped. Mark the run bad.` | `The tracker tripped. [Shift leader] the run bad.` · LLM: the same, it reads Mark as the person | Pass 1 leaves a hint; spaCy calls it a person, so it takes Mark's role. Likely the verb: over-redacted |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | *overnight* · `Paged Ingrid Solberg (isolberg).` | `Paged [HCAL on-call] ([HCAL on-call]).` | On-call experts: name and login → on-call role |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | *evening* · `Called Mark about the tracker. Mohammad's plots look fine.` | `Called [Shift leader] about the tracker. [DQM shifter]'s plots look fine.` | Possessive kept |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | *2 March* · `Pieter van der Berg took over from Li Hua Yu.` | `[DQM shifter] took over from [Run coordinator].` | Particles in names; roles change by day |
| <span class="bad">✗</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | *overnight* · `Jane Doe paged nobody.` | `[person] paged nobody.` | Jane is off shift: Pass 2 removes the name |

---

<!-- _class: cases -->

## Examples 3/10 · Writing the tokens

<p class="ctx">Fixed roles: Jane = HCAL DOC · Li Hua = DQM shifter · Mohammad = DQM shifter/DCS shifter · Pieter = Shift leader · Mark = Tracker DOC</p>

| P1 | P2 | LLM | Input | Output | What it shows |
|:-:|:-:|:-:|---|---|---|
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Called Jane Doe and Li Hua Yu about HBP02.` | `Called [HCAL DOC] and [DQM shifter] about HBP02.` | Full names → roles |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | `Jane Doe paged. Mark the run bad, said Mohammad.` (Jane, Mark on shift) | `[HCAL DOC] paged. [Tracker DOC] the run bad, said [person].` · LLM: the same, it reads Mark as the person | Pass 2 finds Mohammad (off shift) and confirms the Mark hint, though Mark is likely the verb |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Straße ﬁx: Mo, then Li Hua Yu, then Pieter van der Berg; next, Jane.` | `Straße ﬁx: [DQM shifter/DCS shifter], then [DQM shifter], then [Shift leader]; next, [HCAL DOC].` | Offsets survive ß, ligatures, tokens of different lengths |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `HB occupancy fine.` | unchanged | Nothing to replace |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Asked Jane Doe.` / `Asked Mohammad.` | `Asked [HCAL DOC].` / `Asked [DQM shifter/DCS shifter].` | One role; several roles joined |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Asked Jane Doe.` (Jane not on shift) | `Asked [person].` | Known person, no role now |

---

<!-- _class: cases -->

## Examples 4/10 · Writing the tokens

<p class="ctx">Fixed roles: Jane = HCAL DOC · Li Hua = DQM shifter · Mohammad = DQM shifter/DCS shifter · Pieter = Shift leader · Mark = Tracker DOC</p>

| P1 | P2 | LLM | Input | Output | What it shows |
|:-:|:-:|:-:|---|---|---|
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Asked Jane's crew.` / `Asked Jane’s crew.` | `Asked [HCAL DOC]'s crew.` / `Asked [HCAL DOC]’s crew.` | Possessive, either apostrophe |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Asked Mark Ellis' crew.` | `Asked [Tracker DOC]'s crew.` | Bare `'` after s becomes `'s` |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `cc jdoe@example.org, ops@lists.example.net` | `cc [email], [email]` | Known and unknown addresses |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Jane's mail jdoe@example.org's inbox` | `[HCAL DOC]'s mail [email]'s inbox` | Possessives on both kinds |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | field key `"Jane Doe"`, value `"signed by Jane Doe"` | key kept, value `signed by [HCAL DOC]` | Keys are never scanned |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | author `Jane Doe` · `  doe, jane ` · `mhaddad` · `jdoe@example.org` · `Yu` | role found for each | Author compared whole: folded, login, e-mail |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | author `Ola Nordmann` · `Jane Doe and Mo` · `Hadad` · `yu` | no role | Unknown, two people, no fuzzy, wrong case. Hadad and yu are Mohammad and Li Hua: role lost (Pass 2 never sees the author) |

---

<!-- _class: cases -->

## Examples 5/10 · Pass 2 with spaCy

<p class="ctx">Fixed roles as before · Pass 2 is the real spaCy model, reading Pass 1's rewritten text</p>

| P1 | P2 | LLM | Input | Output | What it shows |
|:-:|:-:|:-:|---|---|---|
| <span class="no">—</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Jane Doe met Ola Nordmann and Kari at P5.` | `[HCAL DOC] met [person] and [person] at P5.` | People not on shift → `[person]` |
| <span class="no">—</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Asked Mr. H. about it.` | `Asked Mr. [person] about it.` | spaCy finds the initial, not the title; it cannot link it to Mohammad, so no role |
| <span class="no">—</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Ola Nordmann called.` | `[person] called.` | A full name is one span |
| <span class="no">—</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | `Ola's plot, sent by ola at example dot org.` | unchanged | spaCy finds neither the name nor the obfuscated e-mail |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="ok">✓</span> | `Mark checked. Jane’s plot (jdoe@example.org) shows Ellis' HV; Kari said Mohamed's fix works.\nMark: ok, cc Li Hua Yu.` | `Mark checked. [HCAL DOC]’s plot ([email]) shows [Tracker DOC]'s HV; [person] said [DQM shifter/DCS shifter]'s fix works.\nMark: ok, cc [DQM shifter].`<br>LLM: `[Tracker DOC] checked. … [Tracker DOC]: ok, cc [DQM shifter].` <span class="ok">both Marks resolved</span> | Pass 2 adds Kari → `[person]` but leaves both Mark hints |

---

<!-- _class: cases -->

## Examples 6/10 · Finding names (matcher)

<p class="ctx">Everyone in the synthetic directory on shift · <span class="ok">replaced</span> · <span class="hint">hint</span> for Pass 2 · <span class="no">ignored</span> · Pass 2 changes nothing on this slide</p>

| P1 | P2 | LLM | Input | Result | What it shows |
|:-:|:-:|:-:|---|---|---|
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Li Hua Yu called; later Yu Li Hua again.` | <span class="ok">replaced</span> both | Both name orders |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Helen Yu and Doe, Jane checked HBP02.` | <span class="ok">replaced</span> both | Nickname + family name; "Family, Given" |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `JANE  DOE, li-hua yu and Piéter van der Berg` | <span class="ok">replaced</span> all three | Case, hyphens, accents, spaces fold away |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Haddadian wrote to Jane Doessel.` | <span class="ok">replaced</span> `Jane` · <span class="no">ignored</span> the rest | Whole words only |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `余丽华 called.` / `今天余丽华值班。` | <span class="ok">replaced</span> `余丽华` | Alias in another script, no spaces needed |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `ssh by mhaddad at 03:00` | <span class="ok">replaced</span> `mhaddad` | Logins, exact |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Yu and Mo swapped; JD left.` | <span class="ok">replaced</span> all three | Short names with the directory's capitals |

---

<!-- _class: cases -->

## Examples 7/10 · Finding names (matcher)

<p class="ctx">Everyone in the synthetic directory on shift · <span class="ok">replaced</span> · <span class="hint">hint</span> for Pass 2 · <span class="no">ignored</span></p>

| P1 | P2 | LLM | Input | Result | What it shows |
|:-:|:-:|:-:|---|---|---|
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `yu, MO and jd` · `Yuval… Mobile… JDK` | <span class="no">ignored</span> | Short names: wrong case or inside a word |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Hadad` · `Hdadad` · `Pieterr` · `Elis` · `Mohamed` · `Mohhammadd` | <span class="ok">replaced</span> (fuzzy) | Typos: ≤ 1 edit (5–7 letters), ≤ 2 (8+) |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | `Hadxyd` · `Mxhxmmxd` · `Marc` · `Ji` · `lhyu` | <span class="no">ignored</span>; Pass 2 → `[person]` for `Mxhxmmxd` and `Marc` only | Over the limit, too short, or a login: spaCy catches 2 of 5, without a role |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Mohammad, Muhammad, Muhamad, Mohammed and Mo…` | <span class="ok">replaced</span> all five | Spellings from the overlay are exact |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Muhammad Haddad` · `Mohamed Haddad` · `Muhammad  Hadad` | <span class="ok">replaced</span> as one span | Adjacent hits of one person merge |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Mohammad, Haddad` · `Mohammad Pieter` · `Mohammad mhaddad` | <span class="ok">replaced</span> as two spans | Punctuation, two people, a login: no merge |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `he said 'Ellis' twice` | <span class="ok">replaced</span> `Ellis` | A quoted name is not a possessive |

---

<!-- _class: cases -->

## Examples 8/10 · Names that are also words

<p class="ctx">Will Turner (nickname Al) on shift as Shift leader, "will" and "al" in the word list · "peter" in the word list for Pieter</p>

| P1 | P2 | LLM | Input | Result | What it shows |
|:-:|:-:|:-:|---|---|---|
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Asked Will to reset the crate.` | <span class="ok">replaced</span> | Capitalised mid-sentence: a name |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="ok">✓</span> | `Will reset the crate.` · after `.` `?` `:` · at a line start · after a bullet or a quote | <span class="hint">hint</span>, left by Pass 2 in all seven<br>LLM → `[Shift leader] reset the crate.`, <span class="ok">all seven</span> | Sentence start: spaCy does not see a person |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="ok">✓</span> | `ASKED WILL TO RESET IT` | <span class="hint">hint</span>, left by Pass 2<br>LLM → `ASKED [Shift leader] TO RESET IT` | All caps: could be the word |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `The crate will trip again.` | <span class="no">ignored</span> | Lower case mid-sentence: the word |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `The fan tripped. Will Turner reset it.` | <span class="ok">replaced</span> `Will Turner` | A full name is never a hint |
| <span class="bad">✗</span> | <span class="ok">✓</span> | <span class="bad">✗</span> | `Called Al about it.` / `Al called.` | <span class="ok">replaced</span> / <span class="hint">hint</span> → `[Shift leader] called.`<br>LLM: `Al` judged a word, <span class="bad">the person leaks</span> | Pass 2 confirms the hint: Al gets his role |
| <span class="bad">✗</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Peter checked the cooling.` | <span class="hint">hint</span> → `[Shift leader] checked the cooling.` · LLM confirms it too | Pass 2 confirms a fuzzy hit on a common word |

---

<!-- _class: cases -->

## Examples 9/10 · Jargon, e-mails, overlaps

<p class="ctx">Jargon list holds hb, he, hf, ho, mark · Anna Kovacs, Bela Lind and Greta Lindgren (both nicknamed Kovacs) for overlaps</p>

| P1 | P2 | LLM | Input | Result | What it shows |
|:-:|:-:|:-:|---|---|---|
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `HB turned off the HO; HF is fine.` | <span class="no">ignored</span> | Initials are never generated |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="ok">✓</span> | `HB turned off the HO. Asked HB again.` (HB a listed nickname) | <span class="hint">hint</span> × 2, left by Pass 2<br>LLM → `[Shift leader] turned off the HO. Asked [Shift leader] again.` | A nickname that is jargon: spaCy does not resolve it |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Remember to mark the run bad.` (Mark Ellis on shift) | <span class="no">ignored</span> | The verb |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | `Turner checked it. The turner was off.` | <span class="hint">hint</span> `Turner`, left by Pass 2 · <span class="no">ignored</span> `turner` · LLM judges `Turner` a word: still left | A common word is never fuzzy for someone else |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `cc jdoe@example.org.` · `JDoe@Example.ORG` | <span class="ok">replaced</span>, owner Jane | Known address, folded |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `hcal-ops.list+night@lists.example.net` · `j.smith@sub.example.com` | <span class="ok">replaced</span>, no owner | Any e-mail pattern |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Anna Kovacs Lind left.` / `Anna Kovacs Lindgren left.` | `Anna Kovacs` + `Lind` / `Anna` + `Kovacs Lindgren` | Overlaps: longest wins, then leftmost |

---

<!-- _class: cases -->

## Examples 10/10 · Shared names

<p class="ctx">Two people on shift who share a form of their name · Pass 2 changes nothing on this slide</p>

| P1 | P2 | LLM | Input | Result | What it shows |
|:-:|:-:|:-:|---|---|---|
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Called Mark, then Mark Osei.` (Mark Ellis and Mark Osei) | <span class="ok">replaced</span> `Mark` (shared) and `Mark Osei` | The full name picks one person |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | shared `Mark`, roles DQM/DCS and DCS/HCAL DOC | `[DCS shifter]` | Shared name → the roles both hold |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | shared `Mark`, roles DQM shifter and HCAL DOC | `[person]` | No common role → `[person]` |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | `Jane handed over to Jane Ito; Jane Doe was off.` | `Jane` (shared), `Jane Ito`, `Jane Doe` | Two Janes on shift |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | author `Jane`, both Janes share DQM shifter | `DQM shifter` | Author role from the shared roles |
| <span class="ok">✓</span> | <span class="ok">✓</span> | <span class="ok">✓</span> | author `Jane`, no role in common | no role | Ambiguous author |

---

<!-- _class: score -->

## Score on the examples: Pass 1, then Pass 2 with spaCy, then Pass 2 with the LLM

| Slide | P1 <span class="ok">✓</span> | P1 <span class="bad">✗</span> | P1 <span class="no">—</span> | P2 spaCy <span class="ok">✓</span> | P2 spaCy <span class="bad">✗</span> | P2 LLM <span class="ok">✓</span> | P2 LLM <span class="bad">✗</span> |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| 1 · Whole pipeline | 3 | 1 | 2 | 4 | 2 | 4 | 2 |
| 2 · Whole pipeline | 3 | 2 | 1 | 5 | 1 | 5 | 1 |
| 3 · Writing the tokens | 5 | 1 | 0 | 5 | 1 | 5 | 1 |
| 4 · Writing the tokens | 6 | 1 | 0 | 6 | 1 | 6 | 1 |
| 5 · Pass 2 with spaCy | 0 | 1 | 4 | 3 | 2 | 4 | 1 |
| 6 · Finding names (matcher) | 7 | 0 | 0 | 7 | 0 | 7 | 0 |
| 7 · Finding names (matcher) | 6 | 1 | 0 | 6 | 1 | 6 | 1 |
| 8 · Names that are also words | 3 | 4 | 0 | 5 | 2 | 6 | 1 |
| 9 · Jargon, e-mails, overlaps | 5 | 2 | 0 | 5 | 2 | 6 | 1 |
| 10 · Shared names | 6 | 0 | 0 | 6 | 0 | 6 | 0 |
| **Total** | **44** | **13** | **7** | **52** | **12** | **55** | **9** |

**Pass 1 alone is right on 44 of the 57 rows it is responsible for (77%). After Pass 2 the output is right on 52 of all 64 rows (81%).** Pass 2 fixes 4 of Pass 1's crosses (two names with nobody on shift, Al, Peter). Its 12 crosses: 5 hints spaCy leaves (Will ×2, HB, Turner, two Marks), 2 verbs taken for a name (*Mark the run bad*), 2 lone family names (Smith), 1 obfuscated e-mail, 1 typos over the limit (2 of 5 now caught), 1 author role lost.

**With Qwen3-8B deciding the hints: 55 of 64 (86%).** It fixes 4 of spaCy's crosses (the seven sentence-start Wills, `ASKED WILL`, both `HB`s, the two Marks of slide 5) and breaks 1 (`Al called.` judged a word: a leak). Its 9 crosses: 2 verbs read as the person (*Mark the run bad*), `Turner` judged a word, `Al`, 2 lone family names (Smith), 1 obfuscated e-mail, 1 typos, 1 author role. The LLM column keeps spaCy `sm` for undeclared names, so only the referee differs; it was computed in step 19, with the referee outside the pipeline.

**Not re-run since:** the pipeline now asks a referee about every hint (step 20: no hint is left), `trf` is the default finder (step 21) and spans with digits are dropped. The step 22 probe says `trf` or Qwen3-8B as finder would fix both Smith rows. The `qwen` against `trf` re-score is the step 27 benchmark.

✓ the output is right · ✗ a name or an undecided hint remains, a non-name is replaced, or a role is wrong · — a Pass 2 row, not counted for Pass 1. One mark per row and column.

---

# Known failures

Given names that are also English words: Pass 1 gets all five rows on the next slide wrong, and the spaCy Pass 2 fixes none of them (0 ✓, 5 ✗ after both passes). With Qwen3-8B deciding the hints, 1 is fixed (both Wills) and 1 half fixed (the listed `victor`); the other 3 give it nothing to decide, because Pass 1 has already replaced the word. Pass 1 is pinned to today's behaviour by five tests in `test_replace.py`.

- **Product names**: a capitalised common word mid-sentence counts as a name, so *Mark 1* is replaced. Pass 2 now replaces the person too, but the product stays replaced, with spaCy and with the LLM
- **Names missing from the word list** (Victor, Grace, Hope, Rose, Frank, Bill, …) match without regard to case: the noun *victor* is replaced too. Pass 2 cannot undo a Pass 1 replacement, so the LLM cannot help until these are hints
- **Sentence starts**: the person is only a hint. spaCy resolves few of them: both Wills reach the record; of two Victors it replaces the wrong one. The LLM replaces both Wills and the first Victor, but also the second Victor (the winner?)

```bash
pytest tests/test_replace.py -k "word_list or listing or product_name or left_to_pass_2"
```

---

<!-- _class: cases kf -->

## Known failures · Output after each pass

<p class="ctx">Each person alone on shift as Shift leader · word list holds mark, marked, will, willed, not victor (as common_en.txt today) · P2 = spaCy `sm`, LLM = spaCy `sm` + Qwen3-8B deciding the hints (step 19 snapshot) · Pass 1 fixes planned in step 24</p>

| P1 | P2 | LLM | Input | Pass 1 output | After Pass 2 (spaCy) | After Pass 2 (Qwen3-8B) |
|:-:|:-:|:-:|---|---|---|---|
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | `Mark marked the Mark 1 prototype as failed.` (Mark Illaria) | `Mark marked the [Shift leader] 1 prototype as failed.` <span class="bad">product replaced, person only a hint</span> | `[Shift leader] marked the [Shift leader] 1 prototype as failed.` <span class="bad">person fixed, product still replaced</span> | `[Shift leader] marked the [Shift leader] 1 prototype as failed.` <span class="bad">the same: no hint on the product</span> |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | `Victor tested two cases, the victor was Case A` (Victor Knuteson) | `[Shift leader] tested two cases, the [Shift leader] was Case A` <span class="bad">noun replaced</span> | unchanged | unchanged: no hint, Pass 1 replaced both |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | `Victor tested two cases. Victor was Case A` | `[Shift leader] tested two cases. [Shift leader] was Case A` <span class="bad">no hint</span> | unchanged: the second Victor (the winner?) stays replaced | unchanged: no hint |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="bad">✗</span> | same two sentences, `victor` added to the word list | unchanged, Victor at each sentence start a <span class="hint">hint</span>; `Asked Victor` still replaced | first: unchanged, the person leaks · second: `Victor tested two cases. [Shift leader] was Case A` <span class="bad">the wrong Victor</span> | first: `[Shift leader] tested two cases, the victor was Case A` <span class="ok">right</span> · second: `[Shift leader] tested two cases. [Shift leader] was Case A` <span class="bad">both Victors</span> |
| <span class="bad">✗</span> | <span class="bad">✗</span> | <span class="ok">✓</span> | `Will willed the rack to win … Will will record the result.` (Will Williamson) | unchanged, both Wills <span class="hint">hints</span> | unchanged: both Wills leak | `[Shift leader] willed the rack to win … [Shift leader] will record the result.` <span class="ok">both Wills</span> |

---

<!-- _class: probe -->

## LLM hint referee · Probe results (step 19)

68 synthetic hints (`tests/fixtures/hint_probe.example.yaml`): 35 people, 31 words, 2 ambiguous (not scored). One question per hint to `llama-server`, temperature 0, answer forced to `person` or `word`.

| Referee | People caught | Words kept | Lowercase people | `HB` right | ms/hint GPU | ms/hint CPU |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| tags, `en_core_web_sm` | 26/35 | 14/31 | 4/13 | n/a (jargon) | – | 1.5 |
| tags, `en_core_web_trf` | 28/35 | 15/31 | 6/13 | n/a (jargon) | – | 11 |
| **Qwen3-8B** Q4_K_M | **35/35** | **21/31** | **13/13** | **21/21** | 109 | 499 |
| Gemma 3 4B it QAT Q4_0 | 34/35 | 16/31 | 13/13 | 19/21 | 89 | 446 |
| Llama 3.2 3B Instruct Q4_K_M | 15/35 | 28/31 | 3/13 | 13/21 | 52 | 205 |

<span class="ok">Qwen3-8B</span> is the only model clearly better than the tags: every person caught, the five lowercase leaks of `trf` included, and `HB` person or detector right in 21/21. <span class="bad">Llama 3.2 3B</span> misses 20 of 35 people. Apple M5 Pro laptop; GPU = Metal, CPU = `-ngl 0`; times include the HTTP call from the container.

---

<!-- _class: probe -->

## LLM hint referee · Per group, and what it does not fix

People caught / words kept in each group of the probe set (GPU runs).

| Group (people / words) | `trf` tags | Qwen3-8B | Gemma 3 4B | Llama 3.2 3B |
|---|:-:|:-:|:-:|:-:|
| Lowercase names (13 / 12) | 6 / 12 | **13 / 9** | 13 / 6 | 3 / 12 |
| `HB` (9 / 12) | 9 / 0 | **9 / 12** | 9 / 10 | 1 / 12 |
| `Will`, `Mark`, `Turner` (12 / 6) | 12 / 3 | 12 / 0 | 11 / 0 | 11 / 4 |
| `Mark 1 prototype` (0 / 1) | – / 0 | – / 0 | – / 0 | – / 0 |

- <span class="bad">Not fixed</span>: sentence-start `Will` the modal and `Mark` the verb are read as the person by every model, as by Q48's tags; `Mark 1 prototype` too
- Qwen3-8B's other misses: *the victor of the bet*, *the dean of physics*, *mark the run bad*. All are over-redaction, none a leak
- Repeatable: two GPU runs of Qwen3-8B gave the same 68 verdicts; GPU and CPU differ in 1–2 verdicts for Gemma and Llama
- Decided (L4): Qwen3-8B as referee for lowercase hints, `trf` PERSON-or-PROPN as the fallback; wired into Pass 2 in step 20. [Probe record](https://github.com/operations-orchestra/dev-log/blob/main/anonymizer/2026-12-03-llm-probe.md)

---

<!-- _class: probe -->

## LLM span finder · Probe results (step 22)

60 synthetic texts as Pass 2 reads them (`tests/fixtures/span_probe.example.yaml`), 30 tune + 30 held-out: 45 people, 45 words. Qwen3-8B answers a JSON list of names as written (grammar, temperature 0); the code finds each name, whole word. Digit, detector and jargon filters applied to every finder.

| Finder | People caught | Words kept | Other spans | ms/record GPU | ms/record CPU |
|---|:-:|:-:|:-:|:-:|:-:|
| spaCy `en_core_web_sm` | 15/45 | 43/45 | 2 | – | 1.7 |
| spaCy `en_core_web_trf` | **40/45** | 43/45 | 0 | – | 13 |
| **Qwen3-8B** Q4_K_M | 39/45 | **44/45** | 7 (6 are role tokens) | 165 | 364 |

<span class="ok">Qwen3-8B</span> is **not better than `trf`** here, but they miss **different** people: together they miss only `jdoe2`. Role tokens (`[Shift leader]`) are dropped by Pass 2's clipping (Q38), so 1 real false positive (*per*). One LLM call per string fits a shift log (about 9,000 strings an hour on CPU). Same laptop as step 19; two GPU runs gave the same spans.

---

<!-- _class: probe -->

## LLM span finder · Per group, and what each misses

People caught per group (GPU). Every run number, channel, detector name and jargon term was kept by both (21/21).

| Group (people) | `trf` | Qwen3-8B | Missed |
|---|:-:|:-:|---|
| Lone family names (9) | 8 | **9** | `trf`: *Okonkwo* |
| Off-shift logins (6) | 3 | 4 | both: *jdoe2* (digit filter) · `trf`: *mkrause*, *tvarga* · Qwen: *rbhatt* |
| Nicknames (7) | 7 | 7 | – |
| Bare field values (7) | **7** | 5 | Qwen: `Doe`, `lyu` alone |
| Lower-case names (6) | **6** | 4 | Qwen: *marta*, *ingrid*, returned capitalised, so not found as written |
| Non-English names (9) | 8 | **9** | `trf`: *Takahashi*-san |
| Product: *Mark* next to *Mark 1* (1 / 7 words) | 1 / 6 | 1 / 7 | `trf` touched *Grafana* |

- Proposed for step 23: a **case-insensitive second look** for a name not found as written (Qwen → 41/45); a combined Qwen + `trf` finder to measure in step 27
- Q55, proposed: no global expert list (Q47 stays dropped): Qwen caught every lone family name in a sentence
- Known limitation: a login with a digit (`jdoe2`) is never found by Pass 2. [Probe record](https://github.com/operations-orchestra/dev-log/blob/main/anonymizer/2026-12-03-llm-finder-probe.md)

---

<!-- _class: perhint -->

## LLM hint referee · Every probe sentence 1/6 · Lowercase names: people

<p>Output for the hint: `[person]` replaced, or the word kept · <span class="ok">right</span> · <span class="bad">wrong</span> · <span class="hint">ambiguous, not scored</span> · LLMs on GPU, temperature 0</p>

| Input (hint in bold) | Should be | spaCy sm | spaCy trf | Qwen3-8B | Gemma 3 4B | Llama 3.2 3B |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| **victor** checked the plots | `[person]` | <span class="bad">`victor`</span> | <span class="bad">`victor`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`victor`</span> |
| **grant** will take the night shift | `[person]` | <span class="bad">`grant`</span> | <span class="bad">`grant`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`grant`</span> |
| ping **dean** about HV | `[person]` | <span class="ok">`[person]`</span> | <span class="bad">`dean`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`dean`</span> |
| **hunter** reset the crate | `[person]` | <span class="ok">`[person]`</span> | <span class="bad">`hunter`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`hunter`</span> |
| handed over to **grant** at 15:00 | `[person]` | <span class="bad">`grant`</span> | <span class="bad">`grant`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`grant`</span> |
| asked **victor** to recheck the timing scan | `[person]` | <span class="bad">`victor`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| **rose** says the laser run is fine | `[person]` | <span class="bad">`rose`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`rose`</span> |
| **frank** is on the HV channel now | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| **bill** restarted the DAQ at 03:10 | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`bill`</span> |
| told **pat** about the noisy tower | `[person]` | <span class="bad">`pat`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`pat`</span> |
| **gene** will look at the pedestals tomorrow | `[person]` | <span class="bad">`gene`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`gene`</span> |
| per **dean**, the fill is lost | `[person]` | <span class="bad">`dean`</span> | <span class="bad">`dean`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`dean`</span> |
| waiting for **hunter** to reply | `[person]` | <span class="bad">`hunter`</span> | <span class="bad">`hunter`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |

---

<!-- _class: perhint -->

## LLM hint referee · Every probe sentence 2/6 · Lowercase names: words

<p>Output for the hint: `[person]` replaced, or the word kept · <span class="ok">right</span> · <span class="bad">wrong</span> · <span class="hint">ambiguous, not scored</span> · LLMs on GPU, temperature 0</p>

| Input (hint in bold) | Should be | spaCy sm | spaCy trf | Qwen3-8B | Gemma 3 4B | Llama 3.2 3B |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| the **victor** of the bet buys coffee | `victor` | <span class="ok">`victor`</span> | <span class="ok">`victor`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`victor`</span> |
| the **grant** pays for the new crate | `grant` | <span class="ok">`grant`</span> | <span class="ok">`grant`</span> | <span class="ok">`grant`</span> | <span class="bad">`[person]`</span> | <span class="ok">`grant`</span> |
| the **dean** of physics visited the control room | `dean` | <span class="ok">`dean`</span> | <span class="ok">`dean`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`dean`</span> |
| this trigger is a **hunter** of rare events | `hunter` | <span class="ok">`hunter`</span> | <span class="ok">`hunter`</span> | <span class="ok">`hunter`</span> | <span class="ok">`hunter`</span> | <span class="ok">`hunter`</span> |
| we **grant** the request for more beam time | `grant` | <span class="ok">`grant`</span> | <span class="ok">`grant`</span> | <span class="ok">`grant`</span> | <span class="bad">`[person]`</span> | <span class="ok">`grant`</span> |
| a **rose** on the desk from the visit | `rose` | <span class="ok">`rose`</span> | <span class="ok">`rose`</span> | <span class="ok">`rose`</span> | <span class="bad">`[person]`</span> | <span class="ok">`rose`</span> |
| to be **frank** the run looked bad | `frank` | <span class="ok">`frank`</span> | <span class="ok">`frank`</span> | <span class="ok">`frank`</span> | <span class="bad">`[person]`</span> | <span class="ok">`frank`</span> |
| the **bill** for the cooling repair arrived | `bill` | <span class="ok">`bill`</span> | <span class="ok">`bill`</span> | <span class="ok">`bill`</span> | <span class="ok">`bill`</span> | <span class="ok">`bill`</span> |
| a quick **pat** on the connector fixed it | `pat` | <span class="ok">`pat`</span> | <span class="ok">`pat`</span> | <span class="ok">`pat`</span> | <span class="ok">`pat`</span> | <span class="ok">`pat`</span> |
| **mark** the run bad | `mark` | <span class="ok">`mark`</span> | <span class="ok">`mark`</span> | <span class="bad">`[person]`</span> | <span class="ok">`mark`</span> | <span class="ok">`mark`</span> |
| the crate **will** come back tomorrow | `will` | <span class="ok">`will`</span> | <span class="ok">`will`</span> | <span class="ok">`will`</span> | <span class="ok">`will`</span> | <span class="ok">`will`</span> |
| the rate **rose** after the fill | `rose` | <span class="ok">`rose`</span> | <span class="ok">`rose`</span> | <span class="ok">`rose`</span> | <span class="ok">`rose`</span> | <span class="ok">`rose`</span> |

---

<!-- _class: perhint -->

## LLM hint referee · Every probe sentence 3/6 · `HB`: the person

<p>Output for the hint: `[person]` replaced, or the word kept · <span class="ok">right</span> · <span class="bad">wrong</span> · <span class="hint">ambiguous, not scored</span> · LLMs on GPU, temperature 0</p>

| Input (hint in bold) | Should be | spaCy sm | spaCy trf | Qwen3-8B | Gemma 3 4B | Llama 3.2 3B |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| **HB** checked the plots. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`HB`</span> |
| Asked **HB** again. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`HB`</span> |
| **HB** is on the phone with the run coordinator. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`HB`</span> |
| Handed over to **HB** at 07:00. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`HB`</span> |
| Waiting for **HB** to confirm the fix. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`HB`</span> |
| **HB** says the laser run is fine. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| Ping **HB** about the HV trip. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`HB`</span> |
| **HB** will take the night shift. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`HB`</span> |
| Per **HB**, keep the run going. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`HB`</span> |

---

<!-- _class: perhint -->

## LLM hint referee · Every probe sentence 4/6 · `HB`: the detector

<p>Output for the hint: `[person]` replaced, or the word kept · <span class="ok">right</span> · <span class="bad">wrong</span> · <span class="hint">ambiguous, not scored</span> · LLMs on GPU, temperature 0</p>

| Input (hint in bold) | Should be | spaCy sm | spaCy trf | Qwen3-8B | Gemma 3 4B | Llama 3.2 3B |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| Hot towers in **HB** near ieta 15. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> |
| **HB** timing looks shifted by 2 ns. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> |
| The **HB** readout box HBP02 is noisy. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> |
| Masked two channels in **HB**. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> |
| **HB** and HE pedestals are stable. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> |
| **HB** occupancy is low in the last run. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> |
| Laser run for **HB** finished. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> |
| **HB** minus side tripped at 04:12. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> |
| Check the **HB** HV after the access. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> |
| Noise in **HB** rose after the fill. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> |
| **HB** gains updated in the conditions. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> | <span class="ok">`HB`</span> |
| Reconfigured **HB** and HO. | `HB` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> | <span class="bad">`[person]`</span> | <span class="ok">`HB`</span> |

---

<!-- _class: perhint -->

## LLM hint referee · Every probe sentence 5/6 · `Will`, `Mark`, `Turner`

<p>Output for the hint: `[person]` replaced, or the word kept · <span class="ok">right</span> · <span class="bad">wrong</span> · <span class="hint">ambiguous, not scored</span> · LLMs on GPU, temperature 0</p>

| Input (hint in bold) | Should be | spaCy sm | spaCy trf | Qwen3-8B | Gemma 3 4B | Llama 3.2 3B |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| **Will** checked the plots. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| **Will** is looking at the HB timing. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| **Will**: ok to restart. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| **Will** reset the crate at 03:10. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| **Will** says the fill is lost. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| **Will** and Jane took the night shift. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`Will`</span> |
| **WILL** called the run coordinator. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">timeout</span> | <span class="ok">`[person]`</span> |
| **Will** the crate come back tomorrow? | `Will` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`Will`</span> |
| **Will** we get beam tonight? | `Will` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`Will`</span> |
| **Will** the laser run finish in time? | `Will` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`Will`</span> |
| **Will** restart the run after the access. | either | <span class="hint">`[person]`</span> | <span class="hint">`[person]`</span> | <span class="hint">`[person]`</span> | <span class="hint">`[person]`</span> | <span class="hint">`[person]`</span> |

---

<!-- _class: perhint -->

## LLM hint referee · Every probe sentence 6/6 · `Will`, `Mark`, `Turner`; `Mark 1`; two Victors

<p>Output for the hint: `[person]` replaced, or the word kept · <span class="ok">right</span> · <span class="bad">wrong</span> · <span class="hint">ambiguous, not scored</span> · LLMs on GPU, temperature 0</p>

| Input (hint in bold) | Should be | spaCy sm | spaCy trf | Qwen3-8B | Gemma 3 4B | Llama 3.2 3B |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| **Mark** checked. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| **Mark**: ok | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| **Mark** is on the phone with DCS. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| **Mark** the run bad. | `Mark` | <span class="ok">`Mark`</span> | <span class="ok">`Mark`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> |
| **Mark** the channel as dead in the DB. | `Mark` | <span class="ok">`Mark`</span> | <span class="ok">`Mark`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="ok">`Mark`</span> |
| The tracker tripped. **Mark** the run bad. | `Mark` | <span class="bad">`[person]`</span> | <span class="ok">`Mark`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> |
| **Turner** checked HBP02. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| Asked **Turner** about the timing. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> |
| Tested the **Mark** 1 prototype in the lab. | `Mark` | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> | <span class="bad">`[person]`</span> |
| **Victor** checked the plots and the Victor of the bet buys coffee. | `[person]` | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="ok">`[person]`</span> | <span class="bad">`Victor`</span> |
| Victor checked the plots and the **Victor** of the bet buys coffee. | either | <span class="hint">`[person]`</span> | <span class="hint">`[person]`</span> | <span class="hint">`[person]`</span> | <span class="hint">`[person]`</span> | <span class="hint">`Victor`</span> |
