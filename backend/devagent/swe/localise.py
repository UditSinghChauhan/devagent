"""P's localisation tool: rank code spans against the problem statement (W3 T5).

Deterministic and offline: no model, no embedding, no network. The index is
built per task, inside the task's container, from the repository at its
current state, through the sandbox's ``exec``. So, like every tool, it is in
the attempt's exec log and replays from it.

**Index.** Every tracked Python file (``git ls-files '*.py'``) that the patch
rule does not treat as a test file, up to :data:`MAX_FILE_BYTES`, parsed with
``ast``. One document per symbol:

- a function or method: its whole source (decorators included);
- a class: its header, from the ``class`` line (or its first decorator) to the
  line before its first method, so methods are ranked on their own;
- a module: its path and the first :data:`MODULE_HEAD_LINES` lines.

A file that does not parse contributes a module document only.

**Ranking** (parameters fixed in ``docs/DECISIONS.md`` before any recall was
measured, 2026-12-18, "P's localisation tool"):

1. *BM25* (k1 = 1.2, b = 0.75) between the problem statement and each
   document. Tokens are identifiers, lowercased, plus their snake_case and
   camelCase parts, of at least 2 characters and not in a short stopword list.
   The document's path tokens are part of it.
2. *Identifier boost*, ripgrep-style: the statement's code-like identifiers
   (those in backticks, with an underscore, a dot or an inner capital, or
   followed by ``(``) are matched as fixed strings on word boundaries, case
   sensitive, in each document's text. This is what ``rg -w -F`` does on
   ASCII identifiers; it runs in the index script because not every task
   image ships ``rg``.

``score = bm25 / max_bm25 + 0.5 * min(3, identifiers matched) + 1.0 * [the
symbol's own name is one of them]``. Ties are broken by path, then line.

The tool returns the top :data:`TOP_K` spans with their code (each cut to
:data:`SPAN_MAX_LINES` lines), so the Code Explainer hands *spans*, not file
names, to the next role.
"""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass
from typing import Any, Optional

__all__ = [
    "BOOST_NAME",
    "BOOST_PER_IDENTIFIER",
    "BM25_B",
    "BM25_K1",
    "LOCALISE_VERSION",
    "MAX_FILE_BYTES",
    "MAX_IDENTIFIERS_BOOSTED",
    "SPAN_MAX_LINES",
    "TOP_K",
    "Span",
    "localise",
    "localise_script",
    "parse_output",
    "render_spans",
]

LOCALISE_VERSION = "bm25-ident-v1"
BM25_K1 = 1.2
BM25_B = 0.75
BOOST_PER_IDENTIFIER = 0.5
MAX_IDENTIFIERS_BOOSTED = 3
BOOST_NAME = 1.0
TOP_K = 10
SPAN_MAX_LINES = 60
MAX_FILE_BYTES = 1_000_000
MODULE_HEAD_LINES = 40
_MAX_OUTPUT_BYTES = 20_000_000

