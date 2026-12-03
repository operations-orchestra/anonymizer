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
- **Pass 2 (spaCy named-entity recognition).** `anonymizer.model.SpacyModel` runs spaCy's
  `en_core_web_sm` pipeline in this process on Pass 1's rewritten text only, never the original.
  It returns PERSON entities as spans; the code writes the tokens. A person nobody declared
  becomes `[person]`; a span over a Pass 1 hint takes that person's role. A pipeline that does
  not load stops start-up, and a failure on one record holds that record back.
- **Hint referee (probe only, not yet in the pipeline).** `anonymizer.referee` decides, for one
  Pass 1 hint, whether it is the candidate person or an ordinary word. Backends: spaCy tags
  (`TagReferee`), a local LLM behind `llama-server` (`LlamaReferee`, one question per hint,
  temperature 0, answer forced to `person` or `word`), or a fixed policy (`FixedReferee`).
  `python -m anonymizer.probe` compares them on a labelled synthetic set (below).

The author field is removed and its role kept as `author_role`. The slides in
[`docs/slides.md`](docs/slides.md) walk through examples of both passes and the known failures.

## Install and run the tests

The anonymizer is one of several sibling repositories. Clone them side by side, because the
tests import `adapters.base` from `example-device`:

```
operations-orchestra/
├── anonymizer/        ← this repository
├── example-device/    ← holds the pixi environment and adapters/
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
pixi install                 # Python 3.11, pytest, PyYAML, rapidfuzz, spaCy + en_core_web_sm, from pixi.lock
pixi run test-anon           # = pytest ../anonymizer/tests
```

### Option 2: a plain virtual environment (Python ≥ 3.10)

```bash
cd operations-orchestra/anonymizer
python3 -m venv ~/.venvs/orchestra
~/.venvs/orchestra/bin/pip install pytest pyyaml rapidfuzz "spacy>=3.7.6,<4"
~/.venvs/orchestra/bin/python -m spacy download en_core_web_sm
PYTHONPATH=.:../example-device ~/.venvs/orchestra/bin/python -m pytest -q tests
```

### Option 3: Docker (the image runs the whole suite while it builds)

```bash
cd operations-orchestra
docker build -f utils/Dockerfile -t operations-orchestra .
docker run --rm operations-orchestra pytest -q ../anonymizer/tests
```

Expected result: every test passes, and one is skipped (below). On 3 December 2026: 749 passed,
1 skipped.

### Useful variations

| Command (add to any of the above) | What it does |
|---|---|
| `pytest tests/test_replace.py` | one file: Pass 1 and Pass 2 replacement, tokens, author |
| `pytest tests/test_spacy_model.py` | the spaCy Pass 2: PERSON spans, jargon dropped, load failures, records held back |
| `pytest tests/test_referee.py tests/test_probe.py` | the hint referees (LLM against a stub server on 127.0.0.1) and the probe |
| `pytest tests/test_matcher.py -k mark` | the tests whose names contain `mark` |
| `pytest tests/test_replace.py -k "word_list or listing or product_name or left_to_pass_2"` | the five known Pass 1 limits left to Pass 2 (Mark, Victor, Will) |
| `pytest -v` | one line per test, with its name |
| `pytest --run-model` | also run the tests marked `model`, which run the real spaCy Pass 2 on whole texts |

The `model` tests stay skipped unless you pass `--run-model`. They need no endpoint and no
network: spaCy and `en_core_web_sm` run in-process. Raw text must never reach a hosted model
(see `../CLAUDE.md`), so any Pass 2 model reached over the network must be **on this machine or
a private network**: `anonymizer.model.check_endpoint` refuses every other host.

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

- `--model en_core_web_trf` uses another installed spaCy pipeline (not in the default image)
- `--model stub` runs Pass 1 alone

Only synthetic `*.example.yaml` people files are accepted.

### The hint-referee probe

To compare hint referees on the labelled synthetic set `tests/fixtures/hint_probe.example.yaml`
(68 hints: lowercase names, `HB`, `Will`/`Mark`/`Turner`, `Mark 1 prototype`, two `Victor`s):

```bash
# a local model, served on this machine only
llama-server -m ~/models/gguf/Qwen3-8B-Q4_K_M.gguf --host 127.0.0.1 --port 8080 -c 4096 -np 1 -ngl 99 --jinja
cd operations-orchestra/example-device
pixi run python -m anonymizer.probe --misses \
    --referee tags:en_core_web_sm --referee llm:qwen3-8b=http://127.0.0.1:8080
```

It prints, per referee and per group, the people caught, the words kept, the verdicts on
ambiguous entries, errors and time per call; `--json FILE` keeps every verdict. Referees:
`fixed:person`, `fixed:word`, `tags:<spaCy pipeline>`, `llm:<label>=<url>`. An LLM url must pass
`check_endpoint`; from the Docker image, reach a server on the host with
`--allow host.docker.internal` and `http://host.docker.internal:8080`.

First results (3 December 2026, laptop): Qwen3-8B caught 35/35 people and kept 21/31 words,
against 28/35 and 15/31 for `en_core_web_trf`; see the last slides in
[`docs/slides.md`](docs/slides.md) and the probe record in `dev-log/anonymizer/2026-12-03-llm-probe.md`.
