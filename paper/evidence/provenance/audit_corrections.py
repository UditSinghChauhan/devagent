"""Cross-check: every number asserted in the evidence-pack prose must match the
artifacts. Catches transcription drift between the fact sheet and the data."""
import json, re
from pathlib import Path

P2 = Path("experiments/pilot-02")
cfg = json.loads((P2 / "config.json").read_text())
mat = json.loads((P2 / "matrix.json").read_text())
agg = json.loads((P2 / "aggregate.json").read_text())
tab = json.loads((P2 / "tables.json").read_text())
summ = json.loads((P2 / "summary.json").read_text())

cells = {(c["condition"], c["task_type"]): c for c in mat["cells"]}
ret = {r["condition"]: r for r in tab["table_3_retrieval"]}
cost = {r["condition"]: r for r in tab["table_4_cost_latency"]}
sc = agg["scope_contrast"]

claims = [
    ("24 held-out", cfg["manifest_item_count"] == 24),
    ("12 warm-up", cfg["warmup_item_count"] == 12),
    ("6 families", len(cfg["families"]) == 6),
    ("72 scored rows", mat["completed_total"] == 72),
    ("cg 7/12 in all three", all(cells[(c, "code_generation")]["successes"] == 7
                                 for c in ("S0", "S1", "S2"))),
    ("db 12/12/11", [cells[(c, "debugging")]["successes"] for c in ("S0", "S1", "S2")]
     == [12, 12, 11]),
    ("rescued 0", agg["rescued"] == 0),
    ("harmful 1", agg["harmful"] == 1),
    ("unchanged 47", agg["unchanged"] == 47),
    ("contrast 17 differ", sc["differing"] == 17),
    ("contrast 7 identical", sc["identical"] == 7),
    ("mean shared 2.25", abs(sc["mean_shared_episodes"] - 2.25) < 1e-9),
    ("S0 input 22576", cost["S0"]["input_tokens"] == 22576),
    ("S1 input 35231", cost["S1"]["input_tokens"] == 35231),
    ("S2 input 35292", cost["S2"]["input_tokens"] == 35292),
    ("S2 cache 7", cost["S2"]["cached_items"] == 7),
    ("cache total 7", sum(c["cached_items"] for c in cost.values()) == 7),
    ("56% overhead", round((35231 / 22576 - 1) * 100) == 56),
    ("S1 mean candidates 6", ret["S1"]["mean_candidates"] == 6.0),
    ("S2 mean candidates 12", ret["S2"]["mean_candidates"] == 12.0),
    ("both retrieve 3", ret["S1"]["mean_retrieved"] == ret["S2"]["mean_retrieved"] == 3.0),
    ("duration 895.32", abs(summ["duration_s"] - 895.32) < 0.01),
    ("84 calls / budget 120", cfg["estimated_calls"] == 84 and cfg["call_budget"] == 120),
    ("store 12 episodes", cfg["store_episode_count"] == 12),
    ("protocol v1.1", cfg["difficulty_protocol"] == "difficulty-2026-09-08-v1.1"),
    ("outcome_blind", cfg["task_selection"] == "outcome_blind"),
    ("model frozen", cfg["model_snapshot"] == "gemini-3.1-flash-lite"),
    ("cost null everywhere", all(c["total_cost_usd"] is None for c in cost.values())),
    ("zero failures", all(c["provider_failures"] == 0 and c["infrastructure_failures"] == 0
                          for c in mat["cells"])),
    ("S0/S1 19-24, S2 18-24",
     [c["successes"] for c in agg["conditions"]] == [19, 19, 18]),
]
bad = [name for name, holds in claims if not holds]

forbidden = ["p-value", "statistically significant", "confidence interval",
             "significant improvement"]
hits = []
for f in sorted(Path("paper/evidence").rglob("*.md")):
    text = f.read_text().lower()
    for word in forbidden:
        for m in re.finditer(re.escape(word), text):
            start = text.rfind("\n", 0, m.start()) + 1
            end = text.find("\n", m.end())
            line = text[start:end if end != -1 else len(text)]
            if not any(x in line for x in ("no ", "not ", "never", "do not", "forbidden",
                                           "none was", "none may", "must not", "without")):
                hits.append(f"{f}: {line.strip()[:90]}")

print("claim cross-check:", "ALL PASS" if not bad else f"FAILED {bad}")
print("forbidden-term scan:", "clean" if not hits else hits)

