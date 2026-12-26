"""W3 T3: gold/empty validation under both graders (devagent.swe.candidates), offline."""

from __future__ import annotations

import importlib.util
import itertools
import json
import subprocess
import sys
from pathlib import Path

import pytest

from devagent.swe.candidates import (
    EMPTY_CHECK_PATCH,
    EMPTY_CHECK_PATH,
    PULL_BACKOFF_S,
    PULL_RETRIES,
    amend_pull_failures_from_log,
    classify,
    gold_patch_checks,
    is_image_error,
    is_transport_error,
    validate_candidate,
)
from devagent.swe.patch import changed_paths, is_artifact_path, is_test_path
from devagent.swe.sandbox import ImageInfo, SandboxError
from devagent.swe.tasks import read_rows_jsonl, tasks_from_splits

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "backend" / "tests" / "fixtures" / "swe_rebench_rows.jsonl"
TASK = tasks_from_splits(read_rows_jsonl(FIXTURE))[0]
F2P = list(TASK.evaluation.FAIL_TO_PASS)


def _file(path: str, body: str = "+x\n") -> str:
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-y\n{body}"


def _info(image: str) -> ImageInfo:
    return ImageInfo(image, "sha256:1", "digest", 5_000_000_000, 12.5, False)


class Graders:
    """Scripted graders: ``outcomes[(grader, label)] = (resolved, f2p_passing)``."""

    def __init__(self, tmp_path: Path, outcomes=None, raises=None):
        self.tmp_path, self.calls = tmp_path, []
        self.outcomes = outcomes or {}
        self.raises = raises or {}
        self.counter = itertools.count()

    def default(self, label):
        return (False, []) if label == "empty" else (True, F2P)

    def ours(self, task, patch, label):
        self.calls.append(("ours", label, patch))
        if ("ours", label) in self.raises:
            raise self.raises[("ours", label)]
        resolved, passing = self.outcomes.get(("ours", label), self.default(label))
        return {
            "resolved": resolved,
            "report": {
                "resolved": resolved,
                "FAIL_TO_PASS": {"success": passing, "failure": []},
                "PASS_TO_PASS": {"success": [], "failure": []},
            },
        }

    def official(self, task, patch, label):
        self.calls.append(("official", label, patch))
        if ("official", label) in self.raises:
            raise self.raises[("official", label)]
        resolved, passing = self.outcomes.get(("official", label), self.default(label))
        path = self.tmp_path / f"report-{next(self.counter)}.json"
        status = {"FAIL_TO_PASS": {"success": passing, "failure": []}}
        path.write_text(
            json.dumps({task.instance_id: {"resolved": resolved, "tests_status": status}})
        )
        return {"resolved": resolved, "report_path": str(path)}


def _validate(graders, pull=_info):
    ticks = itertools.count()
    return validate_candidate(
        TASK, ours=graders.ours, official=graders.official, pull=pull,
        clock=lambda: float(next(ticks)),
    )  # fmt: skip


# --- the empty check and the gold patch checks ----------------------------------------


def test_the_empty_check_patch_adds_one_inert_file_that_no_rule_drops():
    assert changed_paths(EMPTY_CHECK_PATCH) == [EMPTY_CHECK_PATH]
    assert not is_test_path(EMPTY_CHECK_PATH) and not is_artifact_path(EMPTY_CHECK_PATH)
    assert not EMPTY_CHECK_PATH.endswith(".py") and "/" not in EMPTY_CHECK_PATH
    assert EMPTY_CHECK_PATCH.strip()  # the official grader skips an empty prediction


def test_gold_patch_checks_list_dropped_files_and_pytest_configuration():
    patch = "".join(
        [
            _file("src/pkg/mod.py"),
            _file("tests/test_mod.py"),
            _file("conftest.py"),
            _file("pyproject.toml", "+[tool.pytest.ini_options]\n"),
            _file("sub/pyproject.toml", "+[project]\n"),
            _file("setup.cfg"),
            _file("tox.ini"),
            _file("docs/old.orig"),
        ]
    )

    checks = gold_patch_checks(patch)

    assert {d["path"]: d["why"] for d in checks["dropped"]} == {
        "tests/test_mod.py": "test file",
        "conftest.py": "test file",
        "docs/old.orig": "artifact",
    }
    assert checks["pytest_config"] == ["conftest.py", "pyproject.toml", "setup.cfg", "tox.ini"]
    assert len(checks["gold_files"]) == 8


# --- one task ---------------------------------------------------------------------------


