> Generated from the DevAgent repository for Claude Web research context. This package is a derived evidence/context snapshot. The repository experiment artifacts remain the source of truth.

# Pilot results

*Sources: `experiments/pilot-01/config.json`, `experiments/pilot-01/matrix.json`,
`experiments/pilot-01/aggregate.json`, `experiments/pilot-01/summary.json`,
`experiments/pilot-02/config.json`, `experiments/pilot-02/matrix.json`,
`experiments/pilot-02/aggregate.json`, `experiments/pilot-02/tables.json`,
`experiments/pilot-02/summary.json`, `experiments/pilot-02/items.jsonl`.
Reconciled by `paper/evidence/provenance/verify_pilot02.py` — 152 checks, 0
failures.*

> ## ⚠ PRELIMINARY EVIDENCE
>
> Both runs are **pilots**: one seed, one fixed item order, one model snapshot,
> one prompt version, descriptive statistics only. **No significance test, no
> p-value, no confidence interval and no effect size was computed for any number
> in this file, and none may be reported.** These numbers establish that the
> apparatus produces sound, reconcilable measurements and indicate whether the
> task set can discriminate. They are not powered to detect an effect.

> ## ⚠ THE TWO PILOTS ARE NEVER POOLED
>
> Different task sets, different difficulty screening, different episode stores.
> Their outcome counts must never be added, averaged, or plotted on a shared
> success axis. They are reported in separate sections below and compared only
> field-by-field in Table 6.

---

## 1. Pilot-01 — the ceiling-effect exploratory run

**Purpose in the paper: a methodological finding, not a results contribution.**

| Field | Value |
|---|---|
| experiment_id | `pilot-01` |
| Task set | `pilot-2026-09-08-v1`, **unscreened** (no difficulty protocol) |
| Held-out items | 30 (15 code generation + 15 debugging), 8 families |
| Warm-up items | 16 planned; 14 completed, so the store holds **14** episodes |
| Scored rows | 90 |
| Provider / model | `gemini` / `gemini-3.1-flash-lite` |
| Wall clock | 14,602.65 s |

### Outcome

| Condition | Code generation | Debugging | Overall |
|---|---|---|---|
| S0 (NONE) | 15/15 = 1.00 | 15/15 = 1.00 | 30/30 |
| S1 (OWN_ROLE) | 15/15 = 1.00 | 15/15 = 1.00 | 30/30 |
| S2 (ALL_ROLES) | 15/15 = 1.00 | 15/15 = 1.00 | 30/30 |

**90/90 successes. Rescued 0, harmful 0, unchanged 60 over 60 pairs.**

### What this means

A run at ceiling measures the **apparatus**, not the variable. With every item
passing under every condition, retrieval scope had no room to show any effect in
either direction. Pilot-01 therefore provides **no evidence about retrieval
scope** and must not be presented as a result.

Two facts about pilot-01 that the paper should state:

- Its 2 warm-up losses were **provider failures**, recorded as infrastructure
  failures and excluded from success rates rather than counted as model failures.
- It carries **no `scope_contrast` field** — that measurement was added after
  pilot-01, so whether S1 and S2 actually differed in that run is unknown.

Pilot-01 is retained unmodified and hash-locked at
`experiments/pilot-01.lock.json`; all 8 artifacts verify byte-identical.

---

## 2. Pilot-02 — the difficulty-controlled preliminary run

**This is the run the paper's results section is built on.**

| Field | Value |
|---|---|
| experiment_id | `pilot-02` |
| Task set | `pilot-2026-09-08-v2`, hash `sha256:f1d04d3f2a8812…` |
| Difficulty protocol | `difficulty-2026-09-08-v1.1`, `task_selection: outcome_blind` |
| Held-out items | 24 (12 code generation + 12 debugging), 6 families, 4 items each |
| Warm-up items | 12 (6+6); **12 completed, 12 episodes indexed** |
| Scored rows | 72 (24 items × 3 conditions) |
| Provider / model | `gemini` / `gemini-3.1-flash-lite`, temperature 1.0, max_tokens 16000 |
| Store | `pilot-02-v1@41a6c8e52681`, frozen, 12 episodes, cosine, `top_k=3`, threshold 0.3 |
| Embedding | `minilm` → `chroma-onnx`, `all-MiniLM-L6-v2`, 384d |
| Wall clock | 895.32 s |