f3 = json.loads(Path("paper/evidence/figures/figure3_success_rate.json").read_text())
cg = f3["primary_series_code_generation"]
print("figure 3 code-generation bars:", [r["successes"] for r in cg],
      "-> drawn identical:", len({r["successes"] for r in cg}) == 1,
      "| denominators labelled:", all(r["label"] == "7/12" for r in cg))

pooled = [str(f) for f in Path("paper/evidence").rglob("*")
          if f.is_file() and f.suffix in (".md", ".csv", ".json")
          and re.search(r"\b(114|90 \+ 72|162)\b", f.read_text())]
print("accidental pooling of pilot totals:", pooled or "none found")

# ---- the seven corrections -------------------------------------------
checks = []
t6 = Path("paper/evidence/tables/table6_pilot01_vs_pilot02.md").read_text()
checks.append(("1. Table 6 pilot-01 label",
               "ceiling-effect exploratory pilot" in t6
               and "Review-2 preliminary retrieval-scope pilot" not in t6))
figs = Path("paper/evidence/figures")
checks.append(("2. Figures 1-4 specified",
               all((figs / f).exists() for f in
                   ("figure1_architecture.mmd", "figure1_components.csv",
                    "figure2_workflow.mmd", "figure3_code_generation.csv",
                    "figure3_success_rate.json", "figure4_role_composition.json",
                    "FIGURES.md"))
               and "leakage" in (figs / "figure2_workflow.mmd").read_text().lower()))
checks.append(("3. pilot-01 timing not interpreted",
               "not interpreted" in t6
               and Path("paper/evidence/provenance/PILOT01_TIMING_NOTE.md").exists()))
t3 = Path("paper/evidence/tables/table3_retrieval_statistics.md").read_text()
checks.append(("4. Table 3 null shown as em dash, not 0",
               "—" in t3 and "no retrieval was performed under S0" in t3))
facts = Path("paper/evidence/experiment_facts.md").read_text()
lims = Path("paper/DEVAGENT_PAPER_CONTEXT/LIMITATIONS_AND_CLAIMS.md").read_text()
struct = Path("paper/DEVAGENT_PAPER_CONTEXT/PAPER_STRUCTURE.md").read_text()
labels = [f"L{i}" for i in range(1, 21)]
checks.append(("5. L1-L20 consistent across facts/limitations/structure",
               all(f"**{l} —" in facts for l in labels)
               and all(f"**{l} —" in lims for l in labels)
               and all(f"({l})" in struct or f"{l};" in struct or f"{l})" in struct
                       for l in ["L1", "L2", "L7", "L16", "L18", "L19", "L20"])))
checks.append(("5b. Test Generator limitation present in all three",
               all("Test Generator" in x for x in (facts, lims, struct))))
q = "Accurately summarized and retrieved previous experience"
checks.append(("6. verbatim [6] quote removed everywhere",
               not [f for f in Path("paper").rglob("*.md") if q in f.read_text()]))
overview = Path("paper/DEVAGENT_PAPER_CONTEXT/PROJECT_OVERVIEW.md").read_text()
# inspect only the "Not implemented" LIST, not the note that explains the merge
notimpl = overview[overview.index("### Not implemented"):]
notimpl_list = notimpl[:notimpl.index("That is **7 distinct")]
checks.append(("7. PAPER_STRUCTURE bad refs fixed + benchmark entry de-duplicated",
               "facts §Reconciliation status" not in struct
               and notimpl_list.lower().count("benchmark-scale") == 1
               and "7 distinct missing components" in overview))
rev = Path("paper/DEVAGENT_PAPER_CONTEXT/REVIEW2_REQUIREMENTS.md").read_text()
checks.append(("8. Review-2 Part A/B separated, ABES status stated",
               "# Part A — Official institutional requirements" in rev
               and "# Part B — Project strategy" in rev
               and "FORM-1" in rev and "40–50% implementation" in rev
               and "not available to this repository" in rev))
scope = ["Test Generator agent is not implemented", "S3 (`OTHER_ROLES`)",
         "orchestrated multi-agent execution workflow"]
checks.append(("9. three scope facts explicit",
               all(s in facts for s in scope) and all(s in lims for s in scope)))
t5 = Path("paper/evidence/tables/table5_scope_contrast.md").read_text()
checks.append(("10. CG scope-contrast detail = 3 of 5",
               "3 had" in t5 and "cg2-eval-04, cg2-eval-10, cg2-eval-12" in t5
               and "3 had identical" in facts.replace("**", "")))

print()
bad2 = [name for name, ok in checks if not ok]
for name, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}")
print()
print("CORRECTIONS:", "ALL VERIFIED" if not bad2 else f"FAILED {bad2}")
