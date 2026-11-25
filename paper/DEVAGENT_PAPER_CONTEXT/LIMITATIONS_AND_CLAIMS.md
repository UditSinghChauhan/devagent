> Generated from the DevAgent repository for Claude Web research context. This package is a derived evidence/context snapshot. The repository experiment artifacts remain the source of truth.

# Limitations and claims

*Source: `paper/evidence/experiment_facts.md` §17–§18, which cites the artifact
path for every number behind these statements. Section references below (§N) are
to `EXPERIMENT_FACTS.md`.*

**This is the boundary file.** If a sentence in the manuscript is not supported
by Part 1 below, it does not go in the paper.

---

# Part 1 — SUPPORTED CLAIMS

Each is directly evidenced by recorded pilot-02 artifacts.

1. **The code-generation task set no longer exhibits a complete ceiling.**
   7/12 under each condition, versus 15/15 in pilot-01.
   *Evidence: `experiments/pilot-02/matrix.json`; `experiments/pilot-01/matrix.json`.*

2. **Debugging remains at or near ceiling.** 12/12 under S0 and S1, 11/12 under
   S2. Single-operator faults with an observable failing test appear repairable
   by this model largely without retrieved context.
   *Evidence: `experiments/pilot-02/matrix.json`.*

3. **One harmful outcome occurred.** `db2-eval-12`, S0 pass → S2 fail.
   *Evidence: `experiments/pilot-02/aggregate.json` → `harmful: 1`.*

4. **No rescued outcomes were observed.** `rescued: 0` over 48 pairs.
   *Evidence: `experiments/pilot-02/aggregate.json`.*

5. **Memory adds measurable retrieval and input-token overhead.** ~56% more input
   tokens (35,231 vs 22,576) and ~66 ms retrieval latency per call, for no
   measured outcome benefit on this task set.
   *Evidence: `experiments/pilot-02/tables.json` → `table_4_cost_latency`,
   `table_3_retrieval`.*

6. **The two memory scopes genuinely differed on 17 of 24 items** and were
   identical on 7, measured from recorded episode ids rather than condition
   names.
   *Evidence: `experiments/pilot-02/aggregate.json` → `scope_contrast`.*

7. **The apparatus is internally consistent and reconciles end to end.** 152
   independent checks recomputed from the per-item rows; the frozen store, the
   embedding identity, the model identity and the leakage boundaries all hold.
   *Evidence: `paper/evidence/provenance/reconciliation_report.md`.*

8. **The difficulty screen is decidable and was applied before execution**, and
   it rejects pilot-01's task set.
   *Evidence: `backend/devagent/experiment/difficulty.py`;
   `experiments/pilot-02/config.json` → `task_selection: "outcome_blind"`.*

### Three scope facts that must accompany any description of the study

*Reproduced from `EXPERIMENT_FACTS.md` §19. These must appear, unmodified in
substance, wherever the study's scope is described.*

1. **The Test Generator agent is not implemented and test generation was not
   studied.** The research question names three task types; two were measured
   (L16, L18).
2. **S3 (`OTHER_ROLES`) is implemented but was not part of either pilot.** The
   conditions run were S0, S1 and S2 only (L19).
3. **The pilot evaluates role-specialised agents independently**, each with no
   memory, own-role memory, or all-roles memory. It is **not** a fully
   orchestrated multi-agent execution workflow: no orchestration loop, no handoff
   between agents, no multi-turn collaboration. The shared episode store is the
   only channel between roles (L20).

### Required wording for supported claims

Use *"preliminary"*, *"descriptive"*, *"pilot"*, *"on this task set"*,
*"we observed"*. Never *"significant"*, *"improves"*, *"outperforms"*,
*"demonstrates that"*, *"proves"*, or *"in general"*.

---

# Part 2 — NOT SUPPORTED

Do not write any of these, in any phrasing.

1. **That memory improves performance.** S0 and S1 are identical at 19/24 each;
   S2 is one item lower. Nothing here is evidence of improvement.