def test_a_task_whose_every_run_behaves_is_valid(tmp_path):
    graders = Graders(tmp_path)

    record = _validate(graders)

    assert record["status"] == "valid" and record["reasons"] == []
    labels = [(r["grader"], r["label"]) for r in record["runs"]]
    assert labels == [
        (g, label)
        for label in ("gold-1", "gold-2", "gold-3", "empty")
        for g in ("ours", "official")
    ]
    gold_patches = {p for g, label, p in graders.calls if label != "empty"}
    assert gold_patches == {TASK.evaluation.patch}
    assert {p for g, label, p in graders.calls if label == "empty"} == {EMPTY_CHECK_PATCH}
    assert record["gold_seconds"] == {"ours": [1.0, 1.0, 1.0], "official": [1.0, 1.0, 1.0]}
    assert record["image_info"]["size_bytes"] == 5_000_000_000
    assert all(r["f2p_passing"] == F2P for r in record["runs"] if r["kind"] == "gold")


def test_one_unresolved_gold_run_makes_the_task_invalid_and_is_a_disagreement(tmp_path):
    record = _validate(Graders(tmp_path, outcomes={("official", "gold-2"): (False, [])}))

    assert record["status"] == "invalid"
    assert record["reasons"] == ["gold_unresolved: official gold-2", "graders_disagree: gold-2"]


def test_an_empty_check_that_passes_a_fail_to_pass_test_is_invalid(tmp_path):
    record = _validate(Graders(tmp_path, outcomes={("ours", "empty"): (False, F2P[:1])}))

    assert record["status"] == "invalid"
    assert record["reasons"] == ["empty_passes_fail_to_pass: ours"]


def test_an_empty_check_that_resolves_is_invalid(tmp_path):
    outcomes = {("ours", "empty"): (True, F2P), ("official", "empty"): (True, F2P)}

    record = _validate(Graders(tmp_path, outcomes=outcomes))

    assert "empty_resolves: ours" in record["reasons"]
    assert "empty_resolves: official" in record["reasons"]


def test_an_image_that_cannot_be_pulled_is_invalid_and_nothing_is_graded(tmp_path):
    graders = Graders(tmp_path)

    def broken(image):
        raise SandboxError("manifest unknown")

    record = _validate(graders, pull=broken)

    assert record["status"] == "invalid" and record["reasons"][0].startswith("image_pull_failed")
    assert graders.calls == [] and record["runs"] == []


SHORT_READ = (
    "pull failed for img: short read: expected 3280218460 bytes but got 633026090: unexpected EOF"
)


@pytest.mark.parametrize(
    "message, transport",
    [
        (SHORT_READ, True),
        ("dial tcp: lookup registry-1.docker.io: Temporary failure in name resolution", True),
        ("read tcp 10.0.0.2:443: connection reset by peer", True),
        ("net/http: TLS handshake timeout", True),
        ("manifest unknown: manifest unknown", False),
        ("pull access denied for x, repository does not exist", False),
        ("pull failed", False),
    ],
)
def test_transport_errors_are_told_apart_from_image_errors(message, transport):
    assert is_transport_error(message) is transport


def _flaky(failures: list[str]):
    """A pull that raises each of ``failures`` in turn, then succeeds."""
    tries = []

    def pull(image):
        tries.append(image)
        if len(tries) <= len(failures):
            raise SandboxError(failures[len(tries) - 1])
        return _info(image)

    return pull, tries


def test_a_transport_failure_is_retried_with_backoff_and_then_succeeds(tmp_path):
    pull, tries = _flaky([SHORT_READ, SHORT_READ])
    waits: list[float] = []

    record = validate_candidate(
        TASK, ours=Graders(tmp_path).ours, official=Graders(tmp_path).official, pull=pull,
        sleep=waits.append,
    )  # fmt: skip

    assert len(tries) == 3 and waits == list(PULL_BACKOFF_S[:2])
    assert record["status"] == "valid" and len(record["pull_failures"]) == 2


def test_an_image_error_is_not_retried(tmp_path):
    pull, tries = _flaky(["manifest unknown"])
    waits: list[float] = []

    record = validate_candidate(
        TASK, ours=Graders(tmp_path).ours, official=Graders(tmp_path).official, pull=pull,
        sleep=waits.append, infrastructure_check=lambda: "would not be asked",
    )  # fmt: skip

    assert len(tries) == 1 and waits == []
    assert record["status"] == "invalid" and record["reasons"][0].startswith("image_pull_failed")
    assert "infrastructure_check_after_pull" not in record