#: The index script. Python 3.6+ (no walrus, no f-string ``=``); before 3.8 a
#: symbol ends at the last line any of its nodes starts on.
_LOCALISE_PY = r'''
import ast, json, math, re, subprocess, sys

MODE, TOP_K = sys.argv[1], int(sys.argv[2])
K1, B = float(sys.argv[3]), float(sys.argv[4])
PER_IDENT, MAX_IDENTS, NAME_BOOST = float(sys.argv[5]), int(sys.argv[6]), float(sys.argv[7])
SPAN_LINES, MAX_BYTES, HEAD = int(sys.argv[8]), int(sys.argv[9]), int(sys.argv[10])
STOP = set("""a an and are as at be been but by can could do does for from has have how i if in
into is it its may might must not of on or our should so than that the their then there these
this those to was we were what when where which while who why will with would you your
self cls def class return none true false import none""".split())
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")

def tokens(text):
    out = []
    for word in IDENT.findall(text):
        parts = [word.lower()]
        for piece in word.split("_"):
            parts.extend(p.lower() for p in CAMEL.findall(piece))
        seen = set()
        for p in parts:
            if len(p) >= 2 and p not in STOP and not p.isdigit() and p not in seen:
                seen.add(p)
                out.append(p)
    return out

def is_test(path):
    parts = path.split("/")
    name = parts[-1]
    return ("tests" in parts[:-1] or name == "conftest.py"
            or name.startswith("test_") or name.endswith("_test.py"))

def end_of(node):
    end = getattr(node, "end_lineno", None)
    return end if end else max(getattr(n, "lineno", node.lineno) for n in ast.walk(node))

def symbols(tree):
    found = []
    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + child.name
                start = min([child.lineno] + [d.lineno for d in child.decorator_list])
                end = end_of(child)
                kind = "class" if isinstance(child, ast.ClassDef) else "function"
                header_end = end
                if kind == "class":
                    inner = [c for c in ast.iter_child_nodes(child)
                             if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef,
                                               ast.ClassDef))]
                    if inner:
                        first = min([inner[0].lineno] + [d.lineno for d in inner[0].decorator_list])
                        header_end = max(start, first - 1)
                found.append({"name": name, "short": child.name, "kind": kind,
                              "start": start, "end": end, "doc_end": header_end})
                visit(child, name + ".")
            else:
                visit(child, prefix)
    visit(tree, "")
    return found

listing = subprocess.check_output(["git", "ls-files", "-z", "--", "*.py"]).decode("utf-8", "replace")
paths = sorted(p for p in listing.split("\0") if p and not is_test(p))
docs, spans_by_file = [], {}
for path in paths:
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except (IOError, OSError):
        continue
    if len(raw) > MAX_BYTES:
        continue
    text = raw.decode("utf-8", "replace")
    lines = text.splitlines()
    path_text = path.replace("/", " ").replace(".py", "")
    docs.append({"path": path, "name": path, "short": "", "kind": "module", "start": 1,
                 "end": min(len(lines), HEAD) or 1,
                 "text": path_text + "\n" + "\n".join(lines[:HEAD])})
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        continue
    found = symbols(tree)
    spans_by_file[path] = [[s["name"], s["kind"], s["start"], s["end"]] for s in found]
    for s in found:
        body = "\n".join(lines[s["start"] - 1:s["doc_end"]])
        docs.append({"path": path, "name": s["name"], "short": s["short"], "kind": s["kind"],
                     "start": s["start"], "end": s["end"], "text": path_text + "\n" + body})

if MODE == "spans":
    print(json.dumps({"files": len(paths), "spans": spans_by_file}))
    sys.exit(0)

query = sys.stdin.read()
query_terms = sorted(set(tokens(query)))
idents = set()
for m in re.finditer(r"`([^`]+)`", query):
    idents.update(IDENT.findall(m.group(1)))
DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
CALL = re.compile(r"\s*\(")
INNER_CAPITAL = re.compile(r"[a-z][A-Z]|^[A-Z][a-z]+[A-Z]")
for m in DOTTED.finditer(query):
    parts = m.group(0).split(".")
    call = CALL.match(query, m.end()) is not None
    for part in parts:
        if len(parts) > 1 or call or "_" in part.strip("_") or INNER_CAPITAL.search(part):
            idents.add(part)
idents = sorted(i for i in idents if len(i) >= 3 and i.lower() not in STOP)
ident_res = [(i, re.compile(r"(?<![A-Za-z0-9_])" + re.escape(i) + r"(?![A-Za-z0-9_])"))
             for i in idents]

wanted = set(query_terms)
tf, lengths, df = [], [], {}
for d in docs:
    toks = tokens(d["text"])
    lengths.append(len(toks))
    counts = {}
    for t in toks:
        if t in wanted:
            counts[t] = counts.get(t, 0) + 1
    tf.append(counts)
    for t in counts:
        df[t] = df.get(t, 0) + 1
n = len(docs)
avgdl = (sum(lengths) / float(n)) if n else 1.0
bm25 = []
for counts, dl in zip(tf, lengths):
    score = 0.0
    for t, f in counts.items():
        idf = math.log(1.0 + (n - df[t] + 0.5) / (df[t] + 0.5))
        score += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * dl / (avgdl or 1.0)))
    bm25.append(score)
top = max(bm25) if bm25 else 0.0
ranked = []
for d, score in zip(docs, bm25):
    matched = [i for i, rx in ident_res if rx.search(d["text"])]
    final = (score / top if top > 0 else 0.0) + PER_IDENT * min(MAX_IDENTS, len(matched))
    if d["short"] and d["short"] in idents:
        final += NAME_BOOST
    if final > 0:
        ranked.append((-round(final, 6), d["path"], d["start"], d, round(score, 4), matched))
ranked.sort(key=lambda r: (r[0], r[1], r[2]))
out, cache = [], {}
for neg, path, start, d, score, matched in ranked[:TOP_K]:
    if path not in cache:
        with open(path, "rb") as handle:
            cache[path] = handle.read().decode("utf-8", "replace").splitlines()
    shown_end = min(d["end"], d["start"] + SPAN_LINES - 1)
    code = "".join("%6d\t%s\n" % (i, cache[path][i - 1])
                   for i in range(d["start"], shown_end + 1) if i <= len(cache[path]))
    if shown_end < d["end"]:
        code += "[... lines %d-%d of this span not shown ...]\n" % (shown_end + 1, d["end"])
    out.append({"path": path, "symbol": d["name"], "kind": d["kind"], "start": d["start"],
                "end": d["end"], "score": -neg, "bm25": score, "identifiers": matched,
                "code": code})
print(json.dumps({"files": len(paths), "documents": n, "query_terms": len(query_terms),
                  "identifiers": idents, "spans": out}))
'''

