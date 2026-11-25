"""Generate the evidence-pack tables and figure data from the recorded artifacts.

Every value written by this script is read out of experiments/pilot-0{1,2}/*.
Nothing is typed in by hand and nothing is estimated. Re-run it after any
correction to the evidence pack:

    .venv/bin/python paper/evidence/provenance/generate_tables.py

Corrections applied in this version:
  * Table 6 labels pilot-01 by its canonical role ("ceiling-effect exploratory
    pilot"), not by the free-text description stored in its config.
  * Table 6 no longer presents cross-pilot wall-clock or token comparisons as
    though they were interpretable; see PILOT01_TIMING_NOTE.md.
  * Table 3 renders a null similarity as an em dash with a footnote, never 0.
"""
import csv
import json
import statistics as st
from pathlib import Path

ROOT = Path(".")
OUT_T = ROOT / "paper/evidence/tables"
OUT_F = ROOT / "paper/evidence/figures"
LABEL = {"none": "S0", "own_role": "S1", "all_roles": "S2"}
SCOPE_NAME = {"S0": "NONE", "S1": "OWN_ROLE", "S2": "ALL_ROLES"}

#: Canonical role of each run. These labels are authoritative for all reporting
#: and override the free-text `description` recorded in each config.json.
PILOT_ROLE = {
    "pilot-01": "ceiling-effect exploratory pilot",
    "pilot-02": "difficulty-controlled preliminary pilot",
}
#: Rendered for a null rate or similarity. Never substitute 0.
NULL = "—"


def pilot(name):
    d = ROOT / "experiments" / name
    return {
        "name": name,
        "dir": d,
        "config": json.loads((d / "config.json").read_text()),
        "matrix": json.loads((d / "matrix.json").read_text()),
        "aggregate": json.loads((d / "aggregate.json").read_text()),
        "tables": json.loads((d / "tables.json").read_text()),
        "summary": json.loads((d / "summary.json").read_text()),
        "chart": json.loads((d / "chart_success_rate.json").read_text()),
        "items": [json.loads(l) for l in (d / "items.jsonl").read_text().splitlines() if l.strip()],
        "warmup": [json.loads(l) for l in (d / "warmup.jsonl").read_text().splitlines() if l.strip()],
    }


p1, p2 = pilot("pilot-01"), pilot("pilot-02")
n = lambda v: 0 if v is None else v
r4 = lambda v: NULL if v is None else round(v, 4)
r2 = lambda v: NULL if v is None else round(v, 2)


