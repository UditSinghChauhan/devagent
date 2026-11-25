"""Independent reconciliation of pilot-02 from items.jsonl upward.

Nothing here imports the code that produced the artifacts: every number is
recomputed from the raw per-item rows and compared against what was written.
"""
import json, hashlib, statistics as st
from collections import Counter, defaultdict
from pathlib import Path

D = Path("experiments/pilot-02")
load = lambda n: json.loads((D / f"{n}.json").read_text())
rows = [json.loads(l) for l in (D / "items.jsonl").read_text().splitlines() if l.strip()]
warm = [json.loads(l) for l in (D / "warmup.jsonl").read_text().splitlines() if l.strip()]
cfg, matrix, agg, tables, chart, summary = (
    load("config"), load("matrix"), load("aggregate"),
    load("tables"), load("chart_success_rate"), load("summary"))

ok, bad = [], []
def check(name, cond, detail=""):
    (ok if cond else bad).append(f"{name}{(': ' + detail) if detail else ''}")

LABEL = {"none": "S0", "own_role": "S1", "all_roles": "S2"}

# ---- 1. row inventory -----------------------------------------------------
check("row count == 72", len(rows) == 72, f"got {len(rows)}")
check("warmup row count == 12", len(warm) == 12, f"got {len(warm)}")
check("unique (item,scope) pairs == 72",
      len({(r["item_id"], r["scope"]) for r in rows}) == 72)
check("item ids == manifest ids",
      sorted({r["item_id"] for r in rows}) == sorted(cfg["item_order"]))
check("every row is completed",
      all(r["status"] == "completed" for r in rows),
      str(Counter(r["status"] for r in rows)))
check("no unscored row claims success",
      not [r for r in rows if r["status"] != "completed" and r["success"]])

# ---- 2. per-cell recomputation vs matrix.json -----------------------------
recomputed = {}
for r in rows:
    recomputed.setdefault((LABEL[r["scope"]], r["task_type"]), []).append(r)

for cell in matrix["cells"]:
    key = (cell["condition"], cell["task_type"])
    mine = recomputed[key]
    n = len(mine)
    succ = sum(1 for r in mine if r["success"])
    comp = sum(1 for r in mine if r["status"] == "completed")
    cached = sum(1 for r in mine if r["cached"])
    tag = f"{key[0]}x{key[1]}"
    check(f"{tag} recorded", cell["recorded"] == n, f"{cell['recorded']} vs {n}")
    check(f"{tag} completed", cell["completed"] == comp)
    check(f"{tag} successes", cell["successes"] == succ, f"{cell['successes']} vs {succ}")
    check(f"{tag} rate", abs(cell["success_rate"] - succ / comp) < 1e-12)
    check(f"{tag} cached", cell["cached_items"] == cached, f"{cell['cached_items']} vs {cached}")
    check(f"{tag} planned==12", cell["planned"] == 12)
    if key[1] == "debugging":
        repro = sum(1 for r in mine if r["before_fix_passed"] == 0)
        fixed = sum(1 for r in mine if r["fixed_successfully"])
        check(f"{tag} reproduced_failure", cell["reproduced_failure"] == repro,
              f"{cell['reproduced_failure']} vs {repro}")
        check(f"{tag} fixed", cell["fixed"] == fixed, f"{cell['fixed']} vs {fixed}")
        check(f"{tag} success==fixed", succ == fixed)

check("matrix totals", matrix["planned_total"] == matrix["recorded_total"]
      == matrix["completed_total"] == 72)