def test_a_transport_failure_followed_by_a_failed_infrastructure_check_is_an_error(tmp_path):
    pull, tries = _flaky([SHORT_READ] * (PULL_RETRIES + 1))
    graders = Graders(tmp_path)

    record = validate_candidate(
        TASK, ours=graders.ours, official=graders.official, pull=pull, sleep=lambda s: None,
        infrastructure_check=lambda: "DNS cannot resolve registry-1.docker.io",
    )  # fmt: skip

    assert len(tries) == PULL_RETRIES + 1
    assert record["status"] == "error" and "amendment 2026-12-23" in record["reasons"][0]
    assert record["infrastructure_check_after_pull"].startswith("DNS")
    assert graders.calls == []


UNREACHABLE = (
    "pull failed for img: Error response from daemon: failed to resolve reference "
    '"docker.io/img": failed to do request: Head "https://registry-1.docker.io/v2/": dialing '
    "registry-1.docker.io:443: connecting to 1.2.3.4:443: no route to host"
)


@pytest.mark.parametrize(
    "message, image_error",
    [
        (SHORT_READ, False),
        (UNREACHABLE, False),
        ("dial tcp: lookup registry-1.docker.io on 10.0.0.1:53: no such host", False),
        ("toomanyrequests: You have reached your pull rate limit", False),
        ("permission denied while trying to connect to the Docker daemon socket", False),
        ("pull failed", False),
        ("manifest unknown: manifest unknown", True),
        ('failed to resolve reference "docker.io/x:latest": docker.io/x:latest: not found', True),
        ("pull access denied for x, repository does not exist", True),
        ("no matching manifest for linux/amd64 in the manifest list entries", True),
    ],
)
def test_only_a_registry_answer_about_the_image_is_an_image_error(message, image_error):
    assert is_image_error(message) is image_error


@pytest.mark.parametrize("message", [SHORT_READ, UNREACHABLE])
def test_an_unreachable_registry_never_makes_a_task_invalid(tmp_path, message):
    # Approved 2026-12-23. The check can pass again by the time it is asked.
    pull, tries = _flaky([message] * (PULL_RETRIES + 1))

    record = validate_candidate(
        TASK, ours=Graders(tmp_path).ours, official=Graders(tmp_path).official, pull=pull,
        sleep=lambda s: None, infrastructure_check=lambda: None,
    )  # fmt: skip

    assert len(tries) == PULL_RETRIES + 1
    assert record["status"] == "error" and record["infrastructure_check_after_pull"] is None


LOG = """\
[19/50] a__b-19
    valid []
[20/50] c__d-20
    invalid ['image_pull_failed: {error}']
stopped before e__f-21: DNS cannot resolve registry-1.docker.io: [Errno -3] Temporary failure
evaluation exit 3
"""


def _pull_failed(task_id: str, error: str = SHORT_READ) -> dict:
    return {"instance_id": task_id, "status": "invalid", "reasons": [f"image_pull_failed: {error}"]}


def test_the_amendment_reclassifies_an_earlier_transport_failure_from_the_log():
    records = [
        {"instance_id": "a__b-19", "status": "valid", "reasons": []},
        _pull_failed("c__d-20"),
    ]

    amended = amend_pull_failures_from_log(records, LOG.format(error=SHORT_READ))

    assert amended == ["c__d-20"]
    record = records[1]
    assert record["status"] == "error" and "from the log" in record["reasons"][0]
    assert record["amended_from"]["status"] == "invalid"
    assert record["amended_from"]["evidence"][2].startswith("stopped before e__f-21")
    assert records[0]["status"] == "valid"


@pytest.mark.parametrize(
    "log, error",
    [
        (LOG.replace("stopped before e__f-21", "[21/50] e__f-21\n    valid []\nx"), SHORT_READ),
        (LOG, "manifest unknown"),  # not a transport error
        ("", SHORT_READ),  # no log evidence
    ],
)
def test_the_amendment_needs_a_transport_error_and_a_failed_check_right_after(log, error):
    records = [_pull_failed("c__d-20", error)]

    assert amend_pull_failures_from_log(records, log.format(error=error)) == []
    assert records[0]["status"] == "invalid"


def test_a_container_that_will_not_start_is_invalid(tmp_path):
    graders = Graders(tmp_path, raises={("ours", "gold-1"): SandboxError("no start")})

    record = _validate(graders)

    assert record["status"] == "invalid"
    assert record["reasons"][0].startswith("container_failed")
    assert len(graders.calls) == 1