2. **That memory degrades performance generally.** A single harmful item over 48
   pairs is fully compatible with noise.

3. **That cross-role retrieval (S2) is superior.** It is not higher on any cell.

4. **That cross-role retrieval is inferior.** One item's difference at n = 24,
   with an effective contrast denominator of 17, supports no such conclusion.

5. **Any statistical significance.** No hypothesis test was run, no p-value
   exists, no confidence interval was computed, and none may be reported.

6. **Any generalization** beyond one model snapshot, one seed, one prompt
   version, one 24-item task set and two task types.

7. **Any causal claim** about memory, beyond the descriptive statement that these
   recorded conditions produced these recorded outcomes.

8. **That the harmful item demonstrates a mechanism of harm.** It is one
   observation; the cause was not isolated.

### Also not supported — novelty claims

Each is refuted by a source in our own bibliography
(`LITERATURE_AND_CITATIONS.md`):

| Never write | Refuted by |
|---|---|
| "Episodic memory for coding agents is novel." | ExpeRepair [1], PMCoder [11] |
| "Shared memory for multi-agent systems is novel." | G-Memory [2], Smarter Together [5] |
| "Cross-role transfer is unexplored." | **AFTER [9]** — cross-role transfer is an explicit controlled setting |
| "No prior work studies experience reuse." | SWE-ContextBench [6], [7], [8] |
| "Role-aware retrieval is novel." | **RCR-Router [4]** — role-aware context routing |
| "We are the first to …" | Nothing in the bibliography supports a priority claim |

The gap is **empirical**. Use the bounded construction:

> "Within the scope of the literature reviewed for this study, we did not
> identify a controlled ablation that varies retrieval scope — own-role versus
> cross-role — within a fixed multi-agent software-development workflow, on
> executable SDLC tasks, while holding the retrieval policy, episode store and
> prompts fixed, and jointly recording task outcomes, retrieval characteristics
> and inference cost."

Do not upgrade "we did not identify" into "there is no".

---

# Part 3 — KNOWN LIMITATIONS

*Canonical list, reproduced from `EXPERIMENT_FACTS.md` §18. **L1–L20 is the one
numbering scheme used across this whole package**; cite these labels rather than
introducing new numbering.*

### Statistical conclusion validity

- **L1 — Small pilot.** 24 held-out items, 72 scored rows, 48 comparison pairs.
  No power analysis was performed; the pilot is not powered to detect a plausible
  effect.

### Internal validity

- **L2 — One seed, one order, no repetition.** Seed 0, manifest order. Run-to-run
  variance at `temperature = 1.0` is entirely unmeasured — the same condition was
  never repeated, so the pilot cannot distinguish a one-item difference from
  noise. With L1, this is why no inferential claim appears anywhere.
- **L3 — Limited effective scope contrast.** S1 and S2 retrieved identical episode
  sets on 7 of 24 items, so those items carry no S1-vs-S2 treatment contrast and
  the effective denominator for any S1-vs-S2 statement is **17, not 24**. Among the
  5 code-generation items that failed under every condition, 3 were in that
  identical set (§20).
- **L4 — Prompt-cache hits** occurred on exactly those 7 items. They do not affect
  correctness measurement but make S2's latency non-comparable.
- **L5 — `git_revision` is null** in both configurations: the runs predate any
  commit, so source state is pinned only by artifact hashes and the working tree.
- **L6 — Runtime pacing is not recorded.** `pace_seconds` is a CLI argument that is
  not persisted into any artifact, so 93.4% of pilot-01's wall clock is
  unattributable and its timing and token figures are marked *not interpreted*.
  See `paper/evidence/provenance/PILOT01_TIMING_NOTE.md`.

### Construct validity

- **L7 — Debugging is still at ceiling** (12/12, 12/12, 11/12), so half the task
  set carries almost no discriminating power.
- **L8 — Single-mutation debugging.** Faults are single deterministic operator
  mutations, too localisable for this model — the direct cause of L7. A harder
  fault model is needed.
