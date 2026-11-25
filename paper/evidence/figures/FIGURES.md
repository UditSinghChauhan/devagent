# Figures — captions, notes and provenance

Four figures. Each has a source file, a caption, the annotations it must carry,
and the artifact it traces to. Read this before plotting anything.

Figures 1 and 2 are Mermaid sources (`.mmd`) — render with the Mermaid CLI or a
Mermaid-aware editor and export to SVG/PDF. Figures 3 and 4 are **data plus
plotting constraints**, not images: the JSON carries `annotation_required` and
`forbidden` fields that are part of the specification, not suggestions.

---

## Figure 1 — System architecture

**Source:** `figure1_architecture.mmd` · **Component map:**
`figure1_components.csv`

**Caption.** *Figure 1. The DevAgent research apparatus. A task is routed by
deterministic rules to one of two role-specialised agents, which calls a
provider-agnostic LLM gateway. The candidate it returns is executed against a
hidden test suite in a resource-limited local sandbox, and the scored outcome is
written as a per-item record. Retrieved episodic memory reaches an agent only as
the optional `memory_context` field of its request: agents never query the store,
embed text, or choose a scope.*

**Flow shown:** task → router → Code Generator / Debugger → LLM gateway → Gemini
provider → execution and evaluation → per-item record, with the episodic-memory
retrieval path entering the agent only through `memory_context`.

**Provenance.** Every box names a module verified to exist in the repository;
`figure1_components.csv` maps box → source file. Configuration values (top_k,
threshold, embedding model and dimension, store identity) are from
`experiments/pilot-02/config.json`.

**Notes and constraints.**

- **Only implemented components appear.** The Test Generator agent, HTTP API, UI,
  container and router orchestration loop do not exist and must not be drawn.
- The dashed edge from the leakage choke point is load-bearing: retrieved context
  passes the same audited barrier as a hand-written prompt.
- The `memory_context = None` branch is the S0 condition. It is the same pipeline
  with nothing eligible, **not** a second agent or a second prompt path.
- Present this as the *research apparatus* architecture, never as a product or
  deployment architecture.

---

## Figure 2 — Experimental workflow

**Source:** `figure2_workflow.mmd`

**Caption.** *Figure 2. The pilot-02 workflow. Task construction and difficulty
screening complete before any model call (the outcome-blind barrier). The warm-up
corpus is executed with no memory, its episodes are indexed, and the store is then
frozen. Every held-out item is evaluated under S0, S1 and S2 against that same
frozen snapshot. The evaluation stage has no write path back into the store, and
held-out material is barred from it in both directions.*

**Flow shown:** task manifest → warm-up corpus → episode indexing → frozen store
→ S0/S1/S2 evaluation → execution and evaluation → JSONL results → aggregate
metrics.

**The leakage barrier is drawn explicitly.** Two dashed barriers appear, and both
are enforced in code with a test behind each:

1. **Outcome-blind barrier** (amber) — no model output exists before it; no task
   is selected, rejected or ranked on any observed result.
2. **No write-back / no leakage barrier** (red) — evaluation writes nothing to the
   frozen store; held-out items have no episode in the corpus; hidden test cases
   never enter a prompt or an episode.

**Provenance.** Phases from `experiments/pilot-02/summary.json` and
`backend/devagent/experiment/{campaign,runner,preconditions}.py`. Manifest hashes,
store identity and episode count from `experiments/pilot-02/config.json`.

**Notes.** Neither barrier is decorative — if either is omitted, the figure no
longer shows why the comparison is controlled, which is the paper's central
methodological claim.

---

## Figure 3 — Pilot-02 code-generation success rate

**Source data:** `figure3_code_generation.csv` (the three primary bars),
`figure3_success_rate.csv` (all conditions and task types, for reference),
`figure3_success_rate.json` (plotting specification)

**Caption.** *Figure 3. Code-generation success rate under the three retrieval
scopes in pilot-02 (difficulty-controlled preliminary pilot). All three
conditions resolve 7 of 12 held-out code-generation items. The bars are identical
by measurement, not by rounding: the same five items fail under S0, S1 and S2.*