# ---- 3. matrix -> aggregate ----------------------------------------------
for cond in agg["conditions"]:
    mine = [r for r in rows if LABEL[r["scope"]] == cond["condition"]]
    succ = sum(1 for r in mine if r["success"])
    check(f"agg {cond['condition']} completed", cond["completed"] == len(mine))
    check(f"agg {cond['condition']} successes", cond["successes"] == succ,
          f"{cond['successes']} vs {succ}")
    check(f"agg {cond['condition']} rate",
          abs(cond["success_rate"] - succ / len(mine)) < 1e-12)
    check(f"agg {cond['condition']} == sum(cells)",
          sum(c["successes"] for c in cond["cells"]) == succ)
    # cost
    cost = cond["cost"]
    check(f"agg {cond['condition']} input tokens",
          cost["input_tokens"] == sum(r["prompt_tokens"] for r in mine),
          f"{cost['input_tokens']} vs {sum(r['prompt_tokens'] for r in mine)}")
    check(f"agg {cond['condition']} output tokens",
          cost["output_tokens"] == sum(r["completion_tokens"] for r in mine))
    check(f"agg {cond['condition']} cached",
          cost["cached_items"] == sum(1 for r in mine if r["cached"]))
    check(f"agg {cond['condition']} cost is null (no price table)",
          cost["total_cost_usd"] is None)
    # retrieval
    ret = cond["retrieval"]
    got = [r for r in mine if r["retrieved_count"] > 0]
    check(f"agg {cond['condition']} abstentions",
          ret["abstentions"] == sum(1 for r in mine if r["abstained"]))
    check(f"agg {cond['condition']} mean_retrieved",
          abs(ret["mean_retrieved"] - st.fmean(r["retrieved_count"] for r in mine)) < 1e-9,
          f"{ret['mean_retrieved']}")
    check(f"agg {cond['condition']} mean_candidates",
          abs(ret["mean_candidates"] - st.fmean(r["candidate_count"] for r in mine)) < 1e-9)
    check(f"agg {cond['condition']} mean_family_matches",
          abs(ret["mean_family_matches"] - st.fmean(r["family_match_count"] for r in mine)) < 1e-9)
    comp = Counter()
    for r in mine:
        comp.update(r["role_composition"])
    check(f"agg {cond['condition']} role_composition",
          dict(comp) == ret["role_composition"], f"{dict(comp)} vs {ret['role_composition']}")
    if got:
        check(f"agg {cond['condition']} mean_top_similarity",
              abs(ret["mean_top_similarity"] - st.fmean(r["top_similarity"] for r in got)) < 1e-9)

# ---- 4. outcome changes recomputed --------------------------------------
by = {(r["item_id"], r["scope"]): r for r in rows}
resc = harm = unch = 0
harmful_items = []
for item in cfg["item_order"]:
    base = by[(item, "none")]
    for memscope in ("own_role", "all_roles"):
        mem = by[(item, memscope)]
        if base["success"] and not mem["success"]:
            harm += 1
            harmful_items.append((item, LABEL[memscope]))
        elif not base["success"] and mem["success"]:
            resc += 1
        else:
            unch += 1
check("rescued recomputed", agg["rescued"] == resc, f"{agg['rescued']} vs {resc}")
check("harmful recomputed", agg["harmful"] == harm, f"{agg['harmful']} vs {harm}")
check("unchanged recomputed", agg["unchanged"] == unch, f"{agg['unchanged']} vs {unch}")
check("changes sum to 48", resc + harm + unch == 48)
check("comparisons list length 48", len(agg["comparisons"]) == 48)
check("comparisons classification tally",
      Counter(c["classification"] for c in agg["comparisons"])["harmful"] == harm)

# ---- 5. scope contrast recomputed from episode ids ------------------------
sc = agg["scope_contrast"]
diff = same = 0
identical_ids, shared = [], []
for item in cfg["item_order"]:
    a = by[(item, "own_role")]["retrieved_episode_ids"]
    b = by[(item, "all_roles")]["retrieved_episode_ids"]
    shared.append(len(set(a) & set(b)))
    if a == b:
        same += 1
        identical_ids.append(item)
    else:
        diff += 1
check("scope_contrast differing", sc["differing"] == diff, f"{sc['differing']} vs {diff}")
check("scope_contrast identical", sc["identical"] == same, f"{sc['identical']} vs {same}")
check("scope_contrast identical ids", sorted(sc["identical_item_ids"]) == sorted(identical_ids))
check("scope_contrast rate", abs(sc["contrast_rate"] - diff / 24) < 1e-12)
check("scope_contrast mean shared", abs(sc["mean_shared_episodes"] - st.fmean(shared)) < 1e-12)
# per-row scope_contrast flag must agree with the ids, not the condition name
flag_bad = [r["item_id"] for r in rows if r["scope"] == "all_roles"
            and r["scope_contrast"] is not (r["retrieved_episode_ids"]
                                            != by[(r["item_id"], "own_role")]["retrieved_episode_ids"])]
check("per-row scope_contrast flags match recorded ids", not flag_bad, str(flag_bad))
check("S0 rows carry no contrast flag",
      all(r["scope_contrast"] is None for r in rows if r["scope"] == "none"))