- **L9 — Code-generation failures are concentrated in the same five items** across
  all conditions, so the number of items that *could* have shown a difference is
  small.
- **L10 — Synthetic authored tasks.** Small single-module Python exercises, not
  repository-scale or real-world issues. External validity to real software work is
  not established.
- **L11 — The warm-up corpus is small and uniformly successful** (12 episodes, all
  passes), so the store holds no failure episodes for the debugger to draw on — a
  property of this pilot, not of the design.
- **L12 — Success is a binary hidden-suite pass.** Partial correctness, code
  quality and maintainability are not measured.

### External validity

- **L13 — One model, one snapshot.** `gemini-3.1-flash-lite` only, and it is not
  the project's default model; it was selected under a free-tier quota constraint
  and frozen before execution.
- **L14 — One prompt version** per role; prompt sensitivity is unmeasured.
- **L15 — Local sandbox limitations.** Execution is a resource-limited local
  subprocess (30 s wall, 20 s CPU, 2 GiB, output caps) with **process isolation
  only** — no container, no seccomp, no OS-level isolation — and Python only. It is
  a controlled execution environment, not a secure sandbox, and it is
  single-language.

### Scope of the study as executed

- **L16 — Two task classes only.** Code generation and debugging. The research
  question names three; the third was not studied.
- **L17 — Two implemented agent roles only.** Code Generator and Debugger.
  "Cross-role" therefore means exactly one foreign role in this pilot.
- **L18 — The Test Generator agent is not implemented**, which is why L16 and L17
  hold. It remains planned work.
- **L19 — S3 (`OTHER_ROLES`) was implemented but not run.** The pure cross-role
  condition, which would isolate foreign-role episodes, is unmeasured.
- **L20 — Agents are evaluated independently, not as an orchestrated workflow.**
  Each item is handled by a single role in a single attempt. There is no
  multi-agent orchestration loop, no inter-agent handoff and no multi-turn
  collaboration; the shared episode store is the only channel between roles. The
  paper must not describe this as a fully orchestrated multi-agent execution
  workflow.

### Reporting consequences

- **No cost figures.** No price table is shipped; token counts are reported instead
  (`cost_usd` is null in every artifact).
- **No cross-pilot cost or timing comparison** is presented, per L6.

---

# Part 4 — FUTURE WORK

Every item traces to a numbered limitation above, not to a wish list.

1. **Multiple seeds and repeated runs** (→ L1, L2). The single highest-value next
   step: without repetition, no result at this scale can be interpreted.
2. **A harder fault model for debugging** — multi-site or semantic faults, so the
   debugging condition leaves the ceiling as code generation did (→ L7, L8).
3. **More held-out items, preceded by a power analysis** before any inferential
   claim is attempted (→ L1).
4. **A design that guarantees an effective scope contrast**, or reporting that
   pre-registers the effective denominator (→ L3, L4).
5. **A second model and a second prompt version**, to test whether anything
   observed is a property of the configuration rather than the variable
   (→ L13, L14).
6. **Run the S3 (`OTHER_ROLES`) condition**, implemented but unrun, to isolate
   purely foreign-role episodes (→ L19).
7. **Implement the Test Generator agent**, covering the third task type in the
   research question and giving cross-role retrieval more than one foreign role
   (→ L16, L17, L18).
8. **Richer warm-up corpora, including failure episodes**, so retrieval has
   something other than successes to offer (→ L11).
9. **Repository-scale tasks** for external validity (→ L10).
10. **Stronger execution isolation** (container or seccomp) and multi-language
    support, if the task set broadens (→ L15).
11. **Persist `pace_seconds` and `git_revision`** into the run configuration so
    duration and source state are interpretable from artifacts alone (→ L5, L6).
12. **Orchestrated multi-agent execution** — handoff between roles, multi-turn
    collaboration — which this study deliberately does not attempt (→ L20).

**Wording rule for this section.** Future work is what will be *measured*, never
what will be *found*. Do not write that a larger study "will show" anything.
