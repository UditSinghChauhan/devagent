# DevAgent: An AI-Powered Multi-Agent Platform for Intelligent Software Development Assistance

[![CI](https://github.com/UditSinghChauhan/devagent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/UditSinghChauhan/devagent/actions/workflows/ci.yml)

DevAgent gives one language model real GitHub issues to fix, inside different agent harnesses, and records what each one submits.

**The question:** with the same model and the same budget, does a harness that checks its own patches submit fewer wrong ones, and how many correct ones does that cost?

## See it work

**[Open the replay site](https://uditsinghchauhan.github.io/devagent/)** to follow an attempt step by step: every command, every edit, the test it wrote, the patch and the verdict.

[![The replay of one attempt by the pipeline on a sqlglot issue. It carries the label "Development run, not a result". The pipeline submitted a wrong patch, although its own test was right.](docs/images/replay-sqlglot.png)](https://uditsinghchauhan.github.io/devagent/#/attempt/tobymao__sqlglot-6389__P__1)

## How the pipeline works

The pipeline, called P, splits the work between roles that all use the same model. Before any patch exists, it writes a test that shows the bug.

![The Code Explainer, the Test Generator and the Test Reviewer work in turn. Without a valid test, the pipeline abstains. With one, the Code Generator writes a patch for the gate. If the gate passes it, the Documentation Writer adds a summary and the patch is submitted. If not, the Debugger repairs it, up to three times, and then the pipeline abstains.](docs/images/pipeline.svg)

- **The gate** lets a patch through if P's test, which failed on the original code, now passes, and no related test that passed before breaks ([`gate.py`](https://github.com/UditSinghChauhan/devagent/blob/b547615679b79e7e9867a38f1adcd51769ad812f/backend/devagent/swe/pipeline/gate.py#L1-L8)).
- **The abstain rule:** without a valid test, or if the gate still rejects the patch after three repair rounds, P submits nothing ([`graph.py`](https://github.com/UditSinghChauhan/devagent/blob/b547615679b79e7e9867a38f1adcd51769ad812f/backend/devagent/swe/pipeline/graph.py#L29-L53)).

## The three harnesses

| | What it is |
|---|---|
| **B0** | [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) 2.4.6, an open-source agent that works through a shell. It is the reference ([`baseline_b0.py`](https://github.com/UditSinghChauhan/devagent/blob/b547615679b79e7e9867a38f1adcd51769ad812f/backend/devagent/swe/baseline_b0.py#L1-L27)) |
| **B1** | One agent with DevAgent's tools. It decides by itself when its patch is ready ([`baseline.py`](https://github.com/UditSinghChauhan/devagent/blob/b547615679b79e7e9867a38f1adcd51769ad812f/backend/devagent/swe/baseline.py#L1-L22)) |
| **P** | The pipeline above |

**The same for all three:** the model (`gemini-3.1-flash-lite`, high thinking), the tasks, the limits of 60 model calls and 60 minutes of active time, the sandbox, the rule that extracts the patch, and the graders. B1 and P also share their tools.

## Results

**The evaluation is running. Results will be added when it is finished.**

It was pre-registered: the question, the 30 tasks, the limits and the analysis were frozen before any evaluation run, at the tag [`v1-prereg-freeze`](https://github.com/UditSinghChauhan/devagent/blob/v1-prereg-freeze/docs/plan/PREREGISTRATION.md). The files of that freeze are not on `main` yet. The [copy on `main`](https://github.com/UditSinghChauhan/devagent/blob/b547615679b79e7e9867a38f1adcd51769ad812f/docs/plan/PREREGISTRATION.md) is an earlier draft.

## Engineering

- **Resumable runs.** A run takes days and stops for quotas, outages and a sleeping PC. State is saved after every model turn, and the next start continues from there ([`campaign.py`](https://github.com/UditSinghChauhan/devagent/blob/b547615679b79e7e9867a38f1adcd51769ad812f/backend/devagent/swe/campaign.py#L1-L23)). An attempt that spans a sleep is run again and never scored ([`suspend.py`](https://github.com/UditSinghChauhan/devagent/blob/b547615679b79e7e9867a38f1adcd51769ad812f/backend/devagent/swe/suspend.py#L1-L23)).
- **Network-isolated sandbox.** The agent's commands run in a Docker container without a network, with limits on CPU, memory and processes ([`sandbox.py`](https://github.com/UditSinghChauhan/devagent/blob/b547615679b79e7e9867a38f1adcd51769ad812f/backend/devagent/swe/sandbox.py#L493-L504)). Model calls are made outside it.
- **Two graders.** The official SWE-rebench grader decides. DevAgent's own grader runs beside it, and a disagreement stops the run ([`grading.py`](https://github.com/UditSinghChauhan/devagent/blob/b547615679b79e7e9867a38f1adcd51769ad812f/backend/devagent/swe/grading.py#L1-L17)).
- **Tests and CI.** On the commit linked here, [CI](https://github.com/UditSinghChauhan/devagent/actions/runs/52529326962) ran 2,595 Python tests, tested the replay site in a browser at phone and desktop width with accessibility checks, and scanned the full git history for secrets. Another 22 tests need Docker, so CI leaves them out.

## Limits

- **Later commits in the task images are not checked yet.** Each image holds the project's git history. If that includes commits made after the task's starting point, an agent could have read the real fix. The images and every recorded command will be checked when the run is finished, and [the plan for that](https://github.com/UditSinghChauhan/devagent/blob/b547615679b79e7e9867a38f1adcd51769ad812f/docs/plan/HISTORY_AUDIT.md) was written before any result table.
- **The tasks are small:** 30 Python issues, each with a reference fix of at most 30 lines in one source file, and tests that run without a network.
- **One model, and one attempt per task and harness.** Variation between attempts isn't measured.
- **30 tasks can miss a real difference.** The pre-registration gives the [chances](https://github.com/UditSinghChauhan/devagent/blob/v1-prereg-freeze/docs/plan/PREREGISTRATION.md#9-what-30-tasks-can-and-cant-show).
- **The run is not blind.** Its log shows each verdict as it is graded. No decision may be based on them.

## Run it

**The replay site** needs Node 22 or newer, and no API key:

```bash
cd web
npm ci
npm run dev
```

**The tests** need Python 3.10 or newer, and no API key:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -m "not docker"
```

**A run of the harnesses** also needs Docker and a Gemini API key in `.env` (copy `.env.example`). `python scripts/doctor.py --no-write` checks the machine. The commands to start, resume and replay a run are at the top of [`run_campaign.py`](https://github.com/UditSinghChauhan/devagent/blob/b547615679b79e7e9867a38f1adcd51769ad812f/scripts/run_campaign.py#L1-L20). Running one makes paid or quota-limited model calls.

## The paper study

An earlier study on this platform asked how the scope of an agent's memory, its own role's episodes or every role's, affects code generation and debugging. Its two pilots are preliminary: one seed, one model and no significance test, so they support no claim either way. [The paper study](docs/PAPER_STUDY.md) describes them and the platform behind them.