def test_a_grader_crash_is_an_infrastructure_error_not_a_verdict(tmp_path):
    graders = Graders(tmp_path, raises={("official", "gold-3"): RuntimeError("no official report")})

    record = _validate(graders)

    assert record["status"] == "error"
    assert record["reasons"] == ["official gold-3: RuntimeError: no official report"]


def test_classify_does_not_call_a_missing_official_verdict_a_disagreement():
    runs = [{"kind": "gold", "label": "gold-1", "grader": "ours", "verdict": {"resolved": True}}]

    assert classify(runs) == ("valid", [])


# --- the script ---------------------------------------------------------------------------


def _script():
    spec = importlib.util.spec_from_file_location(
        "devagent_validate_candidates", ROOT / "scripts" / "validate_candidates.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script = _script()


def test_the_evaluation_pool_needs_the_w3_validation_flag(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(script, "open_dataset_copy", None)

    code = script.main(["--pool", "evaluation", "--out", str(tmp_path / "r.json")])

    assert code == 2 and "--w3-validation" in capsys.readouterr().err
    assert not (tmp_path / "r.json").exists()


def test_the_development_selection_is_the_pool_minus_w1s_validated_tasks():
    ids = script.select("development", script.POOLS, script.W1_VALIDATION)
    w1 = {t["instance_id"] for t in json.loads(script.W1_VALIDATION.read_text())["tasks"]}
    pool = [e["instance_id"] for e in json.loads(script.POOLS.read_text())["development"]]

    assert ids == [i for i in pool if i not in w1] and len(ids) == 4


def test_batch_a_is_the_first_30_valid_in_draw_order():
    order = [f"t{i}" for i in range(40)]
    records = [{"instance_id": i, "status": "invalid" if n % 7 == 0 else "valid"}
               for n, i in enumerate(reversed(order))]  # fmt: skip

    a, b = script.batches(records, order)

    valid = [
        i for i in order if next(r for r in records if r["instance_id"] == i)["status"] == "valid"
    ]
    assert a == valid[:30] and b == valid[30:]


def test_the_report_renders_pending_and_finished_tasks(tmp_path):
    record = {
        "instance_id": "a__b-1", "status": "invalid", "reasons": ["gold_unresolved: ours gold-1"],
        "image_info": {"size_bytes": 2_000_000_000}, "gold_seconds": {"ours": [1.0]},
        "patch_rule": {"dropped": [], "pytest_config": ["tox.ini"], "gold_files": []},
        "image_kept": False,
    }  # fmt: skip
    report = {"pools": {"evaluation": {"order": ["a__b-1", "c__d-2"], "tasks": [record]}}}

    script.write(tmp_path / "v.json", report)

    text = (tmp_path / "v.md").read_text()
    assert "| 2 | `c__d-2` | pending |" in text and "gold_unresolved" in text
    saved = json.loads((tmp_path / "v.json").read_text())
    assert saved["pools"]["evaluation"]["summary"]["gold_pytest_config"] == {"a__b-1": ["tox.ini"]}
    assert saved["batch_a"] == []


#: The evaluation's 50 candidates in draw order (DECISIONS, 2026-12-26, "The freeze").
EVAL_MANIFEST = ROOT / "experiments" / "w4" / "eval_manifest.json"
#: The only place that may name them: the manifest, the draft, the validation, and what the
#: run writes (records, halts, reports, tables, a re-run plan). A directory and not a list
#: of files, because this test is locked once the run has started.
EVAL_ID_DIR = "experiments/w4/"


def _evaluation_ids() -> list[str]:
    manifest = json.loads(EVAL_MANIFEST.read_text(encoding="utf-8"))
    return [e["instance_id"] for e in manifest["evaluation"]]


def _checked_files(root: Path) -> list[str]:
    """Every file git lists in ``root``, tracked or not, that may not name a candidate."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return sorted({f for f in listed.split("\0") if f and not f.startswith(EVAL_ID_DIR)})


def _named_in(root: Path, files: list[str], ids: list[str]) -> list[tuple[str, int]]:
    """``(file, draw position)`` of every mention: positions, never the IDs themselves."""
    found = []
    for name in files:
        path = root / name
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            found += [(name, n) for n, i in enumerate(ids, 1) if i in text]
    return found


def test_no_evaluation_candidate_is_named_in_the_repository_outside_experiments_w4():
    ids = _evaluation_ids()
    files = _checked_files(ROOT)
    assert len(set(ids)) == 50 and len(files) > 100  # the manifest and the listing worked

    assert _named_in(ROOT, files, ids) == []


def test_the_evaluation_id_check_allows_experiments_w4_and_nothing_else(tmp_path):
    ids = _evaluation_ids()
    allowed = [
        "experiments/w4/eval_records.jsonl",
        "experiments/w4/eval_records_halts.jsonl",
        "experiments/w4/eval_records_rerun_plan.json",
        "experiments/w4/eval_records_official_reports/run.json",
        "experiments/w4/eval_tables.md",
    ]
    refused = [
        "README.md",
        "backend/tests/test_x.py",
        "docs/DECISIONS.md",
        "experiments/w3/report.md",
        "experiments/w4_notes.md",
    ]
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for name in allowed + refused:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"see {ids[2]}\n", encoding="utf-8")

    assert _named_in(tmp_path, _checked_files(tmp_path), ids) == [(name, 3) for name in refused]


class FakeCopy:
    revision = "34d5a58864acf91613740a09ec5d205228dcfa39"
    sha256 = "0" * 64

    def describe(self):
        return {"revision": self.revision, "local_copy_sha256": self.sha256}


@pytest.fixture
def fake_run(tmp_path, monkeypatch):
    """``main`` over the fixture's tasks with fake graders, Docker and dataset copy."""
    rows = read_rows_jsonl(FIXTURE)
    ids = [t.instance_id for t in tasks_from_splits(rows)]
    pools = tmp_path / "pools.json"
    pools.write_text(json.dumps({"evaluation": [{"instance_id": i} for i in ids]}))
    state = {"statuses": {}, "removed": [], "validated": [], "down": None, "present": set()}
    monkeypatch.setattr(script, "open_dataset_copy", lambda path: FakeCopy())
    monkeypatch.setattr(script, "read_dataset_copy", lambda copy: rows)
    monkeypatch.setattr(script, "OfficialGrader", lambda **kwargs: None)
    monkeypatch.setattr(script, "remove_image", state["removed"].append)
    monkeypatch.setattr(script, "infrastructure_down", lambda: state["down"])

    def validate(task, **kwargs):
        state["validated"].append(task.instance_id)
        status = state["statuses"].get(task.instance_id, "valid")
        if isinstance(status, list):  # one status per try
            status = status.pop(0)
        return {
            "instance_id": task.instance_id, "image": task.public.docker_image,
            "status": status, "reasons": [] if status == "valid" else ["x"],
            "image_info": {"size_bytes": 1, "already_present": task.instance_id in state["present"]},
            "runs": [],
            "patch_rule": {"dropped": [], "pytest_config": [], "gold_files": []},
        }  # fmt: skip

    monkeypatch.setattr(script, "validate_candidate", validate)
    argv = ["--pool", "evaluation", "--w3-validation", "--pools-file", str(pools),
            "--out", str(tmp_path / "v.json"), "--dataset-dir", str(tmp_path)]  # fmt: skip
    return ids, state, argv, tmp_path / "v.json"


def test_main_prunes_every_image_it_pulled_and_retries_only_unclassified_tasks(fake_run):
    ids, state, argv, out = fake_run
    state["statuses"] = {ids[0]: "invalid", ids[-1]: "error"}
    state["present"] = {ids[1]}  # on disk before the task: someone else's image

    assert script.main([*argv, "--passes", "1"]) == 0

    report = json.loads(out.read_text())
    assert report["batch_a"] == ids[1:-1]
    kept = {r["instance_id"]: r["image_kept"] for r in report["pools"]["evaluation"]["tasks"]}
    assert kept == {i: i == ids[1] for i in ids}
    assert len(state["removed"]) == len(ids) - 1

    state["validated"].clear()
    state["statuses"] = {}
    assert script.main(argv) == 0
    assert state["validated"] == [ids[-1]]  # only the unclassified task runs again
    assert json.loads(out.read_text())["batch_a"] == ids[1:]


def test_a_retried_task_keeps_its_earlier_unclassified_try(fake_run):
    ids, state, argv, out = fake_run
    state["statuses"] = {ids[0]: "error"}
    assert script.main([*argv, "--passes", "1"]) == 0
    state["statuses"] = {}

    assert script.main(argv) == 0

    first = json.loads(out.read_text())["pools"]["evaluation"]["tasks"]
    record = next(r for r in first if r["instance_id"] == ids[0])
    assert record["status"] == "valid"
    assert [t["status"] for t in record["earlier_tries"]] == ["error"]


def test_an_unclassified_task_is_run_again_after_the_others(fake_run):
    # A download that kept failing leaves "error": never a verdict, and tried again.
    ids, state, argv, out = fake_run
    state["statuses"] = {ids[0]: ["error", "error", "valid"]}

    assert script.main(argv) == 0

    assert state["validated"] == [*ids, ids[0], ids[0]]
    tasks = json.loads(out.read_text())["pools"]["evaluation"]["tasks"]
    record = next(r for r in tasks if r["instance_id"] == ids[0])
    assert record["status"] == "valid"
    assert [t["status"] for t in record["earlier_tries"]] == ["error", "error"]


def test_a_task_that_never_classifies_stays_an_error_after_the_last_pass(fake_run):
    ids, state, argv, out = fake_run
    state["statuses"] = {ids[0]: "error"}

    assert script.main(argv) == 0

    assert state["validated"].count(ids[0]) == script.PASSES
    summary = json.loads(out.read_text())["pools"]["evaluation"]["summary"]
    assert list(summary["error"]) == [ids[0]] and summary["invalid"] == {}


def test_main_waits_for_the_infrastructure_when_asked(fake_run, monkeypatch):
    ids, state, argv, _ = fake_run
    answers = iter(["DNS cannot resolve registry-1.docker.io"] * 2)
    monkeypatch.setattr(script, "infrastructure_down", lambda: next(answers, None))
    waits: list[float] = []
    monkeypatch.setattr(script.time, "sleep", waits.append)

    assert script.main([*argv, "--wait-hours", "1"]) == 0

    assert waits == [script.WAIT_INTERVAL_S] * 2 and state["validated"] == ids


def test_amend_from_log_rewrites_the_report_and_validates_nothing(fake_run, tmp_path):
    ids, state, argv, out = fake_run
    out.write_text(json.dumps({"pools": {"evaluation": {
        "order": ids, "tasks": [{
            **_pull_failed(ids[0]), "image": "img", "image_info": {}, "runs": [],
            "patch_rule": {"dropped": [], "pytest_config": [], "gold_files": []},
        }],
    }}}))  # fmt: skip
    log = tmp_path / "t3.log"
    log.write_text(LOG.format(error=SHORT_READ).replace("c__d-20", ids[0]))

    assert script.main([*argv, "--amend-from-log", str(log)]) == 0

    report = json.loads(out.read_text())
    assert report["pools"]["evaluation"]["tasks"][0]["status"] == "error"
    assert state["validated"] == []


def test_main_stops_before_a_task_when_the_infrastructure_is_down(fake_run, capsys):
    ids, state, argv, out = fake_run
    state["down"] = "DNS cannot resolve registry-1.docker.io"

    assert script.main(argv) == 3

    assert state["validated"] == [] and "stopped before" in capsys.readouterr().out
    assert json.loads(out.read_text())["pools"]["evaluation"]["tasks"] == []


@pytest.mark.parametrize("failure", ["dns", "docker"])
def test_validation_stops_when_dns_or_docker_is_down(monkeypatch, failure):
    def no_dns(*args, **kwargs):
        raise OSError("Temporary failure in name resolution")

    class Done:
        returncode = 1

    monkeypatch.setattr(script, "DNS_WAIT_S", 0)  # the retry itself: test_swe_preflight
    if failure == "dns":
        monkeypatch.setattr(script.socket, "getaddrinfo", no_dns)
    else:
        monkeypatch.setattr(script.socket, "getaddrinfo", lambda *a, **k: [])
        monkeypatch.setattr(script.subprocess, "run", lambda *a, **k: Done())

    reason = script.infrastructure_down()

    assert reason and ("DNS" in reason if failure == "dns" else "docker" in reason)


def test_a_pause_file_stops_the_validator_between_tasks_and_removing_it_resumes(
    fake_run, monkeypatch
):
    ids, state, argv, out = fake_run
    pause = out.with_suffix(".pause")
    real = script.validate_candidate

    def validate_then_pause(task, **kwargs):
        pause.touch()
        return real(task, **kwargs)

    monkeypatch.setattr(script, "validate_candidate", validate_then_pause)
    assert script.main(argv) == script.PAUSED_EXIT
    assert state["validated"] == ids[:1]  # the running task finished and was recorded

    monkeypatch.setattr(script, "validate_candidate", real)
    assert script.main(argv) == script.PAUSED_EXIT and state["validated"] == ids[:1]
    pause.unlink()
    assert script.main(argv) == 0
    assert state["validated"] == ids
