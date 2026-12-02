# anonymizer
Anonymizer agent for the Operations Orchestra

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
pixi install                 # Python 3.11, pytest, PyYAML, rapidfuzz, from pixi.lock
pixi run test-anon           # = pytest ../anonymizer/tests
```

### Option 2: a plain virtual environment (Python ≥ 3.10)

```bash
cd operations-orchestra/anonymizer
python3 -m venv ~/.venvs/orchestra
~/.venvs/orchestra/bin/pip install pytest pyyaml rapidfuzz
PYTHONPATH=.:../example-device ~/.venvs/orchestra/bin/python -m pytest -q tests
```

### Option 3: Docker (the image runs the whole suite while it builds)

```bash
cd operations-orchestra
docker build -f utils/Dockerfile -t operations-orchestra .
docker run --rm operations-orchestra pytest -q ../anonymizer/tests
```

Expected result: every test passes, and one is skipped (below).

### Useful variations

| Command (add to any of the above) | What it does |
|---|---|
| `pytest tests/test_replace.py` | one file: Pass 1 and Pass 2 replacement, tokens, author |
| `pytest tests/test_matcher.py -k mark` | the tests whose names contain `mark` |
| `pytest tests/test_replace.py -k "word_list or listing or product_name or left_to_pass_2"` | the five known Pass 1 limits left to Pass 2 (Mark, Victor, Will) |
| `pytest -v` | one line per test, with its name |
| `pytest --run-model` | also run the tests marked `model`, which need a real Pass 2 model |

The `model` tests stay skipped unless you pass `--run-model` and set `ORCHESTRA_MODEL_ENDPOINT`
to a Pass 2 endpoint **on this machine or a private network**. The anonymizer refuses any other
endpoint, because raw text must never reach a hosted model (see `../CLAUDE.md`). No Pass 2 client
exists yet, so those tests still skip.

### The toy experiment

To score Pass 1 on a synthetic record set built by the example device:

```bash
cd operations-orchestra/example-device
pixi run orchestra synth --out out --people ../anonymizer/tests/fixtures/people.example.yaml \
    --overlay ../anonymizer/tests/fixtures/people.overlay.example.yaml
pixi run python -m anonymizer.toy out --people ../anonymizer/tests/fixtures/people.example.yaml \
    --overlay ../anonymizer/tests/fixtures/people.overlay.example.yaml
```

Only synthetic `*.example.yaml` people files are accepted.
