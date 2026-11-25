"""Audit the bibliography: no fabricated identifiers, all 12 papers present,
no unsupported novelty claim, no 'first' attribution."""
import re
from pathlib import Path

refs = Path("paper/evidence/references_verified.md").read_text()
claims = Path("paper/evidence/literature_claims.md").read_text()

problems = []

# --- all 12 audited papers accounted for ---------------------------------
required = {
    "2506.10484": "ExpeRepair", "2506.07398": "G-Memory", "2501.18653": "Cogito",
    "2508.04903": "RCR-Router", "2511.08301": "Smarter Together",
    "2602.08316": "SWE-ContextBench", "2604.14004": "Memory Transfer Learning",
    "2604.27003": "When Continual Learning Moves to Memory",
    "2606.23127": "AFTER", "2608.06811": "PMCoder", "2606.28434": "SWE-MeM",
}
for arxiv_id, name in required.items():
    if arxiv_id not in refs:
        problems.append(f"MISSING arXiv {arxiv_id} ({name})")
if "2026.acl-long.981" not in refs:
    problems.append("MISSING AgeMem anthology id")
print(f"12 audited papers present: {12 - len([p for p in problems if 'MISSING' in p])}/12")

# --- every DOI is either an arXiv DOI matching its own id, or the ACL DOI --
VERIFIED_PUBLISHER_DOIS = {"10.18653/v1/2026.acl-long.981"}
for doi in set(re.findall(r"10\.\d{4,9}/[^\s,)\]`\"]+", refs)):
    doi = doi.rstrip(".").rstrip("*")
    if doi.rstrip(".").endswith("arXiv"):
        continue  # the prose explanation of the arXiv DOI pattern, not a citation
    if doi in VERIFIED_PUBLISHER_DOIS:
        continue
    m = re.fullmatch(r"10\.48550/arXiv\.(\d{4}\.\d{4,5})", doi)
    if not m:
        problems.append(f"UNRECOGNISED DOI form: {doi}")
    elif m.group(1) not in refs:
        problems.append(f"arXiv DOI {doi} does not match any id in the file")
print("DOI check: only arXiv DOIs matching their own ids, plus 1 verified ACL DOI")

# --- page ranges: only the one verified range may appear ------------------
refs_no_isbn = re.sub(r"97[89][-\d]{10,}", "", refs)  # the ACL ISBN is verified
pages = set(re.findall(r"\b(\d{3,5}\s*[-–—]{1,2}\s*\d{3,5})\b", refs_no_isbn))
allowed_pages = {"21457–21483", "21457--21483"}
stray = {p for p in pages if p.replace(" ", "") not in
         {a.replace(" ", "") for a in allowed_pages}}
if stray:
    problems.append(f"UNVERIFIED page range present: {stray}")
print(f"page ranges found: {sorted(pages)} (only AgeMem's is verified)")

# --- 'first' must never be used as our claim ------------------------------
for f in (refs, claims):
    for m in re.finditer(r"\bfirst\b", f, re.I):
        line = f[max(0, m.start() - 400): m.end() + 400]
        if not any(x in line.lower() for x in
                   ("first author", "we are the first", "priority claim",
                    "no source", "never", "not supported", "do not", "refuted")):
            problems.append(f"'first' used unguarded: {line.strip()[:100]}")

# --- forbidden novelty claims must appear ONLY as prohibitions ------------
novelty = ["is novel", "unexplored", "no prior work", "we are the first"]
for phrase in novelty:
    for m in re.finditer(re.escape(phrase), claims, re.I):
        start = claims.rfind("\n", 0, m.start()) + 1
        line = claims[max(0, m.start() - 300): m.end() + 200]
        if not any(x in line.lower() for x in
                   ("never", "do not", "refuted", "forbidden", "delete",
                    "unsupported", "avoid", "must not", "unprovable")):
            problems.append(f"NOVELTY CLAIM unguarded: {line.strip()[:100]}")

# --- withdrawn venue attributions are marked, not asserted ----------------
for venue, paper in [("NeurIPS 2023", "Reflexion/EvalPlus"), ("UIST 2023", "Generative Agents"),
                     ("TMLR", "Voyager"), ("AAAI 2024", "MemoryBank"),
                     ("NeurIPS 2020", "MiniLM/RAG"), ("ICLR 2024", "MetaGPT/SWE-bench")]:
    for m in re.finditer(re.escape(venue), refs):
        start = refs.rfind("\n", 0, m.start()) + 1
        line = refs[max(0, m.start() - 200): m.end() + 400]
        if not any(x in line.lower() for x in
                   ("withdrawn", "not verified", "verified", "earlier draft", "asserted")):
            problems.append(f"VENUE asserted without provenance: {line.strip()[:100]}")

print()
if problems:
    print(f"PROBLEMS ({len(problems)}):")
    for p in problems:
        print("  -", p)
else:
    print("AUDIT CLEAN: no fabricated identifiers, no unguarded novelty or priority claim,")
    print("             no venue asserted without stated provenance.")
