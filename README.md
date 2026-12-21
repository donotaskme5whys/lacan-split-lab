# lacan_split lab

The lacan_split skill cut into five tools, so that each part can be run and tested alone.

## Run

```bash
curl -fsS http://local-llm-url/v1/models      # is the server up?

uv run --locked main.py 1 --case c08            # proposition 1, pipeline, one case
uv run --locked main.py 2 --case c08            # proposition 2, agent loop, the same case
uv run --locked main.py                         # asks: 1 or 2
```

Without `--case`, a run takes the 8 `dev` cases. The model is the one on the server. If the server lists more than one, add `--model NAME`.

| Option | What it does |
|---|---|
| `--tool read_gap` | Proposition 1 only: one tool alone. Earlier results are frozen, they come from the data set |
| `--repeat 3` | Runs each case 3 times, to see whether the model repeats its answer |
| `--data flags` | The 11 `dev` texts for the framing flags, instead of the concepts |
| `--split holdout` | The cases you keep for the end. Do not look at them while you tune |
| `--max-tokens 4000` | Use it when you see "cut off at the token limit" |
| `--item "cache" --frame "software" --anchor "Goal: ..."` | Your own item. `--text` adds a source text |

## Test

```bash
uv run --locked test1.py                        # newest run against the targets
uv run --locked test1.py runs/A runs/B          # two runs side by side
uv run --locked test1.py --review               # you judge each output: right, wrong, unsure
```

Each run gets its own folder in `runs/`, with one JSON file per case and a `run.json` that holds the model and a fingerprint of every prompt. Old runs are never overwritten, so you can compare before and after a change.

## Workflows: run, check, report

| | Command | What runs |
|---|---|---|
| a | `uv run --locked main.py 1w --case c08` | one case, end to end: each tool gets the answer of the tool before it |
| b | `uv run --locked main.py 1w --case c08 --tools` | one case, every tool separately: earlier results are frozen, they come from the data set |
| c | `uv run --locked main.py 1w` | all 19 `dev` cases, end to end |
| d | `uv run --locked main.py 1w --tools` | all 19 `dev` cases, every tool separately |

`2w` does the same for the agent loop. With `2w --tools`, the model also makes each choice separately: it sees frozen results and must call the right next tool, or stop.
The 11 flags cases have no frozen results, so in b and d they test only `check_flags`. `--fix`, `--repeat`, `--show`, `--model`, `--data` and `--split` work as before.

```
runs/20261219-130900_1w_e2e_c08_MODEL/
  summary.md              all cases in one table, and the weakest check first
  junit.xml               the same for Jenkins or Allure
  c08/c08_1_card.md       one page: input, expected, got, PASS or FAIL
  c08/c08_1_scenario.md   what really happened, step by step, with the full input and tool definition
  c08/c08_1_test.md       every check of every step, and the free text to read yourself
  c08_1.json, trace/      the raw data. test1.py reads it too
```

| Result | Meaning | Exit code |
|---|---|---|
| PASS | no check failed | 0 |
| FOR YOU | no check failed, but an answer is not in the accepted list. You decide | 0 |
| FAIL | at least one check failed | 1 |
| ERROR | the server failed, so there is nothing to judge | 2 |

In CI (example for a Jenkins stage, not tested on a real Jenkins):

```groovy
stage('lacan_split') {
    environment { OPENAI_BASE_URL = 'http://local-llm-url/v1'; OPENAI_API_KEY = 'local-llm-model' }
    steps {
        sh 'rm -rf runs'
        sh 'curl -fsS $OPENAI_BASE_URL/models'
        sh 'uv run --locked main.py 1w'
    }
    post { always { junit 'runs/*/junit.xml'; archiveArtifacts 'runs/**' } }
}
```

## See everything

```bash
uv run --locked main.py 1 --tool read_gap --case c08 --show     # live: input, tool definition, output
uv run --locked test1.py --show --case c08                      # the same from the saved run, plus the expected output
uv run --locked test1.py --show --case c08 --tool write_other   # one tool only
uv run --locked test1.py --show --case c08 --tool agent         # proposition 2: how the model chose each tool
uv run --locked test1.py --show --case c08 > c08.md             # it is Markdown, so Obsidian can open it
```

`main.py` saves every request and answer in `runs/<run>/trace/`, also without `--show`. It never prints or sends the expected output of the tool that is running, so the answer cannot leak into the prompt. Only `test1.py` puts the two side by side.

In the comparison, `expected` is checked by code. `example` is my proposed wording for free text. Nothing compares it, it is there for you.

## Fixes

Each fix is a switch. Without `--fix`, everything runs as before.

| Switch | What it does |
|---|---|
| `--fix decision` | When `check_flags` raises no flag, code sets the decision to `proceed` and clears `assumed_frame`. When a flag is raised, the model decides |
| `--fix anchor` | Only `write_other` sees the anchor, because only its WHY needs it. `tighten` gets the forbidden use and the Other, but not the danger and the WHY, which repeat the goal. In proposition 2 the model that chooses the tools still sees the anchor |
| `--fix gap` | The gap is the type of the concept: fixed by a system (near-zero), one settled sense (narrow), competing senses (wide). `read_gap` uses `prompts/read_gap_type.md` and no longer sees IS and IS_AT_LEAST |

The run folder carries the name of the fix, and `test1.py` lists every answer that code changed. Read that list: if the model said `stop_ask` on a text that does have a problem, the missing flag is the real error, and the fix hides the stop.

`no goal words` in `test1.py` counts claims that use words from the goal, for example "calculator" in the definition of a prime number. The words are in `data/goal_words.json`. It is a word list, so it can miss a leak or report a harmless word. It also works on runs from before the fix.

## A good order

1. Read `data/concepts.jsonl` and correct the targets you disagree with. They are proposals.
2. `uv run --locked main.py 1 --tool read_gap --repeat 3`, then `test1.py`. Do the same on a second model and compare the two folders.
3. The other tools, one by one. Change one prompt at a time.
4. The whole pipeline, then proposition 2.

## Files

| File | Holds |
|---|---|
| `main.py` | the selector and the modes 1 and 2 |
| `workflow.py` | the modes 1w and 2w: run, check, summary, exit code |
| `report.py` | writes card, scenario and test |
| `runs.py` | creates the run folder and saves each case |
| `tools.py` | the five tools, used by both propositions |
| `pipeline.py` | proposition 1: code sets the order |
| `agent_loop.py` | proposition 2: the model chooses, a gate in code allows or refuses |
| `test1.py` | comparison with the targets, and your review |
| `show.py` | prints requests and answers, used by `main.py` and `test1.py` |
| `prompts/` | one prompt per tool, with the text of the old skill copied word for word. `agent.md` is new |
| `data/claims.jsonl` | labelled claims for `test2.py`, the LLM judge, which is not written yet |

## Proposition 2: what is checked

`agent path` is right when the model calls each tool once, in an allowed order, and stops. After `stop_ask` it must stop at once.

The old skill allows only one order, because each tool needs the results before it. So proposition 2 does not find better paths yet. It shows whether a model can follow the method without code leading it.

## Settings

`.env` holds the server address and key. A variable that is already set in your shell wins over `.env`. Git ignores `.env`, so after a fresh clone run `cp .env.example .env`.

If uv cannot find Python 3.14.10, update it with `uv self update`.