### 2.1 Outcomes by condition and task type

*Source: `experiments/pilot-02/matrix.json`. Denominators are 12 per cell.*

| Condition | Task type | Planned | Completed | Successes | Rate | Provider fail | Infra fail |
|---|---|---|---|---|---|---|---|
| S0 (NONE) | code generation | 12 | 12 | **7** | 0.5833 | 0 | 0 |
| S0 (NONE) | debugging | 12 | 12 | **12** | 1.0000 | 0 | 0 |
| S1 (OWN_ROLE) | code generation | 12 | 12 | **7** | 0.5833 | 0 | 0 |
| S1 (OWN_ROLE) | debugging | 12 | 12 | **12** | 1.0000 | 0 | 0 |
| S2 (ALL_ROLES) | code generation | 12 | 12 | **7** | 0.5833 | 0 | 0 |
| S2 (ALL_ROLES) | debugging | 12 | 12 | **11** | 0.9167 | 0 | 0 |

Per condition overall: **S0 19/24 (0.7917), S1 19/24 (0.7917), S2 18/24
(0.7500)**.

All 72 planned rows were recorded and completed. Debugging successes equal
`fixed` in every cell, and `reproduced_failure = 12` in every debugging cell —
each injected fault was observable before repair, as the protocol requires.

**Critical detail for honest reporting.** The three code-generation rates are not
merely equal in count — **the same five items fail under all three conditions**:
`cg2-eval-04`, `cg2-eval-05`, `cg2-eval-07`, `cg2-eval-10`, `cg2-eval-12`. Draw
those three bars at the same height, and do not describe the pattern as a trend.

### 2.2 Outcome changes

*Source: `experiments/pilot-02/aggregate.json`. 48 pairs = 24 items × {S1, S2}
against S0.*

| Classification | Count |
|---|---|
| **rescued** (S0 fail → memory pass) | **0** |
| **harmful** (S0 pass → memory fail) | **1** |
| **unchanged** | **47** |

The single harmful case: **`db2-eval-12` under S2** (debugging). S0 pass, S1
pass, S2 fail; the repaired program left 1 of 8 tests failing; not a cache hit;
its S2 retrieval set differs from its S1 set. **One item is one item** — an
observation to report, not an effect.

### 2.3 Scope contrast (S1 vs S2) — measured, not assumed

*Source: `experiments/pilot-02/items.jsonl` → `retrieved_episode_ids`,
`scope_contrast`.*

Contrast is computed by comparing the **ordered retrieved episode ids actually
recorded on each row**, never inferred from the condition's name.

| Measure | Value |
|---|---|
| Items compared | 24 |
| Retrieval sets **differing** | **17** |
| Retrieval sets **identical** | **7** |
| Contrast rate | 0.7083 |
| Mean shared episodes | 2.25 of 3 |

The 7 identical items: `cg2-eval-04`, `cg2-eval-09`, `cg2-eval-10`,
`cg2-eval-12`, `db2-eval-02`, `db2-eval-09`, `db2-eval-10`. On these, S1 and S2
produced the **same prompt**, so they carry no S1-vs-S2 treatment contrast at
all — and the provider served a cache hit for exactly that reason.

**Any S1-vs-S2 statement in the paper must carry the denominator 17/24, not
24/24.** This is a methodological point worth making in its own right: a nominal
condition is not automatically a distinct treatment.

### 2.4 Retrieval statistics

*Source: `experiments/pilot-02/tables.json` → `table_3_retrieval`.*