_PYTHON = (
    'PY=/opt/conda/envs/testbed/bin/python; [ -x "$PY" ] || '
    "PY=$(command -v python3 || command -v python) || "
    "{ echo 'no Python interpreter in the container' >&2; exit 3; }\n"
)


@dataclass(frozen=True)
class Span:
    path: str
    symbol: str
    kind: str
    start: int
    end: int
    score: float
    identifiers: tuple[str, ...] = ()
    #: Numbered lines, cut to SPAN_MAX_LINES.
    code: str = ""

    def describe(self) -> dict[str, Any]:
        return {
            "path": self.path, "symbol": self.symbol, "kind": self.kind, "start": self.start,
            "end": self.end, "score": self.score, "identifiers": list(self.identifiers),
        }  # fmt: skip


def localise_script(mode: str = "rank", top_k: int = TOP_K) -> str:
    """The shell script that writes the index script and runs it in the repository root."""
    if mode not in ("rank", "spans"):
        raise ValueError(f"unknown mode {mode!r}")
    args = " ".join(
        shlex.quote(str(a))
        for a in (
            mode, top_k, BM25_K1, BM25_B, BOOST_PER_IDENTIFIER, MAX_IDENTIFIERS_BOOSTED,
            BOOST_NAME, SPAN_MAX_LINES, MAX_FILE_BYTES, MODULE_HEAD_LINES,
        )
    )  # fmt: skip
    return (
        _PYTHON
        + "F=$(mktemp /tmp/devagent_localise.XXXXXX) || exit 3\n"
        + "cat > \"$F\" <<'DEVAGENT_LOCALISE_PY'\n"
        + _LOCALISE_PY.strip("\n")
        + "\nDEVAGENT_LOCALISE_PY\n"
        + f'"$PY" "$F" {args}; status=$?; rm -f "$F"; exit $status\n'
    )


def parse_output(stdout: str) -> dict[str, Any]:
    """The index script's JSON (its last line)."""
    lines = stdout.strip().splitlines()
    if not lines:
        raise ValueError("the localisation script printed nothing")
    return json.loads(lines[-1])


def localise(
    sandbox: Any, problem_statement: str, *, root: str, top_k: int = TOP_K, timeout: float = 300
) -> tuple[list[Span], dict[str, Any]]:
    """Rank the repository's spans against ``problem_statement``. Returns ``(spans, stats)``.

    Raises:
        RuntimeError: the script failed in the container.
    """
    result = sandbox.exec(
        f"cd {shlex.quote(root)}\n" + localise_script("rank", top_k),
        activate=False,
        stdin=problem_statement.encode("utf-8"),
        timeout=timeout,
        max_output_bytes=_MAX_OUTPUT_BYTES,
    )
    if result.exit_code != 0 or result.timed_out:
        detail = (result.stderr or "").strip()[-500:] or f"exit code {result.exit_code}"
        raise RuntimeError(f"localisation failed: {detail}")
    data = parse_output(result.stdout)
    spans = [
        Span(s["path"], s["symbol"], s["kind"], s["start"], s["end"], s["score"],
             tuple(s["identifiers"]), s.get("code", ""))
        for s in data["spans"]
    ]  # fmt: skip
    stats = {k: data[k] for k in ("files", "documents", "query_terms", "identifiers")}
    return spans, stats


def all_spans(sandbox: Any, *, root: str, timeout: float = 300) -> dict[str, list[list[Any]]]:
    """Every symbol span per indexed file: ``{path: [[name, kind, start, end], ...]}``."""
    result = sandbox.exec(
        f"cd {shlex.quote(root)}\n" + localise_script("spans"),
        activate=False,
        timeout=timeout,
        max_output_bytes=_MAX_OUTPUT_BYTES,
    )
    if result.exit_code != 0 or result.timed_out:
        raise RuntimeError(f"span listing failed: {(result.stderr or '').strip()[-500:]}")
    return parse_output(result.stdout)["spans"]


def render_spans(spans: list[Span], stats: Optional[dict] = None) -> str:
    """The tool's text for the model: each span's place, score and code."""
    head = (
        f"Top {len(spans)} code spans for the problem statement (BM25 over "
        f"{stats['documents']} functions, classes and modules in {stats['files']} files, "
        f"boosted by exact identifiers: {', '.join(stats['identifiers'][:12]) or 'none'})."
        if stats
        else f"Top {len(spans)} code spans."
    )
    parts = [head]
    for rank, span in enumerate(spans, 1):
        parts.append(
            f"\n[{rank}] {span.path}:{span.start}-{span.end} {span.kind} {span.symbol} "
            f"(score {span.score:.3f})\n{span.code}"
        )
    return "\n".join(parts)