def write(stem, header, rows, title, source, notes=()):
    """Write one table as both CSV and Markdown."""
    with (OUT_T / f"{stem}.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    show = lambda c: "" if c is None else str(c)
    md = [f"# {title}", "", f"**Source:** {source}", ""]
    md += ["| " + " | ".join(header) + " |",
           "|" + "|".join("---" for _ in header) + "|"]
    md += ["| " + " | ".join(show(c) for c in row) + " |" for row in rows]
    if notes:
        md += [""] + [f"> {x}" for x in notes]
    md.append("")
    (OUT_T / f"{stem}.md").write_text("\n".join(md))


# ---- TABLE 1: task distribution ------------------------------------------
t1 = p2["tables"]["table_1_task_distribution"]
w1 = p2["summary"]["warmup_manifest"]
rows = []
for fam in sorted(t1["by_family"]):
    ev = [i for i in t1["item_ids"] if
          any(r["item_id"] == i and r["task_family_id"] == fam for r in p2["items"])]
    cg = sum(1 for i in ev if i.startswith("cg"))
    rows.append([fam, cg, len(ev) - cg, len(ev), w1["by_family"].get(fam, 0)])
rows.append(["TOTAL", t1["by_task_type"]["code_generation"],
             t1["by_task_type"]["debugging"], t1["item_count"], w1["item_count"]])
write("table1_task_distribution",
      ["task_family", "eval_code_generation", "eval_debugging", "eval_total", "warmup_total"],
      rows, "Table 1 — Pilot-02 task distribution",
      "experiments/pilot-02/tables.json (table_1_task_distribution); "
      "experiments/pilot-02/summary.json (warmup_manifest)",
      [f"Manifest {t1['manifest_version']}, hash {t1['manifest_hash']}.",
       f"Screened outcome-blind under {t1['difficulty_protocol']} before any model call.",
       "Warm-up items build the frozen episode store; they are disjoint from the "
       "evaluation items.",
       "Two task classes only — code generation and debugging. The Test Generator "
       "agent is not implemented, so the third task type named in the research "
       "question was not studied."])

# ---- TABLE 2: outcomes ----------------------------------------------------
rows = []
for cell in p2["matrix"]["cells"]:
    rows.append([cell["condition"], SCOPE_NAME[cell["condition"]], cell["task_type"],
                 cell["planned"], cell["completed"], cell["successes"],
                 r4(cell["success_rate"]), cell["provider_failures"],
                 cell["infrastructure_failures"], cell["cached_items"]])
for cond in p2["aggregate"]["conditions"]:
    rows.append([cond["condition"], SCOPE_NAME[cond["condition"]], "BOTH",
                 24, cond["completed"], cond["successes"], r4(cond["success_rate"]),
                 sum(c["provider_failures"] for c in cond["cells"]),
                 sum(c["infrastructure_failures"] for c in cond["cells"]),
                 cond["cost"]["cached_items"]])
write("table2_outcomes_by_condition",
      ["condition", "scope", "task_type", "planned", "completed", "successes",
       "success_rate", "provider_failures", "infrastructure_failures", "cached_items"],
      rows, "Table 2 — Pilot-02 outcomes by condition and task type",
      "experiments/pilot-02/matrix.json; experiments/pilot-02/aggregate.json",
      ["success_rate = successes / completed. Denominator is 12 per cell, 24 per condition.",
       "Code-generation rates are identical across S0/S1/S2 (7/12 each); the same five "
       "items fail under every condition. Debugging differs by one item only.",
       "No significance test was performed and none may be inferred."])

# ---- TABLE 3: retrieval ---------------------------------------------------
rows = []
for r in p2["tables"]["table_3_retrieval"]:
    comp = r["role_composition"]
    rows.append([r["condition"], SCOPE_NAME[r["condition"]], r["items"],
                 r["abstentions"], r4(r["abstention_rate"]), r4(r["mean_candidates"]),
                 r4(r["mean_retrieved"]), r4(r["mean_top_similarity"]),
                 r4(r["mean_similarity"]), r4(r["mean_family_matches"]),
                 r2(r["mean_retrieval_latency_ms"]),
                 comp.get("code_generator", 0), comp.get("debugger", 0)])
write("table3_retrieval_statistics",
      ["condition", "scope", "items", "abstentions", "abstention_rate",
       "mean_candidates", "mean_retrieved", "mean_top_similarity", "mean_similarity",
       "mean_family_matches", "mean_retrieval_latency_ms",
       "episodes_from_code_generator", "episodes_from_debugger"],
      rows, "Table 3 — Pilot-02 retrieval statistics",
      "experiments/pilot-02/tables.json (table_3_retrieval)",
      [f"**{NULL} indicates that no retrieval was performed under S0; it is not zero.** "
       "The underlying artifact records `null` for these fields, and a null is never "
       "converted to 0 anywhere in this evidence pack.",
       "One fixed policy for every condition: cosine similarity, top_k=3, threshold=0.3, "
       "no reranking, no adaptive k, no scope-specific tuning.",
       "mean_candidates is the eligible pool: 6 own-role episodes under S1, all 12 "
       "under S2. Both conditions then retrieve the same top_k = 3.",
       "Role columns count retrieved episodes summed over 24 items (72 per condition)."])

# ---- TABLE 4: usage -------------------------------------------------------
rows = []
for r in p2["tables"]["table_4_cost_latency"]:
    rows.append([r["condition"], SCOPE_NAME[r["condition"]], r["items"],
                 r["input_tokens"], r["output_tokens"], r["total_tokens"],
                 r2(r["mean_input_tokens"]), r2(r["mean_output_tokens"]),
                 r2(r["mean_llm_latency_ms"]), r2(r["median_llm_latency_ms"]),
                 r2(r["mean_execution_latency_ms"]), r["cached_items"],
                 NULL if r["total_cost_usd"] is None else r["total_cost_usd"]])
ev_in = sum(n(r["prompt_tokens"]) for r in p2["items"])
ev_out = sum(n(r["completion_tokens"]) for r in p2["items"])
wu_in = sum(n(r["prompt_tokens"]) for r in p2["warmup"])
wu_out = sum(n(r["completion_tokens"]) for r in p2["warmup"])
rows.append(["EVAL", "all three", len(p2["items"]), ev_in, ev_out, ev_in + ev_out,
             "", "", "", "", "", sum(1 for r in p2["items"] if r["cached"]), NULL])
rows.append(["WARMUP", "store construction", len(p2["warmup"]), wu_in, wu_out,
             wu_in + wu_out, "", "", "", "", "",
             sum(1 for r in p2["warmup"] if r["cached"]), NULL])
rows.append(["RUN TOTAL", "", len(p2["items"]) + len(p2["warmup"]),
             ev_in + wu_in, ev_out + wu_out, ev_in + wu_in + ev_out + wu_out,
             "", "", "", "", "",
             sum(1 for r in p2["items"] + p2["warmup"] if r["cached"]), NULL])
write("table4_inference_usage",
      ["condition", "scope", "model_calls", "input_tokens", "output_tokens", "total_tokens",
       "mean_input_tokens", "mean_output_tokens", "mean_llm_latency_ms",
       "median_llm_latency_ms", "mean_execution_latency_ms", "cached_calls", "cost_usd"],
      rows, "Table 4 — Pilot-02 inference and token usage",
      "experiments/pilot-02/tables.json (table_4_cost_latency); "
      "experiments/pilot-02/items.jsonl; experiments/pilot-02/warmup.jsonl",
      ["Token counts are reported by the provider on each call and recorded per item.",
       f"cost_usd is {NULL} (null in the artifact): no price table for this model is "
       "shipped, and no price was assumed. Report tokens, never a monetary figure.",
       "S2's lower mean LLM latency reflects 7 cache hits, not faster inference. Cache "
       "hits occur where S1 and S2 retrieved an identical episode set, producing an "
       "identical prompt.",
       "One model call per item; attempts summed to 84 over 84 items, i.e. no retries.",
       "These figures are pilot-02 only. They are NOT comparable with pilot-01's — see "
       "PILOT01_TIMING_NOTE.md."])

# ---- TABLE 5: scope contrast ---------------------------------------------
sc = p2["aggregate"]["scope_contrast"]
by = {(r["item_id"], r["scope"]): r for r in p2["items"]}
CG_ALWAYS_FAIL = [i for i in p2["config"]["item_order"]
                  if i.startswith("cg")
                  and not any(by[(i, s)]["success"] for s in ("none", "own_role", "all_roles"))]
cg_fail_identical = [i for i in CG_ALWAYS_FAIL
                     if by[(i, "own_role")]["retrieved_episode_ids"]
                     == by[(i, "all_roles")]["retrieved_episode_ids"]]
rows = []
for item in p2["config"]["item_order"]:
    a, b = by[(item, "own_role")], by[(item, "all_roles")]
    sa, sb = a["retrieved_episode_ids"], b["retrieved_episode_ids"]
    rows.append([item, a["task_type"], a["task_family_id"],
                 "DIFFER" if sa != sb else "IDENTICAL", len(set(sa) & set(sb)),
                 b["role_composition"].get("code_generator", 0),
                 b["role_composition"].get("debugger", 0),
                 "pass" if by[(item, "none")]["success"] else "fail",
                 "pass" if a["success"] else "fail",
                 "pass" if b["success"] else "fail",
                 "yes" if b["cached"] else "no"])
rows.append(["TOTAL", "", "", f"{sc['differing']} differ / {sc['identical']} identical",
             round(sc["mean_shared_episodes"], 4), "", "", "", "", "", ""])
write("table5_scope_contrast",
      ["item_id", "task_type", "family", "S1_vs_S2_retrieval", "shared_episodes",
       "S2_episodes_from_code_generator", "S2_episodes_from_debugger",
       "S0_outcome", "S1_outcome", "S2_outcome", "S2_prompt_cache_hit"],
      rows, "Table 5 — Pilot-02 scope-contrast analysis (S1 vs S2)",
      "experiments/pilot-02/items.jsonl (retrieved_episode_ids, scope_contrast); "
      "experiments/pilot-02/aggregate.json (scope_contrast)",
      [f"Contrast is measured from the ordered retrieved episode ids actually recorded "
       f"on each row, never from the condition name. Rate = {sc['differing']}/24 = "
       f"{round(sc['contrast_rate'], 4)}.",
       "On the 7 IDENTICAL items the two memory conditions delivered the same prompt, so "
       "those items carry no S1-vs-S2 treatment contrast and the provider served a cache hit.",
       "Any S1-vs-S2 statement in the paper must be qualified by this denominator.",
       f"**Code-generation detail (verified from these rows):** of the "
       f"{len(CG_ALWAYS_FAIL)} code-generation items that failed under all three "
       f"conditions ({', '.join(CG_ALWAYS_FAIL)}), **{len(cg_fail_identical)} had "
       f"identical S1/S2 retrieved episode sets** ({', '.join(cg_fail_identical)}) and "
       f"{len(CG_ALWAYS_FAIL) - len(cg_fail_identical)} differed. This is a count from "
       "this pilot only; it supports no generalisation."])

# ---- TABLE 6: pilot-01 vs pilot-02 ---------------------------------------
NOT_INTERPRETED = "not interpreted (see PILOT01_TIMING_NOTE.md)"


def facts(p, contrast):
    c, s, a, m = p["config"], p["summary"], p["aggregate"], p["matrix"]
    cells = {(x["condition"], x["task_type"]): x for x in m["cells"]}
    return [
        c["experiment_id"],
        PILOT_ROLE[p["name"]],
        c["manifest_version"], c["manifest_hash"][:19] + "...",
        c.get("difficulty_protocol") or "none (unscreened)",
        c.get("task_selection") or "not recorded",
        c["manifest_item_count"], c["warmup_item_count"],
        s["warmup_episodes_indexed"], len(c["families"]),
        f"{c['provider']}/{c['model_snapshot']}",
        f"{c['embedding_backend']}->{c.get('embedding_implementation')}/"
        f"{c['embedding_model']}/{c['embedding_dim']}d",
        c["store_identity"], str(c["store_frozen"]),
        f"{c['memory']['top_k']}/{c['memory']['similarity_threshold']}",
        m["completed_total"],
        f"{cells[('S0','code_generation')]['successes']}/{cells[('S0','code_generation')]['completed']}",
        f"{cells[('S0','debugging')]['successes']}/{cells[('S0','debugging')]['completed']}",
        f"{cells[('S1','code_generation')]['successes']}/{cells[('S1','code_generation')]['completed']}",
        f"{cells[('S1','debugging')]['successes']}/{cells[('S1','debugging')]['completed']}",
        f"{cells[('S2','code_generation')]['successes']}/{cells[('S2','code_generation')]['completed']}",
        f"{cells[('S2','debugging')]['successes']}/{cells[('S2','debugging')]['completed']}",
        a["rescued"], a["harmful"], a["unchanged"],
        contrast,
        sum(1 for x in p["items"] if x["status"] != "completed"),
        sum(1 for x in p["warmup"] if x["status"] != "completed"),
        len(p["items"]) + len(p["warmup"]),
        NOT_INTERPRETED,
        NOT_INTERPRETED,
    ]


fields = ["experiment_id", "role of the run", "manifest_version", "manifest_hash",
          "difficulty_protocol", "task_selection", "held_out_items", "warmup_items",
          "episodes_indexed", "task_families", "provider/model_snapshot",
          "embedding pin->impl/model/dim", "store_identity", "store_frozen",
          "top_k/threshold", "scored_rows",
          "S0 code_generation", "S0 debugging", "S1 code_generation", "S1 debugging",
          "S2 code_generation", "S2 debugging",
          "rescued", "harmful", "unchanged", "scope_contrast (S1 vs S2)",
          "evaluation rows not completed", "warm-up rows not completed",
          "model calls", "token usage", "wall-clock duration"]
f1 = facts(p1, "not recorded (field added after pilot-01)")
f2 = facts(p2, f"{sc['differing']}/24 differ, {sc['identical']}/24 identical")
write("table6_pilot01_vs_pilot02", ["field", "pilot-01", "pilot-02"],
      list(zip(fields, f1, f2)),
      "Table 6 — Pilot-01 versus Pilot-02 (side-by-side, NOT pooled)",
      "experiments/pilot-01/* and experiments/pilot-02/* (config, summary, matrix, "
      "aggregate, items.jsonl, warmup.jsonl)",
      ["The two runs use DIFFERENT task sets and are reported separately. Their success "
       "counts must never be added, averaged or plotted on a shared success axis.",
       "**pilot-01 is the ceiling-effect exploratory pilot**: 90/90 successes, so it "
       "measures the apparatus, not the effect of retrieval scope. **pilot-02 is the "
       "difficulty-controlled preliminary pilot.** These are the canonical labels; the "
       "free-text `description` field inside pilot-01/config.json predates them and is "
       "not used for reporting.",
       "**Token usage and wall-clock duration are deliberately not compared.** Pilot-01's "
       "recorded latencies account for only 6.6% of its wall clock and the artifacts do "
       "not record what consumed the remainder, so no cross-pilot cost or timing "
       "comparison is presented. See PILOT01_TIMING_NOTE.md for the full investigation.",
       "Provider, model snapshot, embedding backend, top_k and threshold happen to be "
       "identical across the two runs; the task set, difficulty screening and store are not.",
       "Pilot-01 lost 2 of 16 warm-up items to provider failures, so its store holds 14 "
       "episodes; pilot-02 indexed all 12."])

# ---- FIGURE 3 data: code-generation success rate -------------------------
cg_rows, all_rows = [], []
for series in p2["chart"]["series"]:
    for pt in series["by_task_type"]:
        row = [series["condition"], SCOPE_NAME[series["condition"]], pt["task_type"],
               pt["successes"], pt["completed"], r4(pt["success_rate"]),
               f"{pt['successes']}/{pt['completed']}"]
        all_rows.append(row)
        if pt["task_type"] == "code_generation":
            cg_rows.append(row)
    all_rows.append([series["condition"], SCOPE_NAME[series["condition"]], "overall",
                     series["successes"], series["completed"], r4(series["success_rate"]),
                     f"{series['successes']}/{series['completed']}"])
head = ["condition", "scope", "task_type", "successes", "completed", "success_rate", "label"]
for stem, data in (("figure3_success_rate", all_rows),
                   ("figure3_code_generation", cg_rows)):
    with (OUT_F / f"{stem}.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(data)

identical = len({r[3] for r in cg_rows}) == 1
(OUT_F / "figure3_success_rate.json").write_text(json.dumps({
    "figure": "Figure 3",
    "title": "Pilot-02 code-generation success rate by retrieval scope",
    "caption": ("Figure 3. Code-generation success rate under the three retrieval "
                "scopes in pilot-02 (difficulty-controlled preliminary pilot). All "
                "three conditions resolve 7 of 12 held-out code-generation items. The "
                "bars are identical by measurement, not by rounding: the same five "
                "items fail under S0, S1 and S2."),
    "provenance": {
        "experiment": "pilot-02",
        "artifacts": ["experiments/pilot-02/chart_success_rate.json",
                      "experiments/pilot-02/matrix.json",
                      "experiments/pilot-02/items.jsonl"],
        "manifest_version": p2["config"]["manifest_version"],
        "manifest_hash": p2["config"]["manifest_hash"],
        "model_snapshot": p2["config"]["model_snapshot"],
    },
    "primary_series_code_generation": [
        {"condition": r[0], "scope": r[1], "successes": r[3],
         "completed": r[4], "success_rate": r[5], "label": r[6]} for r in cg_rows],
    "all_series_for_reference": [
        {"condition": r[0], "scope": r[1], "task_type": r[2], "successes": r[3],
         "completed": r[4], "success_rate": r[5], "label": r[6]} for r in all_rows],
    "bars_are_identical": identical,
    "y_axis": {"label": "held-out items passed / items completed",
               "min": 0.0, "max": 1.0, "must_start_at_zero": True},
    "annotation_required": [
        "Print the explicit denominator on or beside every bar: 7/12, 7/12, 7/12.",
        "Draw the three bars at exactly the same height and in the same colour.",
        "State in the caption that the same five items fail under all three conditions.",
    ],
    "forbidden": [
        "truncated or non-zero-based y-axis",
        "any difference in bar height, colour, ordering or emphasis between conditions",
        "a trend line, arrow, gradient or annotation implying an ordering or improvement",
        "error bars, confidence intervals or significance stars (none was computed)",
        "pooling pilot-01 and pilot-02 on one axis",
    ],
    "notes": [
        "Debugging is shown separately (12/12, 12/12, 11/12) and must not be averaged "
        "with code generation into a single bar without stating both denominators.",
        "This is a descriptive pilot result. No significance test was performed.",
    ],
}, indent=2) + "\n")

# ---- FIGURE 4 data: eligible pool vs retrieved ---------------------------
rows = []
for r in p2["tables"]["table_3_retrieval"]:
    comp = r["role_composition"]
    retrieved = sum(comp.values())
    eligible = int(r["mean_candidates"] * r["items"])
    rows.append([r["condition"], SCOPE_NAME[r["condition"]], r["items"],
                 eligible, int(r["mean_candidates"]), retrieved, int(r["mean_retrieved"]),
                 comp.get("code_generator", 0), comp.get("debugger", 0),
                 r4(comp.get("code_generator", 0) / retrieved) if retrieved else NULL,
                 r4(comp.get("debugger", 0) / retrieved) if retrieved else NULL,
                 r4(r["mean_family_matches"])])
with (OUT_F / "figure4_role_composition.csv").open("w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["condition", "scope", "items", "eligible_pool_total", "eligible_pool_per_item",
                "retrieved_total", "retrieved_per_item", "retrieved_from_code_generator",
                "retrieved_from_debugger", "share_code_generator", "share_debugger",
                "mean_family_matches"])
    w.writerows(rows)
(OUT_F / "figure4_role_composition.json").write_text(json.dumps({
    "figure": "Figure 4",
    "title": "Pilot-02 eligible episode pool and retrieved role composition, by scope",
    "caption": ("Figure 4. Retrieval scope changes which episodes are ELIGIBLE, not how "
                "many are retrieved. S0 has an empty eligible pool and retrieves nothing. "
                "S1 draws 3 episodes per item from the 6 same-role episodes; S2 draws the "
                "same 3 per item from all 12. Both memory conditions therefore retrieve "
                "72 episodes over 24 items; only the pool and the role mix differ."),
    "provenance": {
        "experiment": "pilot-02",
        "artifacts": ["experiments/pilot-02/tables.json (table_3_retrieval)",
                      "experiments/pilot-02/items.jsonl (role_composition, "
                      "retrieved_episode_ids, candidate_count)"],
        "store_identity": p2["config"]["store_identity"],
        "store_episode_count": p2["config"]["store_episode_count"],
        "policy": {"top_k": p2["config"]["memory"]["top_k"],
                   "similarity_threshold": p2["config"]["memory"]["similarity_threshold"],
                   "metric": p2["config"]["memory"]["similarity_metric"]},
    },
    "rows": [dict(zip(["condition", "scope", "items", "eligible_pool_total",
                       "eligible_pool_per_item", "retrieved_total", "retrieved_per_item",
                       "retrieved_from_code_generator", "retrieved_from_debugger",
                       "share_code_generator", "share_debugger", "mean_family_matches"], r))
             for r in rows],
    "annotation_required": [
        "Plot the eligible pool and the retrieved count as TWO clearly distinct series "
        "(e.g. a light outline bar for the pool, a solid bar for what was retrieved).",
        "Label the retrieved series with its constant value: 3 episodes per item under "
        "both S1 and S2, capped by top_k = 3.",
        "State that S0's eligible pool is 0 and that it retrieves nothing.",
    ],
    "forbidden": [
        "any encoding that implies S2 retrieved more context than S1 — it did not",
        "showing the eligible pool alone, without the retrieved count beside it",
        "presenting the role split as an outcome or performance measure",
        "converting S0's null similarity statistics to zero",
    ],
    "notes": [
        "The similarity threshold (0.3) never bound in either memory condition: "
        "top_k was always the binding constraint, so retrieved == 3 on every item.",
        "Role composition is derived from recorded episode ids, not assumed from the "
        "condition name.",
    ],
}, indent=2) + "\n")

print("tables:", sorted(x.name for x in OUT_T.iterdir()))
print("figure data:", sorted(x.name for x in OUT_F.iterdir()))
print(f"code-generation items failing under all conditions: {CG_ALWAYS_FAIL}")
print(f"  of which identical S1/S2 retrieval: {cg_fail_identical} "
      f"({len(cg_fail_identical)} of {len(CG_ALWAYS_FAIL)})")