| | S0 | S1 | S2 |
|---|---|---|---|
| items | 24 | 24 | 24 |
| abstentions | 24 | 0 | 0 |
| abstention rate | 1.0 | 0.0 | 0.0 |
| mean eligible candidates | 0.0 | 6.0 | 12.0 |
| mean episodes retrieved | 0.0 | 3.0 | 3.0 |
| mean top similarity | **null** | 0.6099 | 0.6268 |
| mean similarity | **null** | 0.5136 | 0.5395 |
| mean same-family matches | 0.0 | 0.9167 | 1.4583 |
| mean retrieval latency (ms) | 0.0088 | 66.71 | 65.07 |
| episodes from code_generator | – | 36 | 38 |
| episodes from debugger | – | 36 | 34 |

Two readings the paper must get right:

- S0's similarity means are **null, not zero**: no retrieval was performed. S0
  is the same pipeline with nothing eligible, not a separate no-memory agent.
- **S2 does not supply more context than S1.** Both retrieved exactly 3 episodes
  on every item (72 each). S2 draws from a larger eligible pool (12 vs 6); the
  threshold never bound in either condition.

### 2.5 Token usage, calls, cache and latency

*Source: `experiments/pilot-02/tables.json` → `table_4_cost_latency`, plus
`items.jsonl` and `warmup.jsonl`.*

| Condition | Input tokens | Output tokens | Cache hits | Mean LLM latency (ms) |
|---|---|---|---|---|
| S0 | 22,576 | 6,750 | 0 | 5,356.58 |
| S1 | 35,231 | 6,753 | 0 | 5,480.35 |
| S2 | 35,292 | 6,794 | **7** | 3,386.99 |

- Evaluation: 93,099 input / 20,297 output over 72 calls.
- Warm-up: 11,335 input / 3,050 output over 12 calls.
- **Run total: 104,434 input, 23,347 output, 84 model calls** (estimate 84,
  budget 120). Attempts sum to 84 over 84 rows — no retry fired.
- **All 7 cache hits are under S2**, on exactly the items where S1 and S2
  retrieved an identical episode set. Caching was left at its normal setting: it
  was neither disabled to manufacture differences nor treated as an error.
- **S2's lower mean latency reflects those cache hits, not faster inference.**
- **`cost_usd` is null in every artifact.** No price table for this model ships
  with DevAgent and no price was assumed. Report tokens; never a dollar figure.

**Cost of memory: ~56% more input tokens** (35,231 / 22,576 = 1.5606) plus ~66 ms
retrieval per call, for **no measured outcome benefit** on this task set.

### 2.6 Failures

**Zero provider failures. Zero infrastructure failures.** All 72 evaluation rows
and all 12 warm-up rows have `status: "completed"`; `error_class` is null on all
72 evaluation rows. No task was substituted, replaced or re-run.

---

## 3. What changed between the pilots, and why it was legitimate

Pilot-01's ceiling could not be fixed by keeping the items the model got wrong —
selecting tasks on observed outcomes converts a controlled comparison into a
search for a difference. Instead:

1. Difficulty was defined **structurally**, as properties of the task itself
   (`difficulty-2026-09-08-v1.1`), before any candidate was written.
2. Candidates were authored, references validated, the structural screen applied,
   and mutants injected and validated — **all before the first model call**.
3. The manifest was frozen with its content hash; only then did the model run.

Four candidates were rewritten during construction because the screen rejected
them. **None was changed after any model outcome, because no model had run.** One
protocol correction (v1.1) fixed a detector that recognised `{...}` literals but
not `set()` / `dict()` constructor calls — a measurement fix, also pre-execution.

The screen rejects pilot-01's one-line exercises, which is the regression test
that the bar is real.

**Outcome: the intervention half worked.** Code generation left the ceiling
(7/12); debugging did not (12/12, 12/12, 11/12). Single-operator mutants remain
too localisable for this model, so half the task set still carries almost no
discriminating power. A harder fault model is required — this is reported as a
limitation, not hidden.
