# anonymizer
Anonymizer agent for the Operations Orchestra

Shift-log records name real people. The anonymizer replaces each name with the person's role
before any hosted model sees the record, in two passes:

- **Pass 1 (deterministic).** Everyone on shift or on call at the event or recording time
  (shift list, on-call list, people directory) is matched by name variants, nicknames,
  spellings, other scripts, logins and e-mails, with fuzzy matching for typos, and replaced by
  their role: `Jane Doe` → `[HCAL DOC]`. Any e-mail address becomes `[email]` and any phone
  number `[phone]`. Uncertain hits, such as a name that is also a word at a sentence start,
  are left as hints for Pass 2.
- **Pass 2 (a span finder and a hint referee).** Both read Pass 1's rewritten text only, never
  the original, and are chosen together as a **setup** (`anonymizer.setups`):
  - The **span finder** (`anonymizer.model.SpanModel`) returns the names Pass 1 did not know, as
    spans; the code writes the tokens. A person nobody declared becomes `[person]`; a span over a
    Pass 1 hint takes that person's role. A span that is a `jargon.txt` term, holds a digit
    (`Run 900015`, `ch13`) or is a detector name (`LV-HB-01`) is dropped.
  - The **hint referee** (`anonymizer.referee`) decides every hint no finder span covers: the
    candidate person (→ the role) or an ordinary word (kept). Backends: spaCy tags
    (`TagReferee`), a local LLM behind `llama-server` (`LlamaReferee`: one question per hint,
    temperature 0, answer forced to `person` or `word`, timeout, retry, start-up health check),
    or a fixed policy (`FixedReferee`).
  - The **`trf` setup**, the default: `SpacyModel("en_core_web_trf")`, run in this process, with
    the tag referee. The **`qwen` setup** (Qwen3-8B finds names and referees hints) is being
    built: its finder was probed in step 22 (`anonymizer.finder`, `python -m anonymizer.probe
    --finder`) and becomes `LlamaSpanModel` in step 23, with a combined `trf` + Qwen finder.

  A model that does not load stops start-up. A failure, a broken answer or a missed deadline
  holds the record back.

The author field is removed and its role kept as `author_role`. The slides in
[`docs/slides.md`](docs/slides.md) walk through examples of both passes and the known failures.

## Install and run the tests

The anonymizer is one of several sibling repositories. Clone them side by side, because it
imports `RawRecord` and `Anonymized` from `record`, and its tests run from `example-device`:

```
operations-orchestra/
├── anonymizer/        ← this repository
├── example-device/    ← holds the pixi environment
├── record/            ← RawRecord, Anonymized
├── aggregator/  orchestrator/  sparsifier/  summarizer/  utils/
```

```bash
mkdir operations-orchestra && cd operations-orchestra
for r in aggregator anonymizer example-device orchestrator sparsifier summarizer utils; do
    git clone git@github.com:operations-orchestra/$r.git
done
```

Without an SSH key on GitHub, clone over HTTPS instead: `https://github.com/operations-orchestra/$r.git`.

The tests use only the synthetic people and shifts in `tests/fixtures/`. They never read the real
shift list or people directory, and they clear `ORCHESTRA_SHIFTLIST` and `ORCHESTRA_PEOPLE` before
every test.

### Option 1: pixi (recommended, the locked versions CI and the Docker image use)

```bash
cd operations-orchestra/example-device
pixi install                 # Python 3.11, pytest, PyYAML, rapidfuzz, spaCy + en_core_web_sm/trf, CPU torch, from pixi.lock
pixi run test-anon           # = pytest ../anonymizer/tests
```

### Option 2: a plain virtual environment (Python ≥ 3.10)

```bash
cd operations-orchestra/anonymizer
python3 -m venv ~/.venvs/orchestra
~/.venvs/orchestra/bin/pip install pytest pyyaml rapidfuzz "spacy>=3.7.6,<4"
~/.venvs/orchestra/bin/python -m spacy download en_core_web_sm
~/.venvs/orchestra/bin/python -m spacy download en_core_web_trf   # the default Pass 2 pipeline; pulls torch
PYTHONPATH=.:../record:../utils:../example-device ~/.venvs/orchestra/bin/python -m pytest -q tests
```

### Option 3: Docker (the image runs the whole suite while it builds)

```bash
cd operations-orchestra
docker build -f utils/Dockerfile -t operations-orchestra .
docker run --rm operations-orchestra pytest -q ../anonymizer/tests
```

Expected result: every test passes, and one is skipped (below). On 3 December 2026, in the
`operations-orchestra:latest` image: 878 passed, 1 skipped; 879 passed with `--run-model`.

### Useful variations

| Command (add to any of the above) | What it does |
|---|---|
| `pytest tests/test_replace.py` | one file: Pass 1 and Pass 2 replacement, tokens, author |
| `pytest tests/test_spacy_model.py` | the spaCy Pass 2: PERSON spans, jargon dropped, load failures, records held back |
| `pytest tests/test_referee.py tests/test_referee_wiring.py tests/test_probe.py` | the hint referees (LLM against a stub server on 127.0.0.1), how Pass 2 uses them, and the probe |
| `pytest tests/test_finder.py tests/test_span_probe.py tests/test_span_probe_set.py` | the LLM span finder's contract (stub server) and the finder probe |
| `pytest tests/test_setups.py` | the named Pass 2 setups |
| `pytest tests/test_bench.py` | the benchmark: harness, input sets, scores, test-suite capture |
| `pytest tests/test_matcher.py -k mark` | the tests whose names contain `mark` |
| `pytest tests/test_replace.py -k "word_list or listing or product_name or left_to_pass_2"` | the five known Pass 1 limits left to Pass 2 (Mark, Victor, Will) |
| `pytest -v` | one line per test, with its name |
| `pytest --run-model` | also run the tests marked `model`, which run the real spaCy Pass 2 on whole texts |

