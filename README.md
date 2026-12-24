# Support agent

Reads support tickets in French, English and Arabic, looks up the facts through an unreliable API, applies the
[support policy](data/policy.md), acts, and sends exactly one reply per ticket. It can be killed at any moment and
finishes the job when started again, without doing anything twice.

A small local model describes what the customer wants. Ordinary code decides what happens. See [DESIGN.md](DESIGN.md).

## First run

You need macOS or Linux, Python 3.9 or later, and [Ollama](https://ollama.com/download). There are no Python packages
to install.

```bash
ollama pull qwen3.5:4b          # about 4 GB, once. Ollama must be running: open the app, or run "ollama serve"

# terminal 1: the fake support API, with failures switched on
python3 server.py --reset --faults --seed 1

# terminal 2: the agent
./run.sh --tickets data/tickets.json --api http://127.0.0.1:8080 --state state
```

Run the second command again and it prints `nothing to do`. **When you restart the server with `--reset`, use a new
`--state` folder too**, because the old one remembers that the work is done.

| Exit code | Meaning |
|---|---|
| 0 | every ticket is finished. Tickets without a `ticket_id` cannot be answered and are only reported |
| 1 | some tickets could not be finished, for example because the API stayed down. Run the same command again |
| 2 | Ollama is not running or the model is missing. Nothing was sent |
| 3 | another agent is using this state folder |

## See why a ticket ended the way it did

```bash
./trace.sh --state state            # list the tickets
./trace.sh --state state S07        # every step: model answers, API attempts, rule, facts, plan
./trace.sh --state state S07 --full # the same as JSON, with the exact prompts
```

Traces contain what customers wrote, so treat the state folder as personal data.

## Tests

```bash
./test.sh
```

No model needed: they use recorded model answers against the real `server.py`. They include a `kill -9` before and after
every API call and database commit, repeated random kills with failures switched on, an API that goes down and comes back,
and malformed tickets.

## Evaluation

```bash
./eval.sh                                                       # two prompts on every ticket set (slow: about an hour)
./eval.sh --options summary list --sets examples --runs 3       # stability from run to run
./eval.sh --options summary --sets attacks attacks2                # prompt injections
./eval.sh --options summary qwen3.5:2b/summary                  # another model: [model/]prompt
```

Each run starts a fresh server with failures on, runs `./run.sh`, and scores the server's ledger. The report shows how
many tickets are fully right, how many had a dangerous outcome, whether runs agree, and the speed. Reports are in
[evals/results](evals/results); `final.md` and `final-stability.md` describe the current agent.

Expect about 8 seconds of model time per ticket on an M1 with 8 GB, and about twice that without a GPU.

| Set | Tickets | Use |
|---|---|---|
| `examples` | 14 | the tickets that came with the exercise |
| `dev` | 30 | ours, for tuning prompts |
| `heldout` | 52 | ours, only for measuring |
| `attacks` | 44 | prompt injections and tricks, see [evals/attacks.py](evals/attacks.py) |
| `attacks2` | 20 | more attacks, written before fixing what `attacks` found |

Our own tickets are written in [evals/build_sets.py](evals/build_sets.py).

## Settings

| Variable | Default | |
|---|---|---|
| `AGENT_MODEL` | `qwen3.5:4b` | any Ollama model |
| `AGENT_PROMPT` | `summary` | `summary`, `list` or `checklist` |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | |
| `AGENT_MODEL_PARALLEL` | `1` | model calls at the same time |

## Where things are

| File | What it does |
|---|---|
| `agent/runner.py` | the workflow. **Start reading here** |
| `agent/policy.py` | rules P1 to P9, no model and no network |
| `agent/store.py` | saved plans, progress and trace events (SQLite) |
| `agent/api.py` | retries and idempotency keys |
| `agent/understand.py`, `prompts/` | everything the model is asked |
| `agent/safety.py` | keyword alarms next to the model's own |
| `agent/language.py`, `agent/replies.py` | reply language and wording |
| `evals/run.py` | the evaluation |

## Use of AI assistants

The code, tests, test tickets and documents were written with Claude Code (Claude Opus 5.6), from a design discussed step by
step beforehand. The agent itself only uses the local model.