**Values — these and no others:**

| Condition | Scope | Successes / completed | Rate |
|---|---|---|---|
| S0 | NONE | **7/12** | 0.5833 |
| S1 | OWN_ROLE | **7/12** | 0.5833 |
| S2 | ALL_ROLES | **7/12** | 0.5833 |

**Required annotations.**

- Print the explicit denominator on or beside every bar: `7/12`, `7/12`, `7/12`.
- Draw the three bars at **exactly** the same height, in the same colour.
- State in the caption that the same five items fail under all three conditions
  (`cg2-eval-04`, `cg2-eval-05`, `cg2-eval-07`, `cg2-eval-10`, `cg2-eval-12`).
- Y-axis is `held-out items passed / items completed`, starting at 0, ending at 1.

**Forbidden.**

- Truncated or non-zero-based y-axis.
- Any difference in height, colour, ordering or emphasis between the conditions.
- A trend line, arrow, gradient or annotation implying an ordering or improvement.
- Error bars, confidence intervals or significance stars — none was computed.
- Pooling pilot-01 and pilot-02 on one axis.

**Provenance.** `experiments/pilot-02/chart_success_rate.json`,
`matrix.json`, `items.jsonl`; manifest `pilot-2026-09-08-v2`, model snapshot
`gemini-3.1-flash-lite`.

**Note.** Debugging (12/12, 12/12, 11/12) is a separate series. If it is shown on
the same axes, both denominators must be visible; it must never be averaged with
code generation into one bar.

---

## Figure 4 — Eligible pool versus retrieved episodes, by scope

**Source data:** `figure4_role_composition.csv`, `figure4_role_composition.json`

**Caption.** *Figure 4. Retrieval scope changes which episodes are **eligible**,
not how many are retrieved. S0 has an empty eligible pool and retrieves nothing.
S1 draws 3 episodes per item from the 6 same-role episodes; S2 draws the same 3
per item from all 12. Both memory conditions therefore retrieve 72 episodes over
24 items; only the pool and the role mix differ.*

**Values:**

| Condition | Eligible pool (per item) | Retrieved (per item) | Retrieved total | from code_generator | from debugger |
|---|---|---|---|---|---|
| S0 | 0 | 0 | 0 | — | — |
| S1 | 6 | **3** | 72 | 36 | 36 |
| S2 | 12 | **3** | 72 | 38 | 34 |

**Required annotations.**

- Plot the eligible pool and the retrieved count as **two clearly distinct
  series** — e.g. a light outline bar for the pool, a solid bar for what was
  actually retrieved.
- Label the retrieved series with its constant value: **3 episodes per item under
  both S1 and S2**, capped by `top_k = 3`.
- State that S0's eligible pool is 0 and that it retrieves nothing.

**Forbidden.**

- **Any encoding that implies S2 retrieved more context than S1 — it did not.**
  This is the specific misreading the two-series design exists to prevent.
- Showing the eligible pool alone, without the retrieved count beside it.
- Presenting the role split as an outcome or performance measure.
- Converting S0's null similarity statistics to zero (see Table 3).

**Provenance.** `experiments/pilot-02/tables.json` (`table_3_retrieval`) and
`items.jsonl` (`role_composition`, `retrieved_episode_ids`, `candidate_count`);
store `pilot-02-v1@41a6c8e52681`, 12 episodes; policy cosine, `top_k = 3`,
threshold 0.3.

**Note.** The similarity threshold never bound in either memory condition —
`top_k` was always the binding constraint, so exactly 3 episodes were retrieved on
every item. Role composition is derived from recorded episode ids, never assumed
from the condition's name.

---

## Rules common to all four figures

1. Pilot-01 and pilot-02 are never plotted together.
2. Every rate carries its denominator on the figure itself.
3. Identical values are drawn identically and described as identical.
4. Nothing inferential appears — no error bars, intervals or significance marks,
   because none was computed.
5. `null` is rendered as `—`, never as 0.
