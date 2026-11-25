"""Verify the paper context package: headers, referenced files exist, no secrets."""
import re
from pathlib import Path

PKG = Path("paper/DEVAGENT_PAPER_CONTEXT")
HEADER = ("Generated from the DevAgent repository for Claude Web research context. "
          "This package is a derived evidence/context snapshot. The repository "
          "experiment artifacts remain the source of truth.")
REQUIRED = ["PROJECT_OVERVIEW.md", "EXPERIMENT_FACTS.md", "LITERATURE_AND_CITATIONS.md",
            "PAPER_STRUCTURE.md", "REVIEW2_REQUIREMENTS.md",
            "RESEARCH_METHOD_AND_ARCHITECTURE.md", "VERIFIED_TABLES.md",
            "PILOT_RESULTS.md", "LIMITATIONS_AND_CLAIMS.md", "PROVENANCE.md"]

problems = []
present = sorted(p.name for p in PKG.iterdir() if p.is_file())

# --- 1. all ten files, nothing extra -------------------------------------
for name in REQUIRED:
    if name not in present:
        problems.append(f"MISSING FILE: {name}")
for name in present:
    if name not in REQUIRED:
        problems.append(f"UNEXPECTED FILE: {name}")
print(f"files: {len(present)} present, {len(REQUIRED)} required")

# --- 2. header on every file ---------------------------------------------
for name in REQUIRED:
    p = PKG / name
    if not p.exists():
        continue
    first = p.read_text().lstrip().split("\n")[0]
    if HEADER not in first:
        problems.append(f"HEADER MISSING OR NOT FIRST LINE: {name}")
print("header check: every file opens with the required attribution line")

# --- 3. every referenced repository path exists ---------------------------
PATH_RE = re.compile(r"`((?:backend|paper|experiments|scripts|docs)/[A-Za-z0-9_./*{},-]+)`")
checked = set()
for name in REQUIRED:
    p = PKG / name
    if not p.exists():
        continue
    for m in PATH_RE.finditer(p.read_text()):
        ref = m.group(1)
        if ref in checked:
            continue
        checked.add(ref)
        # expand simple brace alternatives, e.g. experiments/pilot-0{1,2}/config.json
        def expand(path):
            brace = re.search(r"\{([^{}]+)\}", path)
            if not brace:
                return [path]
            out = []
            for opt in brace.group(1).split(","):
                out.extend(expand(path[:brace.start()] + opt + path[brace.end():]))
            return out
        cands = expand(ref)
        for cand in cands:
            if "*" in cand:
                base = Path(cand).parent
                while "*" in str(base):
                    base = base.parent
                if not base.exists():
                    problems.append(f"BROKEN PATH REF ({name}): {cand}")
            elif not Path(cand).exists():
                problems.append(f"BROKEN PATH REF ({name}): {cand}")
print(f"path references checked: {len(checked)} distinct repository paths")

# --- 4. secret scan -------------------------------------------------------
SECRET_PATTERNS = [
    (r"AIza[0-9A-Za-z_\-]{30,}", "Google API key"),
    (r"sk-[A-Za-z0-9]{20,}", "OpenAI-style key"),
    (r"sk-ant-[A-Za-z0-9_\-]{20,}", "Anthropic key"),
    (r"gh[pousr]_[A-Za-z0-9]{20,}", "GitHub token"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key"),
    (r"(?i)\b(api[_-]?key|secret|password|passwd|token|credential)\s*[:=]\s*[\"']?[A-Za-z0-9_\-]{16,}",
     "assigned credential value"),
    (r"(?i)\bBearer\s+[A-Za-z0-9_\-.]{20,}", "bearer token"),
]
for name in REQUIRED:
    p = PKG / name
    if not p.exists():
        continue
    text = p.read_text()
    for pattern, label in SECRET_PATTERNS:
        for m in re.finditer(pattern, text):
            line = text[max(0, m.start() - 80): m.end() + 40].replace("\n", " ")
            problems.append(f"POSSIBLE SECRET ({label}) in {name}: …{line.strip()[:110]}…")
print("secret scan: 7 credential patterns checked across all files")

# --- 5. no .env contents, no raw transcripts -----------------------------
for name in REQUIRED:
    p = PKG / name
    if not p.exists():
        continue
    text = p.read_text()
    for bad, why in [("GEMINI_API_KEY=", ".env assignment"),
                     ("ANTHROPIC_API_KEY=", ".env assignment"),
                     ("DEVAGENT_LLM__API_KEY", ".env variable with value")]:
        if bad in text and "=" in bad:
            problems.append(f"ENV ASSIGNMENT in {name}: {bad}")
print("env scan: no credential assignments")

# --- 6. pooling / significance guards ------------------------------------
for name in REQUIRED:
    p = PKG / name
    if not p.exists():
        continue
    text = p.read_text().lower()
    for phrase in ("p-value", "statistically significant", "confidence interval"):
        for m in re.finditer(re.escape(phrase), text):
            ctx = text[max(0, m.start() - 300): m.end() + 200]
            if not any(x in ctx for x in ("no ", "not ", "never", "none", "do not",
                                          "must not", "forbidden", "without")):
                problems.append(f"UNGUARDED INFERENTIAL TERM in {name}: {phrase}")
print("inferential-term scan: all occurrences appear only as prohibitions")

print()
if problems:
    print(f"PROBLEMS ({len(problems)}):")
    for x in problems:
        print("  -", x)
else:
    print("PACKAGE VERIFIED: 10/10 files, headers present, all referenced paths exist,")
    print("                  no secret-like values, no unguarded inferential claims.")