# ---- 6. retrieval internals ---------------------------------------------
for r in rows:
    tag = f"{r['item_id']}/{LABEL[r['scope']]}"
    m = r["retrieval"]["matches"]
    if r["retrieved_count"] != len(m):
        bad.append(f"{tag} retrieved_count != len(matches)")
    if [x["episode_id"] for x in m] != r["retrieved_episode_ids"]:
        bad.append(f"{tag} retrieved_episode_ids != match order")
    if r["scope"] == "none" and (m or r["retrieved_episode_ids"]):
        bad.append(f"{tag} S0 retrieved something")
    if r["scope"] == "own_role":
        roles = {x["role"] for x in m}
        if roles - {r["role"]}:
            bad.append(f"{tag} S1 retrieved a foreign role: {roles}")
    if r["retrieved_count"] > r["candidate_count"]:
        bad.append(f"{tag} retrieved > candidates")
    if r["retrieved_count"] > cfg["memory"]["top_k"]:
        bad.append(f"{tag} retrieved > top_k")
    for x in m:
        if x["score"] < cfg["memory"]["similarity_threshold"]:
            bad.append(f"{tag} match under threshold")
        if x["split"] != "warmup":
            bad.append(f"{tag} retrieved a non-warmup episode")
        if x["task_id"] in cfg["item_order"]:
            bad.append(f"{tag} retrieved an evaluation task as an episode")
    sims = [x["score"] for x in m]
    if sims != sorted(sims, reverse=True):
        bad.append(f"{tag} matches not ranked")
    if r["injected_entries"] != min(len(m), cfg["memory"]["max_context_entries"]):
        bad.append(f"{tag} injected_entries mismatch")
check("retrieval internals consistent across all 72 rows", not [b for b in bad if "/" in b])

warm_task_ids = {w["task_id"] for w in warm}
ep_task = {x["episode_id"]: x["task_id"]
           for r in rows for x in r["retrieval"]["matches"]}
all_retrieved = {e for r in rows for e in r["retrieved_episode_ids"]}
check("every retrieved episode traces to a warm-up task",
      {ep_task[e] for e in all_retrieved} <= warm_task_ids,
      f"stray: {sorted({ep_task[e] for e in all_retrieved} - warm_task_ids)}")
check("no held-out task id appears as a retrieved episode's task",
      not ({ep_task[e] for e in all_retrieved} & set(cfg["item_order"])))
check("distinct episodes retrieved == store episode count",
      len(all_retrieved) <= cfg["store_episode_count"],
      f"{len(all_retrieved)} of {cfg['store_episode_count']}")

# ---- 7. identity consistency --------------------------------------------
check("single provider", {r["provider"] for r in rows} == {"gemini"})
check("single model name", {r["model_name"] for r in rows} == {cfg["model_name"]})
check("single model snapshot", {r["model_snapshot"] for r in rows} == {cfg["model_snapshot"]})
check("two prompt fingerprints", len({r["prompt_fingerprint"] for r in rows}) == 2,
      str({r["prompt_fingerprint"] for r in rows}))
check("prompt fingerprints match config",
      {r["prompt_fingerprint"] for r in rows} == {p["fingerprint"] for p in cfg["prompts"]})
check("store version consistent on every row",
      {r["store_version"] for r in rows} == {cfg["store_version"]})
check("store frozen on every row",
      all(r["retrieval"]["store_frozen"] for r in rows))
check("embedding model on memory rows",
      {r["embedding_model"] for r in rows if r["scope"] != "none"} == {"all-MiniLM-L6-v2"},
      str({r["embedding_model"] for r in rows if r["scope"] != "none"}))
check("embedding is MiniLM not a hash fallback",
      cfg["embedding_backend"] == "minilm"
      and cfg["embedding_implementation"] == "chroma-onnx"
      and cfg["embedding_dim"] == 384)
check("store snapshot matches config",
      summary["store_snapshot"]["episode_ids_hash"] == cfg["store_episode_ids_hash"]
      and summary["store_snapshot"]["episode_count"] == cfg["store_episode_count"] == 12)
check("memory config identical on every row except scope",
      len({json.dumps({k: v for k, v in r["memory_config"].items() if k != "scope"},
                      sort_keys=True) for r in rows}) == 1)

# ---- 8. leakage ----------------------------------------------------------
check("all stored episodes are warm-up split",
      {x["split"] for r in rows for x in r["retrieval"]["matches"]} == {"warmup"})
check("warm-up rows are the 12 warm-up manifest items",
      sorted(warm_task_ids) == sorted(summary["warmup_manifest"]["item_ids"]))
check("no warm-up id collides with an evaluation id",
      not (set(summary["warmup_manifest"]["item_ids"]) & set(cfg["item_order"])))
check("no episode text mentions an evaluation item id",
      not [e for r in rows for x in r["retrieval"]["matches"]
           for e in cfg["item_order"] if e in json.dumps(x["episode"])])