The `model` tests stay skipped unless you pass `--run-model`. They need no endpoint and no
network: spaCy runs in-process. Raw text must never reach a hosted model (see `../CLAUDE.md`),
so any Pass 2 model reached over the network, such as `llama-server`, must be **on this machine
or a private network**: `utils.llama.check_endpoint` refuses every other host.

### The toy experiment

To score both passes on a synthetic record set built by the example device:

```bash
cd operations-orchestra/example-device
pixi run orchestra synth --out out --people ../anonymizer/tests/fixtures/people.example.yaml \
    --overlay ../anonymizer/tests/fixtures/people.overlay.example.yaml
pixi run python -m anonymizer.toy out --people ../anonymizer/tests/fixtures/people.example.yaml \
    --overlay ../anonymizer/tests/fixtures/people.overlay.example.yaml
```

It anonymizes every record, scores the audit sample (recall and over-redaction), and reports each
miss and false positive by name. It also runs Pass 1 alone, so the report shows what Pass 2 adds:
the names it caught, the false positives only it made and the hints it resolved.

- `--setup trf` (the default) runs the `trf` setup
- `--model <spaCy pipeline>` uses one installed pipeline as the finder, with the tag referee
- `--model stub` runs Pass 1 alone

Only synthetic `*.example.yaml` people files are accepted.

### The hint-referee probe

To compare hint referees on the labelled synthetic set `tests/fixtures/hint_probe.example.yaml`
(182 hints, a tune half and a held-out half: lowercase names, `HB`, `Will`/`Mark`/`Turner`,
`Mark 1 prototype`, two names in one text, and the hint kinds new since step 24: lower-case
name-words, lower-case `will`/`mark`, a hint next to another person's role token):

```bash
# a local model, served on this machine only
llama-server -m ~/models/gguf/Qwen3-8B-Q4_K_M.gguf --host 127.0.0.1 --port 8080 -c 4096 -np 1 -ngl 99 --jinja
cd operations-orchestra/example-device
pixi run python -m anonymizer.probe --misses \
    --referee tags:en_core_web_sm --referee llm:qwen3-8b=http://127.0.0.1:8080
```

It prints, per referee, per group and per half, the people caught, the words kept, the verdicts on
ambiguous entries, errors and time per call; `--json FILE` keeps every verdict. Referees:
`fixed:person`, `fixed:word`, `tags:<spaCy pipeline>`, `llm:<label>=<url>`. An LLM url must pass
`check_endpoint`; from the Docker image, reach a server on the host with
`--allow host.docker.internal` and `http://host.docker.internal:8080`.

Results (3 December 2026, laptop GPU, step 25 set): Qwen3-8B caught 88/90 people and kept 66/89
words, against 77/90 and 52/89 for the `en_core_web_trf` tag referee; see the probe record in
`dev-log/anonymizer/2026-12-03-llm-probe.md` (the slides in [`docs/slides.md`](docs/slides.md)
show the 68-hint set of step 19 per sentence; the step 27 benchmark slide has the grown set).

### The span-finder probe

To compare span finders on `tests/fixtures/span_probe.example.yaml` (60 texts as Pass 2 reads
them, a tune half and a held-out half; lone family names, logins, nicknames, field values,
lower-case and non-English names, and run numbers, detector names, jargon and product names):

```bash
pixi run python -m anonymizer.probe --misses \
    --finder spacy:en_core_web_trf --finder llm:qwen3-8b=http://127.0.0.1:8080
```

It prints, per finder, per group and per half, the people caught, the words kept, other spans,
names the model gave that the text does not hold, errors and time per record. Finders: `stub`,
`spacy:<pipeline>`, `llm:<label>=<url>`. Results (3 December 2026, laptop): `en_core_web_trf`
40/45 people and 43/45 words at 13 ms per record; Qwen3-8B 39/45 and 44/45 at 165 ms (GPU) and
364 ms (CPU). They miss different people. Record: `dev-log/anonymizer/2026-12-03-llm-finder-probe.md`.

### Measuring every setup (benchmark)

`python -m anonymizer.bench` (step 27) runs input sets end to end through Pass 1 alone (`pass1`)
and each named setup (`trf`, `qwen`, `combined`, `combined-tags`), and scores them: people caught,
words kept, extra replacements, rows right, held-back inputs, time, hints and referee calls per
text, and for a toy set audit recall and over-redaction. The input sets are the test suite's texts
(`bench collect` records every text the tests run through Pass 1, with its context), the slides'
example rows with their right outputs (`anonymizer/bench_slides.py`), both probe sets and a toy set:

```bash
cd operations-orchestra/anonymizer
python -m anonymizer.bench collect /tmp/capture.jsonl
python -m anonymizer.bench run --tests /tmp/capture.jsonl --slides --hint --span --toy OUT \
    --llm-url http://127.0.0.1:8080 --json /tmp/bench.json --misses
```

`--setup` picks setups (default all five); `--limit N` takes the first N inputs per set. In the
image, add `--allow host.docker.internal` and `--llm-url http://host.docker.internal:8080`. On
3 December 2026 (laptop GPU): toy recall `trf` 0.993, both combined setups 1.000; slides `trf`
62/64, `combined-tags` 58, `qwen` and `combined` 55. Record:
`dev-log/anonymizer/2026-12-03-benchmark.md`.