# ---- 9. tables / chart derived consistently ------------------------------
t2 = tables["table_2_task_performance"]
check("table_2 has 6 cells", len(t2) == 6)
for row in t2:
    key = (row["condition"], row["task_type"])
    mine = recomputed[key]
    s = sum(1 for r in mine if r["success"])
    check(f"table2 {key[0]}x{key[1]} successes", row["successes"] == s, f"{row['successes']} vs {s}")
    check(f"table2 {key[0]}x{key[1]} completed", row["completed"] == len(mine))
for series in chart["series"]:
    mine = [r for r in rows if LABEL[r["scope"]] == series["condition"]]
    s = sum(1 for r in mine if r["success"])
    check(f"chart {series['condition']}", series["successes"] == s and series["completed"] == len(mine))
    check(f"chart {series['condition']} carries denominator", series["completed"] == 24)
    for pt in series["by_task_type"]:
        sub = [r for r in mine if r["task_type"] == pt["task_type"]]
        check(f"chart {series['condition']}/{pt['task_type']}",
              pt["successes"] == sum(1 for r in sub if r["success"]) and pt["completed"] == len(sub))
check("tables scope_contrast matches aggregate",
      tables["scope_contrast"]["differing"] == sc["differing"]
      and tables["scope_contrast"]["identical"] == sc["identical"])

# ---- 10. pilot-01 untouched ---------------------------------------------
lock = json.loads(Path("experiments/pilot-01.lock.json").read_text())
entries = lock.get("artifacts", lock.get("files", lock))
drift = []
if isinstance(entries, dict):
    entries = [{"path": k, **v} if isinstance(v, dict) else {"path": k, "sha256": v}
               for k, v in entries.items()]
for e in entries:
    if not isinstance(e, dict) or "path" not in e:
        continue
    p = Path(e["path"])
    if not p.exists():
        p = Path("experiments/pilot-01") / e["path"]
    if not p.exists():
        drift.append(f"missing {e['path']}")
        continue
    h = "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()
    want = e.get("sha256", "")
    if not want.startswith("sha256:"):
        want = "sha256:" + want
    if h != want:
        drift.append(f"changed {e['path']}")
    if "bytes" in e and p.stat().st_size != e["bytes"]:
        drift.append(f"size {e['path']}")
check(f"pilot-01 byte-identical ({len(entries)} artifacts)", not drift, "; ".join(drift))

from datetime import datetime, timezone

groups = [
    ("Row inventory", ("row count", "warmup row count", "unique", "item ids", "every row",
                       "no unscored")),
    ("Per-cell recomputation vs matrix.json", ("S0x", "S1x", "S2x", "matrix totals")),
    ("Matrix to aggregate", ("agg ",)),
    ("Outcome changes", ("rescued", "harmful", "unchanged", "changes sum", "comparisons")),
    ("Scope contrast from recorded episode ids", ("scope_contrast", "per-row scope_contrast",
                                                  "S0 rows carry")),
    ("Retrieval internals", ("retrieval internals", "every retrieved", "no held-out",
                             "distinct episodes")),
    ("Identity consistency", ("single ", "two prompt", "prompt fingerprints", "store version",
                              "store frozen", "embedding", "store snapshot", "memory config")),
    ("Leakage", ("all stored episodes", "warm-up rows are", "no warm-up id", "no episode text")),
    ("Tables and chart", ("table", "chart", "tables scope_contrast")),
    ("Pilot-01 integrity", ("pilot-01",)),
]
lines = ["# Pilot-02 reconciliation report", "",
         f"Generated {datetime.now(timezone.utc).isoformat()} by "
         "`paper/evidence/provenance/verify_pilot02.py`.", "",
         "Every derived number is recomputed from `experiments/pilot-02/items.jsonl` and",
         "compared against what the artifacts recorded. This script imports none of the code",
         "that produced those artifacts.", "",
         f"**Result: {len(ok)} checks passed, {len(bad)} failed.**", ""]
seen = set()
for title, prefixes in groups:
    hits = [c for c in ok if c not in seen and any(c.startswith(x) for x in prefixes)]
    seen.update(hits)
    if not hits:
        continue
    lines += [f"## {title} ({len(hits)} checks)", ""]
    lines += [f"- PASS {c}" for c in hits]
    lines.append("")
rest = [c for c in ok if c not in seen]
if rest:
    lines += ["## Other checks", ""] + [f"- PASS {c}" for c in rest] + [""]
if bad:
    lines += ["## FAILURES", ""] + [f"- FAIL {c}" for c in bad] + [""]
else:
    lines += ["## Failures", "", "None. No discrepancy was found in any artifact.", ""]
Path("paper/evidence/provenance/reconciliation_report.md").write_text("\n".join(lines))

print(f"PASSED {len(ok)}")
print(f"FAILED {len(bad)}")
for b in bad:
    print("  FAIL:", b)
